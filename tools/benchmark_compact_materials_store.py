#!/usr/bin/env python3
"""Benchmark only invented inputs; compare historic close/dice to v1 calculator."""
import argparse
import json
from pathlib import Path
import shutil
import statistics
import tempfile
import time
from unittest.mock import patch

from baen_economy import materials_compact_store as store
from baen_economy.materials import run_materials
from benchmark_materials_store import synthetic_request


def benchmark(periods, receipts, repeats):
    horizon=synthetic_request(periods+1,receipts)
    with tempfile.TemporaryDirectory(prefix="compact-synthetic-benchmark-") as tmp:
        root=Path(tmp); db=root/"journal.sqlite"
        start=time.perf_counter()
        result=store.initialize(db,dict(horizon,periods=horizon["periods"][:1]))
        for period in horizon["periods"][1:periods]:
            result=store.append(db,result["checkpoint"]["anchor"],[period])
        setup=time.perf_counter()-start
        anchor=result["checkpoint"]["anchor"]
        audited=store.verify(db,anchor,include_receipts=True)
        prefix=min(periods,120)
        direct=run_materials(dict(horizon,periods=horizon["periods"][:prefix]))
        assert audited["periods"][:prefix]==direct["periods"] and audited["rolls"]==direct["rolls"]
        expected=result["checkpoint"]["close_hash"]
        assert audited["checkpoint"]["close_hash"]==expected
        verifications=[];continuations=[];continued=None
        new=horizon["periods"][periods:]
        for n in range(repeats):
            start=time.perf_counter()
            check=store.verify(db,anchor)
            verifications.append(time.perf_counter()-start)
            assert check["checkpoint"]["close_hash"]==expected
            clone=root/f"copy-{n}.sqlite";shutil.copy2(db,clone)
            with patch.object(store,"_segment",wraps=store._segment) as run:
                start=time.perf_counter()
                ext=store.append(clone,anchor,new)
                continuations.append(time.perf_counter()-start)
                assert run.call_count==1 and len(run.call_args.args[1])==1
            after=store.verify(clone,ext["checkpoint"]["anchor"],include_receipts=True)
            assert after["periods"][:-1]==audited["periods"]
            assert after["periods"][-1:]==ext["periods"]
            assert continued is None or continued==ext["checkpoint"]["close_hash"]
            continued=ext["checkpoint"]["close_hash"]
        return dict(synthetic=True,periods=periods,events_per_period=receipts*2,repeats=repeats,
                    journal_bytes=db.stat().st_size,setup_seconds=setup,legacy_prefix_compared=prefix,
                    close=expected,continued_close=continued,
                    full_audit_seconds=statistics.median(verifications),
                    append_seconds=statistics.median(continuations),append_calculated_periods=1)


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--periods",type=int,default=72)
    p.add_argument("--receipts",type=int,default=4);p.add_argument("--repeats",type=int,default=3)
    a=p.parse_args()
    if not(1<=a.periods<store.MAX_TOTAL_PERIODS and 1<=a.receipts<=500 and a.repeats>=1):
        p.error("invalid benchmark size")
    print(json.dumps(benchmark(a.periods,a.receipts,a.repeats),indent=2))

if __name__=="__main__":main()
