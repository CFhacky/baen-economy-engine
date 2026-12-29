"""Exact synthetic multi-period manufacturing tests (no campaign records)."""
from copy import deepcopy
from decimal import Decimal as D
from itertools import product as choices
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
from unittest.mock import patch
import unittest

from baen_economy.industrial_schedule import SCHEMA, plan_industrial_schedule
from baen_economy.materials import MaterialsError
from baen_economy.operator_codec import canonical_hash
from baen_economy import production_planner
from test_procurement import opening, current


def scenario_source():
    return {"source_id": "conditional-fixture", "source_path": "synthetic/planning",
            "period": 0, "authority": "projection", "layer": "forward_scenario"}


def prod(family="fibrous material", flow="IN", **extra):
    return dict(owner="farm", site="workshop", family=family, grade="G2",
                release="C1", unit="g", flow=flow, **extra)


def line(family, amount, flow="IN"):
    return dict(product=prod(family, flow), per_batch=str(amount))


def recipe(ident, inputs, outputs, *, duration=1, starts=(1,), cap=3,
           cost="1", labor="1"):
    return dict(id=ident, owner="farm", site="workshop", source=current(0),
                qualification="qualified", duration=duration, cost_per_batch=cost,
                inputs=inputs, outputs=outputs,
                phases=[dict(offset=i, resources=[dict(site="workshop",resource="staff",unit="hours",
                                                         per_batch=labor)]) for i in range(duration)],
                starts=[dict(period=t,max_batches=cap) for t in starts])


def demand(ident, family, quantity="3", *, earliest=1, due=4, minimum="0",
           flow="FG", utility="10", increment="1"):
    return dict(id=ident, kind="forecast_target", source=scenario_source(),
                product=prod(family,flow), quantity=quantity, increment=increment,
                earliest_period=earliest, need_by=due, minimum_fulfillment=minimum,
                utility_per_unit=utility, net_of_existing_allocations=True)


def offer(ident="fiber-offer", family="fibrous material", *, windows=((1,2,6),),
          quantity="6", price="2", minimum="1", increment="1", flow="IN",
          supplier="vendor"):
    return dict(id=ident, supplier=supplier, supply_id=ident, source=current(0),
                product=prod(family,flow), unit_price=price, available_quantity=quantity,
                minimum_quantity=minimum, increment=increment, net_of_existing_orders=True,
                supplier_eligibility_basis="assumed-qualified-vendor",
                windows=[dict(period=t,arrival_period=a,max_quantity=str(q),
                              delivery_assumption=scenario_source()) for t,a,q in windows])


def period(t, capacity="3", hold="0", floor="10"):
    return dict(period=t,source=scenario_source(),operating_hold=hold,operating_floor=floor,
                resources=[dict(site="workshop",resource="staff",unit="hours",capacity=capacity)])


def fixture(n=4):
    r = opening()
    # Source-authorized fibrous material; six unreserved and four reserved.
    r["opening_lots"][0].update(flow="IN",renewable=False)
    for family in ("thread","cloth","shuttle"):
        r["registry"].append(dict(r["registry"][0],family=family,flows=["FG","IN"]))
    r["periods"][0]["close"]["protected_operating"]="10"
    s = dict(schema=SCHEMA,source=scenario_source(),periods=[period(t) for t in range(1,n+1)],
             recipes=[],offers=[],demands=[],opening_wip=[],opening_orders=[],other_opening_claims=[],
             purchase_controls=dict(source=scenario_source(),budget="70",max_order_value="60",
                                    supplier_caps=[dict(supplier="vendor",max_commitment="60")]))
    return r,s


def starts(out, ident=None):
    return [(p["period"], x["recipe_id"], x["batches"]) for p in out["periods"]
            for x in p["production_starts"] if ident is None or x["recipe_id"]==ident]


def purchases(out):
    return [(p["period"], x["offer_id"], D(x["proposed_quantity"])) for p in out["periods"]
            for x in p["purchase_proposals"]]


def stock(out, period_index, family):
    return sum((D(row["quantity"]) for row in out["periods"][period_index]["closing_available_stock"]
                if row["product"]["family"] == family),D(0))


@unittest.skipUnless(importlib.util.find_spec("scipy"),"optional optimizer not installed")
class IndustrialScheduleTests(unittest.TestCase):
    def test_chain_and_work_in_progress_timing(self):
        r,s=fixture()
        s["recipes"]=[
            recipe("spin",[line("fibrous material",2)],[line("thread",1,"FG")],duration=2,starts=(1,)),
            recipe("weave",[line("thread",1,"FG")],[line("cloth",1,"FG")],starts=(2,3)),
        ]
        s["demands"]=[demand("cloth-target","cloth",due=4)]
        before=deepcopy((r,s))
        out=plan_industrial_schedule(r,s)
        self.assertEqual(before,(r,s))
        self.assertEqual(out,plan_industrial_schedule(r,s))
        self.assertEqual(starts(out),[(1,"spin",3),(3,"weave",3)])
        self.assertEqual(len(out["periods"][0]["closing_wip"]),1)
        self.assertEqual(len(out["periods"][1]["closing_wip"]),1)
        self.assertEqual(stock(out,1,"thread"),D(0))
        self.assertEqual(out["periods"][2]["conditional_completions"][0]["recipe_id"],"spin")
        self.assertEqual(out["periods"][3]["conditional_completions"][0]["recipe_id"],"weave")
        self.assertEqual(D(out["targets"][0]["conditional_fulfillment"]),3)
        self.assertEqual(out["total_projected_cost_and_commitments"],"6")
        self.assertFalse(out["postable"]);self.assertFalse(out["canonical"])
        self.assertEqual(out["actual_receipts"],0);self.assertEqual(out["recognized_revenue"],"0")
        self.assertEqual(out["opening_available_lots"][0]["reserved"],"4")
        self.assertEqual(out["result_hash"],canonical_hash({k:v for k,v in out.items() if k!="result_hash"}))
        self.assertNotIn("events",out)

    def test_early_shortage_and_mandatory_infeasibility(self):
        r,s=fixture()
        s["recipes"]=[recipe("spin",[line("fibrous material",1)],[line("thread",1,"FG")],
                             duration=2,starts=(1,))]
        s["demands"]=[demand("early","thread",due=2)]
        out=plan_industrial_schedule(r,s)
        self.assertFalse(starts(out))
        self.assertEqual(out["decision_queue"][0]["quantity"],"3")
        s["demands"][0]["minimum_fulfillment"]="1"
        with self.assertRaisesRegex(MaterialsError,"infeasible"):
            plan_industrial_schedule(r,s)

    def test_delayed_supplier_cannot_feed_early_start(self):
        r,s=fixture()
        r["opening_lots"][0]["reserved"]="10"
        s["recipes"]=[recipe("spin",[line("fibrous material",1)],[line("thread",1,"FG")],
                             starts=(1,2,3))]
        s["offers"]=[offer(windows=((1,3,6),),minimum="2")]
        s["demands"]=[demand("thread","thread",due=4)]
        out=plan_industrial_schedule(r,s)
        self.assertEqual(starts(out),[(3,"spin",3)])
        self.assertEqual(purchases(out),[(1,"fiber-offer",D(3))])
        self.assertFalse(out["periods"][0]["conditional_arrivals"])
        self.assertFalse(out["periods"][1]["conditional_arrivals"])
        self.assertEqual(out["periods"][2]["conditional_arrivals"][0]["conditional_quantity"],"3")
        self.assertEqual(out["total_projected_cost_and_commitments"],"9")

    def test_existing_wip_and_signed_order_claims(self):
        r,s=fixture()
        r["opening_lots"][0]["reserved"]="10"
        r["cash"].update(free="30",research="1000",committed="20")
        s["periods"][0]["resources"][0]["capacity"]="2"
        s["recipes"]=[recipe("spin",[line("fibrous material",1)],[line("thread",1,"FG")],
                             duration=2,starts=(1,2),cost="3")]
        s["opening_wip"]=[dict(id="in-process",recipe_id="spin",batches=2,started_period=0,
                                  source=current(0),inputs_already_issued=True,remaining_cost_per_batch="2",
                                  completion_assumption=scenario_source())]
        s["opening_orders"]=[dict(id="signed",agreement="contract-a",status="signed",supplier="vendor",
                                  source=current(0),product=prod(),remaining_quantity="2",general_stock=True,
                                  unit_price="2",expected_arrival_period=1,delivery_assumption=scenario_source())]
        s["other_opening_claims"]=[dict(id="lease",source=current(0),value="2")]
        s["demands"]=[demand("thread","thread",quantity="4",due=4)]
        out=plan_industrial_schedule(r,s)
        # Two existing items occupy the first phase. Only two additional
        # batches can start in month 2, after the existing items finish.
        self.assertEqual(starts(out),[(2,"spin",2)])
        self.assertEqual(D(out["targets"][0]["conditional_fulfillment"]),4)
        self.assertEqual(sum(D(x["protected_value"]) for x in out["opening_protected_claims"]),10)
        self.assertEqual(out["periods"][0]["resource_capacity"][0]["used"],"2")
        self.assertEqual(out["periods"][1]["conditional_completions"][0]["origin"],"opening")
        self.assertEqual(out["periods"][0]["conditional_arrivals"][0]["origin"],"opening_signed")
        self.assertEqual(out["periods"][0]["conditional_arrivals"][0]["opening_snapshot_period"],0)
        self.assertNotIn("order_period",out["periods"][0]["conditional_arrivals"][0])
        self.assertEqual(out["periods"][-1]["funding"]["remaining_forecast_headroom_after_floor"],"4")
        # An unknown delivery provides no forecast receipt, but the commitment
        # remains protected in every period.
        s["opening_orders"][0]["expected_arrival_period"]=None
        del s["opening_orders"][0]["delivery_assumption"]
        no_arrival=plan_industrial_schedule(r,s)
        self.assertEqual(starts(no_arrival),[])
        self.assertEqual(no_arrival["targets"][0]["conditional_fulfillment"],"2")
        self.assertEqual(no_arrival["periods"][-1]["funding"]["opening_claims_protected"],"10")

    def test_protected_cash_and_minimum_quote(self):
        r,s=fixture(3)
        r["opening_lots"][0]["reserved"]="10"
        r["cash"].update(free="17",research="1000",restricted="500")
        s["periods"][2]["operating_hold"]="2"
        s["offers"]=[offer(quantity="6",minimum="3",windows=((1,2,6),))]
        s["demands"]=[demand("stock","fibrous material",quantity="6",due=3,flow="IN")]
        out=plan_industrial_schedule(r,s)
        # Free 17 - protected 10 - hold 2 = 5; minimum purchase costs 6.
        self.assertEqual(purchases(out),[])
        self.assertEqual(out["targets"][0]["on_time_shortage"],"6")
        r["cash"]["free"]="18"
        out=plan_industrial_schedule(r,s)
        self.assertEqual(purchases(out),[(1,"fiber-offer",D(3))])
        self.assertEqual(out["periods"][-1]["funding"]["remaining_forecast_headroom_after_floor"],"0")

    def test_no_spurious_last_period_or_zero_utility_activity(self):
        r,s=fixture(3)
        s["recipes"]=[recipe("free",[line("fibrous material",1)],[line("thread",1,"FG")],
                             starts=(1,3),cost="0")]
        s["offers"]=[offer(price="0",windows=((1,2,6),(3,4,6)))]
        # No demand means no pointless free production/purchase.
        out=plan_industrial_schedule(r,s)
        self.assertFalse(starts(out));self.assertFalse(purchases(out))
        self.assertEqual(out["total_projected_cost_and_commitments"],"0")

    def test_small_exhaustive_make_or_buy_oracle(self):
        # Independent enumeration of production from initial raw + one
        # supplier arrival, direct finished purchase, shared labor and cash.
        for (free, labor, target, raw, price, min_order) in choices(
                (14,18),(1,2),(2,3),(1,2),(1,3),(1,2)):
            r,s=fixture(3)
            r["cash"]["free"]=str(free); r["opening_lots"][0].update(quantity=str(raw),reserved="0")
            s["periods"][0]["resources"][0]["capacity"]=str(labor)
            s["periods"][1]["resources"][0]["capacity"]=str(labor)
            s["recipes"]=[recipe("make",[line("fibrous material",1)],[line("thread",1,"FG")],
                                 starts=(1,2),cap=2,cost="2")]
            s["offers"]=[offer("raw",quantity="2",windows=((1,2,2),),price="1",minimum="1"),
                         offer("finished","thread",quantity="3",windows=((1,2,3),),
                               price=str(price),minimum=str(min_order),flow="FG")]
            s["demands"]=[demand("finished","thread",quantity=str(target),due=3)]
            out=plan_industrial_schedule(r,s)
            oracle=max((min(target, x+y+b)*10, -(2*(x+y)+a+price*b))
                       for x,y,a,b in choices(range(labor+1),range(labor+1),range(3),
                                              [0]+list(range(min_order,4)))
                       if x <= raw and x+y <= raw+a and 2*(x+y)+a+price*b <= free-10)
            self.assertEqual((D(out["conditional_utility"]),-D(out["total_projected_cost_and_commitments"])),
                             oracle,(free,labor,target,raw,price,min_order))

    def test_exact_decimal_increments_and_priority(self):
        r,s=fixture(2)
        r["opening_lots"][0].update(quantity="1.5",reserved=".25")
        s["demands"]=[demand("a","fibrous material",quantity="1",due=2,flow="IN",increment=".25",utility="2"),
                      demand("b","fibrous material",quantity="1",due=2,flow="IN",increment=".25",utility="3")]
        out=plan_industrial_schedule(r,s)
        self.assertEqual(D(out["targets"][0]["conditional_fulfillment"]),D(".25"))
        self.assertEqual(D(out["targets"][1]["conditional_fulfillment"]),1)
        self.assertEqual(D(out["conditional_utility"]),D("3.5"))

    def test_duplicate_supply_and_missing_capacity_fail_closed(self):
        r,s=fixture()
        s["offers"]=[offer(),dict(offer(),id="alias")]
        with self.assertRaisesRegex(MaterialsError,"duplicate offer supply"):
            plan_industrial_schedule(r,s)
        s["offers"]=[]
        s["recipes"]=[recipe("spin",[line("fibrous material",1)],[line("thread",1,"FG")],
                             duration=2,starts=(1,))]
        s["periods"][1]["resources"]=[]
        with self.assertRaisesRegex(MaterialsError,"missing declared"):
            plan_industrial_schedule(r,s)

    def test_input_authority_and_validation(self):
        for mutation in (
            lambda r,s:r["opening_lots"][0].update(source=scenario_source()),
            lambda r,s:s.update(source=current(0)),
            lambda r,s:s["periods"][0].update(operating_floor="0"),
            lambda r,s:s["periods"][0].update(operating_hold=1.5),
            lambda r,s:s.update(unrecognized_funding="1000"),
            lambda r,s:s["demands"][0].update(kind="confirmed_net"),
            lambda r,s:s["demands"][0]["product"].update(release="C3"),
            lambda r,s:s["demands"][0]["product"].update(release="C2"),
            lambda r,s:s["offers"][0]["windows"][0].update(arrival_period=1),
            lambda r,s:s["offers"][0]["windows"][0].update(delivery_assumption=current(0)),
            lambda r,s:s["offers"][0].update(increment="0"),
            lambda r,s:s["offers"][0].update(net_of_existing_orders=False),
        ):
            r,s=fixture()
            s["offers"]=[offer()]
            s["demands"]=[demand("fiber","fibrous material",flow="IN")]
            mutation(r,s)
            with self.assertRaises(MaterialsError):
                plan_industrial_schedule(r,s)

    def test_duplicate_claim_and_overcommitted_opening(self):
        r,s=fixture()
        s["other_opening_claims"]=[dict(id="same",source=current(0),value="1")]*2
        with self.assertRaisesRegex(MaterialsError,"duplicate"):
            plan_industrial_schedule(r,s)
        s["other_opening_claims"]=[dict(id="bad",source=current(0),value="100")]
        with self.assertRaisesRegex(MaterialsError,"funding gap"):
            plan_industrial_schedule(r,s)

    def test_shared_occupancy_and_vendor_capacity_across_windows(self):
        r,s=fixture(4)
        r["opening_lots"][0].update(quantity="20",reserved="0")
        s["recipes"]=[
            recipe("slow",[line("fibrous material",1)],[line("thread",1,"FG")],
                   duration=2,starts=(1,2),cap=3,cost="1"),
            recipe("fast",[line("fibrous material",1)],[line("cloth",1,"FG")],
                   starts=(2,),cap=3,cost="1"),
        ]
        s["demands"]=[demand("high","cloth",quantity="2",due=3,utility="20"),
                      demand("slow","thread",quantity="3",due=4,utility="10")]
        out=plan_industrial_schedule(r,s)
        self.assertEqual(starts(out,"fast"),[(2,"fast",2)])
        self.assertEqual(sum(n for _,_,n in starts(out,"slow")),1)
        self.assertEqual(out["periods"][1]["resource_capacity"][0]["used"],"3")
        s["recipes"]=[]
        s["offers"]=[offer("a","cloth",flow="FG",windows=((1,2,2),(2,3,2)),
                            quantity="2",price="2"),
                     offer("b","thread",flow="FG",windows=((1,2,3),(2,3,3)),
                           quantity="3",price="2")]
        s["purchase_controls"]["supplier_caps"][0]["max_commitment"]="6"
        out=plan_industrial_schedule(r,s)
        self.assertEqual(sum(q for _,_,q in purchases(out)),3)
        self.assertEqual(sum(q for _,qid,q in purchases(out) if qid=="a"),2)
        self.assertEqual(out["total_projected_cost_and_commitments"],"6")

    def test_incompatible_stock_product_and_reserved_stock(self):
        r,s=fixture(2)
        r["registry"][0]["grades"].append("G3")
        r["registry"][0]["releases"].append("C3")
        r["opening_lots"].append(dict(r["opening_lots"][0],id="protected",quantity="100",
                                      reserved="100",release="C3"))
        r["opening_lots"].append(dict(r["opening_lots"][0],id="other-grade",quantity="100",
                                      reserved="0",grade="G3"))
        s["demands"]=[demand("fiber","fibrous material",quantity="10",flow="IN",due=2)]
        out=plan_industrial_schedule(r,s)
        self.assertEqual(out["targets"][0]["conditional_fulfillment"],"6")
        self.assertEqual(out["targets"][0]["on_time_shortage"],"4")
        s["recipes"]=[recipe("bad",[line("fibrous material",1)],[line("thread",1,"IN")],starts=(1,))]
        with self.assertRaisesRegex(MaterialsError,"recipe output"):
            plan_industrial_schedule(r,s)

    def test_cli_nonposting_result_and_blocked_input(self):
        r,s=fixture(2)
        s["demands"]=[demand("fiber","fibrous material",flow="IN",due=2)]
        expected=plan_industrial_schedule(r,s)
        with tempfile.TemporaryDirectory() as path:
            a=Path(path)/"opening.json"; b=Path(path)/"scenario.json"
            a.write_text(json.dumps(r)); b.write_text(json.dumps(s))
            command=[sys.executable,"-m","baen_economy.industrial_schedule",str(a),str(b)]
            result=subprocess.run(command,capture_output=True,text=True)
            self.assertEqual(result.returncode,0,result.stderr)
            self.assertEqual(json.loads(result.stdout),expected)
            s["periods"][0]["operating_hold"]=100.0
            b.write_text(json.dumps(s))
            result=subprocess.run(command,capture_output=True,text=True)
            self.assertEqual(result.returncode,2)
            self.assertIn("blocked",result.stderr)
            self.assertEqual(result.stdout,"")

    def test_exact_rejects_tampered_solver(self):
        r,s=fixture(2)
        s["demands"]=[demand("a","fibrous material",quantity="10",due=2,flow="IN")]
        real=production_planner._solver()
        scipy,milp,Bounds,LinearConstraint,np=real
        def bad(**kwargs):
            # Each selected variable respects its bound, but both allocations
            # together far exceed the physical opening stock.
            return SimpleNamespace(success=True,status=0,x=np.array([10.,10.]))
        with patch.object(production_planner,"_solver",return_value=(scipy,bad,Bounds,LinearConstraint,np)):
            with self.assertRaisesRegex(MaterialsError,"exact constraint"):
                plan_industrial_schedule(r,s)

if __name__ == "__main__":
    unittest.main()
