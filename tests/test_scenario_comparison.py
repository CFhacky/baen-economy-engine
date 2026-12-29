"""Independent alternative forecasting, never shared accounting."""
from copy import deepcopy
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from baen_economy.materials import run_materials
from baen_economy.operator_codec import canonical_dumps, canonical_hash
from baen_economy.scenario_comparison import (
    REQUEST_SCHEMA, ScenarioComparisonError, compare_materials_scenarios,
)
from test_materials_acceptance import census, harvest, month, request


def comparison():
    original = request(
        month(1, [harvest(1, "collection", replay=False)], replay=False),
        month(2, replay=False), replay=False, cohorts=[census(replay=False)]
    )
    stronger = deepcopy(original)
    stronger["periods"][0]["events"][0]["target"] = 18
    alternative = deepcopy(original)
    alternative["periods"][0]["events"][0]["collections"] = 3
    return {"schema": REQUEST_SCHEMA, "scenarios": [
        {"id": "z-original", "request": original},
        {"id": "a-trained", "request": stronger},
        {"id": "m-more-collections", "request": alternative},
    ]}


class ScenarioComparisonAcceptance(unittest.TestCase):
    def test_sequential_and_spawn_parallel_are_byte_equivalent(self):
        envelope = comparison()
        before = deepcopy(envelope)
        sequential = compare_materials_scenarios(envelope)
        parallel = compare_materials_scenarios(envelope, max_workers=2)
        self.assertEqual(envelope, before)
        self.assertEqual(sequential, parallel)
        self.assertEqual(canonical_dumps(sequential),canonical_dumps(parallel))
        self.assertEqual([row["id"] for row in parallel["scenarios"]],
                         [row["id"] for row in envelope["scenarios"]])
        for row, item in zip(parallel["scenarios"], envelope["scenarios"]):
            self.assertEqual(row["result"], run_materials(item["request"]))
            self.assertEqual(row["closing_cash"], row["result"]["periods"][-1]["state"]["cash"])
        self.assertEqual(parallel["result_hash"], canonical_hash({
            key: value for key, value in parallel.items() if key != "result_hash"
        }))
        self.assertEqual(parallel["writes"],0)
        self.assertFalse(parallel["postable"])
        self.assertFalse(parallel["campaign_time_advanced"])
        self.assertEqual(parallel["isolation"],"independent_alternatives_not_mergeable")

    def test_ambiguous_and_out_of_bounds_inputs_refused(self):
        for workers in (0, 9, True, 1.5):
            with self.subTest(workers=workers):
                with self.assertRaisesRegex(ScenarioComparisonError,"max_workers"):
                    compare_materials_scenarios(comparison(), max_workers=workers)
        duplicate = comparison()
        duplicate["scenarios"][1]["id"] = duplicate["scenarios"][0]["id"]
        with self.assertRaisesRegex(ScenarioComparisonError,"duplicate"):
            compare_materials_scenarios(duplicate,max_workers=2)
        empty = {"schema": REQUEST_SCHEMA, "scenarios": []}
        with self.assertRaisesRegex(ScenarioComparisonError,"1..32"):
            compare_materials_scenarios(empty)
        for mode in ("replay", "canonical", "write"):
            invalid=comparison()
            invalid["scenarios"][0]["request"]["mode"]=mode
            with self.assertRaisesRegex(ScenarioComparisonError,"noncanonical"):
                compare_materials_scenarios(invalid,max_workers=2)
        extra = comparison()
        extra["merge_cash"] = True
        with self.assertRaisesRegex(ScenarioComparisonError,"schema"):
            compare_materials_scenarios(extra)

    def test_worker_failure_aborts_entire_comparison(self):
        broken = comparison()
        broken["scenarios"][1]["request"]["periods"][0]["events"][0]["cohort"]="absent"
        for workers in (1, 2):
            with self.assertRaisesRegex(ScenarioComparisonError, "a-trained.*failed"):
                compare_materials_scenarios(broken,max_workers=workers)

    def test_cli_parallel_output_is_complete_and_not_overwritten(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); src=root/"request.json"; out=root/"result.json"
            src.write_text(json.dumps(comparison()),encoding="utf-8")
            env=dict(os.environ,PYTHONPATH=str(Path(__file__).resolve().parents[1]/"src"))
            base=[sys.executable,"-m","baen_economy.scenario_comparison",str(src),
                  "--workers","2","--output",str(out)]
            passed=subprocess.run(base,env=env,text=True,capture_output=True)
            self.assertEqual(passed.returncode,0,passed.stderr)
            self.assertEqual(json.loads(out.read_text()),compare_materials_scenarios(comparison()))
            old=out.read_bytes()
            second=subprocess.run(base,env=env,text=True,capture_output=True)
            self.assertNotEqual(second.returncode,0)
            self.assertEqual(out.read_bytes(),old)


if __name__=="__main__":
    unittest.main()
