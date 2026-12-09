"""Check the allowlisted plan contract before any simulator write."""
from math import ceil


def validate(plan, briefing, master):
    if set(plan) != {"day","runs","purchases","overtime"} or plan["day"] != briefing["day"]:
        raise ValueError("Plan schema or day is invalid")
    orders = {o["id"]:o for o in briefing["orders"]}
    cap = master["overtime"]["max_min_per_station_per_day"]
    seen = set()
    for run in plan["runs"]:
        if set(run) != {"order","station","qty"}:
            raise ValueError("Invalid production run fields")
        order = orders.get(run["order"])
        station = run["station"]
        key = (run["order"], station)
        if (not order or station not in master["products"][order["product"]]["routing_min_per_unit"]
                or type(run["qty"]) is not int or not 0 < run["qty"] <= ceil(order["qty"]*1.15)
                or key in seen):
            raise ValueError("Invalid production run")
        seen.add(key)
    for station, minutes in plan["overtime"].items():
        if station not in master["stations"] or type(minutes) is not int or not 0 < minutes <= cap:
            raise ValueError("Invalid overtime request")
    seen.clear()
    for buy in plan["purchases"]:
        if set(buy) != {"material","supplier","qty","expedite"}:
            raise ValueError("Invalid purchase fields")
        material = buy["material"]
        options = master["materials"].get(material,{}).get("supplier_options",[])
        option = next((opt for opt in options if opt["supplier"] == buy["supplier"]),None)
        qty = buy["qty"]
        if (not option or type(qty) is not int or not option["moq"] <= qty <= 1_000_000
                or qty % option["order_multiple"] or type(buy["expedite"]) is not bool or material in seen):
            raise ValueError("Invalid purchase request")
        seen.add(material)


def check_dry_run(result):
    if result.get("error") or result["warnings"] or any(r["limited_by"] == "invalid" for r in result["runs"]):
        raise ValueError("Simulator validation rejected the draft. Refresh and review the plan.")
    return [r for r in result["runs"] if r["limited_by"]]
