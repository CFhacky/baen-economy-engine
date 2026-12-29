"""P3 synthetic oracles: exact historic commitments and lock-free audit consumers."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import current_thread, Event
import unittest
from unittest.mock import patch

from baen_economy import materials_compact_store as store, materials_store as v1, operator_codec
from baen_economy.materials import Lot, run_materials
from test_materials_acceptance import event, lot, month, request


def anchor(result):
    return result["checkpoint"]["anchor"]


class P3AuditScaling(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name)/"compact.sqlite"

    def test_no_receipts_audit_avoids_reencoding_unchanged_lots(self):
        # Every period adds unique lots, with nested/Unicode provenance.
        # The audit must reproduce the exact legacy close, not new hashes.
        n = 36
        periods = []
        for p in range(1, n+1):
            new = lot(f"inventory-{p}-☃", "wire", "3.0", p=p)
            new["source"]["details"] = {"é": [p, True, "source,{}"]}
            periods.append(month(p, [event(p, "receipt", f"intake-{p}", lot=new)]))
        r = request(*periods)
        expected = run_materials(r)
        out = store.initialize(self.path, r)
        self.assertEqual(out["periods"], expected["periods"])

        calls = 0
        original = operator_codec.asdict
        def observed(value):
            nonlocal calls
            if type(value) is Lot:
                calls += 1
            return original(value)

        with patch.object(operator_codec, "asdict", side_effect=observed):
            audited = store.verify(self.path, anchor(out))
        # This is a deterministic work oracle, not a slow-host timing threshold.
        # Allow for capture at every batch boundary, including all prior lots.
        self.assertLessEqual(calls, 4*n)
        self.assertEqual(audited["checkpoint"], out["checkpoint"])
        self.assertTrue(audited["full_history_replayed"])
        self.assertTrue(audited["external_anchor_verified"])
        self.assertEqual(audited["periods"], [])
        self.assertEqual(audited["rolls"], [])
        self.assertEqual(store.verify(self.path, anchor(out), include_receipts=True)["periods"],
                         expected["periods"])

    def test_changed_lots_ancestry_contract_decimal_and_unicode_commitments_exact(self):
        from test_industrial_contracts import fixture, opened, pay, delivery
        lid='goods-"雪"'
        moved='moved-\\-☃'
        first=delivery(2,"ship-☃","1.25","0.5",lot_id=lid)
        first["source"]["details"]={"β": [True, "quoted\\source", {"n": 1}]}
        transfer=event(3,"transfer","transfer-雪",lot_id=lid,new_lot_id=moved,
                       quantity="1",unit="pair",destination_site="warehouse-雪",
                       transport_receipt="transport-☃")
        transfer["source"]["details"]={"δ": [False, "moved source"]}
        r=fixture(month(1,[opened(quantity="2.5",unit_price="3.33",
                                  invoice_rounding="half_even",
                                  rounding_authority="signed-☃"),pay(1,"advance","8.32")]),
                  month(2,[first]),
                  month(3,[transfer,event(3,"consume","use-☃",lot_id=moved,
                                         quantity="0.125",unit="pair")]),
                  month(4,[delivery(4,"ship-雪","1.25",lot_id=lid)]))
        r["opening_lots"][0]["id"]=lid
        r["opening_lots"][0]["source"]["details"]={"α": [0,"opening",True]}
        expected=run_materials(r)
        initial=store.initialize(self.path,dict(r,periods=r["periods"][:2]))
        appended=store.append(self.path,anchor(initial),r["periods"][2:])
        full=store.verify(self.path,anchor(appended),include_receipts=True)
        minimal=store.verify(self.path,anchor(appended))
        recovered=store.recover(self.path,anchor(initial),r["periods"][2:])
        self.assertEqual(full["periods"],expected["periods"])
        self.assertEqual(minimal["checkpoint"],full["checkpoint"])
        self.assertEqual(recovered["periods"],expected["periods"][2:])
        self.assertEqual(recovered["rolls"],appended["rolls"])
        self.assertEqual(anchor(recovered),anchor(appended))

    def _write_during(self, operation, first, new_period, *, rebase=False):
        started, proceed = Event(), Event()
        original_segment, original_connect = store._segment, store._connect
        original_calc = store.calculator_hash
        def pause(*args, **kwargs):
            if current_thread().name.startswith("audit"):
                started.set()
                if not proceed.wait(15):
                    raise AssertionError("audit did not resume")
            return original_segment(*args, **kwargs)
        def brief(path, create=False):
            db = original_connect(path, create)
            db.execute("PRAGMA busy_timeout=100")
            return db
        def running_calc():
            # Only the replay/rebase is testing an alternate source revision;
            # the concurrent writer remains the original revision.
            if rebase and current_thread().name.startswith("audit"):
                return "f"*64
            return original_calc()
        with patch.object(store, "_segment", side_effect=pause), \
             patch.object(store, "_connect", side_effect=brief), \
             patch.object(store, "calculator_hash", side_effect=running_calc):
            with ThreadPoolExecutor(max_workers=1, thread_name_prefix="audit") as pool:
                future = pool.submit(operation)
                try:
                    self.assertTrue(started.wait(5))
                    extended = store.append(self.path, anchor(first), [new_period])
                finally:
                    proceed.set()
                audited = future.result(timeout=10)
        self.assertEqual(anchor(store.verify(self.path, anchor(extended))), anchor(extended))
        return audited

    def test_recover_replay_does_not_lock_append(self):
        first = store.initialize(self.path, request(month(1)))
        second = store.append(self.path, anchor(first), [month(2)])
        recovered = self._write_during(
            lambda: store.recover(self.path, anchor(first), [month(2)]), second, month(3))
        self.assertEqual(recovered["periods"], second["periods"])
        self.assertEqual(anchor(recovered), anchor(second))
        self.assertTrue(recovered["external_anchor_verified"])

    def test_recover_init_replay_does_not_lock_append(self):
        r = request(month(1))
        initial = store.initialize(self.path, r)
        recovered = self._write_during(lambda: store.recover_init(self.path, r), initial, month(2))
        self.assertEqual(recovered["periods"], initial["periods"])
        self.assertEqual(anchor(recovered), anchor(initial))

    def test_rebase_replay_does_not_lock_append(self):
        first = store.initialize(self.path, request(month(1)))
        new = Path(self.tmp.name)/"rebased.sqlite"
        rebased = self._write_during(
            lambda: store.rebase_calculator(self.path, new, anchor(first)), first, month(2),
            rebase=True)
        self.assertEqual(rebased["checkpoint"]["close_hash"], first["checkpoint"]["close_hash"])
        self.assertEqual(store.verify(new, anchor(rebased))["historical_periods"], 1)
        self.assertEqual(store.verify(self.path)["historical_periods"], 2)


class P3LegacyAuditLocks(unittest.TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/"legacy.sqlite"

    def _write_during(self, operation, prior):
        started, proceed = Event(), Event()
        original_calc, original_connect = v1.run_materials, v1._connect
        def pause(request):
            if current_thread().name.startswith("audit"):
                started.set()
                if not proceed.wait(15):
                    raise AssertionError("legacy audit did not resume")
            return original_calc(request)
        def brief(path, *, create=False):
            db=original_connect(path,create=create)
            db.execute("PRAGMA busy_timeout=100")
            return db
        close=prior["periods"][-1]["state_hash"]
        with patch.object(v1,"run_materials",side_effect=pause), patch.object(v1,"_connect",side_effect=brief):
            with ThreadPoolExecutor(max_workers=1,thread_name_prefix="audit") as pool:
                future=pool.submit(operation)
                try:
                    self.assertTrue(started.wait(5))
                    new=v1.append(self.path,close,[month(prior["periods"][-1]["period"]+1)],
                                  expected_result_hash=prior["result_hash"])
                finally:
                    proceed.set()
                audited=future.result(timeout=10)
        self.assertEqual(v1.verify(self.path,new["periods"][-1]["state_hash"],
                                   expected_result_hash=new["result_hash"]),new)
        return audited

    def test_verify_replay_does_not_lock_append(self):
        first=v1.initialize(self.path,request(month(1)))
        audit=self._write_during(lambda:v1.verify(self.path,first["periods"][-1]["state_hash"],
                                 expected_result_hash=first["result_hash"]),first)
        self.assertEqual(audit,first)

    def test_recover_init_replay_does_not_lock_append(self):
        r=request(month(1))
        first=v1.initialize(self.path,r)
        self.assertEqual(self._write_during(lambda:v1.recover_init(self.path,r),first),first)

    def test_recover_replay_does_not_lock_append(self):
        first=v1.initialize(self.path,request(month(1)))
        close=first["periods"][-1]["state_hash"]
        second=v1.append(self.path,close,[month(2)],expected_result_hash=first["result_hash"])
        recovered=self._write_during(lambda:v1.recover(self.path,close,[month(2)],
                                     expected_result_hash=first["result_hash"]),second)
        self.assertEqual(recovered,second)

    def test_migration_replay_does_not_lock_append(self):
        first=v1.initialize(self.path,request(month(1)))
        target=Path(self.tmp.name)/"compact.sqlite"
        migrated=self._write_during(lambda:store.migrate_v1(self.path,target,
                                    first["periods"][-1]["state_hash"],first["result_hash"]),first)
        self.assertEqual(migrated["periods"],first["periods"])
        self.assertEqual(store.verify(target,anchor(migrated))["historical_periods"],1)


if __name__ == "__main__":
    unittest.main()
