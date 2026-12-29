import copy
import importlib.util
import unittest
from decimal import Decimal
from baen_economy.gm_preview import evaluate_gm_preview, evaluate_gm_timeline, SCHEMA
from baen_economy.operator_codec import canonical_hash
from test_materials import request, sale, lot

SOURCES = {"ledger":"a"*64,"husbandry":"b"*64}
SEED="1"*64

def src(period=0):
    return {"source_id":"ledger","source_path":"fixture/ledger","period":period,
            "authority":"observed_operating_state" if period==0 else "projection",
            "layer":"current_actual" if period==0 else "forward_scenario"}

def fixture():
    r=request([sale()])
    r["seed"]=None
    # All references are to prepared source roles; the future sale is a scenario.
    def replace(x):
        if isinstance(x,dict):
            if "source_id" in x: x.update(src(x["period"]))
            else:
                for v in x.values():replace(v)
        elif isinstance(x,list):
            for v in x:replace(v)
    replace(r)
    r["registry"]=[dict(family="fibrous material",status="qualified",source=src(),
                        qualification="fixture",sites=["workshop"],owners=["farm"],units=["g"],
                        flows=["RN"],grades=["G2"],releases=["C1"])]
    packet=dict(schema=SCHEMA,materials=r,source_receipts=SOURCES,approval="manager",
                account_map={x:x for x in ("operating","restricted","audit_hold","research","commitment","advance")},
                inventory_map=[dict(owner="farm",site="workshop",family="fibrous material",
                                    unit="g",grade="G2",release="C1",item="fibres",units_per_quantity="10",source=src())],
                period_ends=[dict(period=1,day=30,source=src())],audit=dict(date="2026-01-01",currency="GP"))
    opening=dict(clock=0, accounts=dict(operating=10000,restricted=2000,audit_hold=0,research=1000,commitment=1000,advance=0),
                 restricted_accounts=["restricted","audit_hold","commitment","advance"],inventory={"fibres":80},
                 cohorts={}, contracts={}, authorizations=["manager"])
    return packet,opening

def run(p,o,**kw):
    return evaluate_gm_preview(p,allowed_sources=SOURCES,seed=SEED,gm_opening=o,**kw)

def recipe_authority(*events):
    # The fixture host supplies selected recipe events before the submitted
    # candidates are copied into the GM packet.
    return dict(schema="tnp.gm.material-authority/1",entries=[
        dict(period=1,kind="production_candidate",record=copy.deepcopy(e),source=src())
        for e in events])

def combined_fixture():
    from test_biology_simulation import req, period, policy, family
    from test_materials_acceptance import lot as biological_lot
    from test_procurement import demand, quote, controls
    p,o=fixture()
    bio=req(period(1),opening_basis="actual",stock_policies=[policy(["renew"])])
    bio["scope"]="synthetic";bio["seed"]=None
    # Keep the feed, procurement stock and sale stock physically distinct.
    spare=biological_lot("spare","spare","5",unit="g",reserve="1",replay=False)
    sale_lot=biological_lot("sale-stock","sale-stock","10",unit="g",reserve="2",replay=False)
    bio["opening_lots"] += [spare,sale_lot]
    bio["registry"] += [family("spare","g","IN"),family("sale-stock","g","IN")]
    def bind(x):
        if isinstance(x,dict):
            if "source_id" in x:
                x.clear();x.update(src())
            else:
                for v in x.values():bind(v)
        elif isinstance(x,list):
            for v in x:bind(v)
    bind(bio)
    bio["periods"][0]["source"]=src(1)
    r=p["materials"];r["scope"]=bio["scope"];r["eligible_owners"]=["collective"]
    r["opening_lots"]=copy.deepcopy(bio["opening_lots"]);r["registry"]=copy.deepcopy(bio["registry"])
    # Every family has its exact unit conversion and release classification.
    p["inventory_map"]=[]
    for f in bio["registry"]:
        p["inventory_map"].append(dict(owner="collective",site="forge",family=f["family"],
              unit=f["units"][0],grade="G2",release=f["releases"][0],item=f["family"],units_per_quantity="10",source=src()))
    o["inventory"]={"feed":950,"fiber":0,"hide":0,"bone":0,"spare":40,"sale-stock":80}
    r["periods"][0]["events"]=[dict(sale(),lot_id="sale-stock",source=src(1))]
    p["biology"]=bio
    d=demand(owner="collective",site="forge",family="spare",quantity="10",need_by=2,source=src())
    q=quote(owner="collective",site="forge",family="spare",source=src(),unit_price="3",concession_prices={})
    p["procurement"]={"demands":[d],"supplier_offers":[q],"controls":controls(source=src(),operating_floor="50")}
    return p,o

class GMPreviewTests(unittest.TestCase):
    def test_exact_projection_reserves_research_and_stock(self):
        p,o=fixture();before=copy.deepcopy(p)
        result=run(p,o)
        self.assertEqual(p,before)
        self.assertEqual(result["projected_accounts"]["operating"],11000)
        self.assertEqual(result["projected_accounts"]["research"],2000)
        self.assertEqual(result["projected_accounts"]["commitment"],1000)
        self.assertEqual(result["projected_inventory"],{"fibres":40})
        self.assertEqual(result["cash_delta_minor"],2000)
        self.assertFalse(result["canonical"]);self.assertFalse(result["postable"])
        self.assertEqual(result,run(p,o))
        self.assertEqual(result["result_hash"],canonical_hash({k:v for k,v in result.items() if k!="result_hash"}))

    def test_blocks_wrong_authority_projection_or_unmapped_source(self):
        for problem in ("missing_approval","forged_source","projection_opening","receipt_mismatch","caller_seed"):
            p,o=fixture()
            if problem=="missing_approval":o["authorizations"]=[]
            if problem=="forged_source":p["materials"]["periods"][0]["events"][0]["source"]["source_id"]="missing"
            if problem=="projection_opening":p["materials"]["opening_lots"][0]["source"]["authority"]="projection"
            if problem=="receipt_mismatch":p["source_receipts"]={"ledger":"c"*64}
            if problem=="caller_seed":p["materials"]["seed"]="untrusted"
            with self.subTest(problem=problem),self.assertRaises(ValueError):run(p,o)

    def test_no_duplicate_account_or_census_authority(self):
        for problem in ("cash","restricted","inventory","cohort","contract","research","clock","fraction"):
            p,o=fixture()
            if problem=="cash":o["accounts"]["operating"]+=1
            if problem=="restricted":o["restricted_accounts"].remove("advance")
            if problem=="inventory":o["inventory"]["fibres"]+=1
            if problem=="cohort":o["cohorts"]={"x":{}}
            if problem=="contract":o["contracts"]={"x":{}}
            if problem=="research":p["materials"]["periods"][0]["close"]["research_spend"]="1"
            if problem=="clock":p["period_ends"][0]["day"]=0
            if problem=="fraction":p["inventory_map"][0]["units_per_quantity"]=".123"
            with self.subTest(problem=problem),self.assertRaises(ValueError):run(p,o)

    def test_combined_biology_procurement_material_cash_authority(self):
        p,o=combined_fixture(); result=run(p,o)
        self.assertEqual(result["biology"]["periods"][0]["closing_heads"],4)
        self.assertEqual(result["projected_inventory"]["feed"],870)
        self.assertEqual(result["projected_inventory"]["spare"],0)
        self.assertEqual(result["projected_inventory"]["sale-stock"],40)
        self.assertEqual(result["procurement"]["proposed_orders"][0]["quantity"],"6")
        self.assertEqual(result["procurement"]["funding"]["proposed_commitments"],"18")
        self.assertEqual(result["procurement"]["placed_orders"],0)
        self.assertEqual(result["cash_delta_minor"],2000)
        self.assertEqual(result,run(p,o))

    def test_combined_conflicting_stock_refused(self):
        p,o=combined_fixture()
        # Consume material already reserved for a distinct requisition.
        p["materials"]["periods"][0]["events"].append(dict(id="collision",op="consume",
            lot_id="spare",quantity="1",unit="g",source=src(1)))
        with self.assertRaisesRegex(ValueError,"insufficient eligible inventory"):run(p,o)

    def test_biology_feed_stream_cannot_change_between_periods(self):
        p,o=combined_fixture()
        p["materials"]["periods"][0]["events"].append(dict(id="extra-feed",op="consume",
            lot_id="feed-a",quantity="1",unit="kg",source=src(1)))
        with self.assertRaisesRegex(ValueError,"authoritative biological feed stream"):run(p,o)

    def test_secondary_diet_is_part_of_shared_feed_authority(self):
        from test_biology_refinements import multi_component
        p,o=combined_fixture(); b=multi_component(p["biology"],quantity="10")
        p["materials"]["opening_lots"]=copy.deepcopy(b["opening_lots"])
        p["materials"]["registry"]=copy.deepcopy(b["registry"])
        p["inventory_map"].append(dict(owner="collective",site="forge",family="water",unit="litre",
            grade="G2",release="C1",item="water",units_per_quantity="10",source=src()))
        o["inventory"]["water"]=100
        def bind(node):
            if type(node) is dict:
                if "source_id" in node:node.update(src(node["period"]))
                else:
                    for v in node.values():bind(v)
            elif type(node) is list:
                for v in node:bind(v)
        bind(p)
        result=run(p,o)
        self.assertEqual(result["projected_inventory"]["water"],60)
        p["materials"]["periods"][0]["events"].append(dict(id="extra-water",op="consume",
            lot_id="water-a",quantity="1",unit="litre",source=src(1)))
        with self.assertRaisesRegex(ValueError,"authoritative biological feed stream"):run(p,o)

    def test_purchase_commitment_precedes_research_sweep(self):
        p,o=combined_fixture()
        # 50 units of planned proposals plus 50 floor protect the entire opening
        # operating balance. A new sale may increase available headroom, but an
        # aggressive research policy cannot sweep the committed cash.
        p["procurement"]["demands"][0]["quantity"]="29"
        p["procurement"]["supplier_offers"][0]["available_quantity"]="25"
        p["procurement"]["supplier_offers"][0]["unit_price"]="2"
        p["materials"]["policy"].update(sweep_rate="1",sweep_cap="100",research_target="100",long_target="100")
        # 25 proposed × 2 = 50; no free opening cash beyond protection. Add an
        # actual expense of 15 and a 20 sale; only 5 may be swept.
        p["materials"]["periods"][0]["events"].append(dict(id="cost",op="expense",payer="collective",cost="15",source=src(1)))
        # costs are after collected proceeds; floor survives and only surplus is swept.
        result=run(p,o); close=result["materials"]["periods"][0]
        self.assertEqual(close["financial"]["protected_operating"],"100")
        self.assertEqual(Decimal(close["financial"]["sweep"]),Decimal("5"))
        self.assertEqual(Decimal(close["state"]["cash"]["free"]),Decimal("100"))

    def test_existing_contract_history_duplicate_payment_rejected(self):
        p,o=fixture()
        old=dict(id="open",seller="farm",buyer="external",family="fibrous material",unit="g",
                 quantity="4",unit_price="5",due_period=1,delivered="0",rejected="0",received="20",
                 refunded="0",cleared="0",closed=False,agreement="existing-order",price_authority="quote-0",
                 documents=[dict(kind="payment",reference="old-deposit")],source=src())
        p["materials"]["opening_contracts"]=[old];o["accounts"]["advance"]=2000
        p["materials"]["periods"][0]["events"]=[dict(id="repeat",op="contract_pay",contract_id="open",
            amount="1",payment_receipt="old-deposit",source=src(1))]
        with self.assertRaisesRegex(ValueError,"duplicate contract source receipt"):run(p,o)

    @unittest.skipUnless(importlib.util.find_spec("beancount"),"optional Beancount not installed")
    def test_existing_escrow_and_acceptance_no_historical_double_booking(self):
        p,o=fixture()
        p["materials"]["opening_contracts"]=[dict(id="open",seller="farm",buyer="external",family="fibrous material",unit="g",
                 quantity="4",unit_price="5",due_period=1,delivered="0",rejected="0",received="20",
                 refunded="0",cleared="0",closed=False,agreement="existing-order",price_authority="quote-0",
                 documents=[dict(kind="payment",reference="old-deposit")],source=src())]
        o["accounts"]["advance"]=2000
        p["materials"]["periods"][0]["events"]=[dict(id="delivery",op="contract_delivery",contract_id="open",
            lot_id="a",unit="g",accepted="2",rejected="0",delivery_receipt="new-delivery",
            quality_receipt="new-assay",source=src(1))]
        result=run(p,o)
        self.assertEqual(result["projected_accounts"]["advance"],1000)
        self.assertEqual(result["projected_accounts"]["operating"],10500)
        self.assertEqual(result["projected_accounts"]["research"],1500)
        self.assertEqual(result["cash_delta_minor"],0)
        self.assertEqual(result["contract_audits"][0]["transaction_count"],2)
        self.assertTrue(result["contract_audits"][0]["checker"]["passed"])
        with self.assertRaisesRegex(ValueError,"opening cash"):
            o["accounts"]["advance"]=0
            run(p,o)

    @unittest.skipUnless(importlib.util.find_spec("scipy"),"optional SciPy not installed")
    def test_optimizer_uses_remaining_opening_stock_not_double_sale(self):
        from test_production_planner import candidate,order
        p,o=fixture()
        c=candidate("weave","finished","1","1","1",cost="2")
        c["event"]["source"]=src(1); c["event"]["outputs"][0]["lot"]["source"]=src(1)
        c["event"].update(yield_limits={"g":"1"},yield_authority="qualified-fixture-recipe",losses={"g":"0"})
        authority=recipe_authority(c["event"])
        d=order("weave","finished");d["source"]=src()
        p["production"]={"candidates":[copy.deepcopy(c)],"demand":[d]}
        p["materials"]["registry"].append(dict(family="finished",status="qualified",source=src(),
             qualification="fixture",sites=["workshop"],owners=["farm"],units=["g"],
             flows=["FG"],grades=["G2"],releases=["C1"]))
        p["inventory_map"].append(dict(owner="farm",site="workshop",family="finished",unit="g",
             grade="G2",release="C1",item="finished",units_per_quantity="10",source=src()))
        o["inventory"]["finished"]=0
        result=run(p,o,trusted_material_authority=authority)
        self.assertEqual(result["production"]["planned_batches"],{"weave":4})
        self.assertEqual(result["projected_inventory"],{"fibres":0,"finished":40})
        self.assertNotIn("request",result["production"])

    def test_direct_source_is_required(self):
        for key in ("inventory_map","period_ends"):
            for malformed in ({},None,"untyped"):
                p,o=fixture();p[key][0]["source"]=malformed
                with self.subTest(key=key,malformed=malformed),self.assertRaises(ValueError):run(p,o)

    def test_required_new_lot_mapping_fails_closed(self):
        p,o=fixture()
        p["materials"]["opening_lots"][0]["grade"]="G1"
        p["materials"]["registry"][0]["grades"].append("G1")
        with self.assertRaisesRegex(ValueError,"mapping"):run(p,o)

    def test_timeline_research_changes_next_sweep_without_new_actual_opening(self):
        p,o=fixture();p["research_timeline"]=True
        second=copy.deepcopy(p["materials"]["periods"][0]);second.update(period=2,source=src(2))
        second["events"]=[dict(sale(id="second-sale",quantity="2",collected="10",contract_id="s2"),source=src(2))]
        p["materials"]["periods"].append(second)
        p["period_ends"].append(dict(period=2,day=60,source=src()))
        original=copy.deepcopy(p);views=[]
        def research(view):
            views.append(copy.deepcopy(view));a=view["accounts"]
            if view["period"]==1:a["research"]-=1500
            return a
        result=evaluate_gm_timeline(p,allowed_sources=SOURCES,seed=SEED,gm_opening=o,after_close=research)
        self.assertEqual(p,original)
        self.assertEqual([v["accounts"]["research"] for v in views],[2000,1000])
        self.assertEqual(result["projected_accounts"]["research"],1000)
        self.assertEqual(result["projected_inventory"]["fibres"],20)
        self.assertEqual(result["cash_delta_minor"],1500)
        self.assertTrue(result["timeline_nonpostable"])
        self.assertEqual(result["materials"]["periods"][1]["parent_hash"],result["materials"]["periods"][0]["state_hash"])
        self.assertFalse(result["canonical"]);self.assertFalse(result["postable"])
        with self.assertRaisesRegex(ValueError,"trusted GM checkpoint"):run(p,o)

    def test_timeline_hook_cannot_create_or_release_cash(self):
        for operation in ("mint","release_commitment","operating","escrow","bad_type"):
            p,o=fixture();p["research_timeline"]=True
            def bad(view):
                a=view["accounts"]
                if operation=="mint":a["research"]+=1
                if operation=="release_commitment":a["research"]+=1;a["commitment"]-=1
                if operation=="operating":a["operating"]-=1
                if operation=="escrow":a["advance"]+=1
                if operation=="bad_type":a["research"]=True
                return a
            with self.subTest(operation=operation),self.assertRaises(ValueError):
                evaluate_gm_timeline(p,allowed_sources=SOURCES,seed=SEED,gm_opening=o,after_close=bad)

    def test_timeline_preserves_duplicate_historical_receipt_barrier(self):
        p,o=fixture();p["research_timeline"]=True
        second=copy.deepcopy(p["materials"]["periods"][0]);second.update(period=2,source=src(2))
        second["events"]=[dict(sale(id="different-event"),source=src(2))]
        p["materials"]["periods"].append(second)
        p["period_ends"].append(dict(period=2,day=60,source=src()))
        with self.assertRaisesRegex(ValueError,"duplicate settled contract"):
            evaluate_gm_timeline(p,allowed_sources=SOURCES,seed=SEED,gm_opening=o,after_close=lambda v:v["accounts"])

    @unittest.skipUnless(importlib.util.find_spec("scipy"),"optional SciPy not installed")
    def test_joint_optimizer_handoff_reserves_purchase_cash_and_manufactures(self):
        from test_economy_optimizer import scenario
        from test_procurement import demand,quote,controls
        p,o=fixture();r,cs,ds=scenario();r["seed"]=None
        p["materials"]=r;o["inventory"]={"fibres":60,"cloth":0}
        p["inventory_map"].append(dict(p["inventory_map"][0],family="cloth",item="cloth"))
        def bind(node):
            if type(node) is dict:
                if "source_id" in node:node.update(src(node["period"]))
                else:
                    for v in node.values():bind(v)
            elif type(node) is list:
                for v in node:bind(v)
        bind(cs)
        cs[0]["event"].update(yield_limits={"g":"1"},yield_authority="qualified-fixture-recipe",losses={"g":"1"})
        authority=recipe_authority(*(c["event"] for c in cs))
        p["joint"]=dict(production_candidates=copy.deepcopy(cs),production_demand=ds,
            procurement_demands=[demand(quantity="6")],supplier_offers=[quote(unit_price="3",concession_prices={})],
            controls=controls(),procurement_weights={"d":"2"})
        bind(p)
        result=run(p,o,trusted_material_authority=authority)
        self.assertEqual(result["joint"]["planned_batches"],{"cloth-order":3})
        self.assertEqual(result["projected_inventory"],{"fibres":0,"cloth":30})
        self.assertEqual(result["projected_accounts"]["operating"],9400)
        self.assertEqual(result["procurement"]["funding"]["proposed_commitments"],"18")
        self.assertEqual(result["procurement"]["placed_orders"],0)
        self.assertEqual(result["materials"]["periods"][0]["financial"]["protected_operating"],"68")
        p["production"]={}
        with self.assertRaisesRegex(ValueError,"separate planners"):run(p,o)

if __name__=="__main__":unittest.main()
