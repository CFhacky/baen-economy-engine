"""Compare independent materials previews, never execute a shared economy.

Every alternative is a self-contained request to the existing noncanonical
materials calculator. Process isolation is only for independent comparisons;
there is deliberately no operation to merge these results, settle a contract,
or let concurrent workers spend common resources. Output order and content
hash are independent of worker count and scheduling.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor
import json
import multiprocessing
from pathlib import Path

from .materials import SCHEMA, label, run_materials
from .operator_codec import canonical_dumps, canonical_hash

REQUEST_SCHEMA = "tnp.economy.scenario-comparison-request/1"
RESULT_SCHEMA = "tnp.economy.scenario-comparison-result/1"
MAX_SCENARIOS = 32
MAX_WORKERS = 8


class ScenarioComparisonError(ValueError):
    """Unsafe comparison input or failed isolated calculation."""


def _need(condition: bool, message: str) -> None:
    if not condition:
        raise ScenarioComparisonError(message)


def _calculate(scenario: dict) -> dict:
    """Top-level spawn-safe worker; no mutable shared state or I/O."""
    name, request = scenario["id"], scenario["request"]
    try:
        result = run_materials(request)
    except (ValueError, TypeError, KeyError) as exc:
        raise ScenarioComparisonError(f"scenario {name!r} failed: {exc}") from exc
    _need(result["mode"] == "preview" and not result["canonical"]
          and not result["campaign_time_advanced"]
          and not result["ledger"]["postable"] and not result["notion"]["write_attempted"],
          f"scenario {name!r} returned an unsafe result")
    closing = result["periods"][-1]
    return {
        "id": name,
        "opening_definition_hash": canonical_hash({
            key: value for key, value in request.items() if key != "periods"
        }),
        "closing_period": closing["period"],
        "closing_state_hash": closing["state_hash"],
        "closing_cash": closing["state"]["cash"],
        "result": result,
    }


def compare_materials_scenarios(request: dict, *, max_workers: int = 1) -> dict:
    """Return exact ordered alternatives; invalid input yields no partial report.

    One worker runs sequentially. A larger explicit worker limit uses the
    standard library's spawn-based process executor (Windows/Linux portable).
    The executor is bounded by both the user limit and number of alternatives.
    It cannot be used as a concurrent append API or shared-enterprise scheduler.
    """
    _need(type(max_workers) is int and 1 <= max_workers <= MAX_WORKERS,
          f"max_workers must be an integer in 1..{MAX_WORKERS}")
    _need(isinstance(request, dict) and set(request) == {"schema", "scenarios"}
          and request["schema"] == REQUEST_SCHEMA, "invalid comparison request schema")
    scenarios = request["scenarios"]
    _need(isinstance(scenarios, list) and 1 <= len(scenarios) <= MAX_SCENARIOS,
          f"comparison requires 1..{MAX_SCENARIOS} explicit scenarios")
    # Normalize/freeze a private copy before any worker runs. This uses the
    # canonical data codec and rejects noncanonical numbers (e.g. floats).
    frozen = json.loads(canonical_dumps(request))
    ordered = frozen["scenarios"]
    seen = set()
    for row in ordered:
        _need(isinstance(row, dict) and set(row) == {"id", "request"},
              "each scenario requires exactly an id and self-contained request")
        try:
            name = label(row["id"])
        except ValueError as exc:
            raise ScenarioComparisonError("invalid scenario id") from exc
        _need(name not in seen, "duplicate scenario id")
        seen.add(name)
        r = row["request"]
        _need(isinstance(r, dict) and r.get("schema") == SCHEMA
              and r.get("mode") == "preview",
              f"scenario {name!r} requires a noncanonical materials preview")
    workers = min(max_workers, len(ordered))
    if workers == 1:
        alternatives = [_calculate(row) for row in ordered]
    else:
        with ProcessPoolExecutor(max_workers=workers,
                                 mp_context=multiprocessing.get_context("spawn")) as pool:
            # map returns submission order, not completion order. Any failed
            # alternative aborts the entire report; no partial result is used.
            alternatives = list(pool.map(_calculate, ordered))
    body = {
        "schema": RESULT_SCHEMA,
        "request_hash": canonical_hash(frozen),
        "mode": "preview",
        "isolation": "independent_alternatives_not_mergeable",
        "scenarios": alternatives,
        "canonical": False,
        "campaign_time_advanced": False,
        "postable": False,
        "writes": 0,
    }
    return {**body, "result_hash": canonical_hash(body)}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("request", type=Path)
    parser.add_argument("--workers", type=int, default=1)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    try:
        result = compare_materials_scenarios(
            json.loads(args.request.read_text(encoding="utf-8")), max_workers=args.workers
        )
        rendered = json.dumps(result, indent=2, ensure_ascii=False, allow_nan=False) + "\n"
        if args.output:
            with args.output.open("x", encoding="utf-8") as handle:
                handle.write(rendered)
        else:
            print(rendered, end="")
    except (ValueError, KeyError, TypeError, OSError) as exc:
        parser.exit(2, f"scenario-comparison: {exc}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
