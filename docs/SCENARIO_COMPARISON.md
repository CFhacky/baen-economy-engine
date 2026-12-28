# Independent materials scenario comparison

The comparison module executes a list of isolated materials previews using
the existing calculator and no new dependencies. It is for comparing
hypothetical alternatives, sensitivity cases and synthetic workloads.
It is **not** a shared-enterprise transaction scheduler or an authority
to advance campaign time.

Each scenario is a complete self-contained materials-preview request. The
envelope has exactly these keys:

```json
{
  "schema": "tnp.economy.scenario-comparison-request/1",
  "scenarios": [
    {"id": "baseline", "request": "full materials preview object here"},
    {"id": "alternative", "request": "full alternative materials preview object here"}
  ]
}
```

Replace those illustrative strings with actual request objects. Scenarios
can share the same opening, seed and event IDs to compare the effect of
changing a single decision. Those identities remain local to each
alternative. The report does not total their cash or inventories, merge
receipts, or permit simultaneous realization against a common opening.

Example using a repository synthetic fixture (not campaign data):

```sh
python - <<'PY'
from copy import deepcopy
import json
from pathlib import Path
base = json.loads(Path("fixtures/materials/synthetic-two-month.json").read_text())
alternative = deepcopy(base)
alternative["policy"]["sweep_rate"] = "0"
print_path = Path("comparison-input.json")
with print_path.open("x") as output:
    json.dump({"schema": "tnp.economy.scenario-comparison-request/1",
               "scenarios": [
                   {"id": "baseline", "request": base},
                   {"id": "no-research-sweep", "request": alternative}
               ]}, output)
PY

PYTHONPATH=src python -m baen_economy.scenario_comparison comparison-input.json --workers 2
# Optional new-file output; an existing file cannot be overwritten.
PYTHONPATH=src python -m baen_economy.scenario_comparison comparison-input.json --workers 2 --output comparison-result.json
```

Use a private temporary directory for any later campaign-derived previews.

Python API:

```python
from baen_economy.scenario_comparison import compare_materials_scenarios
report = compare_materials_scenarios(envelope, max_workers=4)
```

For spawn-based parallel execution in a script, call from its
`if __name__ == "__main__":` entry point. The CLI handles this automatically.
Default one worker is sequential. Workers are bounded to 1–8 and scenarios
to 1–32. A worker count above the scenario count does not start unnecessary
processes. Any failed calculation aborts the entire comparison; no partial
economic report is accepted. Every scenario remains mode `preview`.

The result includes ordered alternatives, their opening-definition hashes,
closing periods and cash balances, complete underlying receipts and a
canonical comparison hash. Identical requests produce identical output
regardless of worker count, including deterministic dice. Compare the
opening-definition hashes to identify scenarios with different opening,
seed or policy assumptions. There is no automatic aggregation of results.

## Performance verification

A synthetic benchmark exercises both execution modes and verifies that the
complete report hash remains identical:

```sh
PYTHONPATH=src python tools/benchmark_scenario_comparison.py --scenarios 8 --periods 12 --receipts 8 --workers 4 --repeats 3
```

Local measurement: Python 3.12.16/Linux x86-64, 8 alternatives, each 12
periods and 16 events/period, 3 repetitions. Median sequential execution
1.189 s; median four-worker execution 0.849 s (1.40× faster). Exact
comparison result hash across both modes:
`9d7bdc5aed376308641693b26f41f541361cd5035f090b703754b5f54820e066`.
This is a measured synthetic workload, not a claim that small requests or
shared enterprises will speed up by the same amount. Spawn overhead and
transfer of complete receipts may outweigh parallelism for small inputs.

Unit tests check ordered byte-equivalent parallel/sequential output,
unchanged inputs, duplicate/invalid scenarios, bounds, worker failure
rejection and actual CLI delivery/no-overwrite.
