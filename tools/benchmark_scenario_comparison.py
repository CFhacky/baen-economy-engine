#!/usr/bin/env python3
"""Compare sequential and independent process execution on invented inputs."""
from __future__ import annotations

import argparse
from copy import deepcopy
import json
import platform
import statistics
import time

from baen_economy.scenario_comparison import REQUEST_SCHEMA, compare_materials_scenarios
from benchmark_materials_store import synthetic_request


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenarios", type=int, default=8)
    parser.add_argument("--periods", type=int, default=12)
    parser.add_argument("--receipts", type=int, default=8)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--repeats", type=int, default=3)
    args = parser.parse_args()
    if not (2 <= args.scenarios <= 32 and 1 <= args.periods < 120
            and 1 <= args.receipts <= 500 and 2 <= args.workers <= 8 and args.repeats >= 1):
        parser.error("invalid bounded synthetic workload")
    base = synthetic_request(args.periods, args.receipts)
    base.update(mode="preview", seed="synthetic-scenario-comparison")
    alternatives = []
    for index in range(args.scenarios):
        request = deepcopy(base)
        # Differing costs, not a different world's source data. All are
        # independent possible plans for exactly the same synthetic opening.
        for period in request["periods"]:
            for event in period["events"]:
                if event["op"] == "receipt":
                    event["cost"] = str(index+1)
        alternatives.append({"id": f"alternative-{index}", "request": request})
    envelope = {"schema": REQUEST_SCHEMA, "scenarios": alternatives}
    sequential_seconds = []
    parallel_seconds = []
    expected_hash = None
    for _ in range(args.repeats):
        for workers, samples in ((1, sequential_seconds), (args.workers, parallel_seconds)):
            start = time.perf_counter()
            result = compare_materials_scenarios(envelope, max_workers=workers)
            samples.append(time.perf_counter()-start)
            if expected_hash is None:
                expected_hash = result["result_hash"]
            elif result["result_hash"] != expected_hash:
                raise AssertionError("parallel comparison changed the deterministic report")
            del result
    sequential = statistics.median(sequential_seconds)
    parallel = statistics.median(parallel_seconds)
    print(json.dumps({
        "synthetic": True,
        "scenarios": args.scenarios, "periods_each": args.periods,
        "events_per_period": args.receipts*2,
        "workers": min(args.workers,args.scenarios), "repeats": args.repeats,
        "python": platform.python_version(), "platform": platform.platform(),
        "sequential_seconds": sequential, "parallel_seconds": parallel,
        "speedup": sequential/parallel, "identical_result_hash": expected_hash,
    }, indent=2))


if __name__ == "__main__":
    main()
