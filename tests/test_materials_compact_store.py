"""Synthetic acceptance of the anchored compact journal; no campaign records."""
from concurrent.futures import ThreadPoolExecutor
import copy
import json
from pathlib import Path
from contextlib import closing
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from baen_economy import materials_compact_store as store, materials_store as v1
from baen_economy.materials import run_materials
from baen_economy.operator_codec import canonical_dumps, canonical_hash
from test_materials_acceptance import census, evidence, event, harvest, lot, month, request, sale, manufacture
from test_industrial_contracts import fixture, opened, pay, delivery, refund


def anchor(result):
    return result["checkpoint"]["anchor"]


class CompactStoreAcceptance(unittest.TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/"compact.sqlite"

    def compare(self, r, batches):
        orig=run_materials(r)
        i=batches[0]
        out=store.initialize(self.path,dict(r,periods=r["periods"][:i]))
        history=out["periods"][:]; rolls=out["rolls"][:]
        for batch in batches[1:]:
            ext=r["periods"][i:i+batch]
            out=store.append(self.path,anchor(out),ext)
            i+=batch
            history.extend(out["periods"]);rolls.extend(out["rolls"])
            self.assertFalse(out["full_history_replayed"])
            self.assertTrue(out["external_anchor_verified"])
        self.assertEqual(i,len(r["periods"]))
        self.assertEqual(history,orig["periods"])
        self.assertEqual(rolls,orig["rolls"])
        audit=store.verify(self.path,anchor(out),include_receipts=True)
        self.assertEqual(audit["periods"],orig["periods"])
        self.assertEqual(audit["rolls"],orig["rolls"])
        self.assertTrue(audit["full_history_replayed"])
        self.assertTrue(audit["external_anchor_verified"])
        self.assertFalse(audit["canonical"] or audit["ledger_postable"] or audit["campaign_time_advanced"])
        self.assertEqual(audit["checkpoint"],out["checkpoint"])
        # Independently check the no-receipts commitment path against the
        # full public export for every fixture (dice, contracts, fractional
        # balances, lot changes/ancestry, and cross-batch restoration).
        compact=store.verify(self.path,anchor(out))
        self.assertEqual(compact["checkpoint"],audit["checkpoint"])
        self.assertEqual(compact["periods"],[])
        self.assertEqual(compact["rolls"],[])
        self.assertTrue(compact["full_history_replayed"] and compact["external_anchor_verified"])
        return out

    def test_dice_recurring_cohort_and_quarantine_continuation_exact(self):
        rule=dict(id="scheduled",start_period=2,end_period=4,event=harvest(1,"placeholder"))
        r=request(month(1,[harvest(1,"first")],replay=False),
                  month(2,[event(2,"cohort_hold","hold",replay=False,cohort="colony",held=True,authorization="ward")],replay=False),
                  month(3,[event(3,"cohort_hold","release",replay=False,cohort="colony",held=False,
                                  authorization="ward",independent_assay="assay")],replay=False),
                  month(4,[event(4,"cohort_update","grow",replay=False,cohort="colony",
                                laid=1,hatched=2,matured=1,egg_loss=0,juvenile_loss=0,loss=1,reserve=3)],replay=False),
                  replay=False,cohorts=[dict(census(replay=False),maturity_schedule=[dict(period=4,count=1,source=evidence(0,False))])],recurring=[rule])
        self.compare(r,[1,1,2])

    def test_contract_escrow_journals_and_lot_ancestry_exact(self):
        r=fixture(month(1,[opened(),pay(1,"advance","70")]),
                  month(2,[delivery(2,"ship1","5","2"),refund(2,"refund","20")]),
                  month(3,[delivery(3,"ship2","2")]),
                  month(4,[pay(4,"final","20"),event(4,"contract_close","done",
                       contract_id="order",cancel_remaining=True,cancellation_authority="cancel")]))
        self.compare(r,[1,1,1,1])

    def test_explicit_contract_terms_survive_compact_checkpoint(self):
        r=fixture(month(1,[opened(quantity="2.5",unit_price="3.33",
                                  grade="G2",release="C1",invoice_rounding="half_even",
                                  rounding_authority="signed-invoice"),
                           pay(1,"advance","8.32"),delivery(1,"ship1","1.25")]),
                  month(2,[delivery(2,"ship2","1.25")]))
        self.compare(r,[1,1])

    def test_P3_audit_replay_does_not_hold_append_lock(self):
        from threading import Event, current_thread
        first=store.initialize(self.path,request(month(1)))
        started=Event(); proceed=Event()
        original=store._segment
        def pause_audit(*args,**kwargs):
            if current_thread().name.startswith("audit"):
                started.set()
                if not proceed.wait(15):
                    raise AssertionError("audit pause not released")
            return original(*args,**kwargs)
        with patch.object(store,"_segment",side_effect=pause_audit):
            with ThreadPoolExecutor(max_workers=1,thread_name_prefix="audit") as pool:
                future=pool.submit(store.verify,self.path,anchor(first),include_receipts=True)
                try:
                    self.assertTrue(started.wait(5))
                    # No clock-dependent pause: audit is deliberately stalled
                    # after the snapshot while a separate writer commits.
                    second=store.append(self.path,anchor(first),[month(2)])
                finally:
                    proceed.set()
                audit=future.result(timeout=10)
        self.assertEqual(anchor(audit),anchor(first))
        self.assertEqual(audit["historical_periods"],1)
        self.assertEqual(store.verify(self.path,anchor(second))["historical_periods"],2)

    def test_replay_transformations_preserve_lots_cash_and_parent_ids(self):
        r=request(month(1,[event(1,"receipt","wire",lot=lot("w","wire","8",p=1)),
                           manufacture(1,"mill","fiber","w",2,"3")]),
                  month(2,[sale(2,"sale","mill-goods","1","10"),
                           event(2,"transfer","transport",lot_id="w",new_lot_id="wire-other",
                                 quantity="2",unit="g",destination_site="warehouse",transport_receipt="truck")],
                        named_profit="5"),
                  month(3,[event(3,"consume","use",lot_id="wire-other",quantity="1",unit="g")]),
                  opening_lots=[lot("fiber","silk","8",flow="RN")])
        self.compare(r,[1,2])

    def test_derived_fractional_lot_quantities_and_protected_reserves_resume_exactly(self):
        # Each request coefficient is within the public 24-place scale bound.
        # Manufacturing takes 1e-25 from each input, producing a *derived*
        # on-hand balance at 25 places; protected stock's reserve tracks it.
        process=manufacture(1,"micro","ordinary","protected","1e-12","0")
        for inp in process["inputs"]:
            inp["per_batch"]="1e-13"
        process.update(authorization="protected-issue",release_authorization="release",
                       independent_assay="assay")
        r=request(month(1,[process]),*[month(n) for n in range(2,26)],
                  opening_lots=[lot("ordinary","silk","1"),
                                lot("protected","wire","1",release="C3",reserve="1")])
        # The audit batching boundary must work too, not just the append path.
        ordinary=run_materials(r)
        remaining={x["id"]:x for x in ordinary["periods"][-1]["state"]["lots"]}
        self.assertEqual(remaining["ordinary"]["quantity"],"0.9999999999999999999999999")
        self.assertEqual(remaining["protected"]["quantity"],"0.9999999999999999999999999")
        self.assertEqual(remaining["protected"]["reserved"],"0.9999999999999999999999999")
        self.compare(r,[1,23,1])

    def test_derived_checkpoint_scale_does_not_relax_public_input_bound(self):
        for field in ("quantity","reserved"):
            with self.subTest(field=field):
                raw=lot("stock","wire","1")
                raw[field]="1e-25"
                with self.assertRaisesRegex(ValueError,"out of bounds"):
                    run_materials(request(month(1),opening_lots=[raw]))

    def test_internal_restore_rejects_invalid_derived_quantity_and_reserve(self):
        # The parser is not caller-controlled on append. Probe its invariants
        # directly as defense-in-depth, without minting any external anchor.
        r=request(month(1),opening_lots=[lot("stock","wire","1",reserve=".5")])
        opening={key:value for key,value in r.items() if key!="periods"}
        _,state=store._segment(opening,r["periods"])
        for changes in (dict(quantity="-1"),dict(reserved="-1"),dict(reserved="1.1"),
                        dict(quantity="1000000000000000001"),dict(quantity="NaN"),
                        dict(reserved="Infinity"),dict(quantity=.5)):
            with self.subTest(changes=changes):
                malformed=copy.deepcopy(state)
                malformed["lots"][0].update(changes)
                with self.assertRaises(ValueError):
                    store._segment(opening,[month(2)],malformed)

    def test_hidden_extra_singleton_rows_are_rejected_before_simulation(self):
        for table,trigger_name,columns in (
            ("metadata","metadata_no_insert","schema,opening_json,opening_hash,calculator_hash"),
            ("checkpoint","checkpoint_no_insert","seq,state_json,state_hash,anchor"),
        ):
            with self.subTest(table=table):
                path=Path(self.tmp.name)/(table+".sqlite")
                out=store.initialize(path,request(month(1)))
                with closing(sqlite3.connect(path)) as db, db:
                    trigger=db.execute("SELECT sql FROM sqlite_master WHERE name=?",
                                       (trigger_name,)).fetchone()[0]
                    db.execute("DROP TRIGGER "+trigger_name)
                    db.execute("PRAGMA ignore_check_constraints=ON")
                    db.execute("INSERT INTO "+table+" SELECT 2,"+columns+" FROM "+table+
                               " WHERE singleton=1")
                    db.execute(trigger)
                before=path.read_bytes()
                with patch.object(store,"_segment",wraps=store._segment) as calculator:
                    with self.assertRaisesRegex(ValueError,"singleton"):
                        store.verify(path,anchor(out))
                    with self.assertRaisesRegex(ValueError,"singleton"):
                        store.append(path,anchor(out),[month(2)])
                    self.assertEqual(calculator.call_count,0)
                self.assertEqual(path.read_bytes(),before)

    def test_append_only_computes_new_periods_and_beyond_legacy_limit(self):
        r=request(*[month(n) for n in range(1,121)])
        out=store.initialize(self.path,r)
        period=[month(121),month(122)]
        with patch.object(store,"_segment",wraps=store._segment) as calculator:
            result=store.append(self.path,anchor(out),period)
            self.assertEqual(calculator.call_count,1)
            self.assertEqual(calculator.call_args.args[1],period)
            self.assertIsNotNone(calculator.call_args.args[2])
        self.assertEqual(result["historical_periods"],122)
        audit=store.verify(self.path,anchor(result),include_receipts=True)
        self.assertEqual(audit["periods"][:120],run_materials(r)["periods"])
        self.assertEqual(audit["periods"][-2:],result["periods"])
        self.assertEqual(audit["periods"][-1]["parent_hash"],audit["periods"][-2]["state_hash"])
        self.assertEqual(len(audit["periods"]),122)

    def test_duplicate_event_lot_recovery_contract_and_document_ids_across_resume(self):
        purchase=event(1,"receipt","purchase",lot=lot("purchased","wire","2",p=1),
                    purchase_id="po",agreement="signed",supplier="outside-supplier",payer="collective",
                    unit_price="2",cost="4",delivery_receipt="pd",quality_receipt="pq",payment_receipt="pp")
        r=request(month(1,[purchase, event(1,"recover","recovery",lot=lot("hide","hide","1",flow="FR",p=1),
                        recovery_record="creature"),opened(),pay(1,"advance","50")]))
        out=store.initialize(self.path,r)
        trials=[
          event(2,"expense","purchase",cost="1",payer="collective"),
          event(2,"receipt","new-lot",lot=lot("purchased","wire","1",p=2)),
          event(2,"recover","recovery2",lot=lot("hide2","hide","1",flow="FR",p=2),recovery_record="creature"),
          dict(opened(2),id="new-contract"),
          pay(2,"new-pay","1",payment_receipt="advance-receipt"),
        ]
        for key in ("delivery_receipt","quality_receipt","payment_receipt"):
            ev=copy.deepcopy(purchase)
            ev.update(id="new-purchase",source=evidence(2),lot=lot("purchased2","wire","2",p=2),
                      delivery_receipt="new-d",quality_receipt="new-q",payment_receipt="new-p")
            ev[key]=purchase[key];trials.append(ev)
        for bad in trials:
            with self.subTest(op=bad["op"],id=bad["id"]):
                with self.assertRaisesRegex(ValueError,"duplicate"):
                    store.append(self.path,anchor(out),[month(2,[bad])])
        self.assertEqual(store.verify(self.path,anchor(out))["historical_periods"],1)

    def test_wrong_anchor_concurrent_append_and_rollback_are_atomic(self):
        first=store.initialize(self.path,request(month(1)))
        with self.assertRaisesRegex(ValueError,"anchor"):
            store.append(self.path,"0"*64,[month(2)])
        with self.assertRaisesRegex(ValueError,"nonconsecutive"):
            store.append(self.path,anchor(first),[month(3)])
        def compete(i):
            try:return store.append(self.path,anchor(first),[month(2,[event(2,"expense",str(i),cost="1",payer="collective")])])
            except store.Error:return None
        with ThreadPoolExecutor(max_workers=2) as pool: outcomes=list(pool.map(compete,range(2)))
        successes=[x for x in outcomes if x]
        self.assertEqual(len(successes),1)
        self.assertEqual(store.verify(self.path,anchor(successes[0]))["historical_periods"],2)

    def test_history_tampering_rejected_on_fast_append_without_replay(self):
        out=store.initialize(self.path,request(month(1),month(2)))
        with closing(sqlite3.connect(self.path)) as db, db:
            with self.assertRaises(sqlite3.DatabaseError):
                db.execute("UPDATE periods SET rolls_hash=? WHERE seq=1",("0"*64,))
            trigger=db.execute("SELECT sql FROM sqlite_master WHERE name='periods_no_update'").fetchone()[0]
            db.execute("DROP TRIGGER periods_no_update")
            row=db.execute("SELECT input_json FROM periods WHERE seq=1").fetchone()[0]
            forged=json.loads(row);forged["hidden_changed_metadata"]="forged"
            db.execute("UPDATE periods SET input_json=?,input_hash=? WHERE seq=1",
                       (canonical_dumps(forged),canonical_hash(forged)))
            db.execute(trigger)
        with patch.object(store,"_segment",wraps=store._segment) as calculator:
            with self.assertRaisesRegex(ValueError,"chain commitment"):
                store.append(self.path,anchor(out),[month(3)])
            self.assertEqual(calculator.call_count,0)

    def test_internally_rehashed_forged_checkpoint_detected_by_external_anchor_and_audit(self):
        out=store.initialize(self.path,request(month(1)))
        with closing(sqlite3.connect(self.path)) as db, db:
            trigger=db.execute("SELECT sql FROM sqlite_master WHERE name='checkpoint_move_forward'").fetchone()[0]
            db.execute("DROP TRIGGER checkpoint_move_forward")
            state=json.loads(db.execute("SELECT state_json FROM checkpoint").fetchone()[0])
            state["cash"]["free"]="999999"
            sh=canonical_hash(state)
            oh=db.execute("SELECT opening_hash FROM metadata").fetchone()[0]
            chain,close=db.execute("SELECT chain_hash,close_hash FROM periods").fetchone()
            calc=db.execute("SELECT calculator_hash FROM metadata").fetchone()[0]
            fake_anchor=store._anchor(oh,1,chain,close,sh,calc)
            db.execute("UPDATE checkpoint SET state_json=?,state_hash=?,anchor=?",
                       (canonical_dumps(state),sh,fake_anchor))
            db.execute(trigger)
        with self.assertRaisesRegex(ValueError,"external checkpoint anchor"):
            store.append(self.path,anchor(out),[month(2)])
        with self.assertRaisesRegex(ValueError,"does not reproduce"):
            store.verify(self.path)
        with self.assertRaisesRegex(ValueError,"does not reproduce"):
            store.verify(self.path,fake_anchor)

    def test_code_revision_drift_never_fast_resumes(self):
        out=store.initialize(self.path,request(month(1)))
        new_path=Path(self.tmp.name)/"rebased.sqlite"
        before=self.path.read_bytes()
        with patch.object(store,"calculator_hash",return_value="f"*64):
            with self.assertRaisesRegex(ValueError,"calculator revision changed"):
                store.append(self.path,anchor(out),[month(2)])
            audit=store.verify(self.path,anchor(out))
            self.assertTrue(audit["full_history_replayed"])
            self.assertFalse(audit["running_calculator_matches"])
            rebased=store.rebase_calculator(self.path,new_path,anchor(out))
            self.assertNotEqual(anchor(out),anchor(rebased))
            self.assertEqual(out["checkpoint"]["close_hash"],rebased["checkpoint"]["close_hash"])
            advanced=store.append(new_path,anchor(rebased),[month(2)])
            self.assertEqual(store.verify(new_path,anchor(advanced))["historical_periods"],2)
        self.assertEqual(before,self.path.read_bytes())

    def test_migrate_v1_preserves_every_close_and_dice_then_continues(self):
        legacy=Path(self.tmp.name)/"legacy.sqlite"
        r=request(month(1,[harvest(1,"one")],replay=False),replay=False,cohorts=[census(replay=False)])
        first=v1.initialize(legacy,r)
        second=v1.append(legacy,first["periods"][-1]["state_hash"],[month(2,[harvest(2,"two")],replay=False)])
        before=legacy.read_bytes()
        with self.assertRaisesRegex(ValueError,"expected result hash"):
            store.migrate_v1(legacy,self.path,second["periods"][-1]["state_hash"],"0"*64)
        self.assertFalse(self.path.exists())
        migrated=store.migrate_v1(legacy,self.path,second["periods"][-1]["state_hash"],second["result_hash"])
        self.assertEqual(migrated["periods"],second["periods"])
        self.assertEqual(migrated["rolls"],second["rolls"])
        close=store.append(self.path,anchor(migrated),[month(3,[harvest(3,"three")],replay=False)])
        audit=store.verify(self.path,anchor(close),include_receipts=True)
        expected=run_materials(dict(r,periods=[r["periods"][0],month(2,[harvest(2,"two")],replay=False),
                                  month(3,[harvest(3,"three")],replay=False)]))
        self.assertEqual(audit["periods"],expected["periods"])
        self.assertEqual(audit["rolls"],expected["rolls"])
        self.assertEqual(legacy.read_bytes(),before)

    def test_schema_guard_and_existing_destination_are_checked(self):
        out=store.initialize(self.path,request(month(1)))
        with self.assertRaisesRegex(ValueError,"replace"):
            store.initialize(self.path,request(month(1)))
        with closing(sqlite3.connect(self.path)) as db, db:db.execute("DROP TRIGGER periods_no_delete")
        with self.assertRaisesRegex(ValueError,"protections"):
            store.verify(self.path,anchor(out))


if __name__=="__main__":unittest.main()
