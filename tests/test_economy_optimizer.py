"""Synthetic acceptance of one shared exact procurement/manufacturing authority."""
import copy
from decimal import Decimal as D
import importlib.util
from types import SimpleNamespace
from unittest.mock import patch
import unittest

from baen_economy.economy_optimizer import plan_joint_period, schedule_joint_periods
from baen_economy.materials import MaterialsError
from baen_economy.procurement import confirm_procurement_order
from test_procurement import opening,current,controls,demand,quote,signed,receipt
from test_production_planner import candidate,order


def scenario():
    r=opening()
    r["registry"].append(dict(r["registry"][0],family="cloth",flows=["FG","IN"]))
    c=candidate("cloth-order","cloth","2","1","5",cost="2",demand="cloth-order")
    c["event"]["source"]=current(0)
    d=order("cloth-order","cloth",qty="5")
    return r,[c],[d]


def joint(r=None,cs=None,ds=None,ps=None,qs=None,ctl=None,w=None,old=(),alternatives=None):
    defaults=scenario()
    return plan_joint_period(r if r is not None else defaults[0],
                             cs if cs is not None else defaults[1],
                             ds if ds is not None else defaults[2],
                             ps if ps is not None else [demand(quantity="6")],
                             qs if qs is not None else [quote(unit_price="3",concession_prices={})],
                             controls=ctl if ctl is not None else controls(),
                             procurement_weights=w if w is not None else {"d":"2"},
                             existing_orders=old,make_or_buy=alternatives)


class GateTests(unittest.TestCase):
    def test_no_missing_comparable_utility(self):
        for weights in ({},{"d":"0"},{"d":"2","unknown":"1"}):
            with self.assertRaises(MaterialsError):
                joint(w=weights)

    def test_fail_closed_on_foreign_or_projection_openings(self):
        r,cs,ds=scenario()
        r["opening_lots"][0]["source"]=dict(current(0),authority="projection")
        with self.assertRaisesRegex(MaterialsError,"current actual"):
            joint(r=r)
        r,cs,ds=scenario();cs[0]["event"]["source"]=dict(current(0),authority="projection")
        with self.assertRaisesRegex(MaterialsError,"current actual"):
            joint(cs=cs)
        r,cs,ds=scenario();r["registry"][-1]["status"]="unavailable";r["registry"][-1]["reason"]="unknown"
        with self.assertRaisesRegex(MaterialsError,"unavailable"):
            joint(r=r)

    def test_exact_make_or_buy_confirmed_quantity_and_identity(self):
        for p,m in ((demand(id="cloth-order"),None),
                    (demand(id="p",family="cloth",quantity="7"),{"p":"cloth-order"}),
                    (demand(id="p",family="fibrous material",quantity="5"),{"p":"cloth-order"}),
                    (demand(id="p",family="cloth",quantity="5"),{"p":"unknown"})):
            with self.assertRaises(MaterialsError):
                joint(ps=[p],w={p["id"]:"5"},alternatives=m)

    def test_funding_gap_cannot_be_invented_away(self):
        old=dict(demand(),id="existing",demand_id="d",status="signed",supplier="vendor-old",
                 remaining_quantity="10",unit_price="6",agreement="signed-before",source=current(0),
                 due_period=2,payment_terms="on_acceptance")
        with self.assertRaisesRegex(MaterialsError,"funding gap"):
            joint(old=[old])


@unittest.skipUnless(importlib.util.find_spec("scipy") is not None,"optional optimizer not installed")
class JointTests(unittest.TestCase):
    def test_joint_stock_budget_and_no_future_receipt(self):
        r,cs,ds=scenario();before=copy.deepcopy((r,cs,ds))
        out=joint(r=r,cs=cs,ds=ds)
        self.assertEqual((r,cs,ds),before)
        self.assertEqual(out,joint(r=r,cs=cs,ds=ds))
        self.assertEqual(out["planned_batches"],{"cloth-order":3})
        self.assertEqual(out["procurement"]["stock_allocations"],[])
        self.assertEqual(out["procurement"]["proposed_orders"][0]["quantity"],"6")
        self.assertEqual(D(out["planned_spend_and_commitments"]),D("24"))
        close=out["materials_result"]["periods"][0]
        raw=next(lot for lot in close["state"]["lots"] if lot["id"]=="a")
        self.assertEqual((raw["quantity"],raw["reserved"]),("4","4"))
        self.assertEqual(len(close["state"]["lots"]),2)
        self.assertEqual(D(close["financial"]["paid"]),D("6"))
        self.assertEqual(D(close["financial"]["gross"]),D("0"))
        self.assertEqual(out["protected_operating"],"68")
        self.assertFalse(out["postable"])
        self.assertEqual(out["writes"],0)
        self.assertFalse(out["campaign_time_advanced"])
        self.assertEqual(out["procurement"]["placed_orders"],0)
        # The plan's ordinary confirmation workflow accepts the exact proposal.
        confirmed=signed(out["procurement"])
        self.assertEqual(confirmed["status"],"signed")

    def test_priority_competing_allocation_and_vendor_ceiling(self):
        r,cs,ds=scenario();r["cash"]["free"]="54"
        out=joint(r=r,w={"d":"10"},ctl=controls(order_ceiling="4"))
        self.assertEqual(out["planned_batches"],{"cloth-order":0})
        self.assertEqual(out["procurement"]["stock_allocations"][0]["quantity"],"6")
        self.assertFalse(out["procurement"]["proposed_orders"])
        self.assertEqual(out["events"][0]["op"],"reserve")
        self.assertEqual(out["decision_queue"][0]["kind"],"production_shortage")

    def test_make_or_buy_uses_one_confirmed_order_cap_cost_tiebreak(self):
        p=demand(id="buy",family="cloth",quantity="5")
        q=quote(family="cloth",unit_price="3",concession_prices={},minimum_quantity="1")
        out=joint(ps=[p],qs=[q],w={"buy":"5"},alternatives={"buy":"cloth-order"})
        self.assertEqual(out["planned_batches"],{"cloth-order":3})
        self.assertEqual(out["procurement"]["proposed_orders"][0]["quantity"],"2")
        self.assertEqual(out["make_or_buy_fulfillment"][0]["on_time_shortage"],"0")
        self.assertEqual(D(out["planned_spend_and_commitments"]),12)
        self.assertFalse(any(x["kind"].endswith("shortage") for x in out["decision_queue"]))
        # A more affordable same-quality supply now beats manufacturing.
        q.update(unit_price="1",floor_unit_price="1")
        out=joint(ps=[p],qs=[q],w={"buy":"5"},alternatives={"buy":"cloth-order"})
        self.assertEqual(out["planned_batches"],{"cloth-order":0})
        self.assertEqual(out["procurement"]["proposed_orders"][0]["quantity"],"5")

    def test_existing_late_signed_inbound_is_not_duplicated(self):
        p=demand(id="buy",family="cloth",quantity="5",need_by=2)
        old=dict(p,id="existing",demand_id="buy",status="signed",supplier="vendor-old",
                 remaining_quantity="3",unit_price="1",agreement="signed-before",
                 source=current(0),due_period=4,payment_terms="on_acceptance")
        out=joint(ps=[p],qs=[],w={"buy":"5"},alternatives={"buy":"cloth-order"},old=[old])
        self.assertEqual(out["planned_batches"],{"cloth-order":2})
        self.assertEqual(out["make_or_buy_fulfillment"][0]["late_signed_inbound"],"3")
        self.assertEqual(out["make_or_buy_fulfillment"][0]["on_time_shortage"],"3")
        self.assertEqual(out["protected_operating"],"53")
        self.assertEqual(out["decision_queue"][0]["kind"],"make_or_buy_shortage")

    def test_exact_shared_constraints_against_exhaustive_oracle(self):
        r,cs,ds=scenario();r["cash"]["free"]="58"
        out=joint(r=r,qs=[quote(unit_price="2",concession_prices={},minimum_quantity="2",
                               available_quantity="4")],w={"d":"4"})
        # x manufacturing batches, s direct stock allocation, q quoted units.
        # 4 utility per procurement unit, 5 per production batch; no sale income.
        oracle=max((5*x+4*(s+q),-(2*x+2*q))
                   for x in range(6) for s in range(7) for q in [0,2,3,4]
                   if 2*x+s<=6 and s+q<=6 and 2*x+2*q<=8)
        self.assertEqual((D(out["objective"]),-D(out["planned_spend_and_commitments"])),oracle)

    def test_sourcing_minimum_increment_and_price_constraints(self):
        r,cs,ds=scenario()
        out=joint(r=r,cs=[],ds=[],ps=[demand(quantity="9")],
                  qs=[quote(unit_price="3",concession_prices={},increment="2",minimum_quantity="4")])
        # Unlike the greedy stock-first allocator, the joint optimizer can use
        # five existing units and four quoted units, satisfying the minimum
        # contract size without overbuying the requisition.
        self.assertEqual(out["procurement"]["proposed_orders"][0]["quantity"],"4")
        self.assertEqual(out["procurement"]["stock_allocations"][0]["quantity"],"5")
        self.assertFalse(any(x["kind"].endswith("shortage") for x in out["decision_queue"]))

    def test_shared_existing_protection_cannot_be_spent(self):
        r,cs,ds=scenario();r["cash"]["free"]="55";r["periods"][0]["close"]["protected_operating"]="55"
        out=joint(r=r)
        self.assertEqual(out["planned_batches"],{"cloth-order":0})
        close=out["materials_result"]["periods"][0]
        self.assertEqual(D(close["state"]["cash"]["free"]),55)
        self.assertGreaterEqual(D(out["protected_operating"]),55)

    def test_zero_or_missing_demand_produces_nothing(self):
        out=joint(cs=[],ds=[],ps=[],qs=[],w={})
        self.assertEqual(out["events"],[])
        self.assertEqual(out["objective"],"0")
        self.assertEqual(out["planned_spend_and_commitments"],"0")

    def test_optimizer_tamper_detected_independently(self):
        import numpy as np
        import scipy
        from scipy.optimize import Bounds,LinearConstraint
        def overallocate(**kwargs):
            n=len(kwargs["c"])
            return SimpleNamespace(success=True,status=0,x=np.full(n,2.0))
        with patch("baen_economy.production_planner._solver",
                   return_value=(scipy,overallocate,Bounds,LinearConstraint,np)):
            with self.assertRaisesRegex(MaterialsError,"noninteger or invalid allocation|exact shared constraint"):
                joint()


    def test_checkpoint_series_observed_deliveries_not_forecast_stock(self):
        def packet(period=0, existing=()):
            r=opening(period)
            return dict(materials_request=r,production_candidates=[],production_demand=[],
                procurement_demands=[demand(quantity="8",need_by=period+3,source=current(period))],
                supplier_offers=[quote(valid_until=period+1,source=current(period),
                    unit_price="3",concession_prices={})],
                controls=controls(source=current(period)),procurement_weights={"d":"2"},existing_orders=existing)
        a=packet(); first=plan_joint_period(**a)
        proposal=first["procurement"]["proposed_orders"][0]
        signature=dict({k:proposal[k] for k in ("owner","site","family","unit","grade","release")},
            purchase_id=proposal["id"],supplier=proposal["supplier"],signed=True,
            quantity=proposal["quantity"],unit_price=proposal["unit_price"],due_period=proposal["due_period"],
            payment_terms="on_acceptance",agreement="signed-"+proposal["id"],source=current(1))
        confirmation=confirm_procurement_order(first["procurement"],proposal["id"],signature,period=1)
        b=packet(1,[confirmation])
        t1=dict(observed_period=copy.deepcopy(a["materials_request"]["periods"][0]),
                signed_agreements=[signature])
        from baen_economy.procurement import preview_procurement_receipt
        accepted=receipt(proposal,accepted="2",rejected="0")
        rec=preview_procurement_receipt(first["procurement"],proposal["id"],[accepted],
                                       signed_order=confirmation,period=2)
        t2=dict(observed_period=copy.deepcopy(b["materials_request"]["periods"][0]))
        t2["observed_period"]["events"]=rec["events"]
        c=packet(2)
        c["materials_request"]["cash"]["free"]="94"
        c["materials_request"]["opening_lots"].append(rec["events"][0]["lot"])
        out=schedule_joint_periods([a,b,c],[t1,t2])
        self.assertEqual(len(out["plans"]),3)
        self.assertEqual(out["plans"][1]["procurement"]["proposed_orders"],[])
        self.assertEqual(out["plans"][1]["procurement"]["demands"][0]["timely_inbound"],"2")
        self.assertEqual(out["plans"][2]["procurement"]["demands"][0]["stock_allocated"],"8")
        self.assertEqual(out["observed_transitions"][0]["outstanding_purchase_value"],"6")
        self.assertEqual(out["observed_transitions"][1]["outstanding_purchase_value"],"0")
        self.assertEqual(out,schedule_joint_periods([a,b,c],[t1,t2]))
        # Raise actual opening balances without an independently observed event.
        changed=copy.deepcopy(c);changed["materials_request"]["cash"]["free"]="95"
        with self.assertRaisesRegex(MaterialsError,"opening cash differs"):
            schedule_joint_periods([a,b,changed],[t1,t2])
        changed=copy.deepcopy(b);changed["existing_orders"]=[]
        with self.assertRaisesRegex(MaterialsError,"signed purchase commitments differ"):
            schedule_joint_periods([a,changed],[t1])
        # The first proposal does not become a commitment absent the signature.
        changed=copy.deepcopy(t1);changed.pop("signed_agreements")
        with self.assertRaisesRegex(MaterialsError,"signed purchase commitments differ"):
            schedule_joint_periods([a,b],[changed])
        changed=copy.deepcopy(t2);changed["observed_period"]["events"][0]["source"]=dict(current(2),authority="projection")
        with self.assertRaisesRegex(MaterialsError,"replay requires actual"):
            schedule_joint_periods([a,b,c],[t1,changed])

if __name__=="__main__":
    unittest.main()
