"""Cross-process, append-only materials acceptance; entirely invented data."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import json
from decimal import Decimal
import os
from pathlib import Path
from contextlib import closing
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from baen_economy import materials_store as store
from baen_economy.operator_codec import canonical_dumps, canonical_hash
from baen_economy.materials_store import MaterialsStoreError, append, initialize, verify
from baen_economy.materials import run_materials
from test_materials_acceptance import census, event, harvest, lot, month, request, sale


class MaterialContinuationAcceptance(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name)/"preview materials.sqlite"

    def test_extend_preview_preserves_historical_dice_and_closes(self):
        p1 = month(1,[harvest(1,"collection-a")],replay=False)
        p2 = month(2,[harvest(2,"collection-b")],replay=False)
        initial = request(p1,replay=False,cohorts=[census(replay=False)])
        first = initialize(self.path,initial)
        self.assertEqual(verify(self.path),first)
        next_result = append(self.path, first["periods"][-1]["state_hash"], [p2])
        expected = run_materials(dict(initial,periods=[p1,p2]))
        self.assertEqual(next_result,expected)
        self.assertEqual(next_result["periods"][:1],first["periods"])
        self.assertEqual(next_result["rolls"][:2],first["rolls"])
        self.assertEqual(verify(self.path),next_result)

    def test_stale_or_wrong_head_and_existing_path_refused(self):
        first = initialize(self.path,request(month(1)))
        close = first["periods"][-1]["state_hash"]
        second = append(self.path,close,[month(2)])
        with self.assertRaisesRegex(MaterialsStoreError,"stale"):
            append(self.path,close,[month(3)])
        with self.assertRaisesRegex(MaterialsStoreError,"replace"):
            initialize(self.path,request(month(1)))
        self.assertEqual(verify(self.path),second)
        self.assertEqual(verify(self.path,second["periods"][-1]["state_hash"]),second)
        with self.assertRaisesRegex(MaterialsStoreError,"stale"):
            verify(self.path,close)

    def test_duplicate_event_recovery_and_contract_ids_across_processes(self):
        initial = request(month(1,[
            event(1,"receipt","supplier-a",lot=lot("wire","wire","10",p=1)),
            event(1,"recover","eye-a",lot=lot("eyes","eye","1",flow="FR",p=1),recovery_record="specimen"),
            sale(1,"sale-a","wire","1","5",unit="g",contract_id="sold-before")
        ]))
        first = initialize(self.path,initial)
        close = first["periods"][-1]["state_hash"]
        duplicates = [
            event(2,"receipt","supplier-a",lot=lot("new-wire","wire","10",p=2)),
            event(2,"recover","eye-b",lot=lot("other-eyes","eye","1",flow="FR",p=2,unit="kg"),recovery_record="specimen"),
            sale(2,"sale-b","wire","1","5",unit="g",contract_id="sold-before"),
        ]
        for step in duplicates:
            with self.subTest(op=step["op"]):
                with self.assertRaisesRegex(ValueError,"duplicate"):
                    append(self.path,close,[month(2,[step])])
                self.assertEqual(verify(self.path),first)

    def test_no_forged_or_nonconsecutive_period_or_canonical_transition(self):
        first = initialize(self.path,request(month(1)))
        close = first["periods"][-1]["state_hash"]
        for periods in ([], [month(1)], [month(3)]):
            with self.assertRaises(ValueError):
                append(self.path,close,periods)
        self.assertEqual(verify(self.path),first)
        with self.assertRaises(ValueError):
            initialize(Path(self.tmp.name)/"canonical.sqlite",request(month(1),mode="canonical"))
        self.assertFalse((Path(self.tmp.name)/"canonical.sqlite").exists())

    def test_two_competing_appends_against_same_close_only_one_commits(self):
        first = initialize(self.path, request(month(1)))
        close = first["periods"][-1]["state_hash"]
        def candidate(i):
            try:
                return append(self.path,close,[month(2,[event(2,"expense",str(i),cost="1",payer="collective")])])
            except MaterialsStoreError:
                return None
        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(candidate, range(2)))
        accepted = [out for out in outcomes if out is not None]
        self.assertEqual(len(accepted),1)
        self.assertEqual(verify(self.path),accepted[0])

    def test_tampered_result_or_missing_append_only_guard_refused(self):
        initialize(self.path,request(month(1)))
        with closing(sqlite3.connect(self.path)) as db, db:
            with self.assertRaises(sqlite3.DatabaseError):
                db.execute("UPDATE versions SET result_hash=?",("0"*64,))
            row,=db.execute("SELECT seq,parent_close,close_hash,request_json,request_hash,result_json,result_hash FROM versions").fetchall()
            # INSERT OR REPLACE on a duplicate close must not erase history.
            with self.assertRaises(sqlite3.DatabaseError):
                db.execute("INSERT OR REPLACE INTO versions VALUES(?,?,?,?,?,?,?)",
                           (2,row[2],*row[2:]))
            trigger,=db.execute("SELECT sql FROM sqlite_master WHERE name='versions_no_update'").fetchone()
            db.execute("DROP TRIGGER versions_no_update")
            db.execute("UPDATE versions SET result_hash=?",("0"*64,))
            db.execute(trigger)  # Restoring the guard does not repair changed data.
        with self.assertRaisesRegex(MaterialsStoreError,"hash"):
            verify(self.path)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("DROP TRIGGER versions_no_delete")
        with self.assertRaisesRegex(MaterialsStoreError,"protections"):
            verify(self.path)

    def test_single_replay_covers_every_historical_version_including_grouped_periods(self):
        r = request(month(1,[harvest(1,"first")],replay=False),
                    month(2,replay=False),replay=False,
                    cohorts=[census(replay=False)])
        first = initialize(self.path,r)
        self.assertEqual(first["periods"][1]["period"],2)
        extension = [month(3,[harvest(3,"third")],replay=False),
                     month(4,[harvest(4,"fourth")],replay=False)]
        second = append(self.path,first["periods"][-1]["state_hash"],extension)
        with patch.object(store,"run_materials",wraps=run_materials) as calculator:
            self.assertEqual(verify(self.path),second)
            self.assertEqual(calculator.call_count,1)
            self.assertEqual(len(calculator.call_args.args[0]["periods"]),4)
        new_period = month(5,[harvest(5,"fifth")],replay=False)
        with patch.object(store,"run_materials",wraps=run_materials) as calculator:
            third = append(self.path,second["periods"][-1]["state_hash"],[new_period])
            self.assertEqual(calculator.call_count,1)
            self.assertEqual(len(calculator.call_args.args[0]["periods"]),5)
        self.assertEqual(third["periods"][:4],second["periods"])
        self.assertEqual(third["rolls"][:len(second["rolls"])],second["rolls"])
        self.assertEqual(third,run_materials(dict(r,periods=[*r["periods"],*extension,new_period])))

    def test_rehashed_past_roll_cannot_be_hidden_behind_a_valid_current_close(self):
        first = initialize(self.path,request(month(1,[harvest(1,"first")],replay=False),
                            replay=False,cohorts=[census(replay=False)]))
        second = append(self.path,first["periods"][-1]["state_hash"],[month(2,replay=False)])
        current_close = second["periods"][-1]["state_hash"]
        with closing(sqlite3.connect(self.path)) as db, db:
            trigger,=db.execute("SELECT sql FROM sqlite_master WHERE name='versions_no_update'").fetchone()
            previous_json,=db.execute("SELECT result_json FROM versions WHERE seq=1").fetchone()
            forged=json.loads(previous_json)
            forged["rolls"][0]["dice"][0] = 8  # A self-consistent hash of an impossible d6.
            forged["result_hash"]=canonical_hash({k:v for k,v in forged.items() if k!="result_hash"})
            db.execute("DROP TRIGGER versions_no_update")
            db.execute("UPDATE versions SET result_json=?,result_hash=? WHERE seq=1",
                       (canonical_dumps(forged),forged["result_hash"]))
            db.execute(trigger)
        with self.assertRaisesRegex(MaterialsStoreError,"does not reproduce"):
            verify(self.path,current_close)
        with self.assertRaisesRegex(MaterialsStoreError,"does not reproduce"):
            append(self.path,current_close,[month(3,replay=False)])
        with closing(sqlite3.connect(self.path)) as db, db:
            count,=db.execute("SELECT COUNT(*) FROM versions").fetchone()
            self.assertEqual(count,2)

    def test_rehashed_historical_request_metadata_cannot_change_frozen_prefix(self):
        initial = request(month(1))
        first = initialize(self.path,initial)
        second = append(self.path,first["periods"][-1]["state_hash"],[month(2)])
        close = second["periods"][-1]["state_hash"]
        # Unknown user metadata does not affect state_hash, but request hashes
        # still bind it. Alter it, regenerate every affected hash, and restore
        # the immutability trigger. The complete journal must still reject it.
        initial["periods"][0]["forged_note"] = "unapproved historical amendment"
        forged = run_materials(initial)
        self.assertEqual(forged["periods"][0]["state_hash"],first["periods"][0]["state_hash"])
        with closing(sqlite3.connect(self.path)) as db, db:
            trigger,=db.execute("SELECT sql FROM sqlite_master WHERE name='versions_no_update'").fetchone()
            db.execute("DROP TRIGGER versions_no_update")
            db.execute("UPDATE versions SET request_json=?,request_hash=?,result_json=?,result_hash=? WHERE seq=1",
                       (canonical_dumps(initial),canonical_hash(initial),canonical_dumps(forged),forged["result_hash"]))
            db.execute(trigger)
        with self.assertRaisesRegex(MaterialsStoreError,"historical prefix"):
            verify(self.path,close)

    def test_external_result_anchor_binds_metadata_not_visible_in_physical_close(self):
        initial = request(month(1))
        first = initialize(self.path,initial)
        close = first["periods"][-1]["state_hash"]
        self.assertEqual(verify(self.path,close,expected_result_hash=first["result_hash"]),first)
        # Replace every affected hash in a one-version history. Its
        # operational close is unchanged, but the original result anchor
        # retained outside SQLite detects the replacement.
        initial["periods"][0]["forged_note"]="metadata not represented in state hash"
        forged=run_materials(initial)
        self.assertEqual(forged["periods"][-1]["state_hash"],close)
        self.assertNotEqual(forged["result_hash"],first["result_hash"])
        with closing(sqlite3.connect(self.path)) as db, db:
            trigger,=db.execute("SELECT sql FROM sqlite_master WHERE name='versions_no_update'").fetchone()
            db.execute("DROP TRIGGER versions_no_update")
            db.execute("UPDATE versions SET request_json=?,request_hash=?,result_json=?,result_hash=? WHERE seq=1",
                       (canonical_dumps(initial),canonical_hash(initial),canonical_dumps(forged),forged["result_hash"]))
            db.execute(trigger)
        self.assertEqual(verify(self.path,close),forged)
        with self.assertRaisesRegex(MaterialsStoreError,"expected result hash"):
            verify(self.path,close,expected_result_hash=first["result_hash"])
        with self.assertRaisesRegex(MaterialsStoreError,"expected result hash"):
            append(self.path,close,[month(2)],expected_result_hash=first["result_hash"])
        self.assertEqual(verify(self.path,close,expected_result_hash=forged["result_hash"]),forged)

    def test_actual_cli_across_processes_replay_no_dice_or_campaign_writes(self):
        req = Path(self.tmp.name)/"request.json"
        periods = Path(self.tmp.name)/"next periods.json"
        r = request(month(1,[event(1,"receipt","lot-a",lot=lot("wire","wire","10",p=1))]))
        req.write_text(json.dumps(r))
        periods.write_text(json.dumps([month(2,[sale(2,"sold","wire","2","5",unit="g")])]))
        base = [sys.executable,"-m","baen_economy.materials_store"]
        def call(*args):
            env = dict(os.environ,PYTHONPATH=str(Path(__file__).resolve().parents[1]/"src"))
            return subprocess.run([*base,*map(str,args)],text=True,capture_output=True,env=env)
        run = call("init",self.path,req)
        self.assertEqual(run.returncode,0,run.stderr)
        first=json.loads(run.stdout)
        run=call("append",self.path,first["periods"][-1]["state_hash"],periods,
                 "--expected-result-hash",first["result_hash"])
        self.assertEqual(run.returncode,0,run.stderr)
        result=json.loads(run.stdout)
        self.assertEqual(result["rolls"],[])
        self.assertFalse(result["campaign_time_advanced"])
        self.assertFalse(result["ledger"]["postable"])
        self.assertFalse(result["notion"]["write_attempted"])
        self.assertEqual(Decimal(result["periods"][-1]["state"]["cash"]["free"]),Decimal(1005))
        self.assertEqual(json.loads(call("verify",self.path,"--expected-close",result["periods"][-1]["state_hash"],
                                         "--expected-result-hash",result["result_hash"]).stdout),result)
        self.assertNotEqual(call("append",self.path,first["periods"][-1]["state_hash"],periods).returncode,0)


if __name__ == "__main__":
    unittest.main()
