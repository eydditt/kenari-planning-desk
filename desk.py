"""Local Kenari planner dashboard and approval API. Python 3.10+."""
import argparse
import hashlib
import hmac
import json
import logging
import os
import secrets
import threading
import time
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from ai_review import review
from gateway import Embedded, FIXTURES, ROOT, Remote
from planning import Planner
from validation import check_dry_run, validate

STATIC = ROOT / "dashboard"
DEMO = {
    "outage": lambda d: {"type":"breakdown","station":"S2","loss":{str(d):480,str(d+1):480},
                        "message":{"text":f"S2 reflow down Day {d}-{d+1}. Technician expects repair after two days.",
                                   "from":"Maintenance","channel":"MES alert"}},
    "rush": lambda d: {"type":"new_order","order":{"id":f"DEMO{d:03d}","product":"SA700","qty":75,
                                                  "due":d+2,"rush":True,"penalty":1200},
                       "message":{"text":f"Urgent SA700 demand: 75 units due Day {d+2}. Check the order book.",
                                  "from":"Sales","channel":"Email"}},
    "hold": lambda d: {"type":"quality_hold","material":"IC-MCU1","qty":250,"day":d,
                       "message":{"text":"QA: 250 pcs IC-MCU1 quarantined from current stock today.",
                                  "from":"QA","channel":"Email"}},
}


def fingerprint(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(",",":")).encode()).hexdigest()


class Desk:
    def __init__(self, gateway, practice):
        self.gateway = gateway
        self.practice = practice
        self.lock = threading.Lock()
        self.ai_lock = threading.Lock()
        self.ai_cache = {}
        self.load()

    def load(self):
        self.engine = Planner(self.gateway.call("/master"))
        self.cached = None
        self.preflight = None
        self.observed = None
        self.fresh_until = 0

    def read(self, force=False):
        if self.cached and not force and time.monotonic() < self.fresh_until:
            return self.cached
        b = self.gateway.call("/briefing")
        clock = b.pop("clock",{})
        if self.cached and (b["day"] < self.cached["day"] or
                             (b["day"] == 1 and not b["inbox"] and self.engine.facts)):
            self.load()
        signature = fingerprint(b)
        if self.cached and signature == self.cached["revision"]:
            self.cached = dict(self.cached, clock=clock)
        else:
            previous = self.cached
            current = self.engine.make(b)
            validate(current["plan"], b, self.engine.master)
            report = self.gateway.call("/report")
            if report["day"] != b["day"]:
                raise ValueError("The simulator advanced while the plan was calculated. Refresh to retry.")
            self.cached = dict(current, revision=signature, clock=clock, practice=self.practice,
                               report=report, changes=self.diff(previous, current))
            self.preflight = None
        self.observed = b
        self.fresh_until = time.monotonic()+.7
        return self.cached

    @staticmethod
    def diff(previous, current):
        if previous is None:
            return {"orders":[],"stations":[],"runs":[],"purchases":[]}
        def changes(before, after, key):
            a, b = {key(o):o for o in before}, {key(o):o for o in after}
            return [{"key":k,"before":a.get(k),"after":b.get(k)} for k in sorted(a.keys()|b.keys())
                    if a.get(k) != b.get(k)]
        old_orders = [{k:o[k] for k in ("id","qty","due","rush","risk")} for o in previous["orders"]]
        new_orders = [{k:o[k] for k in ("id","qty","due","rush","risk")} for o in current["orders"]]
        return {"previous_day":previous["day"],
                "orders":changes(old_orders,new_orders,lambda o:o["id"]),
                "stations":changes(previous["stations"],current["stations"],lambda s:s["station"]),
                "runs":changes(previous["plan"]["runs"],current["plan"]["runs"],lambda r:r["order"]+"/"+r["station"]),
                "purchases":changes(previous["plan"]["purchases"],current["plan"]["purchases"],lambda p:p["material"])}

    def check(self, revision):
        view = self.read(force=True)
        if (view["revision"] != revision or view["finished"] or view["clock"].get("plan_submitted_today")):
            raise ValueError("This draft is no longer open for approval. Refresh the latest plan.")
        validate(view["plan"], self.observed, self.engine.master)
        return view

    def action(self, path, body):
        if path == "/api/view":
            return self.read()
        if path == "/api/preview":
            view = self.check(body.get("revision"))
            result = self.gateway.call("/plan?dry_run=1",view["plan"])
            cuts = check_dry_run(result)
            token = self.preflight = (view["revision"], fingerprint(result))
            logging.info("preflight day=%s revision=%s cuts=%s",view["day"],view["revision"][:10],len(cuts))
            return {"ticket":token[1],"cuts":cuts,"capacity":result["capacity_used"]}
        if path == "/api/approve":
            view = self.check(body.get("revision"))
            if self.preflight is None or (view["revision"],body.get("ticket")) != self.preflight:
                raise ValueError("Validate this draft before approving it.")
            result = self.gateway.call("/plan?dry_run=1",view["plan"])
            cuts = check_dry_run(result)
            if fingerprint(result) != self.preflight[1] or (cuts and body.get("accept_cuts") is not True):
                raise ValueError("Dry-run results changed or constrained runs need acknowledgement.")
            self.check(view["revision"])
            self.preflight = None
            self.fresh_until = 0
            committed = self.gateway.call("/plan",view["plan"])
            if committed.get("error"):
                raise ValueError("The simulator did not accept this plan.")
            logging.info("approved day=%s revision=%s",view["day"],view["revision"][:10])
            return {"result":committed}
        if path == "/api/demo" and self.practice:
            view = self.read(force=True)
            scenario = body.get("scenario")
            event = body.get("event")
            if scenario in FIXTURES:
                self.gateway = Embedded(ROOT/"scenarios"/scenario)
                self.load()
            elif event in DEMO and not view["finished"]:
                self.gateway.call("/inject",DEMO[event](view["day"]))
                self.fresh_until = 0
            else:
                raise ValueError("Choose an available practice event or scenario.")
            return self.read(force=True)
        raise ValueError("Unknown or unavailable action")

    def advisory(self, reference):
        with self.lock:
            event = next((f for f in self.read()["events"] if f["id"] == reference),None)
        if not event:
            raise ValueError("The message is no longer in today's briefing.")
        if not self.ai_lock.acquire(blocking=False):
            raise ValueError("Another AI review is running. Try again shortly.")
        try:
            digest = fingerprint(event["text"])
            if digest not in self.ai_cache:
                if len(self.ai_cache) >= 100:
                    raise ValueError("This session has reached its AI review message limit.")
                self.ai_cache[digest] = review(event["text"])
            return self.ai_cache[digest]
        finally:
            self.ai_lock.release()


class BoundedServer(ThreadingHTTPServer):
    slots = threading.BoundedSemaphore(20)
    request_queue_size = 24

    def process_request(self, request, address):
        if not self.slots.acquire(blocking=False):
            try:
                body = b'{"error":"Planner busy. Retry shortly."}'
                headers = ("HTTP/1.0 503 Service Unavailable\r\n"
                           "Content-Type: application/json\r\n"
                           f"Content-Length: {len(body)}\r\nRetry-After: 2\r\n\r\n")
                request.settimeout(.25)
                request.sendall(headers.encode("ascii") + body)
            except OSError:
                pass
            finally:
                self.shutdown_request(request)
            return
        try:
            super().process_request(request,address)
        except BaseException:
            self.slots.release()
            raise

    def process_request_thread(self, request, address):
        try:
            super().process_request_thread(request,address)
        finally:
            self.slots.release()


class Handler(BaseHTTPRequestHandler):
    def setup(self):
        self.request.settimeout(8)
        super().setup()

    def log_message(self, fmt, *args):
        if self.command == "POST":
            logging.info("desk %s", fmt % args)

    def send(self, status, value, content_type="application/json; charset=utf-8"):
        data = json.dumps(value,allow_nan=False).encode() if isinstance(value,dict) else value
        self.send_response(status)
        self.send_header("Content-Type",content_type)
        self.send_header("Content-Length",str(len(data)))
        self.send_header("Content-Security-Policy","default-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'")
        self.send_header("X-Content-Type-Options","nosniff")
        self.send_header("Referrer-Policy","no-referrer")
        self.send_header("Cache-Control","no-store")
        self.end_headers()
        self.wfile.write(data)

    def role(self):
        value = self.headers.get("Authorization","").removeprefix("Bearer ").encode()
        if hmac.compare_digest(value,self.server.approver.encode()):
            return "planner"
        if self.server.viewer and hmac.compare_digest(value,self.server.viewer.encode()):
            return "viewer"
        return None

    def do_GET(self):
        files = {"/":("index.html","text/html"),"/desk.css":("desk.css","text/css"),
                 "/desk.js":("desk.js","application/javascript")}
        if self.path in files:
            filename, content = files[self.path]
            self.send(200,(STATIC/filename).read_bytes(),content+"; charset=utf-8")
        elif self.path == "/api/view":
            self.api()
        else:
            self.send(404,{"error":"Page not found."})

    def do_POST(self):
        self.api()

    def api(self):
        role = self.role()
        if role is None or (self.command == "POST" and role != "planner"):
            self.send(401 if role is None else 403,{"error":"A matching access token is required."})
            return
        try:
            body = {}
            if self.command == "POST":
                length = int(self.headers.get("Content-Length","0"))
                if self.headers.get_content_type() != "application/json" or not 1 <= length <= 4096:
                    raise ValueError("Send a JSON object within 4 KB.")
                body = json.loads(self.rfile.read(length))
                if not isinstance(body,dict):
                    raise ValueError("Expected a JSON object.")
            elif self.path != "/api/view":
                self.send(405,{"error":"This action requires POST."})
                return
            desk = self.server.desk
            if self.path == "/api/ai":
                result = desk.advisory(body.get("message"))
            else:
                if not desk.lock.acquire(timeout=2):
                    self.send(503,{"error":"Planner busy. Retry shortly."})
                    return
                try:
                    result = desk.action(self.path,body)
                finally:
                    desk.lock.release()
            self.send(200,dict(result,role=role))
        except (ValueError, TypeError, KeyError) as exc:
            self.send(409,{"error":str(exc)})
        except Exception:
            logging.exception("Planner request failed")
            self.send(500,{"error":"Planner request failed. Check the server log and retry."})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port",type=int,default=8091)
    parser.add_argument("--scenario",default="practice1",help="practice1, practice2, or path to a local scenario JSON")
    parser.add_argument("--sim-url",default=os.getenv("SIM_URL"))
    parser.add_argument("--no-browser",action="store_true")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO,format="%(asctime)s %(levelname)s %(message)s")
    practice = not args.sim_url and args.scenario in {"practice1","practice2"}
    gateway = Remote(args.sim_url) if args.sim_url else Embedded(
        ROOT/"scenarios"/(args.scenario+".json") if practice else args.scenario)
    desk = Desk(gateway,practice)
    server = BoundedServer(("127.0.0.1",args.port),Handler)
    server.desk = desk
    server.approver = os.getenv("KENARI_PLANNER_TOKEN") or secrets.token_urlsafe(24)
    server.viewer = os.getenv("KENARI_VIEWER_TOKEN")
    from urllib.parse import quote
    url = f"http://127.0.0.1:{server.server_port}/#{quote(server.approver,safe='')}"
    print("Open the local Kenari planner:", url, flush=True)
    if not args.no_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
