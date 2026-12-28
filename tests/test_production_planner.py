import copy
import importlib.util
import unittest
from decimal import Decimal as D
from types import SimpleNamespace
from unittest.mock import patch

from baen_economy.materials import MaterialsError
from baen_economy.production_planner import plan_production, SCIPY_VERSION
from test_materials import request, lot, process, source


def order(id, family, qty="10", **kwargs):
    return dict(id=id,buyer="external",owner="farm",site="workshop",family=family,unit="g",grade="G2",release="C1",
                confirmed=True,net_unfilled=qty,source=dict(source(0),authority="observed_operating_state",layer="current_actual"),**kwargs)


def candidate(id, family, raw, labour, priority, *, recipe=None, cap="10", labor_cap="8", cost="2", demand=None):
    e=process(id)
    e.pop("batches");e.update(recipe=recipe or id,batch_cap=cap,labor_per_batch=labour,labor_available=labor_cap,payer="farm")
    e["inputs"][0]["per_batch"]=raw
    e["outputs"][0]["per_batch"]="1"
    e["outputs"][0]["lot"]["family"]=family
    return dict(event=e,demand_id=demand or id,cost_per_batch=cost,priority_per_batch=priority)


def scenario():
    r=request();r["opening_lots"]=[lot(q="12",reserved="2")]
    c=[candidate("a","cloth-a","2","1","3"),candidate("b","cloth-b","1","2","4",cost="3")]
    d=[order("a","cloth-a"),order("b","cloth-b")]
    return r,c,d


def stock(result, lid):
    return next(row for row in result["materials_result"]["periods"][0]["state"]["lots"] if row["id"]==lid)


class PlannerGateTests(unittest.TestCase):
    def test_reject_projection_and_missing_confirmed_demand_before_solver(self):
        r,c,d=scenario();d[0]["source"]=source(0)
        with self.assertRaisesRegex(MaterialsError,"current confirmed"): plan_production(r,c,d)
        r,c,d=scenario();d[0]["confirmed"]=False
        with self.assertRaisesRegex(MaterialsError,"confirmed demand"): plan_production(r,c,d)

    def test_refuse_protected_even_authorized(self):
        r,c,d=scenario();r["opening_lots"][0].update(release="C3",reserved="12")
        c[0]["event"]["authorization"]="permit"
        with self.assertRaisesRegex(MaterialsError,"protected"): plan_production(r,c,d)

    def test_refuse_wrong_order_quality(self):
        r,c,d=scenario();d[0]["grade"]="G3"
        with self.assertRaisesRegex(MaterialsError,"product mismatches"): plan_production(r,c,d)

    def test_refuse_missing_upstream_no_fallback(self):
        r,c,d=scenario()
        real_import=__import__
        def fake_import(name,*args,**kwargs):
            if name=="scipy": raise ImportError("not installed")
            return real_import(name,*args,**kwargs)
        with patch("builtins.__import__", side_effect=fake_import):
            with self.assertRaisesRegex(MaterialsError,"requires optional dependency"): plan_production(r,c,d)

    def test_empty_period_only(self):
        r,c,d=scenario();r["periods"][0]["events"]=[process()]
        with self.assertRaisesRegex(MaterialsError,"exactly one empty"): plan_production(r,c,d)

    def test_shared_recipe_and_site_capacity_conflicts(self):
        r,c,d=scenario();c[0]["event"]["recipe"]="same";c[1]["event"].update(recipe="same",batch_cap="9")
        with self.assertRaisesRegex(MaterialsError,"inconsistent shared capacity"): plan_production(r,c,d)


@unittest.skipUnless(importlib.util.find_spec("scipy") is not None,"optional optimizer not installed")
class UpstreamProductionPlannerTests(unittest.TestCase):
    def test_shared_stock_labour_and_decimal_independent_oracle(self):
        r,c,d=scenario();saved=copy.deepcopy((r,c,d));out=plan_production(r,c,d)
        self.assertEqual((r,c,d),saved)
        # independent exhaustive oracle for synthetic small exact integer case
        feasible = [(3*a+4*b,a,b) for a in range(11) for b in range(11) if 2*a+b<=10 and a+2*b<=8]
        obj,a,b=max(feasible)
        self.assertEqual(out["planned_batches"],{"a":a,"b":b})
        self.assertEqual(D(out["objective"]),D(obj));self.assertEqual((a,b),(4,2))
        self.assertEqual((stock(out,"a")["quantity"],stock(out,"a")["reserved"]),("2","2"))
        self.assertEqual(stock(out,"aout")["quantity"],"4")
        self.assertEqual(stock(out,"bout")["quantity"],"2")
        self.assertEqual(D(out["materials_result"]["periods"][0]["state"]["cash"]["free"]),D("86"))
        self.assertFalse(out["materials_result"]["ledger"]["postable"])
        self.assertEqual(out["solver"]["version"],SCIPY_VERSION)
        self.assertEqual(out,plan_production(r,c,d))

    def test_confirmed_demand_cap_and_per_order_shared(self):
        r,c,d=scenario();c[1]["event"]["outputs"][0]["lot"]["family"]="cloth-a";c[1]["demand_id"]="a"
        d=[order("a","cloth-a",qty="3")];out=plan_production(r,c,d)
        self.assertEqual(sum(out["planned_batches"].values()),3)
        self.assertEqual(out["planned_batches"],{"a":0,"b":3})

    def test_cash_and_recipe_caps(self):
        r,c,d=scenario();r["cash"]["free"]="12";r["periods"][0]["close"]["hold"]="4"
        c[0]["event"].update(recipe="same",batch_cap="2");c[1]["event"].update(recipe="same",batch_cap="2")
        out=plan_production(r,c,d);self.assertEqual(out["planned_batches"],{"a":0,"b":2})
        r["cash"]["free"]="7";out=plan_production(r,c,d)
        self.assertEqual(out["planned_batches"],{"a":0,"b":1})

    def test_subgram_exact_fraction(self):
        r,c,d=scenario();r["opening_lots"]=[lot(q="0.000012",reserved="0.000002")]
        c[0]["event"]["inputs"][0]["per_batch"]="0.000002"
        c[1]["event"]["inputs"][0]["per_batch"]="0.000001"
        out=plan_production(r,c,d)
        self.assertEqual(out["planned_batches"],{"a":4,"b":2})
        self.assertEqual(D(stock(out,"a")["quantity"]),D("0.000002"))

    def test_zero_net_unfilled_never_produces(self):
        r,c,d=scenario();d[0]["net_unfilled"]=d[1]["net_unfilled"]="0"
        out=plan_production(r,c,d);self.assertEqual(out["events"],[])
        self.assertEqual(out["planned_batches"],{"a":0,"b":0})
        self.assertEqual(stock(out,"a")["quantity"],"12")

    def test_independent_exact_audit_rejects_solver_overbooking(self):
        import numpy as np
        import scipy
        from scipy.optimize import Bounds, LinearConstraint
        r,c,d=scenario()
        fake=lambda **kwargs: SimpleNamespace(success=True,status=0,x=np.array([4.,4.]))
        with patch("baen_economy.production_planner._solver", return_value=(scipy,fake,Bounds,LinearConstraint,np)):
            with self.assertRaisesRegex(MaterialsError,"exact shared constraint"): plan_production(r,c,d)

    def test_duplicate_input_coefficients_summed(self):
        r,c,d=scenario();c[0]["event"]["inputs"].append(copy.deepcopy(c[0]["event"]["inputs"][0]))
        # 4g per A; 1g per B. Labor and stock jointly constrain result.
        out=plan_production(r,c,d)
        obj,a,b=max((3*a+4*b,a,b) for a in range(11) for b in range(11) if 4*a+b<=10 and a+2*b<=8)
        self.assertEqual(D(out["objective"]),D(obj))
        self.assertEqual(out["planned_batches"],{"a":a,"b":b})

if __name__ == "__main__": unittest.main()
