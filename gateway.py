"""Simulator API adapters. Embedded mode uses the supplied Sim engine verbatim."""
import json
import ssl
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, HTTPSHandler, ProxyHandler, Request, build_opener

from app import master

ROOT = Path(__file__).resolve().parent
FIXTURES = {"practice1.json", "practice2.json"}


def master_data(calendar=None):
    return {
        "stations": {k: dict(name=v[0], capacity_min_per_day=v[1], setup_min=v[2]) for k,v in master.STATIONS.items()},
        "products": {k: dict(name=v[0], routing_min_per_unit=v[1],
                             bom=[dict(material=m, qty=q, station=s) for m,q,s in v[2]])
                     for k,v in master.PRODUCTS.items()},
        "materials": {k: dict(name=v[0], unit_cost=v[1],
                              supplier_options=[dict(supplier=s, lead_days=l, moq=q, order_multiple=n, price_factor=f)
                                                for s,l,q,n,f in v[2]]) for k,v in master.MATERIALS.items()},
        "overtime": {"max_min_per_station_per_day": master.OT_MAX_MIN, "cost_per_min": master.OT_COST_PER_MIN},
        "expedite": {"lead_days": master.EXPEDITE_LEAD, "price_factor": master.EXPEDITE_PREMIUM},
        "suppliers": master.SUPPLIERS,
        "calendar": calendar or {},
    }


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def open_request(request, timeout):
    # Build a verified TLS context without inheriting shell TLS key-log settings.
    if request.type == "https":
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.load_default_certs()
        opener = build_opener(ProxyHandler({}), NoRedirect(), HTTPSHandler(context=context))
    else:
        return HTTP_OPENER.open(request, timeout=timeout)
    return opener.open(request, timeout=timeout)


# An explicit HTTPS handler also prevents urllib from building a default TLS context for plain HTTP.
HTTP_OPENER = build_opener(ProxyHandler({}), NoRedirect(),
                           HTTPSHandler(context=ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)))


class Embedded:
    def __init__(self, scenario):
        import sys
        app_dir = str(ROOT / "app")
        if app_dir not in sys.path:
            sys.path.insert(0, app_dir)
        from sim import Sim
        if not isinstance(scenario, dict):
            scenario = json.loads(Path(scenario).read_text(encoding="utf-8-sig"))
        self.sim = Sim(scenario)

    def call(self, path, body=None):
        if path == "/master":
            return master_data(self.sim.sc.get("calendar"))
        if path == "/briefing":
            return dict(self.sim.briefing(), clock={"mode": "manual", "plan_submitted_today": False})
        if path == "/report":
            return self.sim.report()
        if path == "/inject":
            return {"id": self.sim.inject(body)}
        if path in ("/plan", "/plan?dry_run=1"):
            if body["day"] != self.sim.day:
                raise ValueError("The simulator day changed. Refresh the briefing.")
            return self.sim.submit(body, dry_run=path != "/plan")
        raise ValueError("Unknown simulator action")


class Remote:
    def __init__(self, origin):
        parts = urlsplit(origin)
        if (parts.scheme not in ("http", "https") or not parts.hostname or parts.username
                or parts.query or parts.fragment or parts.path not in ("", "/")):
            raise ValueError("Set SIM_URL to the simulator origin, for example http://127.0.0.1:8090")
        self.origin = origin.rstrip("/")

    def call(self, path, body=None):
        data = json.dumps(body).encode() if body is not None else None
        request = Request(self.origin+path, data=data, headers={"Content-Type": "application/json"})
        try:
            with open_request(request, timeout=3) as response:
                return json.load(response)
        except HTTPError as exc:
            raise ValueError(f"Simulator rejected {path} (HTTP {exc.code}). Refresh and check the clock.") from exc
        except OSError as exc:
            raise ValueError("Simulator is unavailable. Check the connection and retry.") from exc
