"""Supplier sourcing, autonomous negotiation and purchase lifecycle (synthetic)."""
import copy
from pathlib import Path
from tempfile import TemporaryDirectory
from decimal import Decimal as D
import unittest
from baen_economy.procurement import (plan_procurement, confirm_procurement_order,
    preview_procurement_receipt, reconcile_procurement_period, derive_procurement_demands,
    plan_procurement_from_rules)
from baen_economy.materials import run_materials, MaterialsError
from baen_economy.materials_store import initialize, append
from baen_economy.operator_codec import canonical_hash
from test_materials import request, lot, event


def current(period):
    return {"source_id":"fixture", "source_path":f"synthetic/actual/{period}", "period":period,
            "authority":"observed_operating_state","layer":"current_actual"}


def product(**changes):
    return dict(dict(owner="farm",site="workshop",family="fibrous material",
                     unit="g",grade="G2",release="C1"), **changes)


def opening(period=0):
    r = request()
    r["opening_period"] = period
    r["opening_source"]=r["policy_source"]=current(period)
    r["periods"][0].update(period=period+1,source=current(period+1))
    r["opening_lots"]=[dict(lot(q="10",reserved="4"),source=current(period))]
    r["registry"]=[dict(family="fibrous material",status="qualified",source=current(period),
                        qualification="qualified-fiber",sites=["workshop"],owners=["farm"],
                        units=["g"],flows=["IN","RN"],grades=["G2"],releases=["C1","C2"])]
    return r


def demand(id="d",**changes):
    return dict(dict(product(),id=id,quantity="20",maximum_unit_price="8",need_by=3,
                     confirmed=True,priority=1,source=current(0)), **changes)


def quote(id="a",**changes):
    return dict(dict(product(),id=id,supplier=f"vendor-{id}",supply_id=f"stock-{id}",
                     net_of_existing_orders=True,payment_terms="on_acceptance",approved_supplier=True,
                     supplier_authorization="qualified-vendor",quote_reference="supplier-quote",
                     valid_until=1,lead_periods=1,increment="1",minimum_quantity="2",
                     available_quantity="20",unit_price="3",floor_unit_price="2",
                     concession_prices={k:"2" for k in ("critical_success","success_by_5_plus","success","exact_target")},
                     source=current(0)), **changes)


def controls(**changes):
    return dict(dict(source=current(0),operating_floor="50",budget="100",order_ceiling="100",
                     merchant_target=16,delegation_authority="authorized-procurement"), **changes)


def plan(r=None, ds=None, qs=None, cs=None, old=()):
    return plan_procurement(r or opening(),ds if ds is not None else [demand()],
                            qs if qs is not None else [quote()],controls=cs or controls(),
                            existing_orders=old)


def signed(p,o=None,**changes):
    o=o or p["proposed_orders"][0]
    agreement=dict(product(),purchase_id=o["id"],supplier=o["supplier"],signed=True,
                   quantity=o["quantity"],unit_price=o["unit_price"],due_period=o["due_period"],
                   payment_terms="on_acceptance",agreement="signed-"+o["id"],source=current(o["order_period"]))
    return confirm_procurement_order(p,o["id"],dict(agreement,**changes),period=o["order_period"])


def receipt(o,id="a",at=2,accepted="3",rejected="1",**changes):
    return dict(dict(product(),id=id,purchase_id=o["id"],supplier=o["supplier"],
                     agreement="signed-"+o["id"],period=at,unit_price=o["unit_price"],accepted=accepted,
                     rejected=rejected,rejected_disposition="returned_to_supplier",return_receipt="return-"+id,
                     paid=str(D(accepted)*D(o["unit_price"])),delivery_receipt="delivery-"+id,
                     quality_receipt="assay-"+id,payment_receipt="payment-"+id,source=current(at)), **changes)


class ProcurementTest(unittest.TestCase):
    def test_autonomous_reorder_trigger_and_production_requirements(self):
        reorder=dict(demand(),kind="reorder_point",rule_authority="approved-stock-policy",
                     reorder_point="8",target_quantity="20")
        p=plan_procurement_from_rules(opening(),[reorder],[quote()],controls=controls())
        self.assertEqual(p["demands"][0]["requested"],"20")
        self.assertEqual(p["proposed_orders"][0]["quantity"],"14")
        quiet=dict(reorder,reorder_point="5")
        self.assertEqual(derive_procurement_demands(opening(),[quiet]),[])
        production=dict(demand("job"),kind="production_input",rule_authority="approved-job",
                        production_order="confirmed-order",recipe="qualified-recipe",
                        qualification="verified-method",per_batch="2",confirmed_batches=5)
        p=plan_procurement_from_rules(opening(),[production],[quote()],controls=controls())
        self.assertEqual(p["demands"][0]["requested"],"10")
        self.assertEqual(p["proposed_orders"][0]["quantity"],"4")
        with self.assertRaises(MaterialsError):
            derive_procurement_demands(opening(),[production,reorder])

    def test_stock_reserve_budget_and_prices(self):
        r=opening(); prior=copy.deepcopy(r)
        p=plan(r)
        self.assertEqual(p,plan(r));self.assertEqual(r,prior)
        self.assertEqual(p["stock_allocations"][0]["quantity"],"6")
        self.assertEqual(p["stock_reservations"][0]["opening_reserved"],"4")
        self.assertEqual(p["stock_reservations"][0]["remaining_free"],"0")
        self.assertEqual(p["demands"][0]["requested"],"20")
        self.assertEqual(p["demands"][0]["uncovered"],"0")
        self.assertEqual(p["funding"]["headroom"],"50")
        self.assertEqual(p["funding"]["restricted_and_research_used"],"0")
        self.assertEqual(p["placed_orders"],0)
        self.assertEqual(p["proposed_orders"][0]["quantity"],"14")
        self.assertEqual(p["negotiation"][0]["roll"]["total"],sum(p["negotiation"][0]["roll"]["dice"]))
        self.assertEqual(D(p["proposed_orders"][0]["value"]),14*D(p["proposed_orders"][0]["unit_price"]))
        self.assertFalse(p["ledger_postable"])

    def test_supplier_selection_deadline_expiry_approval_and_priority(self):
        p=plan(ds=[demand("later",priority=2,quantity="7"),demand("urgent",quantity="12")],
               qs=[quote("exp",valid_until=0),quote("unapproved",approved_supplier=False),
                   quote("late",lead_periods=5),quote("preferred",available_quantity="6",unit_price="1",
                         floor_unit_price="1",concession_prices={}),quote("backup",available_quantity="2")])
        self.assertEqual(p["stock_allocations"][0]["demand_id"],"urgent")
        self.assertEqual(p["proposed_orders"][0]["supplier"],"vendor-preferred")
        self.assertEqual(p["proposed_orders"][0]["demand_id"],"urgent")
        self.assertEqual(p["proposed_orders"][1]["supplier"],"vendor-backup")
        self.assertEqual(p["demands"][1]["uncovered"],"5")
        self.assertIn("late_quote",p["demands"][1]["unfilled_reasons"])

    def test_shared_supplier_capacity_and_delegation_aggregate(self):
        qs=[quote("a",available_quantity="30",unit_price="3",concession_prices={})]
        p=plan(ds=[demand("a",quantity="12"),demand("b",quantity="12")],qs=qs,
               cs=controls(order_ceiling="24"))
        self.assertEqual(sum(D(o["value"]) for o in p["proposed_orders"]),24)
        self.assertEqual([o["quantity"] for o in p["proposed_orders"]],["6","2"])
        self.assertEqual(p["demands"][1]["uncovered"],"10")

    def test_minimum_increment_and_budget_no_overbuy(self):
        p=plan(ds=[demand(quantity="9")],qs=[quote(increment="2",minimum_quantity="4")])
        self.assertEqual(p["proposed_orders"],[])
        self.assertEqual(p["demands"][0]["uncovered"],"3")
        p=plan(cs=controls(budget="5"),qs=[quote(unit_price="3",concession_prices={})])
        self.assertEqual(p["proposed_orders"],[])
        self.assertEqual(p["demands"][0]["uncovered"],"14")
        p=plan(cs=controls(budget="9"),qs=[quote(unit_price="3",concession_prices={})])
        self.assertEqual(p["proposed_orders"][0]["quantity"],"3")
        self.assertEqual(p["funding"]["proposed_commitments"],"9")

    def test_existing_orders_entire_commitment_and_no_duplicate_on_late_supply(self):
        old=dict(product(),id="already",demand_id="d",status="signed",supplier="vendor-old",
                 remaining_quantity="6",unit_price="3",agreement="signed-before",source=current(0),
                 due_period=0,payment_terms="on_acceptance")
        unrelated=dict(old,id="other",demand_id="other",remaining_quantity="2",
                       agreement="signed-other",due_period=2)
        p=plan(old=[old,unrelated],qs=[quote(unit_price="3",concession_prices={})])
        self.assertEqual(p["funding"]["existing_commitments"],"24")
        self.assertEqual(p["funding"]["headroom"],"26")
        self.assertEqual(p["demands"][0]["late_or_overdue_inbound"],"6")
        self.assertEqual(p["demands"][0]["on_time_shortage"],"6")
        self.assertEqual(p["proposed_orders"][0]["quantity"],"8")

    def test_no_invented_quotes_or_registry_qualification(self):
        p=plan(qs=[])
        self.assertEqual(p["demands"][0]["uncovered"],"14")
        self.assertEqual(p["demands"][0]["unfilled_reasons"],["no_qualified_quote"])
        r=opening();r["registry"]=[dict(family="fibrous material",status="unavailable",reason="unverified")]
        with self.assertRaises(MaterialsError):plan(r)
        r=opening();r["registry"][0]["source"]=dict(current(0),authority="projection")
        with self.assertRaises(MaterialsError):plan(r)
        with self.assertRaises(MaterialsError):plan(qs=[quote(source=dict(current(0),authority="projection"))])
        with self.assertRaises(MaterialsError):plan(ds=[demand(confirmed=False)])
        with self.assertRaises(MaterialsError):plan(qs=[quote("a"),quote("b",supplier="vendor-a",supply_id="stock-a")])
        with self.assertRaises(MaterialsError):plan(qs=[quote(net_of_existing_orders=False)])
        with self.assertRaises(MaterialsError):plan(qs=[quote(payment_terms="prepayment")])

    def test_protected_and_wrong_unit_fail_closed(self):
        with self.assertRaises(MaterialsError):plan(ds=[demand(release="C3")])
        with self.assertRaises(MaterialsError):plan(qs=[quote(unit="kg")])
        with self.assertRaises(MaterialsError):plan(ds=[demand(release="C2")])
        with self.assertRaises(MaterialsError):plan(qs=[quote(concession_prices={"success":"1"})])
        with self.assertRaises(MaterialsError):plan(qs=[quote(supplier="farm")])

    def test_receipt_only_after_exact_signed_agreement(self):
        p=plan();o=p["proposed_orders"][0]
        with self.assertRaises(MaterialsError):signed(p,quantity="100")
        with self.assertRaises(MaterialsError):signed(p,signed=False)
        confirmed=signed(p)
        self.assertEqual(confirmed["status"],"signed")
        self.assertEqual(confirmed["outstanding_commitment"],o["value"])
        rec=receipt(o)
        result=preview_procurement_receipt(p,o["id"],[rec],signed_order=confirmed,period=2)
        self.assertEqual(result["accepted_total"],"3")
        self.assertEqual(result["remaining_quantity"],"11")
        self.assertEqual(result["events"][0]["lot"]["quantity"],"3")
        self.assertEqual(result["events"][0]["cost"],rec["paid"])
        self.assertEqual(result["carried_order"]["remaining_quantity"],"11")
        next_receipt=receipt(o,"b",at=3,accepted="11",rejected="0")
        full=preview_procurement_receipt(p,o["id"],[rec,next_receipt],signed_order=confirmed,period=3)
        self.assertEqual(full["outstanding_commitment"],"0")
        self.assertIsNone(full["carried_order"])
        self.assertEqual(len(full["events"]),1)
        self.assertEqual(full["paid_total"],o["value"])
        self.assertEqual(full,preview_procurement_receipt(p,o["id"],[next_receipt,rec],signed_order=confirmed,period=3))

    def test_receipt_duplicate_overfill_wrong_price_wrong_agreement_and_return(self):
        p=plan();o=p["proposed_orders"][0];signed_order=signed(p)
        rec=receipt(o)
        cases=[[rec,rec],[rec,receipt(o,"b",delivery_receipt=rec["delivery_receipt"])],
               [receipt(o,accepted="15")],[receipt(o,paid="0")],
               [receipt(o,agreement="fake")],[receipt(o,rejected_disposition="discarded")],
               [receipt(o,unit_price="9")]]
        for records in cases:
            with self.subTest(records=records):
                with self.assertRaises(MaterialsError):
                    preview_procurement_receipt(p,o["id"],records,signed_order=signed_order,period=2)
        tampered=dict(p,period=999)
        with self.assertRaises(MaterialsError):
            preview_procurement_receipt(tampered,o["id"],[rec],signed_order=signed_order,period=2)

    def test_receipt_period_with_materials_and_durable_duplicate_guard(self):
        p=plan();o=p["proposed_orders"][0];confirmed=signed(p)
        rec=receipt(o)
        r=opening(1)
        result=reconcile_procurement_period(p,[confirmed],{o["id"]:[rec]},r,period=2)
        close=result["materials_result"]["periods"][0]
        self.assertEqual(D(close["financial"]["paid"]),D(rec["paid"]))
        self.assertEqual(D(close["state"]["cash"]["free"]),D("100")-D(rec["paid"]))
        self.assertEqual(close["state"]["lots"][-1]["quantity"],"3")
        self.assertEqual(close["state"]["lots"][0]["reserved"],"4")
        self.assertEqual(close["financial"]["gross"],"0")
        with TemporaryDirectory() as tmp:
            path=Path(tmp)/"receipt.sqlite"
            first=initialize(path,result["request"])
            self.assertEqual(first,result["materials_result"])
            event=copy.deepcopy(result["events"][0])
            event["source"]=event["lot"]["source"]=current(3)
            next_period=dict(r["periods"][0],period=3,source=current(3),events=[event])
            with self.assertRaises(ValueError):
                append(path,first["periods"][-1]["state_hash"],[next_period])

    def test_protected_operating_floor_limits_sweeps_and_costs(self):
        earned=event("settled_service",seller="farm",buyer="outside",external=True,
                     accepted=True,contract_id="service",collected="30")
        r=request([earned])
        legacy=run_materials(r)["periods"][0]
        self.assertNotIn("protected_operating",legacy["financial"])
        self.assertEqual(D(legacy["financial"]["sweep"]),D("15"))
        r["periods"][0]["close"]["protected_operating"]="125"
        close=run_materials(r)["periods"][0]
        self.assertEqual(D(close["state"]["cash"]["free"]),D("125"))
        self.assertEqual(D(close["financial"]["protected_operating"]),D("125"))
        self.assertEqual(D(close["financial"]["sweep"]),D("5"))
        self.assertEqual(D(close["state"]["cash"]["research"]),D("25"))
        r["periods"][0]["close"]["controller_pass"]=False
        close=run_materials(r)["periods"][0]
        self.assertEqual(D(close["state"]["cash"]["free"]),D("125"))
        self.assertEqual(D(close["financial"]["audit_frozen"]),D("5"))
        self.assertEqual(D(close["financial"]["sweep"]),D("0"))
        r=request([event("expense",cost="6",payer="farm")])
        r["periods"][0]["close"]["protected_operating"]="95"
        with self.assertRaisesRegex(MaterialsError,"invades protected"):
            run_materials(r)
        r=request()
        r["periods"][0]["close"]["protected_operating"]="101"
        with self.assertRaisesRegex(MaterialsError,"insufficient protected"):
            run_materials(r)

    def test_cross_plan_purchase_document_duplicate_in_durable_history(self):
        first_plan=plan()
        first_order=first_plan["proposed_orders"][0]
        first_receipt=receipt(first_order)
        first_confirmed=signed(first_plan)
        r=opening(1)
        result=reconcile_procurement_period(first_plan,[first_confirmed],{first_order["id"]:[first_receipt]},r,period=2)
        # A newly sourced (distinct) plan can have a different proposal ID,
        # delivery document and receipt ID, while reusing an old payment record.
        next_plan=plan(ds=[demand("different")])
        next_order=next_plan["proposed_orders"][0];confirmed=signed(next_plan)
        new_receipt=receipt(next_order,id="different",at=3,payment_receipt=first_receipt["payment_receipt"])
        later=preview_procurement_receipt(next_plan,next_order["id"],[new_receipt],
                                         signed_order=confirmed,period=3)
        self.assertNotEqual(later["events"][0]["id"],result["events"][0]["id"])
        with TemporaryDirectory() as tmp:
            path=Path(tmp)/"receipts.sqlite"
            first=initialize(path,result["request"])
            next_period=dict(r["periods"][0],period=3,source=current(3),events=later["events"])
            with self.assertRaisesRegex(MaterialsError,"duplicate purchase source document"):
                append(path,first["periods"][-1]["state_hash"],[next_period])

    def test_reconciliation_refuses_missing_history_or_unfunded_payment(self):
        p=plan();o=p["proposed_orders"][0];confirmed=signed(p);r=opening(1)
        with self.assertRaises(MaterialsError):
            reconcile_procurement_period(p,[confirmed],{},r,period=2)
        r["cash"]["free"]="50"
        with self.assertRaises(MaterialsError):
            reconcile_procurement_period(p,[confirmed],{o["id"]:[receipt(o)]},r,period=2)

    def test_no_cross_order_duplicate_documents(self):
        p=plan(ds=[demand("a",quantity="10"),demand("b",quantity="6")])
        self.assertEqual(len(p["proposed_orders"]),2)
        a,b=p["proposed_orders"];sa,sb=signed(p,a),signed(p,b)
        with self.assertRaises(MaterialsError):
            reconcile_procurement_period(p,[sa,sb],{a["id"]:[receipt(a)],b["id"]:[receipt(b)]},
                                         opening(1),period=2)


if __name__=="__main__":unittest.main()
