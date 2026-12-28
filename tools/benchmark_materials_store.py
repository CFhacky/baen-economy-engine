#!/usr/bin/env python3
"""Reproducible synthetic materials journal benchmark; never accesses campaign data.

Build an append-only test journal, then independently time its full verification
and one-period continuation. Include calculator call/period counts alongside
elapsed times, so measurements do not rely solely on host speed.
"""
from __future__ import annotations

import argparse
import json
import platform
from pathlib import Path
import shutil
import statistics
import tempfile
import time
from unittest.mock import patch

from baen_economy.materials import run_materials
from baen_economy import materials_store as store


def synthetic_request(period_count: int, receipts_per_period: int) -> dict:
    def evidence(period: int) -> dict:
        return {
            "source_id": f"synthetic-performance-{period}",
            "source_path": f"synthetic/benchmark/{period}",
            "period": period, "authority": "observed_operating_state",
            "layer": "historical_observation",
        }

    periods = []
    for period in range(1, period_count + 1):
        events = []
        for line in range(receipts_per_period):
            lid = f"synthetic-lot-{period}-{line}"
            events.append({
                "id": f"intake-{lid}", "op": "receipt", "source": evidence(period),
                "lot": {"id": lid, "family": "synthetic-feedstock", "site": "synthetic-works",
                        "owner": "synthetic-enterprise", "flow": "IN", "unit": "kg",
                        "grade": "G2", "release": "C1", "renewable": False,
                        "living": False, "quantity": "3", "reserved": "0",
                        "source": evidence(period)},
                "cost": "1", "payer": "synthetic-enterprise",
            })
            events.append({
                "id": f"consume-{lid}", "op": "consume", "source": evidence(period),
                "lot_id": lid, "quantity": "2", "unit": "kg",
            })
        periods.append({
            "period": period, "source": evidence(period), "events": events,
            "close": {"hold": "0", "research_spend": "0", "new_commitment": "0",
                      "named_profit": "0", "controller_pass": True},
        })
    return {
        "schema": "tnp.economy.materials-request/1", "mode": "replay",
        "scope": "synthetic-benchmark", "opening_period": 0, "seed": None,
        "eligible_owners": ["synthetic-enterprise"], "opening_lots": [], "cohorts": [],
        "cash": {"free": "100000", "restricted": "0", "research": "0", "committed": "0"},
        "policy": {"sweep_rate": ".5", "sweep_cap": "60", "named_rate": ".1",
                   "research_target": "100", "operating_target": "1000", "long_target": "200"},
        "opening_source": evidence(0), "policy_source": evidence(0),
        "periods": periods,
    }


def measure(operation, expected: dict) -> dict:
    calls = 0
    periods = 0

    def counted(request):
        nonlocal calls, periods
        calls += 1
        periods += len(request["periods"])
        return run_materials(request)

    with patch.object(store, "run_materials", side_effect=counted):
        start = time.perf_counter()
        result = operation()
        elapsed = time.perf_counter() - start
    if result != expected:
        raise AssertionError("journal result differs from the fresh deterministic calculator")
    return {"elapsed_seconds": elapsed, "calculator_calls": calls,
            "calculator_periods": periods}


def benchmark(periods: int, receipts: int, repeats: int) -> dict:
    horizon = synthetic_request(periods + 1, receipts)
    initial = {**horizon, "periods": horizon["periods"][:1]}
    with tempfile.TemporaryDirectory(prefix="baen-synthetic-benchmark-") as tmp:
        root = Path(tmp)
        database = root / "journal.sqlite"
        start = time.perf_counter()
        result = store.initialize(database, initial)
        for period in horizon["periods"][1:periods]:
            result = store.append(database, result["periods"][-1]["state_hash"], [period])
        setup = time.perf_counter() - start
        expected = run_materials({**horizon, "periods": horizon["periods"][:periods]})
        next_expected = run_materials(horizon)
        if result != expected:
            raise AssertionError("setup journal differs from fresh deterministic calculator")
        close = result["periods"][-1]["state_hash"]
        verification = []
        continuation = []
        for index in range(repeats):
            verification.append(measure(lambda: store.verify(database, close), expected))
            clone = root / f"append-{index}.sqlite"
            shutil.copy2(database, clone)
            continuation.append(measure(
                lambda: store.append(clone, close, [horizon["periods"][-1]]), next_expected
            ))
            if store.verify(clone, next_expected["periods"][-1]["state_hash"]) != next_expected:
                raise AssertionError("continued journal does not reopen")
        return {
            "synthetic": True, "periods": periods, "receipts_per_period": receipts,
            "events_per_period": receipts * 2, "repeats": repeats,
            "python": platform.python_version(), "platform": platform.platform(),
            "journal_bytes": database.stat().st_size,
            "setup_seconds": setup, "expected_close": close,
            "expected_continued_close": next_expected["periods"][-1]["state_hash"],
            "verification": summarize(verification),
            "continuation": summarize(continuation),
        }


def summarize(rows):
    return {name: statistics.median(row[name] for row in rows)
            for name in rows[0]}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--periods", type=int, default=12)
    parser.add_argument("--receipts", type=int, default=4)
    parser.add_argument("--repeats", type=int, default=3)
    args = parser.parse_args()
    if not (1 <= args.periods < 120 and 1 <= args.receipts <= 500 and args.repeats >= 1):
        parser.error("periods must be 1–119, receipts 1–500, and repeats positive")
    print(json.dumps(benchmark(args.periods, args.receipts, args.repeats), indent=2))


if __name__ == "__main__":
    main()
