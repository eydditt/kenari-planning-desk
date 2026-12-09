"""Run an approved 25-day demonstration through the planner HTTP interface."""
import argparse
import json
import threading
from pathlib import Path
from secrets import randbits, token_urlsafe
from time import perf_counter
from urllib.request import Request

from desk import BoundedServer, Desk, Handler
from gateway import Embedded, open_request
from make_holdout import holdout


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("scenario", nargs="?", type=Path, help="Lecturer-provided or custom scenario JSON")
    cli.add_argument("--fresh", action="store_true", help="Generate an independent random scenario at run time")
    cli.add_argument("--save-scenario", type=Path, help="Save the generated scenario for reproducing the run")
    cli.add_argument("--output",type=Path,default=Path("live-run-results.json"))
    args = cli.parse_args()
    if bool(args.scenario) == args.fresh:
        cli.error("Supply a scenario JSON or use --fresh.")
    if args.save_scenario and not args.fresh:
        cli.error("--save-scenario requires --fresh.")
    seed = randbits(32) if args.fresh else None
    scenario = holdout(seed) if args.fresh else args.scenario
    if args.save_scenario:
        args.save_scenario.write_text(json.dumps(scenario, indent=2) + "\n", encoding="utf-8")
    server = BoundedServer(("127.0.0.1",0),Handler)
    server.approver = token_urlsafe(24)
    server.viewer = None
    server.desk = Desk(Embedded(scenario), False)
    origin = f"http://127.0.0.1:{server.server_port}"
    thread = threading.Thread(target=server.serve_forever,daemon=True)
    thread.start()
    log = []

    def call(action, body=None):
        headers = {"Authorization":"Bearer "+server.approver,"Content-Type":"application/json"}
        req = Request(origin+"/api/"+action,data=json.dumps(body).encode() if body is not None else None,headers=headers)
        with open_request(req,timeout=10) as response:
            return json.load(response)

    try:
        while True:
            started = perf_counter()
            view = call("view")
            turnaround = round((perf_counter()-started)*1000,1)
            if view["finished"]:
                break
            revision = view["revision"]
            proof = call("preview",{"revision":revision})
            response = call("approve",{"revision":revision,"ticket":proof["ticket"],"accept_cuts":True})
            result = response["result"]
            log.append({"day":view["day"],"dashboard_ms":turnaround,"planner_ms":view["replan_ms"],
                        "runs":len(view["plan"]["runs"]),"purchases":len(view["plan"]["purchases"]),
                        "cuts":len(proof["cuts"]),"cost_so_far":result["cost_so_far"]})
            print(f'Day {view["day"]:02}: {turnaround:6.1f} ms · {log[-1]["runs"]:2} runs · RM {result["cost_so_far"]:,.2f}')
        args.output.write_text(json.dumps({"generated_seed":seed,"report":view["report"],"daily":log},indent=2)+"\n",encoding="utf-8")
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


if __name__ == "__main__":
    main()
