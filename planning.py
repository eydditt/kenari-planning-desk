"""Rolling-horizon scheduler and material requirements planner."""
import copy
import csv
import math
import statistics
from collections import defaultdict
from pathlib import Path
from time import perf_counter

from inbox import parse

ROOT = Path(__file__).resolve().parent


class History:
    def __init__(self):
        demand = defaultdict(float)
        delays = defaultdict(list)
        with (ROOT / "history/orders_history.csv").open(newline="") as stream:
            for row in csv.DictReader(stream):
                demand[row["product"]] += float(row["qty"]) / 60
        with (ROOT / "history/supplier_history.csv").open(newline="") as stream:
            for row in csv.DictReader(stream):
                days = max(0, int(row["actual_lead_days"]) - int(row["promised_lead_days"]))
                delays[row["supplier"]].append(days)
        self.demand = demand
        self.delays = {s: round(statistics.mean(values), 2) for s, values in delays.items()}


class Planner:
    def __init__(self, master):
        self.master = master
        self.stations = master["stations"]
        self.products = master["products"]
        self.materials = master["materials"]
        self.history = History()
        self.facts = {}
        self._bom_cache = {}

    def make(self, briefing):
        self._bom_cache.clear()
        t = perf_counter()
        today = self.today = briefing["day"]
        end = self.end = briefing["last_day"]
        self.orders = briefing["orders"]
        for message in briefing["inbox"]:
            key = (message["day"], message["id"], message["text"])
            if key not in self.facts:
                self.facts[key] = parse(message, self.master, end)
        self.active = list(self.facts.values())
        self.status = briefing["station_status"]
        self.pos = self.arrivals(briefing["purchase_orders"])
        stock = dict(briefing["stock"])
        last = briefing["last_product_on_station"]
        horizon = min(today + 11, end)
        _, ideal, _ = self.project(stock, last, horizon, [], "balanced", 0, unlimited=True)
        purchases, balances = self.replenish(stock, ideal)
        candidates = []
        for policy in ("balanced", "deadline", "throughput"):
            for overtime in (0, min(120, self.master["overtime"]["max_min_per_station_per_day"])):
                days, usage, done = self.project(stock, last, min(today + 5, end), purchases, policy, overtime)
                if days:
                    candidates.append((self.score(days, done), days, done, policy))
        if candidates:
            _, days, done, policy = min(candidates, key=lambda x: x[0])
        else:
            days, done, policy = [], {}, "balanced"
        current = days[0] if days else {"runs": [], "overtime": {}, "used": {}}
        materials = self.material_view(ideal, stock, balances, purchases)
        orders = self.order_view(done, materials)
        machine = []
        for station, settings in self.stations.items():
            caps = [self.capacity(station, d) for d in range(today, today+6)]
            machine.append({"station": station, "name": settings["name"], "status": self.status[station],
                            "capacity": caps, "return_day": next((today+i for i, c in enumerate(caps)
                                                                 if c == settings["capacity_min_per_day"]), None),
                            "used": current["used"].get(station, 0),
                            "overtime": current["overtime"].get(station, 0)})
        plan = {"day": today, "runs": current["runs"], "overtime": current["overtime"],
                "purchases": [{k: p[k] for k in ("material", "supplier", "qty", "expedite")} for p in purchases]}
        flags = []
        if plan["overtime"]:
            flags.append(f'Approve {sum(plan["overtime"].values())} overtime minutes.')
        if any(p["expedite"] for p in purchases):
            premium = sum(p["premium"] for p in purchases)
            flags.append(f"Approve RM {premium:,.2f} in expedite premiums.")
        if any(f["confidence"] in ("estimate", "review") and f["day"] == today for f in self.active):
            flags.append("Review uncertain inbox details and contact the sender where needed.")
        if any(o["risk"] != "On track" for o in orders):
            flags.append("Review due dates and material constraints for at-risk jobs.")
        return {"day": today, "last_day": end, "finished": briefing["finished"],
                "plan": plan, "tomorrow": days[1]["runs"] if len(days) > 1 else [],
                "orders": orders, "materials": materials, "stations": machine,
                "events": [f for f in self.active if f["day"] == today],
                "flags": flags, "policy": policy, "replan_ms": round((perf_counter()-t)*1000, 1)}

    def capacity(self, station, day):
        cap = self.stations[station]["capacity_min_per_day"]
        fractions = [f["fraction"] for f in self.active if f["type"] == "breakdown"
                     and f["station"] == station and f["first"] <= day <= f["end"]]
        if day == self.today:
            status = self.status[station]
            if status == "DOWN":
                return 0
            if status == "UP":
                return cap
            if status == "DEGRADED":
                # Exact lost minutes are unavailable. Use the reported fraction if credible.
                return max(0, int(cap * (1 - min(.9, sum(fractions) or .5))))
        return max(0, int(cap * (1 - sum(fractions))))

    def bom(self, product, day, station):
        key = (product, day, station)
        if key not in self._bom_cache:
            lines = {l["material"]: l["qty"] for l in self.products[product]["bom"] if l["station"] == station}
            for f in sorted((f for f in self.active if f["type"] == "bom_change" and f["product"] == product
                             and f["station"] == station and f["effective_day"] <= day),
                            key=lambda f: f["effective_day"]):
                lines.pop(f["old"], None)
                lines[f["new"]] = f["qty"]
            self._bom_cache[key] = tuple(lines.items())
        return self._bom_cache[key]

    def arrivals(self, pos):
        adjusted = []
        for p in pos:
            eta = p["promised_arrival"]
            for f in self.active:
                if (f["type"] == "supplier_delay" and p["supplier"] == f["supplier"]
                        and p["ordered_day"] < f["day"] and f["first"] <= eta <= f["end"]):
                    eta += f["delay"]
            adjusted.append(dict(p, eta=max(self.today if eta >= self.today else self.today+1, eta)))
        return adjusted

    def scrap(self, station, product, day):
        base = .01 if station == "S5" else .005
        for f in self.active:
            if (f["type"] == "yield_drop" and f["station"] == station
                    and f["product"] in (None, product) and f["first"] <= day <= f["end"]):
                base = max(base, f["scrap"])
        return base

    def holds(self, day):
        return [(f["material"], f["qty"]) for f in self.active
                if f["type"] == "quality_hold" and f["effective_day"] == day]

    def project(self, stock, last, horizon, buys, policy, ot_limit, unlimited=False):
        stock = defaultdict(float, stock)
        last = dict(last)
        wip = {o["id"]: dict(o["wip"]) for o in self.orders}
        done = {}
        days, usage = [], defaultdict(lambda: defaultdict(lambda: defaultdict(float)))
        for day in range(self.today, horizon+1):
            for p in self.pos + buys:
                if p["eta"] == day:
                    stock[p["material"]] += p["qty"]
            for m, qty in self.holds(day):
                stock[m] = max(0, stock[m] - qty)
            runs, overtime, used = [], {}, {}
            for station in sorted(self.stations):
                cap = self.capacity(station, day)
                minutes = 0
                remaining = {o["id"]: o for o in self.orders if o["id"] not in done
                             and station in self.products[o["product"]]["routing_min_per_unit"]}
                while remaining and minutes < cap + (ot_limit if cap else 0):
                    choices = []
                    for oid, o in remaining.items():
                        product = o["product"]
                        routing = self.products[product]["routing_min_per_unit"]
                        route = sorted(routing)
                        idx = route.index(station)
                        position = wip[oid][station]
                        rate = self.scrap(station, product, day)
                        target = o["qty"]
                        for downstream in reversed(route[idx:]):
                            target = math.ceil((target-.49)/(1-self.scrap(downstream, product, day)))
                        want = target - position
                        # Never feed a blocked next station far ahead of its recovery.
                        if idx+1 < len(route):
                            nxt = route[idx+1]
                            if not self.capacity(nxt, day):
                                want = min(want, max(0, math.ceil(self.stations[nxt]["capacity_min_per_day"]
                                                                 / routing[nxt]) - position + wip[oid][nxt]))
                        available = (wip[oid][route[idx-1]] if idx else math.ceil(o["qty"]*1.15)) - position
                        setup = 0 if last[station] == product else self.stations[station]["setup_min"]
                        slack = o["due"] - day
                        urgent = slack <= (2 if o["rush"] else 0)
                        extra = ot_limit if urgent and cap else 0
                        room = math.floor((cap+extra-minutes-setup+1e-8)/routing[station])
                        bom = self.bom(product, day, station)
                        mat = min((int(stock[m]/q + 1e-8) for m, q in bom), default=10**9) if not unlimited else 10**9
                        qty = min(want, available, room, mat)
                        if qty <= 0:
                            continue
                        if policy == "deadline":
                            priority = (-o["due"], o["penalty_per_day"], qty, -setup)
                        elif policy == "throughput":
                            priority = (o["rush"] * 500 + o["penalty_per_day"] * qty / max(1, want)
                                        - 22 * max(slack, 0) - setup, qty)
                        else:
                            priority = (o["penalty_per_day"]/(1+max(0, slack)*.32)
                                        + 50*qty/max(1, want) - setup*.85 - len(route[idx+1:])*7, qty)
                        choices.append((priority, oid, qty, setup, bom, rate))
                    if not choices:
                        break
                    _, oid, qty, setup, bom, rate = max(choices, key=lambda x: (x[0], x[1]))
                    o = remaining.pop(oid)
                    product = last[station] = o["product"]
                    minutes += setup + qty*self.products[product]["routing_min_per_unit"][station]
                    for m, q in bom:
                        stock[m] -= q*qty
                        usage[m][day][oid] += q*qty
                    wip[oid][station] += round(qty*(1-rate))
                    runs.append({"order": oid, "station": station, "qty": qty})
                    if station == max(self.products[product]["routing_min_per_unit"]) and wip[oid][station] >= o["qty"]:
                        done[oid] = day
                used[station] = round(minutes, 2)
                if minutes > cap + 1e-7:
                    overtime[station] = math.ceil(minutes-cap-1e-8)
            days.append({"day": day, "runs": runs, "overtime": overtime, "used": used})
        return days, usage, done

    def score(self, days, done):
        last = days[-1]["day"]
        cost = sum(sum(d["overtime"].values()) * self.master["overtime"]["cost_per_min"] for d in days)
        for o in self.orders:
            completion = done.get(o["id"], last+2)
            cost += max(0, completion-o["due"]) * o["penalty_per_day"]
            if o["id"] not in done:
                cost += o["penalty_per_day"]*.22
        # A marginal reward for useful work differentiates equally late projections.
        return cost - .04*sum(r["qty"] for d in days for r in d["runs"])

    def replenish(self, stock, usage):
        buys, balances = [], {}
        forecast = defaultdict(float)
        for product, daily in self.history.demand.items():
            if product in self.products:
                for station in self.products[product]["routing_min_per_unit"]:
                    for m, qty in self.bom(product, min(self.today+5,self.end), station):
                        forecast[m] += daily*qty
        for material, data in self.materials.items():
            options = data["supplier_options"]
            if not options:
                continue
            def lead(option):
                return option["lead_days"] + round(self.history.delays.get(option["supplier"],0)*.5)

            daily = {d: sum(v.values()) for d, v in usage[material].items()}
            pos = [p for p in self.pos if p["material"] == material]
            first_short, peak, cumulative = None, 0, {}
            balance = stock.get(material, 0)
            for d in range(self.today, self.end+1):
                balance += sum(p["qty"] for p in pos if p["eta"] == d)
                balance -= sum(q for m, q in self.holds(d) if m == material) + daily.get(d,0)
                cumulative[d] = round(balance, 3)
                if balance < -.001:
                    peak = max(peak, -balance)
                    first_short = d if first_short is None else first_short
            balances[material] = (first_short, cumulative, forecast[material])
            normal = sorted(options, key=lambda p: (lead(p), p["price_factor"]))[0]
            earliest = self.today + lead(normal)
            reserve = forecast[material] * min(7, max(0, self.end-earliest)) * .45
            # Buy only against a signal within the lead-time window; use earlier arrivals first.
            lookahead = min(self.end, earliest+3)
            if self.today+2 > self.end:
                continue
            open_gap = max(0., -min((v for d,v in cumulative.items() if d <= lookahead), default=0.))
            all_supply = stock.get(material, 0) + sum(p["qty"] for p in pos if p["eta"] <= lookahead)
            remaining_need = sum(daily.values()) + reserve - all_supply
            if open_gap <= .001 and remaining_need <= .001:
                continue
            chosen = normal
            expedite = False
            eta = earliest
            want = max(open_gap, remaining_need)
            exp_lead = self.master["expedite"]["lead_days"]
            exp_day = self.today + exp_lead
            cheap = min(options, key=lambda p: p["price_factor"])
            if self.today+lead(cheap) <= lookahead and (first_short is None or self.today+lead(cheap) <= first_short):
                chosen, eta = cheap, self.today+lead(cheap)
            if first_short is not None and first_short < earliest and exp_day < earliest:
                trial = max(0., -min((v for d,v in cumulative.items() if d < earliest), default=0.))
                exp_opt = min(options, key=lambda o: (self.lot(trial, o)*o["price_factor"], o["lead_days"]))
                units = self.lot(trial, exp_opt)
                premium = units*data["unit_cost"]*exp_opt["price_factor"]*(self.master["expedite"]["price_factor"]-1)
                exposed = {oid for d, group in usage[material].items() if first_short <= d < earliest
                           for oid in group}
                exposure = sum(o["penalty_per_day"]*max(0, min(earliest,self.end+1)-max(exp_day,o["due"]))
                               for o in self.orders if o["id"] in exposed)
                if trial > .001 and premium <= exposure*1.3:
                    chosen, expedite, eta, want = exp_opt, True, exp_day, trial
            if eta > self.end:
                continue
            qty = self.lot(want, chosen)
            if qty <= 0:
                continue
            premium = qty*data["unit_cost"]*chosen["price_factor"]*(self.master["expedite"]["price_factor"]-1) if expedite else 0
            buys.append({"material": material, "supplier": chosen["supplier"], "qty": qty,
                         "expedite": expedite, "eta": eta, "premium": round(premium,2),
                         "reason": f"Projected shortage from day {first_short}." if first_short is not None
                         else "Open orders and historical demand buffer exceed expected supply."})
        return buys, balances

    @staticmethod
    def lot(qty, option):
        multiple = option["order_multiple"]
        return math.ceil(max(qty-.00001, option["moq"]) / multiple)*multiple

    def material_view(self, usage, stock, balances, purchases):
        result = []
        for material in self.materials:
            if material not in balances:
                continue
            first_short, cumulative, forecast = balances[material]
            result.append({"material": material, "stock": round(stock.get(material, 0),3),
                           "forecast_daily": round(forecast,2), "short_day": first_short,
                           "positions": [{"day": d, "balance": cumulative[d]}
                                         for d in range(self.today, min(self.end,self.today+5)+1)],
                           "needs": [{"day": d, "qty": round(sum(orders.values()), 3),
                                      "orders": list(orders), "products": sorted({o["product"] for o in self.orders
                                                                                 if o["id"] in orders})}
                                     for d, orders in sorted(usage[material].items())],
                           "pos": [p for p in self.pos if p["material"] == material],
                           "buy": next((p for p in purchases if p["material"] == material), None)})
        return sorted(result, key=lambda m: (m["short_day"] is None, m["short_day"] or 0, m["material"]))

    def order_view(self, done, materials):
        orders = []
        for o in sorted(self.orders, key=lambda o: (o["due"], not o["rush"], -o["penalty_per_day"])):
            finish = done.get(o["id"])
            reasons = [m["material"] for m in materials if m["short_day"] is not None
                       and any(o["id"] in n["orders"] and n["day"] >= m["short_day"] for n in m["needs"])]
            affected = [s for s in o["wip"] if self.status[s] != "UP"]
            risk = "On track" if finish is not None and finish <= o["due"] else (
                "At risk" if o["due"] <= self.today+5 or reasons else "Outside 6-day projection")
            why = []
            if risk != "On track":
                if affected:
                    why.append("Reduced capacity at " + ", ".join(affected))
                if reasons:
                    why.append("Projected material gaps in " + ", ".join(reasons))
                if not why:
                    why.append("Shared capacity and remaining work")
            orders.append(dict(o, projected_day=finish, risk=risk, reason=". ".join(why)))
        return orders
