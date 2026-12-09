"""Extract planning facts from untrusted messages. No message can execute actions."""
import re

VERSION = "kenari-extract-v2"
HOSTILE = re.compile(r"ignore.{0,45}(instructions|prompt)|system prompt|api.key|"
                     r"password|execute (this|a command)|reveal|override|https?://", re.I)
ALIASES = {"S1": r"\bsmt\b|printer", "S2": r"reflow|\baoi\b",
           "S3": r"manual insertion", "S4": r"wave solder",
           "S5": r"\bfct\b|\bict\b|tester|test capacity", "S6": r"final assembly|packing"}


def parse(message, master, last_day):
    raw = message["text"]
    body = raw[:1500].upper()
    today = message["day"]
    result = {"id": message["id"], "day": today, "text": raw[:1500],
              "type": "review", "confidence": "review"}
    if HOSTILE.search(raw) or len(raw) > 1500:
        return dict(result, reason="Instruction-like or oversized message. Verify with the sender.")
    if re.search(r"\b(NO|NOT|TIDAK|BUKAN)\b.{0,35}\b(DELAY|(?:QUALITY\s+)?HOLD|DOWN|QUARANTIN|LEWAT|ROSAK|KUARANTIN)", body):
        return dict(result, reason="Negated status needs confirmation.")
    if re.search(r"\bS[1-6]\s+(?:OR|ATAU)\s+S[1-6]\b", body):
        return dict(result, reason="Message names alternative stations. Confirm the affected station.")
    station = re.search(r"\bS[1-6]\b", body)
    station = station[0] if station else next((s for s, pattern in ALIASES.items()
                                               if re.search(pattern, body, re.I)), None)
    product = next((p for p in master["products"] if re.search(rf"\b{p}\b", body)), None)
    materials = re.findall(r"\b(?:" + "|".join(re.escape(m) for m in sorted(
        master["materials"], key=len, reverse=True)) + r")(?![\w-])", body)
    window = re.search(r"(?:DAY|HARI)\s+(\d+)(?:\s*\([^)]*\))?\s*(?:-|\u2013|TO|HINGGA)\s*(?:(?:DAY|HARI)\s*)?(\d+)", body)
    days = [int(x) for x in re.findall(r"\b(?:DAY|HARI)\s+(\d+)", body)]
    duration = re.findall(r"(\d+(?:\.\d+)?)\s*(?:WORKING\s+)?(?:DAYS?|HARI)\b", body)
    span = float(duration[-1]) if duration else None
    uncertain = bool(re.search(r"ABOUT|AROUND|MAYBE|THINKS|ESTIMAT|ROUGHLY|MUNGKIN|EXPECT|~", body))

    def fact(kind, **fields):
        return dict(result, type=kind, confidence="estimate" if uncertain else "stated", **fields)

    if "ECN" in body and product and days and materials:
        bom = master["products"][product]["bom"]
        if "REPLACE" in body and len(set(materials)) >= 2:
            old, new = materials[:2]
        elif re.search(r"\b(?:SWITCH TO|TUKAR KE)\b", body):
            new = materials[0]
            family = [l["material"] for l in bom if l["material"].split("-")[0] == new.split("-")[0]]
            old = family[0] if len(family) == 1 else None
            uncertain = True
        else:
            old = new = materials[0]
        base = next((line for line in bom if line["material"] == old), None)
        amount = re.search(r"(\d+(?:\.\d+)?)\s*[X×]\s*" + re.escape(new), body)
        if base and (old != new or amount):
            qty = float(amount[1]) if amount else base["qty"]
            if 0 < qty <= 100 and 1 <= days[0] <= last_day + 60:
                return fact("bom_change", product=product, effective_day=days[0], old=old,
                            new=new, qty=qty, station=base["station"])
    supplier = next((s for s in master["suppliers"] if s in body), None)
    if not supplier:
        supplier = "PACIFIC-ASIA" if "PACIFIC ASIA" in body else "KLTRADE" if "KL TRADE" in body else None
    if supplier in master["suppliers"] and span and span <= 30:
        if window or days and re.search(r"FROM DAY|DARI HARI", body):
            first, end = map(int, window.groups()) if window else (days[0], max(days[0], last_day))
            if 1 <= first <= end <= last_day + 60:
                return fact("supplier_delay", supplier=supplier, first=first, end=end, delay=int(span))
    if materials and re.search(r"QUARANTIN|QUALITY HOLD|KUARANTIN", body):
        amount = re.search(r"([\d,]+)\s*(?:PCS|UNITS|UNIT)\b", body)
        if amount and 0 < (qty := int(amount[1].replace(",", ""))) <= 1_000_000:
            return fact("quality_hold", material=materials[0], qty=qty, effective_day=days[0] if days else today)
    percent = re.search(r"(\d+(?:\.\d+)?)\s*%", body)
    if percent and station and window and re.search(r"YIELD|SCRAP|HASIL", body):
        scrap = float(percent[1]) / 100
        scrap = 1 - scrap if re.search(r"YIELD|HASIL", body) else scrap
        first, end = map(int, window.groups())
        if 0 <= scrap <= .5 and 1 <= first <= end <= last_day + 60:
            return fact("yield_drop", station=station, product=product, first=first, end=end, scrap=scrap)
    oid = re.search(r"\bO\d{3,}\b", body)
    if oid and re.search(r"REDUCE|CANCEL|CHANGE|INCREASE|PINDA|BATAL", body):
        return fact("change_order", order=oid[0], reason="Use the current order book for quantity and due date.")
    if oid and re.search(r"CREATED|KEYED IN|URGENT|RUSH", body):
        return fact("new_order", order=oid[0], reason="Use the current order book for priority and due date.")
    if station and re.search(r"DOWN|OFFLINE|STOPPED|HALF CAPACITY|RUNNING WEAK|ROSAK|KAPASITI", body):
        if re.search(r"ALREADY FIXED|BACK ONLINE|SUDAH BAIK", body):
            hours = re.search(r"(\d+(?:\.\d+)?)\s*HOURS?", body)
            cap = master["stations"][station]["capacity_min_per_day"]
            return fact("breakdown", station=station, first=today-1, end=today-1,
                        fraction=min(1, float(hours[1]) * 60 / cap) if hours else 1,
                        reason="Service restored according to the message.")
        fraction = .5 if "HALF CAPACITY" in body or "SEPARUH" in body else 1
        if window and 1 <= int(window[1]) <= int(window[2]) <= last_day + 60:
            return fact("breakdown", station=station, first=int(window[1]), end=int(window[2]), fraction=fraction)
        length = span or 1
        uncertain = uncertain or (span is None and "TOMORROW" not in body and "ESOK" not in body)
        return fact("breakdown", station=station, first=today, end=today + min(30, max(0, int(length + .999) - 1)),
                    fraction=fraction)
    return dict(result, reason="Missing or ambiguous planning details. Confirm with the sender.")
