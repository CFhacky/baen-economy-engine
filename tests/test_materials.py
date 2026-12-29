import copy
import unittest
from decimal import Decimal as D
from baen_economy.materials import SCHEMA, Cash, Policy, close_cash, run_materials

def source(period, replay=False):
    return dict(source_id="synthetic-fixture",source_path=f"period/{period}",period=period,
                authority="observed_operating_state" if replay else "projection",
                layer="historical_observation" if replay else "forward_scenario")

def lot(id="a",q="10",release="C1",reserved="2",flow="RN",grade="G2",owner="farm",period=0,replay=False):
    return dict(id=id,family="fibrous material",site="workshop",owner=owner,flow=flow,
                unit="g",grade=grade,release=release,renewable=flow=="RN",living=False,
                quantity=q,reserved=reserved,source=source(period,replay))

def event(op,id="e",**kwargs):
    return dict(op=op,id=id,source=source(1),**kwargs)

def request(events=(),replay=False):
    return dict(schema=SCHEMA,mode="replay" if replay else "preview",scope="synthetic",
                opening_period=0,seed=None if replay else "test-seed",eligible_owners=["farm","workshop"],
                opening_source=source(0,replay),policy_source=source(0,replay),
                cash=dict(free="100",restricted="20",research="20",committed="10"),
                policy=dict(sweep_rate=".5",sweep_cap="20",named_rate=".1",research_target="30",
                            operating_target="110",long_target="50"),
                opening_lots=[lot(replay=replay)],cohorts=[],
                periods=[dict(period=1,source=source(1,replay),events=list(events),
                  close=dict(hold="0",research_spend="0",new_commitment="0",named_profit="0",controller_pass=True))])

def sale(**kwargs):
    data=dict(lot_id="a",quantity="4",unit="g",buyer="external",contract_id="s1",external=True,
              accepted=True,unit_price="5",collected="20")
    data.update(kwargs)
    return event("sale",**data)

def harvest():
    return event("harvest_rule",cohort="c",target=12,collections=2,per_adult=".1",
                 factor_base="1",factor_step=".1",failure_factor=".5",
                 lot=lot("h","0",reserved="0",period=1))

def cohort():
    return dict(id="c",adults=10,reserve=2,eggs=5,juveniles=3,site="workshop",owner="farm",
                held=False,source=source(0))

def process(id="p"):
    return event("process",id=id,recipe="weave",qualification="trained",site="workshop",
        batches="2",batch_cap="2",labor_per_batch="3",labor_available="6",
        inputs=[dict(id="a",unit="g",per_batch="1")],
        outputs=[dict(per_batch="2",lot=lot(id+"out","0",reserved="0",flow="FG",period=1))])

class MaterialsTests(unittest.TestCase):
    def invalid(self,r):
        with self.assertRaises((ValueError,KeyError)): run_materials(r)

    def test_sale_cash_and_reserved(self):
        r=run_materials(request([sale()]))
        p=r["periods"][0]
        self.assertEqual(D(p["financial"]["sweep"]),D("10"))
        self.assertEqual(D(p["state"]["cash"]["research"]),D("30"))
        self.assertEqual(p["state"]["lots"][0]["quantity"],"6")
        self.assertEqual(p["state"]["lots"][0]["reserved"],"2")
        self.assertFalse(r["ledger"]["postable"])

    def test_held_and_protected(self):
        for rel in ("C3","C4","Q"):
            r=request([sale()]);r["opening_lots"]=[lot(release=rel,reserved="10")]
            self.invalid(r)
        r=request([harvest()]);r["cohorts"]=[dict(cohort(),held=True)];self.invalid(r)

    def test_unfunded_and_oversell(self):
        self.invalid(request([sale(quantity="9",collected="45")]))
        self.invalid(request([event("expense",cost="101",payer="farm")]))
        self.invalid(request([event("expense",cost="5",payer="unaffiliated")]))

    def test_affiliate_not_revenue(self):
        self.invalid(request([sale(buyer="workshop")]))
        r=request([sale()]);r["opening_lots"]=[lot(owner="outside")];self.invalid(r)

    def test_duplicate_settlement(self):
        r=request([sale(),dict(sale(),id="e2")]);self.invalid(r)

    def test_source_and_temporal_gate(self):
        r=request([sale()]);r["periods"][0]["events"][0]["source"]=source(2);self.invalid(r)
        r=request([sale()],replay=True);self.invalid(r)
        r=request();r["periods"][0]["period"]=3;self.invalid(r)

    def test_replay_never_rolls(self):
        r=request(replay=True)
        r["periods"][0]["events"]=[dict(sale(),source=source(1,True))]
        out=run_materials(r);self.assertEqual(out["rolls"],[])
        r["seed"]="bad";self.invalid(r)

    def test_recurring_harvest_stable(self):
        r=request();r["cohorts"]=[cohort()]
        r["recurring"]=[dict(id="rec",start_period=1,end_period=2,event=harvest())]
        p=copy.deepcopy(r["periods"][0]);p["period"]=2;p["source"]=source(2);r["periods"].append(p)
        a=run_materials(r);b=run_materials(r)
        self.assertEqual(a,b);self.assertEqual(len(a["rolls"]),4)
        self.assertEqual(a["periods"][1]["parent_hash"],a["periods"][0]["state_hash"])

    def test_no_finite_repeat(self):
        r=request([event("recover",recovery_record="a",lot=lot("bones","2",flow="FR",reserved="0",period=1))])
        out=run_materials(r);self.assertEqual(len(out["periods"][0]["state"]["lots"]),2)
        r["recurring"]=[dict(id="rec",start_period=1,end_period=2,event=r["periods"][0]["events"][0])]
        self.invalid(r)

    def test_census_conservation(self):
        e=event("cohort_update",cohort="c",laid=3,hatched=2,matured=2,egg_loss=1,
                juvenile_loss=1,loss=1,reserve=2)
        r=request([e]);r["cohorts"]=[dict(cohort(),maturity_schedule=[dict(period=1,count=3,source=source(0))])];p=run_materials(r)["periods"][0]["state"]["cohorts"]["c"]
        self.assertEqual((p["adults"],p["eggs"],p["juveniles"]),(11,5,2))
        e["matured"]=4;self.invalid(r)

    def test_process_and_shared_capacity(self):
        o=run_materials(request([process()]))
        p=o["periods"][0]["state"]["lots"];self.assertEqual(p[1]["parents"],["a"])
        self.assertEqual(p[0]["quantity"],"8");self.assertEqual(p[1]["quantity"],"4")
        self.invalid(request([process(),process("p2")]))
        e=process("p2");e["recipe"]="other";self.invalid(request([process(),e]))

    def test_protected_release_needs_assay(self):
        r=request([process()]);r["opening_lots"]=[lot(release="C3",reserved="10")]
        r["periods"][0]["events"][0]["authorization"]="permit"
        self.invalid(r)
        r["periods"][0]["events"][0].update(release_authorization="release",independent_assay="assay")
        self.assertEqual(run_materials(r)["periods"][0]["state"]["lots"][1]["quantity"],"4")

    def test_research_commit_and_controller(self):
        p=Policy.parse(request()["policy"]); c=Cash(D("100"),D("20"),D("20"),D("10"))
        end,fin=close_cash(c,p,gross=D("20"),paid=D("0"),hold=D("2"),research_spend=D("5"),
                           new_commitment=D("0"),named_profit=D("8"),controller_pass=False)
        self.assertEqual(end.audit_hold,D("9"));self.assertEqual(fin["sweep"],D("0"))
        self.assertEqual(end.research,D("15"))
        with self.assertRaises(ValueError):
            close_cash(c,p,gross=D("0"),paid=D("0"),hold=D("0"),research_spend=D("11"),
                       new_commitment=D("0"),named_profit=D("0"),controller_pass=True)

if __name__=="__main__": unittest.main()
