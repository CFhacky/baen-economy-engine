#!/usr/bin/env python3
"""Reproduce legacy procurement index timing against a supplied Git baseline."""
from pathlib import Path
from importlib.util import spec_from_file_location, module_from_spec
from statistics import median
from subprocess import check_output
from tempfile import TemporaryDirectory
from time import perf_counter
import argparse
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/"src"),str(ROOT/"tests")]
from baen_economy.procurement import plan_procurement
from test_procurement import opening,demand,quote,controls


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline",help="Git ref of prior implementation to compare")
    parser.add_argument("--repeat",type=int,default=3)
    parser.add_argument("--sizes",nargs="+",type=int,default=[100,500,1200])
    args=parser.parse_args()
    if args.repeat<=0 or any(not 1<=n<=2000 for n in args.sizes):
        parser.error("positive repeat; size 1–2000")
    with TemporaryDirectory() as tmp:
        path=Path(tmp)/"baseline.py"
        path.write_bytes(check_output(["git","show",args.baseline+":src/baen_economy/procurement.py"],cwd=ROOT))
        spec=spec_from_file_location("baen_economy._benchmark_old_procurement",path)
        old=module_from_spec(spec);spec.loader.exec_module(old)
        for count in args.sizes:
            template=opening();r=opening();r["cash"]["free"]="1000000"
            r["opening_lots"]=[];r["registry"]=[];ds=[];qs=[]
            for i in range(count):
                family=f"material-{i}"
                r["registry"].append(dict(template["registry"][0],family=family))
                r["opening_lots"].append(dict(template["opening_lots"][0],id=f"lot-{i}",family=family))
                ds.append(demand(id=f"demand-{i}",family=family))
                qs.append(quote(id=f"quote-{i}",family=family))
            ctl=controls(budget="1000000",order_ceiling="100000")
            times=[];hashes=set()
            for fn in (old.plan_procurement,plan_procurement):
                ts=[]
                for _ in range(args.repeat):
                    start=perf_counter();out=fn(r,ds,qs,controls=ctl);ts.append(perf_counter()-start)
                    hashes.add(out["result_hash"])
                times.append(median(ts))
            if len(hashes)!=1:
                raise SystemExit("legacy result drift at size "+str(count))
            print(f"{count}: {times[0]:.4f}s -> {times[1]:.4f}s; {times[0]/times[1]:.2f}x; "
                  f"complete result hash: {next(iter(hashes))}",flush=True)


if __name__=="__main__":
    main()
