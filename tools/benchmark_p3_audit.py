#!/usr/bin/env python3
"""Measure exact-history audits using ONLY invented journals and retained anchors."""
import argparse
import json
from pathlib import Path
import statistics
import time
from unittest.mock import patch

from baen_economy import materials_compact_store as store, operator_codec
from baen_economy.materials import Lot
from benchmark_materials_store import synthetic_request


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--directory",type=Path,required=True)
    p.add_argument("--build",action="store_true",help="Create a fresh synthetic benchmark directory")
    p.add_argument("--repeats",type=int,default=1)
    p.add_argument("--periods",type=int,nargs="+",default=[72,240,480])
    p.add_argument("--receipts",type=int,default=4)
    a=p.parse_args()
    if not (a.repeats>=1 and 1<=a.receipts<=500 and
            all(1<=n<=store.MAX_TOTAL_PERIODS for n in a.periods)
            and len(set(a.periods))==len(a.periods)):
        p.error("invalid synthetic benchmark dimensions")
    if a.build:
        a.directory.mkdir()
    for n in a.periods:
        db=a.directory/f"{n}.sqlite"
        evidence=a.directory/f"{n}.json"
        request=synthetic_request(n,a.receipts)
        if a.build:
            result=store.initialize(db,dict(request,periods=request["periods"][:120]))
            for off in range(120,n,120):
                result=store.append(db,result["checkpoint"]["anchor"],request["periods"][off:off+120])
            with evidence.open("x",encoding="utf-8") as file:
                json.dump(dict(synthetic=True,periods=n,receipts=a.receipts,
                               checkpoint=result["checkpoint"]),file)
        expected=json.loads(evidence.read_text(encoding="utf-8"))
        if (expected.get("synthetic"),expected.get("periods"),expected.get("receipts")) != (True,n,a.receipts):
            raise ValueError("wrong benchmark evidence")
        # Freeze the synthetic inputs, not just the caller-provided evidence flag.
        frozen=store.export_inputs(db,expected["checkpoint"]["anchor"])
        if operator_codec.canonical_hash(frozen["request"])!=operator_codec.canonical_hash(request):
            raise ValueError("not the expected synthetic benchmark inputs")
        times=[];counts=[]
        for _ in range(a.repeats):
            calls=0
            original=operator_codec.asdict
            def observed(value):
                nonlocal calls
                if type(value) is Lot:
                    calls+=1
                return original(value)
            with patch.object(operator_codec,"asdict",side_effect=observed):
                start=time.perf_counter()
                result=store.verify(db,expected["checkpoint"]["anchor"])
                times.append(time.perf_counter()-start)
            counts.append(calls)
            if not (result["checkpoint"]==expected["checkpoint"] and
                    result["full_history_replayed"] and result["external_anchor_verified"]):
                raise AssertionError("anchored synthetic replay did not reproduce")
        print(json.dumps(dict(synthetic=True,periods=n,receipts_per_period=a.receipts,
                         full_audit_seconds=statistics.median(times),lot_serializations=counts,
                         checkpoint=expected["checkpoint"])),flush=True)


if __name__=="__main__":
    main()
