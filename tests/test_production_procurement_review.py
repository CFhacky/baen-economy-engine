import copy
import importlib.util
import unittest
import random
from fractions import Fraction as F
from itertools import product
from math import gcd
from functools import reduce
from decimal import Decimal as D
from baen_economy.production_planner import plan_production
from baen_economy.procurement import plan_procurement
from baen_economy.economy_optimizer import plan_joint_period
from baen_economy.materials import MaterialsError
from test_economy_optimizer import scenario
from test_procurement import opening, demand, quote, controls, current, signed

@unittest.skipUnless(importlib.util.find_spec("scipy"), "optional optimizer not available")
class ReviewRegressions(unittest.TestCase):
    def test_e7_order_five_batch_six(self):
        r, cs, ds = scenario()
        cs[0]["event"]["outputs"][0]["per_batch"] = "6"
        p = plan_production(r, cs, ds)
        self.assertEqual(p["planned_batches"], {"cloth-order":1})
        q = plan_joint_period(r, cs, ds, [], [], controls=controls(), procurement_weights={})
        self.assertEqual(q["planned_batches"], {"cloth-order":1})
        for x in (p,q):
            row=x["production_fulfillment"][0]
            self.assertEqual((row["produced"],row["credited"],row["surplus"]),("6","5","1"))
            self.assertEqual(F(int(x["objective_exact"]["numerator"]),int(x["objective_exact"]["denominator"])),F(25,6))
            close=x["materials_result"]["periods"][0]
            self.assertEqual(close["financial"]["gross"],"0")
            self.assertEqual(next(l["quantity"] for l in close["state"]["lots"] if l["family"]=="cloth"),"6")
            self.assertFalse(x["materials_result"]["ledger"]["postable"])

    def test_explicit_stock_cap_and_zero_demand(self):
        r, cs, ds=scenario();cs[0]["event"]["outputs"][0]["per_batch"]="6"
        ds[0]["surplus_cap"]="0"
        self.assertEqual(plan_production(r,cs,ds)["planned_batches"],{"cloth-order":0})
        ds[0]["surplus_cap"]="1"
        self.assertEqual(plan_production(r,cs,ds)["planned_batches"],{"cloth-order":1})
        ds[0]["net_unfilled"]="0";ds[0]["surplus_cap"]="9"
        cs[0]["cost_per_batch"]="0"
        self.assertEqual(plan_production(r,cs,ds)["planned_batches"],{"cloth-order":0})

    def test_make_or_buy_credits_only_uncovered_quantity(self):
        r,cs,ds=scenario();cs[0]["event"]["outputs"][0]["per_batch"]="6"
        p=demand("buy",family="cloth",quantity="5")
        old=dict(p,id="existing",demand_id="buy",status="signed",supplier="vendor-old",
                 remaining_quantity="2",unit_price="1",agreement="signed-before",
                 source=current(0),due_period=4,payment_terms="on_acceptance")
        out=plan_joint_period(r,cs,ds,[p],[],controls=controls(),procurement_weights={"buy":"4"},
                              existing_orders=[old],make_or_buy={"buy":"cloth-order"})
        row=out["production_fulfillment"][0]
        self.assertEqual((row["produced"],row["credited"],row["surplus"]),("6","3","3"))
        self.assertEqual(out["make_or_buy_fulfillment"][0]["manufacturing"],"3")
        self.assertEqual(out["make_or_buy_fulfillment"][0]["on_time_shortage"],"2")
        self.assertEqual(out["procurement"]["funding"]["existing_commitments"],"2")
        self.assertEqual(out["procurement"]["placed_orders"],0)
        self.assertFalse(out["procurement"]["proposed_orders"])

    def test_seeded_exact_brute_force_surplus_oracle(self):
        # Enumerate full integer batches AND partial credited quantities
        # independently. Gross units left in inventory earn no utility.
        rng=random.Random(504007)
        for i in range(80):
            r,cs,ds=scenario()
            base=cs[0]; other=copy.deepcopy(base)
            other["event"].update(id="other",recipe="other")
            other["event"]["outputs"][0]["lot"]["id"]="other-output"
            cs.append(other)
            sizes=[rng.randint(2,5) for t in cs]
            weights=[rng.randint(1,8) for t in cs]
            costs=[rng.randint(0,3) for t in cs]
            cap=rng.randint(1,4)
            quantity=rng.randint(1,11)
            stock_qty=rng.randint(1,8)
            r["opening_lots"][0].update(quantity=str(stock_qty),reserved="0")
            for t,y,w,c in zip(cs,sizes,weights,costs):
                t["event"]["outputs"][0]["per_batch"]=str(y)
                t["event"]["inputs"][0]["per_batch"]="1"
                t["event"].update(batch_cap=str(cap),labor_available="8",labor_per_batch="1")
                t["priority_per_batch"]=str(w);t["cost_per_batch"]=str(c)
            ds[0]["net_unfilled"]=str(quantity)
            scale=reduce(gcd,[quantity,*sizes]);surplus_cap=max(sizes)-scale
            candidates=[]
            for counts in product(range(cap+1),repeat=2):
                if sum(counts)>min(stock_qty,8):continue
                made=[n*y for n,y in zip(counts,sizes)]
                spend=sum(n*c for n,c in zip(counts,costs))
                for fills in product(*(range(0,min(m,quantity)+1,scale) for m in made)):
                    if sum(fills)>quantity or sum(made)-sum(fills)>surplus_cap:continue
                    util=sum((F(f*w,y) for f,w,y in zip(fills,weights,sizes)),F())
                    candidates.append((util,-spend,-sum(counts)))
            optimum=max(candidates)
            with self.subTest(case=i,sizes=sizes,qty=quantity,cap=surplus_cap):
                plans=[plan_production(r,cs,ds), plan_joint_period(
                    r,cs,ds,[],[],controls=controls(operating_floor="0"),procurement_weights={})]
                for j,x in enumerate(plans):
                    score=x.get("objective_exact")
                    utility=F(score["numerator"]+"/"+score["denominator"]) if score else F(D(x["objective"]))
                    spend=sum(D(e["cost"]) for e in x["events"])
                    self.assertEqual(utility,optimum[0])
                    if surplus_cap or j:
                        self.assertEqual(-spend,optimum[1])
                    if surplus_cap:
                        self.assertEqual(-sum(x["planned_batches"].values()),optimum[2])
                        row=x["production_fulfillment"][0]
                        self.assertLessEqual(D(row["surplus"]),D(surplus_cap))
                        self.assertLessEqual(D(row["credited"]),D(quantity))


    def test_e13_exact_allocation_fills_seven(self):
        r = opening()
        r["opening_lots"][0]["reserved"] = r["opening_lots"][0]["quantity"]
        ds = [demand("a", quantity="5",maximum_unit_price="2"),
              demand("b", quantity="2",maximum_unit_price="1",priority=2)]
        qs = [quote("cheap", available_quantity="5",minimum_quantity="1",unit_price="1",
                    floor_unit_price="1",concession_prices={}),
              quote("alternative",available_quantity="5",minimum_quantity="1",unit_price="2",
                    concession_prices={})]
        ctl = controls()
        greedy = plan_procurement(r, ds, qs, controls=ctl)
        self.assertEqual(sum(D(row["uncovered"]) for row in greedy["demands"]), 2)
        ctl.update(allocation_strategy="exact_integer_optimizer",procurement_weights={"a":"2","b":"1"})
        optimum = plan_procurement(r, ds, qs, controls=ctl)
        self.assertEqual(sum(D(row["uncovered"]) for row in optimum["demands"]), 0)
        self.assertEqual(optimum["placed_orders"],0)
        self.assertFalse(optimum["ledger_postable"])
        self.assertEqual(optimum["allocation_strategy"],"exact_integer_optimizer")
        self.assertEqual(signed(optimum)["status"],"signed")
        bad=dict(ctl,procurement_weights={"a":"2"})
        with self.assertRaisesRegex(MaterialsError,"utility weight"):
            plan_procurement(r,ds,qs,controls=bad)
        bad=dict(ctl,allocation_strategy="unknown")
        with self.assertRaisesRegex(MaterialsError,"strategy"):
            plan_procurement(r,ds,qs,controls=bad)

if __name__ == "__main__": unittest.main()
