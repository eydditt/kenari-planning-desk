"""Generate a separately seeded scenario for the HTTP/live rehearsal."""
import argparse
import json
import random
from pathlib import Path

from gateway import master_data


def holdout(seed):
    rng = random.Random(seed)
    master = master_data()
    products = list(master["products"])
    stock = {m:rng.randrange(700,1501) if m not in ("SOLDER-PASTE","SOLDER-BAR") else 170
             for m in master["materials"]}
    stock["IC-WIFI2"] = 0
    stock["DISPLAY"] = 400
    orders, events = [], []

    def order(i, day, rush=False):
        return {"id":f"O{i:04d}","product":rng.choice(products),"qty":rng.randrange(12,44)*10,
                "received_day":day,"due":day+(3 if rush else rng.randrange(7,12)),
                "rush":rush,"penalty":1400 if rush else rng.choice((150,200,250,300))}

    for i in range(1,16):
        orders.append(order(i,1))
    for i in range(16,58):
        day = 2+(i-16)//2
        events.append({"id":f"N{i}","announce_day":day,"type":"new_order","order":order(i,day,i%13==0)})
    disruptions = [
        (4,"breakdown",{"station":"S3","loss":{"4":360,"5":360}},
         "S3 manual insertion at half capacity Day 4-5. Maintenance is replacing a jig."),
        (6,"supplier_delay",{"supplier":"PACIFIC-ASIA","arr_from":7,"arr_to":12,"delay_days":2},
         "Pacific Asia deliveries Day 7-12 delayed by 2 working days."),
        (7,"bom_change",{"product":"GW300","effective_day":13,"remove":{"material":"IC-WIFI"},
                         "add":{"material":"IC-WIFI2","qty":1,"station":"S1"}},
         "ECN-77: GW300 replace IC-WIFI with IC-WIFI2 effective Day 13."),
        (10,"quality_hold",{"material":"CONN-A","qty":220,"day":10},
         "QA: 220 pcs CONN-A quarantined from stock today."),
        (14,"yield_drop",{"station":"S5","product":None,"scrap":.07,"days":[14,15,16]},
         "S5 test scrap 7% for all products Day 14-16."),
    ]
    for day,kind,data,message in disruptions:
        events.append(dict(data,id=f"D{day}",announce_day=day,type=kind,
                           message={"text":message,"from":"Planning office","channel":"Email"}))
    events.sort(key=lambda event:event["announce_day"])
    pos = [{"id":f"PO{i:04d}","supplier":"PACIFIC-ASIA","material":m,"qty":500,"arrival":day}
           for i,(m,day) in enumerate((("IC-WIFI",8),("DISPLAY",10),("PCB-D",12)),1)]
    return {"name":f"Independent Kenari scenario (seed {seed})","days":25,"stock":stock,"orders":orders,
            "pos":pos,"events":events,"calendar":{}}


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("output",type=Path)
    cli.add_argument("--seed",type=int,required=True)
    args = cli.parse_args()
    args.output.write_text(json.dumps(holdout(args.seed),indent=2)+"\n",encoding="utf-8")
