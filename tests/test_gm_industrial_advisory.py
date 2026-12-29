"""The separately authorized GM forecast cannot feed realized closing registers."""
from copy import deepcopy
import importlib.util
import unittest
from baen_economy.gm_preview import evaluate_gm_industrial_advisory,SCHEMA
from baen_economy.operator_codec import canonical_hash
from test_industrial_schedule import fixture,recipe,line,demand
from test_procurement import current

SOURCES={"fixture":"a"*64,"conditional-fixture":"b"*64}
SEED="1"*64


def gm_fixture():
    r,s=fixture()
    r["seed"]=None
    s["recipes"]=[recipe("spin",[line("fibrous material",2)],[line("thread",1,"FG")],duration=2)]
    s["demands"]=[demand("thread","thread",due=4)]
    account_map={x:x for x in ("operating","restricted","audit_hold","research","commitment","advance")}
    inv=[dict(owner="farm",site="workshop",family=f["family"],unit="g",grade="G2",release="C1",
              item=f["family"],units_per_quantity="1",source=current(0)) for f in r["registry"]]
    p=dict(schema=SCHEMA,materials=r,account_map=account_map,inventory_map=inv,
           source_receipts=SOURCES,approval="manager",period_ends=[dict(period=1,day=30,source=current(0))],
           audit=dict(date="2026-01-01",currency="GP"))
    o=dict(clock=0,accounts=dict(operating=10000,restricted=2000,audit_hold=0,research=1000,commitment=1000,advance=0),
           restricted_accounts=["restricted","audit_hold","commitment","advance"],
           inventory={f["family"]:6 if f["family"]=="fibrous material" else 0 for f in r["registry"]},
           cohorts={},contracts={},authorizations=["manager","industrial-forecast"])
    return p,s,o


def run(p,s,o,approval="industrial-forecast"):
    return evaluate_gm_industrial_advisory(p,s,allowed_sources=SOURCES,seed=SEED,gm_opening=o,forecast_approval=approval)


@unittest.skipUnless(importlib.util.find_spec("scipy"),"optional optimizer not installed")
class GMIndustrialAdvisoryTests(unittest.TestCase):
    def test_advisory_has_actual_opening_but_no_realized_close(self):
        p,s,o=gm_fixture()
        before=deepcopy((p,s,o))
        out=run(p,s,o)
        self.assertEqual(before,(p,s,o))
        self.assertEqual(out["opening_inventory"],o["inventory"])
        self.assertEqual(out["opening_accounts"],o["accounts"])
        self.assertTrue(out["forecast_only"])
        self.assertEqual(out["industrial_forecast"]["targets"][0]["conditional_fulfillment"],"3")
        for key in ("projected_inventory","projected_accounts","economy_end_day","cash_delta_minor","ledger"):
            self.assertNotIn(key,out)
        self.assertFalse(out["campaign_time_advanced"] or out["postable"] or out["canonical"])
        self.assertEqual(out,run(p,s,o))
        self.assertEqual(out["result_hash"],canonical_hash({k:v for k,v in out.items() if k!="result_hash"}))

    def test_approval_source_and_actual_opening_gates(self):
        for problem in ("approval","same_approval","unprepared","inventory","cash","concurrent","other_advisory","seed"):
            p,s,o=gm_fixture(); approval="industrial-forecast"
            if problem=="approval":o["authorizations"].remove(approval)
            if problem=="same_approval":approval="manager"
            if problem=="unprepared":s["recipes"][0]["source"]["source_id"]="not-prepared"
            if problem=="inventory":o["inventory"]["fibrous material"]+=1
            if problem=="cash":o["accounts"]["operating"]+=1
            if problem=="concurrent":p["materials"]["periods"][0]["events"]=[{"not":"empty"}]
            if problem=="other_advisory":p["biology"]={}
            if problem=="seed":p["materials"]["seed"]="caller-seed"
            with self.subTest(problem=problem),self.assertRaises(ValueError):run(p,s,o,approval)
