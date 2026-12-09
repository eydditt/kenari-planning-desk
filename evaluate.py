"""Reproduce 25-day evaluations with the original baseline client and simulator engine."""
import argparse
import contextlib
import io
import json
import random
import runpy
import statistics
import sys
import urllib.request
from copy import deepcopy
from pathlib import Path
from validation import check_dry_run, validate
from unittest.mock import patch

from gateway import Embedded, ROOT
from planning import Planner


def baseline(scenario):
    sim = Embedded(deepcopy(scenario))

    def open_call(request, *args, **kwargs):
        path = request.selector.replace("?dry_run=0", "")
        data = json.loads(request.data) if request.data else None
        return io.BytesIO(json.dumps(sim.call(path, data)).encode())

    with patch.object(sys, "argv", ["baseline_client.py"]), patch.object(urllib.request, "urlopen", open_call):
        with contextlib.redirect_stdout(io.StringIO()):
            runpy.run_path(str(ROOT / "baseline_client.py"), run_name="__main__")
    return sim.call("/report")


def ours(scenario):
    sim = Embedded(deepcopy(scenario))
    planner = Planner(sim.call("/master"))
    timing, checks, mismatches = [], [], []
    cuts = 0
    while not (brief := sim.call("/briefing"))["finished"]:
        draft = planner.make(brief)
        timing.append(draft["replan_ms"])
        labelled = [e for e in scenario["events"] if e.get("message") and e["announce_day"] == brief["day"]]
        for event, actual in zip(labelled, draft["events"], strict=True):
            correct = fields_match(event, actual)
            checks.append(correct)
            if not correct:
                mismatches.append({"event": event["id"], "expected": event["type"], "extracted": actual})
        validate(draft["plan"], brief, planner.master)
        preview = sim.call("/plan?dry_run=1", draft["plan"])
        check_dry_run(preview)
        result = sim.call("/plan", draft["plan"])
        if result["warnings"] or any(r["limited_by"] == "invalid" for r in result["runs"]):
            raise AssertionError(result)
        cuts += sum(1 for r in result["runs"] if r["limited_by"])
    return dict(sim.call("/report"), parse_correct=sum(checks), parse_total=len(checks), discrepancies=mismatches,
                replan_p50_ms=statistics.median(timing), replan_p95_ms=sorted(timing)[int(.95*(len(timing)-1))],
                replan_max_ms=max(timing), simulator_cut_runs=cuts)


def fields_match(e, f):
    t = e["type"]
    if t != f["type"]:
        return False
    if t == "bom_change":
        return (f["product"], f["effective_day"], f["old"], f["new"], f["qty"], f["station"]) == (
            e["product"], e["effective_day"], e["remove"]["material"], e["add"]["material"], e["add"]["qty"], e["add"]["station"])
    if t == "breakdown":
        losses = {int(day): loss for day,loss in e["loss"].items()}
        cap = __import__("app.master", fromlist=["STATIONS"]).STATIONS[e["station"]][1]
        return f["station"] == e["station"] and {
            d: round(cap*f["fraction"]) for d in range(f["first"],f["end"]+1)} == losses
    if t == "supplier_delay":
        return (f["supplier"],f["first"],f["end"],f["delay"]) == (e["supplier"], e["arr_from"], e["arr_to"],e["delay_days"])
    if t == "quality_hold":
        return (f["material"],f["qty"],f["effective_day"]) == (e["material"],e["qty"],e["day"])
    if t == "yield_drop":
        return (f["station"],f["product"],list(range(f["first"],f["end"]+1))) == (
            e["station"],e.get("product"),e["days"]) and abs(f["scrap"]-e["scrap"]) < 1e-7
    return f["order"] == (e["order"]["id"] if t == "new_order" else e["order_id"])


def custom_scenario(template, seed=603):
    """Perturb demand and add independently worded disruptions. This is a test fixture."""
    sc = deepcopy(template)
    sc["name"] = f"Kenari stress test (seed {seed})"
    rng = random.Random(seed)
    for o in sc["orders"] + [e["order"] for e in sc["events"] if e["type"] == "new_order"]:
        o["qty"] = max(10, round(o["qty"]*rng.uniform(.85, 1.15)))
    extra = [
        {"id":"T1","type":"breakdown","announce_day":3,"station":"S6","loss":{"3":720,"4":720},
         "message":{"text":"S6 rosak. Line stopped Day 3-4. Restoration expected on Day 5.",
                    "from":"Maintenance","channel":"WhatsApp"}},
        {"id":"T2","type":"quality_hold","announce_day":4,"day":4,"material":"PCB-F","qty":120,
         "message":{"text":"QA kuarantin 120 unit PCB-F. Failed inspection. Hold effective Day 4.",
                    "from":"QA","channel":"Email"}},
    ]
    sc["events"].extend(extra)
    sc["events"].sort(key=lambda e: e["announce_day"])
    return sc


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--extra-scenario", type=Path, help="Also compare an independent scenario to the baseline")
    cli.add_argument("--output", type=Path, default=ROOT / "evaluation-results.json")
    args = cli.parse_args()
    paths = [ROOT/"scenarios/practice1.json", ROOT/"scenarios/practice2.json"]
    scenarios = [json.loads(p.read_text(encoding="utf-8")) for p in paths]
    scenarios.append(custom_scenario(scenarios[0]))
    if args.extra_scenario:
        scenarios.append(json.loads(args.extra_scenario.read_text(encoding="utf-8-sig")))
    results = []
    for sc in scenarios:
        result = {"baseline": baseline(sc), "planner": ours(sc)}
        results.append(result)
        print(sc["name"], result["baseline"]["total_cost"], result["planner"]["total_cost"], flush=True)
    args.output.write_text(json.dumps(results, indent=2)+"\n", encoding="utf-8")


if __name__ == "__main__":
    main()
