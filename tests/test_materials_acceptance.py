"""Black-box industrial acceptance contract, using invented data only.

Expected balances come from an independently calculated miniature ledger,
not from the engine. The fixtures must never be used as campaign data.
"""
import copy
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from decimal import Decimal as D

from baen_economy.materials import SCHEMA, Cash, Policy, close_cash, run_materials
from baen_economy.operator_codec import canonical_hash
from baen_economy.operator_dice import classify_3d6

def evidence(p, replay=True):
    return dict(source_id=f"fictional-record-{p}",source_path=f"test/month/{p}",period=p,
                authority="observed_operating_state" if replay else "projection",
                layer="historical_observation" if replay else "forward_scenario")

def lot(lid, family, q, *, unit="g", site="forge", owner="collective", flow="IN",
        release="C1", reserve="0", grade="G2", p=0, replay=True, living=False):
    return dict(id=lid,family=family,site=site,owner=owner,unit=unit,flow=flow,grade=grade,
         release=release,quantity=q,reserved=reserve,renewable=flow=="RN",
         living=living,source=evidence(p,replay))

def event(p, op, eid, *, replay=True, **fields):
    return dict(id=eid,op=op,source=evidence(p,replay),**fields)

def close(**fields):
    return dict(dict(hold="0",research_spend="0",new_commitment="0",named_profit="0",
                     controller_pass=True),**fields)

def month(p, events=(), *, replay=True, **fields):
    return dict(period=p,source=evidence(p,replay),events=list(events),close=close(**fields))

def request(*periods, replay=True, **fields):
    return dict(dict(schema=SCHEMA,mode="replay" if replay else "preview",
            scope="fictional-industrial-acceptance",opening_period=0,
            seed=None if replay else "fixed-acceptance-seed",
            eligible_owners=["collective","affiliate"],opening_lots=[],cohorts=[],
            opening_source=evidence(0,replay),policy_source=evidence(0,replay),
            cash=dict(free="1000",restricted="100",research="80",committed="20"),
            policy=dict(sweep_rate=".5",sweep_cap="60",named_rate=".1",research_target="100",
                        operating_target="1000",long_target="200"),periods=list(periods)),**fields)

def sale(p,eid,lid,q,price,unit="pair",**fields):
    args=dict(lot_id=lid,quantity=q,unit=unit,buyer="outside-client",contract_id=eid,
              accepted=True,external=True,unit_price=price,collected=str(D(q)*D(price)))
    args.update(fields)
    return event(p,"sale",eid,**args)

def manufacture(p,eid,silk,wire,batches,cost):
    return event(p,"process",eid,recipe="ward-cloth",qualification="qualified-workers",
        site="forge",batches=str(batches),batch_cap="5",labor_per_batch="3",labor_available="15",
        inputs=[dict(id=silk,unit="g",per_batch="2"),dict(id=wire,unit="g",per_batch="1")],
        outputs=[dict(per_batch="1",lot=lot(eid+"-goods","cloth","0",unit="pair",flow="FG",p=p)),
                 dict(per_batch=".25",lot=lot(eid+"-scrap","scrap","0",flow="W",p=p))],
        cost=cost,payer="collective")

def census(replay=True, held=False):
    return dict(id="colony",site="forge",owner="collective",adults=12,reserve=2,
                eggs=5,juveniles=3,held=held,source=evidence(0,replay))

def harvest(p=1,eid="collection",replay=False,**fields):
    args=dict(cohort="colony",target=12,collections=2,per_adult=".1",factor_base="1",
              factor_step=".2",failure_factor=".5",
              lot=lot(eid+"-lot","silk","0",flow="RN",p=p,replay=replay))
    args.update(fields)
    return event(p,"harvest_rule",eid,replay=replay,**args)

def accepts_no_writes(t,r):
    t.assertFalse(r["canonical"]); t.assertFalse(r["campaign_time_advanced"])
    t.assertFalse(r["ledger"]["postable"]);t.assertEqual(r["ledger"]["posting_count"],0)
    t.assertFalse(r["notion"]["write_attempted"])

class IndustrialAcceptance(unittest.TestCase):
    def invalid(self,r):
        with self.assertRaises((ValueError,KeyError,TypeError)): run_materials(r)

    def test_A01_three_month_receipts_to_finished_goods_to_research(self):
        # 1: revenues 150, paid 80, hold 10, research spend 20, sweep 30.
        # 2: revenues 250, paid 100, hold 20, candidate 60 frozen on audit failure.
        # 3: revenues 100, paid 30, research spend 20, sweep 35.
        r=request(
          month(1,[
            event(1,"receipt","wire-delivery",lot=lot("wire","wire","10",p=1),cost="40",payer="collective"),
            event(1,"harvest_observed","silk-1",lot=lot("h1","silk","10",flow="RN",p=1),cohort="colony",cost="10",payer="collective"),
            manufacture(1,"mill1","old-silk","wire",4,"20"),
            sale(1,"invoice1","mill1-goods","3","50"),
            event(1,"expense","administration1",cost="10",payer="collective"),
          ],hold="10",research_spend="20",named_profit="20"),
          month(2,[
            event(2,"recover","recovered-eye",recovery_record="specimen-1",lot=lot("eye","eye","2",unit="each",flow="FR",release="C3",reserve="2",p=2)),
            event(2,"recover","recovered-hide",recovery_record="specimen-1",lot=lot("hide","hide","6",unit="kg",flow="FR",p=2)),
            manufacture(2,"mill2","h1","wire",4,"60"),
            sale(2,"invoice2-a","mill1-goods","1","50"),
            sale(2,"invoice2-b","mill2-goods","4","50"),
            event(2,"expense","administration2",cost="40",payer="collective")
          ],hold="20",named_profit="50",new_commitment="20",controller_pass=False),
          month(3,[
            event(3,"harvest_observed","silk-3",lot=lot("h3","silk","4",flow="RN",p=3),cohort="colony",cost="10",payer="collective"),
            manufacture(3,"mill3","h3","wire",2,"20"),
            sale(3,"invoice3","mill3-goods","2","50")
          ],research_spend="20",named_profit="10"),
          opening_lots=[lot("old-silk","silk","10",flow="RN",reserve="2")],cohorts=[census()])
        original=copy.deepcopy(r)
        result=run_materials(r)
        self.assertEqual(r,original);self.assertEqual(result["rolls"],[])
        expected=[
            ("1030","110","90","0","0","150","80","30","0","2"),
            ("1100","190","90","20","60","250","100","0","60","0"),
            ("1135","190","105","0","60","100","30","35","0","1")]
        prior=None
        for p,expected_row in zip(result["periods"],expected):
            cash=p["state"]["cash"];fin=p["financial"]
            got=tuple(D(cash[k]) for k in ("free","restricted","research","committed","audit_hold"))+tuple(D(fin[k]) for k in ("gross","paid","sweep","audit_frozen","named_within_sweep"))
            self.assertEqual(got,tuple(map(D,expected_row)))
            if prior: self.assertEqual(p["parent_hash"],prior)
            self.assertEqual(p["state_hash"],canonical_hash({k:v for k,v in p.items() if k!="state_hash"}))
            prior=p["state_hash"]
        end={x["id"]:x for x in result["periods"][-1]["state"]["lots"]}
        quantities={"old-silk":"2","wire":"0","h1":"2","h3":"0","eye":"2","hide":"6",
                    "mill1-goods":"0","mill2-goods":"0","mill3-goods":"0",
                    "mill1-scrap":"1","mill2-scrap":"1","mill3-scrap":".5"}
        self.assertEqual({k:D(v["quantity"]) for k,v in end.items()},{k:D(v) for k,v in quantities.items()})
        self.assertEqual(end["old-silk"]["reserved"],"2")
        self.assertEqual(end["eye"]["reserved"],"2")
        self.assertEqual(end["mill3-goods"]["parents"],["h3","wire"])
        self.assertEqual(result["result_hash"],canonical_hash({k:v for k,v in result.items() if k!="result_hash"}))
        accepts_no_writes(self,result)

    def test_A02_inter_site_transport_keeps_title_and_stock_no_revenue(self):
        r=request(month(1,[event(1,"transfer","ship",lot_id="f",quantity="3",unit="g",
                       destination_site="forge",new_lot_id="arrived",transport_receipt="delivery-note",
                       cost="5",payer="collective")]),
                  opening_lots=[lot("f","fiber","5",site="farm",reserve="2")])
        out=run_materials(r)["periods"][0]
        lots={x["id"]:x for x in out["state"]["lots"]}
        self.assertEqual((lots["f"]["quantity"],lots["f"]["reserved"]),("2","2"))
        self.assertEqual((lots["arrived"]["site"],lots["arrived"]["owner"],lots["arrived"]["quantity"]),("forge","collective","3"))
        self.assertEqual(lots["arrived"]["parents"],["f"])
        self.assertEqual(D(out["financial"]["gross"]),D(0))
        self.assertEqual(D(out["state"]["cash"]["free"]),D(995))

    def test_A03_protected_reserve_not_laundered_by_reclassification(self):
        r=request(month(1,[event(1,"reclassify","assay",lot_id="f",authorization="permit",
                      independent_assay="lab",lot=lot("new","fiber","2",p=1))]),
                  opening_lots=[lot("f","fiber","10",reserve="8")])
        out=run_materials(r)["periods"][0]["state"]["lots"]
        self.assertEqual(D(out[0]["reserved"]),D(8))
        r["periods"][0]["events"][0]["lot"]["quantity"]="3"
        self.invalid(r)

    def test_A04_duplicate_carcass_record_cannot_change_unit_to_duplicate(self):
        a=event(1,"recover","eye-g",recovery_record="animal",lot=lot("eye1","eye","1000",flow="FR",p=1))
        b=event(2,"recover","eye-kg",recovery_record="animal",lot=lot("eye2","eye","1",unit="kg",flow="FR",p=2))
        self.invalid(request(month(1,[a]),month(2,[b])))

    def test_A05_unconfirmed_source_cannot_disguise_itself_as_observed(self):
        r=request(month(1,replay=False),replay=False)
        r["opening_source"]["authority"]="unconfirmed"
        self.invalid(r)

    def test_A06_controlled_internal_issue_requires_approval(self):
        r=request(month(1,[event(1,"internal_issue","issue",lot_id="f",quantity="1",unit="g")]),
                  opening_lots=[lot("f","controlled","2",release="C2")])
        self.invalid(r)
        r["periods"][0]["events"][0]["authorization"]="permit"
        self.assertEqual(run_materials(r)["periods"][0]["state"]["lots"][0]["quantity"],"1")

    def test_A07_future_months_do_not_reroll_prior_work(self):
        r=request(month(1,replay=False),replay=False,cohorts=[census(False)])
        r["recurring"]=[dict(id="harvest",start_period=1,end_period=1,event=harvest())]
        first=run_materials(r)
        r["periods"].append(month(2,replay=False));r["recurring"][0]["end_period"]=2
        second=run_materials(r)
        self.assertEqual(first["rolls"],second["rolls"][:2])

    def test_A08_hold_stops_scheduled_output_not_unrelated_business(self):
        r=request(month(1,[event(1,"cohort_hold","ward",replay=False,cohort="colony",held=True,
                              authorization="ward-inspector"),
             event(1,"settled_service","outside-sale",replay=False,contract_id="outside-sale",
                    buyer="client",seller="affiliate",external=True,accepted=True,collected="40")],replay=False),
             replay=False,cohorts=[census(False)])
        r["recurring"]=[dict(id="harvest",start_period=1,end_period=1,event=harvest())]
        o=run_materials(r)
        self.assertEqual(o["rolls"],[])
        self.assertEqual(D(o["periods"][0]["financial"]["gross"]),D(40))
        self.assertEqual(o["periods"][0]["entries"][-1]["status"],"held")
        self.assertEqual(o["periods"][0]["state"]["lots"],[])
        # A deliberate attempt to harvest a held cohort still fails closed.
        r["periods"][0]["events"].append(harvest())
        self.invalid(r)

    def test_A09_observed_losses_during_quarantine_are_not_erased(self):
        r=request(month(1,[event(1,"cohort_update","loss",cohort="colony",
                 laid=0,hatched=0,matured=0,egg_loss=1,juvenile_loss=1,loss=2,reserve=2)]),
                 cohorts=[census(held=True)])
        c=run_materials(r)["periods"][0]["state"]["cohorts"]["colony"]
        self.assertEqual((c["adults"],c["eggs"],c["juveniles"],c["held"]),(10,4,2,True))

    def test_A10_multi_city_capacity_independent_but_inside_site_shared(self):
        # Different recipes sharing a forge may not each claim the same labor budget.
        r=request(month(1,[manufacture(1,"x","silk","wire",4,"0"),
                            manufacture(1,"y","silk","wire",2,"0")]),
                  opening_lots=[lot("silk","silk","100",flow="RN"),lot("wire","wire","100")])
        r["periods"][0]["events"][1]["recipe"]="other"
        self.invalid(r)
        # Separate city has independently evidenced material and capacity.
        e=r["periods"][0]["events"][1]; e["site"]="second-city";e["inputs"][0]["id"]="s2";e["inputs"][1]["id"]="w2"
        for x in e["outputs"]:x["lot"]["site"]="second-city"
        r["opening_lots"] += [lot("s2","silk","100",site="second-city",flow="RN"),lot("w2","wire","100",site="second-city")]
        end=run_materials(r)["periods"][0]["state"]["lots"]
        self.assertEqual(sum(D(x["quantity"]) for x in end if x["family"]=="cloth"),D(6))

    def test_A11_invalid_cash_recognition_and_unfunded_purchase(self):
        for mutation in ({"collected":"10"},{"accepted":False},{"buyer":"affiliate"},{"external":False},
                         {"quantity":"6","collected":"60"},{"unit":"kg"}):
            with self.subTest(mutation=mutation):
                r=request(month(1,[sale(1,"s","f","2","10",**mutation)]),
                          opening_lots=[lot("f","cloth","5",unit="pair")])
                self.invalid(r)
        r=request(month(1,[event(1,"receipt","new",lot=lot("material","wire","1",p=1),cost="1001",payer="collective")]))
        self.invalid(r)

    def test_A12_long_run_rolls_reconcile_with_census_and_formula(self):
        r=request(*(month(i,replay=False) for i in range(1,13)),replay=False,cohorts=[census(False)])
        r["recurring"]=[dict(id="harvest",start_period=1,end_period=12,event=harvest(collections=12))]
        o=run_materials(r)
        self.assertEqual(len(o["rolls"]),144)
        self.assertEqual(o,run_materials(r))
        total=D(0)
        for check in o["rolls"]:
            faces=check["dice"]; self.assertEqual(len(faces),3);self.assertTrue(all(1<=v<=6 for v in faces))
            dice=sum(faces);target=12
            # For skill 12: 3/4 critical success, 17/18 critical failure; all >12 fail.
            amount=D(10)*D(".1")*(1+D(".2")*(check["yield_die"]-1))
            if dice>target: amount*=D(".5")
            self.assertEqual(D(check["quantity"]),amount);total+=amount
            expected=("critical_success" if dice<=4 else "critical_failure" if dice>=17
                      else "success_by_5_plus" if dice<=7 else "success" if dice<12
                      else "exact_target" if dice==12 else "failure")
            self.assertEqual(check["outcome"],expected)
        self.assertEqual(sum(D(x["quantity"]) for x in o["periods"][-1]["state"]["lots"]),total)
        accepts_no_writes(self,o)

    def test_A13_exact_cent_funding_and_no_named_double_count(self):
        policy=Policy.parse(request()["policy"])
        opening=Cash(D(1000),D(100),D(100),D(0))
        c,f=close_cash(opening,policy,gross=D("100.03"),paid=D(0),hold=D(0),
                       research_spend=D(0),new_commitment=D(0),named_profit=D("100.03"),controller_pass=True)
        self.assertEqual(f["sweep"],D("50.01"))
        self.assertEqual(f["named_within_sweep"],D("10.00"))
        self.assertEqual((c.free,c.restricted,c.research),(D("1050.02"),D(100),D("150.01")))
        self.assertEqual(c.free+c.research+c.restricted,D("1300.03"))

    def test_A14_cli_roundtrip_and_never_overwrite(self):
        root=Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as tmp:
            fixture=root/"fixtures/materials/synthetic-two-month.json"
            result=Path(tmp)/"result.json"
            cmd=[sys.executable,"-m","baen_economy.materials",str(fixture),"--output",str(result)]
            env=dict(os.environ,PYTHONPATH=str(root/"src"))
            first=subprocess.run(cmd,cwd=root,capture_output=True,env=env)
            self.assertEqual(first.returncode,0,first.stderr.decode())
            before=result.read_bytes();out=json.loads(before);accepts_no_writes(self,out)
            self.assertEqual(len(out["periods"]),2)
            second=subprocess.run(cmd,cwd=root,capture_output=True,env=env)
            self.assertNotEqual(second.returncode,0);self.assertEqual(result.read_bytes(),before)


    def test_A15_transfer_restricted_keeps_reserve_and_does_not_create_title(self):
        move=event(1,"transfer","move",lot_id="sealed",quantity="2",unit="g",
                   destination_site="vault-b",new_lot_id="arrived",
                   transport_receipt="receiving-ledger")
        r=request(month(1,[move]),opening_lots=[lot("sealed","restricted","5",release="C4",reserve="5")])
        self.invalid(r)
        move["authorization"]="custody-permit"
        end=run_materials(r)["periods"][0]["state"]["lots"]
        self.assertEqual([(v["quantity"],v["reserved"],v["release"],v["owner"]) for v in end],
                         [("3","3","C4","collective"),("2","2","C4","collective")])
        move["quantity"]="6";self.invalid(r)
        move["quantity"]="2";move["unit"]="kg";self.invalid(r)

    def test_A16_hold_release_requires_assay_and_no_backdated_output(self):
        release=event(2,"cohort_hold","release",replay=False,cohort="colony",held=False,
                      authorization="inspector")
        r=request(month(1,replay=False),month(2,[release],replay=False),replay=False,
                  cohorts=[census(False,held=True)])
        r["recurring"]=[dict(id="harvest",start_period=1,end_period=2,event=harvest())]
        self.invalid(r)
        release["independent_assay"]="separate-assay"
        out=run_materials(r)
        self.assertEqual([v["period"] for v in out["rolls"]],[2,2])
        self.assertEqual(out["periods"][0]["entries"][0]["status"],"held")
        self.assertFalse(out["periods"][1]["state"]["cohorts"]["colony"]["held"])

    def test_A17_legitimate_multi_part_recovery_and_multi_period_provenance(self):
        r=request(month(1,[event(1,"recover","eye",recovery_record="carcass",
              lot=lot("eye","eye","2",unit="each",flow="FR",release="C3",reserve="2",p=1)),
              event(1,"recover","hide",recovery_record="carcass",
              lot=lot("hide","hide","1",unit="each",flow="FR",p=1))]),
              month(2,[sale(2,"tanned-hide","hide","1","20",unit="each")]))
        out=run_materials(r)
        self.assertEqual(out["periods"][1]["state"]["lots"][0]["quantity"],"2")
        self.assertEqual(out["periods"][1]["state"]["lots"][1]["quantity"],"0")
        self.assertEqual(D(out["periods"][1]["financial"]["gross"]),D(20))
        r["periods"][1]["events"][0]["lot_id"]="eye";self.invalid(r)

    def test_A18_fail_closed_for_unsupported_canonical_or_future_operations(self):
        r=request(month(1));r["mode"]="canonical";self.invalid(r)
        r=request(month(1,[event(1,"create_purchase_order","not-a-settlement")]))
        self.invalid(r)
        r=request(month(1,[event(1,"receipt","unknown",lot=lot("u","unknown","1",p=1))]))
        r["periods"][0]["events"][0]["lot"]["source"]["authority"]="unconfirmed";self.invalid(r)
        r=request(month(1));r["eligible_owners"]="collective";self.invalid(r)



    def test_A19_dice_mechanics_exhaustive_216_combinations(self):
        from collections import Counter
        from itertools import product
        for target,critical_success,critical_failure,success_total in (
                (12,4,4,160),(15,10,4,206),(16,20,1,212)):
            counts=Counter(classify_3d6(total=sum(faces),effective_target=target)
                           for faces in product(range(1,7),repeat=3))
            self.assertEqual(counts["critical_success"],critical_success)
            self.assertEqual(counts["critical_failure"],critical_failure)
            self.assertEqual(sum(counts[x] for x in ("critical_success","success_by_5_plus","success","exact_target")),
                             success_total)
            self.assertEqual(sum(counts.values()),216)
        self.assertEqual(classify_3d6(total=17,effective_target=20),"failure")

if __name__=="__main__":unittest.main()
