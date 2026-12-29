"""Independent host authority regressions: invented observations only."""
from copy import deepcopy
import unittest
from unittest.mock import patch
from baen_economy.gm_preview import evaluate_gm_preview, validate_gm_preview
from baen_economy.material_authority import SCHEMA, controlled_records
from test_gm_preview import fixture, src, SOURCES, SEED, combined_fixture
from test_materials import cohort
from test_materials_acceptance import month

def actual(period=1):
    return dict(src(),period=period)

def event(op,id=None,**kw):
    return dict(id=id or op,op=op,source=src(1),**kw)

def base(*events):
    p,o=fixture();p["materials"]["periods"][0]["events"]=list(events)
    return p,o

def proof(*entries):
    # Explicit test evidence supplied from the test harness; never from a
    # candidate scan. Each literal case separately constructs expected event.
    return dict(schema=SCHEMA,entries=[dict(period=period,kind=kind,record=deepcopy(record),
                                           source=actual(0)) for period,kind,record in entries])

def adopt(p,o,release="Q",reserve="10"):
    l=p["materials"]["opening_lots"][0];l.update(release=release,reserved=reserve)
    p["materials"]["registry"][0]["releases"]=["Q","C1","C2","C3","C4"]
    p["inventory_map"][0].update(release=release)
    o["inventory"]["fibres"]=0 if release!="C1" else 100-int(reserve)*10
    return l

def receipt(op="receipt",**changes):
    p,o=fixture()
    lot=deepcopy(p["materials"]["opening_lots"][0]);lot.update(id="new",
       quantity="4",reserved="0",source=actual(),flow="IN",renewable=False)
    e=dict(id="intake",op=op,source=actual(),lot=lot)
    e.update(changes)
    return e

class MaterialAuthorityTests(unittest.TestCase):
    def run_gm(self,p,o,**kw):
        return evaluate_gm_preview(p,allowed_sources=SOURCES,seed=SEED,gm_opening=o,**kw)

    def reject(self,p,o,**kw):
        # Both entrypoints must refuse before opening research callback. This
        # is also before any actual native GM seed is needed.
        def forbidden(_): self.fail("opening research callback reached")
        with self.assertRaisesRegex(ValueError,"host authority|host-prepared|procurement close|current actual|explicit yield limits|recipe yield exceeds|do not balance"):
            validate_gm_preview(p,allowed_sources=SOURCES,gm_opening=o,before_open=forbidden,**kw)
        with self.assertRaisesRegex(ValueError,"host authority|host-prepared|procurement close|current actual|explicit yield limits|recipe yield exceeds|do not balance"):
            self.run_gm(p,o,before_open=forbidden,**kw)

    def test_free_stock_must_be_independently_admitted(self):
        original=receipt();host=proof((1,"material_event",original))
        q=deepcopy(original)
        p,o=base(q);p["materials"]["registry"][0]["flows"].append("IN")
        self.reject(p,o)
        # Relabelling cost, adding a separate expense or selling invented
        # stock cannot avoid the stock-intake gate.
        p["materials"]["periods"][0]["events"] += [event("expense",payer="farm",cost="6")]
        self.reject(p,o)
        result=self.run_gm(p,o,trusted_material_authority=host)
        self.assertEqual(result["projected_inventory"]["fibres"],120)
        self.assertFalse(result["canonical"] or result["postable"])
        self.assertIn("host_authority_hash",result)
        q["lot"]["quantity"]="8"
        self.reject(p,o,trusted_material_authority=host)

    def test_projection_and_extra_or_duplicate_proofs_are_refused(self):
        e=receipt();p,o=base(e);p["materials"]["registry"][0]["flows"].append("IN")
        for h in (proof(),proof((1,"material_event",e),(1,"material_event",e)),
                  proof((2,"material_event",e))):
            self.reject(p,o,trusted_material_authority=h)
        e["source"]=src(1)
        self.reject(p,o,trusted_material_authority=proof((1,"material_event",e)))

    def test_paid_receipt_missing_identity_cannot_masquerade_as_free(self):
        e=receipt(agreement="signed",cost="0")
        p,o=base(e);p["materials"]["registry"][0]["flows"].append("IN")
        self.reject(p,o,trusted_material_authority=proof((1,"material_event",e)))
        # Full actual purchase, separately authenticated by the upstream
        # procurement close in production; this fixture is the trusted output.
        e=receipt(purchase_id="po",supplier="supplier",agreement="signed",payer="farm",
                  unit_price="2",cost="8",payment_receipt="paid",quality_receipt="assay",
                  delivery_receipt="delivery")
        p,o=base(e);p["materials"]["registry"][0]["flows"].append("IN")
        self.reject(p,o)
        trusted=deepcopy(e)
        out=self.run_gm(p,o,trusted_purchase_events=[trusted])
        self.assertEqual(out["projected_inventory"]["fibres"],120)
        self.assertEqual(out["cash_delta_minor"],-800)
        p["materials"]["periods"][0]["events"].append(receipt(id="extra"))
        self.reject(p,o,trusted_purchase_events=[trusted])

    def test_recovery_and_observed_harvest_intake_are_controlled(self):
        for op,flow in (("recover","FR"),("harvest_observed","RN")):
            e=receipt(op=op);e["lot"].update(flow=flow,renewable=flow=="RN")
            if op=="recover":e["recovery_record"]="finite-record"
            p,o=base(e);p["materials"]["registry"][0]["flows"]=sorted({"RN",flow})
            self.reject(p,o)
            result=self.run_gm(p,o,trusted_material_authority=proof((1,"material_event",e)))
            self.assertEqual(result["projected_inventory"]["fibres"],120)

    def test_locked_discard_reclassify_transfer_and_restricted_sales(self):
        for release in ("Q","C2","C3","C4"):
            e=event("discard",lot_id="a",quantity="1",unit="g",authorization="any text")
            p,o=base(e);adopt(p,o,release,reserve="0" if release=="C2" else "10")
            self.reject(p,o)
            result=self.run_gm(p,o,trusted_material_authority=proof((1,"material_event",e)))
            self.assertEqual(result["materials"]["periods"][0]["state"]["lots"][0]["quantity"],"9")
        e=event("discard",lot_id="a",quantity="1",unit="g")
        p,o=base(e);adopt(p,o,"C1",reserve="2");self.reject(p,o)
        p,o=base();l=adopt(p,o)
        e=event("reclassify",lot_id="a",authorization="any text",independent_assay="any text",
                lot=dict(l,id="release",quantity="10",reserved="0",release="C1",source=src(1)))
        p["materials"]["periods"][0]["events"]=[e];self.reject(p,o)
        e=event("transfer",lot_id="a",new_lot_id="moved",quantity="1",unit="g",
                destination_site="elsewhere",transport_receipt="free text",authorization="any text")
        p,o=base(e);adopt(p,o);self.reject(p,o)
        from test_materials import sale
        e=dict(sale(),source=src(1),buyer_authorization="any text")
        p,o=base(e);adopt(p,o,"C2",reserve="0");self.reject(p,o)

    def test_cohort_hold_reserve_loss_and_cash_release(self):
        c=dict(cohort(),source=actual(0),id="colony",held=True)
        update=event("cohort_update",cohort="colony",laid=0,hatched=0,matured=0,
                     egg_loss=0,juvenile_loss=0,loss=0,reserve=2)
        unhold=event("cohort_hold",cohort="colony",held=False,authorization="free",independent_assay="free")
        p,o=base(unhold,update);p["materials"]["cohorts"]=[c]
        self.reject(p,o)
        result=self.run_gm(p,o,trusted_material_authority=proof((1,"material_event",unhold)))
        self.assertFalse(result["materials"]["periods"][0]["state"]["cohorts"]["colony"]["held"])
        for change in ({"reserve":0},{"loss":1},{"loss":10,"reserve":0},{"loss":2,"matured":2}):
            e=dict(update,**change);p,o=base(e);p["materials"]["cohorts"]=[dict(c,held=False)]
            self.reject(p,o)
        e=event("hold_release",amount="1",release_authority="any text",release_receipt="any text")
        p,o=base(e);self.reject(p,o)
        out=self.run_gm(p,o,trusted_material_authority=proof((1,"material_event",e)))
        self.assertEqual(out["materials"]["periods"][0]["financial"]["hold_released"],"1")

    def test_decoy_data_and_duplicated_lot_cannot_erase_lock(self):
        from test_materials import sale
        p,o=base()
        locked=deepcopy(adopt(p,o,"C2",reserve="0"))
        decoy=event("expense",payer="farm",cost="0",lot=dict(locked,release="C1"))
        consume=event("consume",lot_id="a",quantity="1",unit="g")
        discard=event("discard",lot_id="a",quantity="1",unit="g",authorization="text")
        restricted_sale=dict(sale(),source=src(1),buyer_authorization="text")
        for e in (consume,discard,restricted_sale):
            p["materials"]["periods"][0]["events"]=[decoy,e]
            self.assertEqual(controlled_records(p),[(1,"material_event",e)])
            self.reject(p,o)
        duplicate=receipt();duplicate["lot"].update(id="a",release="C1")
        p["materials"]["periods"][0]["events"]=[duplicate,restricted_sale]
        with self.assertRaisesRegex(ValueError,"duplicate lot ID"):
            controlled_records(p)
        self.reject(p,o,trusted_material_authority=proof((1,"material_event",duplicate)))

    def test_new_quarantine_and_future_recurring_identity_not_usable(self):
        e=receipt();e["lot"].update(release="Q",reserved="4")
        discard=event("discard",lot_id="new",unit="g",quantity="1",authorization="free")
        p,o=base(e,discard);p["materials"]["registry"][0].update(flows=["RN","IN"],releases=["C1","Q"])
        self.reject(p,o,trusted_material_authority=proof((1,"material_event",e)))
        # A forecast cannot fabricate a known lot identity from a future
        # recurring rule before the generated receipt is executed.
        from test_materials import harvest
        h=harvest();h["source"]=src(1);h["lot"]["source"]=src(1)
        rule=dict(id="later",start_period=2,end_period=2,event=h)
        transfer=event("transfer",lot_id="later:2:lot",new_lot_id="moved",
                       quantity="1",unit="g",destination_site="other",transport_receipt="x")
        p,o=base(transfer);p["materials"]["recurring"]=[rule]
        self.assertEqual(controlled_records(p),[(1,"material_event",transfer)])
        self.reject(p,o)

    def test_explicit_and_recurring_harvest_are_authorized_forecasts(self):
        from test_materials import harvest
        h=harvest();h["source"]=src(1);h["lot"]["source"]=src(1)
        p,o=base(h);p["materials"]["cohorts"]=[dict(cohort(),source=actual(0))]
        self.reject(p,o)
        self.assertFalse(validate_gm_preview(p,allowed_sources=SOURCES,gm_opening=o,
                                            trusted_material_authority=proof((1,"material_event",h))))
        authorized=proof((1,"material_event",h))
        h["per_adult"]="1000000"
        self.reject(p,o,trusted_material_authority=authorized)
        h["per_adult"]=".1"
        p["materials"]["periods"][0]["events"]=[]
        rule=dict(id="scheduled",start_period=1,end_period=1,event=h)
        p["materials"]["recurring"]=[rule]
        self.reject(p,o)
        self.assertFalse(validate_gm_preview(p,allowed_sources=SOURCES,gm_opening=o,
                                            trusted_material_authority=proof((1,"recurring_harvest_rule",rule))))

    def test_autonomous_arrival_and_hold_release_need_authority(self):
        p,o=combined_fixture();b=p["biology"];arrival=receipt()
        l=deepcopy(b["opening_lots"][0]);l.update(id="new-feed",quantity="1",reserved="0",source=actual())
        arrival.update(lot=l,cost="0")
        b["periods"][0]["arrivals"]=[arrival];self.reject(p,o)
        self.assertIn((1,"biology_arrival",arrival),controlled_records(p))
        b["periods"][0]["arrivals"]=[]
        b["opening_held_sites"]=["forge"]
        release=dict(site="forge",authorization="any",independent_assay="any",source=src(1))
        b["periods"][0]["hold_releases"]=[release];self.reject(p,o)
        self.assertIn((1,"biology_hold_release",release),controlled_records(p))

    def manufacture(self, output_unit="g"):
        p,o=base()
        m=p["materials"]
        m["registry"][0]["flows"].append("PR")
        lot=deepcopy(m["opening_lots"][0])
        lot.update(id="made",quantity="0",reserved="0",unit=output_unit,
                   flow="PR",renewable=False,source=src(1))
        if output_unit!="g":
            m["registry"][0]["units"].append(output_unit)
            p["inventory_map"].append(dict(p["inventory_map"][0],unit=output_unit,item="made"))
            o["inventory"]["made"]=0
        e=event("process",recipe="fixture-recipe",qualification="qualified-fixture",
                site="workshop",batches="1",batch_cap="1",labor_per_batch="1",
                labor_available="1",cost="0",
                inputs=[dict(id="a",unit="g",per_batch="1")],
                outputs=[dict(lot=lot,per_batch="0.5" if output_unit=="g" else "1")],
                yield_limits={output_unit:"0.5" if output_unit=="g" else "1"},
                yield_authority="fixture-qualified-yield",
                losses={"g":"0.5"} if output_unit=="g" else {})
        return p,o,e

    def test_every_process_requires_independently_qualified_bounded_recipe(self):
        # The fixture host supplies the exact admitted recipe before the
        # submitted plan is prepared, including cross-unit conversion.
        for unit in ("g","piece"):
            p,o,permitted=self.manufacture(unit)
            host=proof((1,"material_event",permitted))
            submitted=deepcopy(permitted)
            p["materials"]["periods"][0]["events"]=[submitted]
            self.reject(p,o)
            out=self.run_gm(p,o,trusted_material_authority=host)
            self.assertEqual(out["projected_inventory"],{"fibres":75} if unit=="g"
                             else {"fibres":70,"made":10})
            self.assertFalse(out["canonical"] or out["postable"])
            submitted.pop("yield_limits")
            self.reject(p,o,trusted_material_authority=host)
            submitted["yield_limits"]={unit:"1000000"}
            submitted["outputs"][0]["per_batch"]="1000000"
            # Even a caller-supplied massive bound is not authority.
            self.reject(p,o)
            self.reject(p,o,trusted_material_authority=host)
            if unit=="g":
                # A purported host limit cannot waive comparable mass balance.
                self.reject(p,o,trusted_material_authority=proof((1,"material_event",submitted)))

    def test_every_candidate_requires_recipe_proof_before_solver(self):
        for option,key in (("production","candidates"),("joint","production_candidates")):
            for unit in ("g","piece"):
                p,o,permitted=self.manufacture(unit)
                permitted.pop("batches")
                host=proof((1,"production_candidate",permitted))
                e=deepcopy(permitted)
                p[option]={key:[dict(event=e)]}
                self.assertEqual(controlled_records(p),[(1,"production_candidate",e)])
                self.reject(p,o)
                e.pop("yield_limits")
                self.reject(p,o,trusted_material_authority=host)
                e["yield_limits"]={unit:"1000000"}
                e["outputs"][0]["per_batch"]="1000000"
                self.reject(p,o,trusted_material_authority=host)

    def test_opening_expiry_and_production_candidate_proof_detected(self):
        p,o=combined_fixture(); e=dict(lot_id="feed-a",expiry_period=1,source=actual(0))
        p["biology"]["opening_feed_expiries"]=[e];self.reject(p,o)
        self.assertIn((0,"biology_expiry",e),controlled_records(p))
        p,o,candidate=self.manufacture()
        candidate.pop("batches")
        p["materials"]["periods"][0]["events"]=[]
        p["production"]={"candidates":[dict(event=candidate)]}
        self.assertIn((1,"production_candidate",candidate),controlled_records(p))
        self.reject(p,o)

if __name__=="__main__":unittest.main()
