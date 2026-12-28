"""Independent synthetic receipt/journal oracles, not campaign data."""
from decimal import Decimal as D
import copy
import unittest
from baen_economy.materials import run_materials, MaterialsError
from test_materials_acceptance import request, month, event, lot


def opened(p=1, **kw):
    return event(p,"contract_open","open-order",**dict(dict(contract_id="order",
        seller="collective",buyer="client",family="cloth",unit="pair",quantity="10",
        unit_price="10",due_period=2,agreement="agreement-1",price_authority="quote-1"),**kw))


def pay(p,eid,amount,**kw):
    return event(p,"contract_pay",eid,**dict(dict(contract_id="order",amount=amount,
        payment_receipt=eid+"-receipt"),**kw))


def delivery(p,eid,accepted,rejected="0",**kw):
    return event(p,"contract_delivery",eid,**dict(dict(contract_id="order",lot_id="goods",
        unit="pair",accepted=accepted,rejected=rejected,delivery_receipt=eid+"-delivery",
        quality_receipt=eid+"-assay",rejected_disposition="returned_to_seller",
        rejected_lot_id=eid+"-quarantine"),**kw))


def refund(p,eid,amount):
    return event(p,"contract_refund",eid,contract_id="order",amount=amount,refund_receipt=eid+"-receipt")


def fixture(*periods):
    return request(*periods, opening_lots=[lot("goods","cloth","10",unit="pair",flow="FG")])


class ContractTests(unittest.TestCase):
    def test_deposit_partial_qc_refund_arrears_and_settlement(self):
        # P1 deposit 70 not earned; P2 accept five for 50, reject two,
        # refund 20; P3 deliver two more on credit; P4 settle 20 and cancel.
        data=fixture(month(1,[opened(),pay(1,"advance","70")]),
                     month(2,[delivery(2,"ship1","5","2"),refund(2,"refund","20")]),
                     month(3,[delivery(3,"ship2","2")]),
                     month(4,[pay(4,"final","20"),event(4,"contract_close","closed",
                           contract_id="order",cancel_remaining=True,cancellation_authority="cancel-1")]))
        result=run_materials(data)
        expected=[("0","70","0","10"),("50","0","0","3"),("0","0","20","1"),("20","0","0","1")]
        for period,(gross,escrow,arrears,remaining) in zip(result["periods"],expected):
            self.assertEqual(D(period["financial"]["gross"]),D(gross))
            s=period["state"]
            self.assertEqual(D(s["customer_advance_escrow"]),D(escrow))
            self.assertEqual(D(s["contract_receivables"]),D(arrears))
            self.assertEqual(D(next(l for l in s["lots"] if l["id"]=="goods")["quantity"]),D(remaining))
            for j in s["contract_journal"]:
                self.assertEqual(sum(D(p["amount"]) for p in j["postings"]),0)
        last=result["periods"][-1]["state"]
        c=last["contracts"][0]
        self.assertEqual((D(c["earned"]),D(c["cleared"]),D(c["refunded"])),(D(70),D(70),D(20)))
        self.assertTrue(c["closed"])
        self.assertEqual(D(next(l for l in last["lots"] if l["id"]=="ship1-quarantine")["reserved"]),2)
        self.assertFalse(result["ledger"]["postable"])
        self.assertFalse(result["rolls"])

    def test_no_sweep_from_advance_and_cannot_spend_escrow(self):
        d=fixture(month(1,[opened(),pay(1,"advance","100")]))
        p=run_materials(d)["periods"][0]
        self.assertEqual(D(p["financial"]["sweep"]),0)
        self.assertEqual(D(p["state"]["cash"]["free"]),1000)
        d["periods"][0]["events"].append(event(1,"expense","unfunded",cost="1001",payer="collective"))
        with self.assertRaises(MaterialsError): run_materials(d)

    def test_duplicate_and_overpayment_refuse(self):
        for ev in [pay(2,"again","20",payment_receipt="advance-receipt"),pay(2,"too-much","99")]:
            with self.subTest(ev=ev):
                with self.assertRaises(MaterialsError):
                    run_materials(fixture(month(1,[opened(),pay(1,"advance","70")]),month(2,[ev])))

    def test_refund_or_close_cannot_erase_receivable(self):
        for ev in [refund(2,"badrefund","5"),event(2,"contract_close","badclose",contract_id="order",cancel_remaining=True,cancellation_authority="x")]:
            with self.subTest(ev=ev):
                with self.assertRaises(MaterialsError):
                    run_materials(fixture(month(1,[opened(),delivery(1,"ship","2")]),month(2,[ev])))

    def test_wrong_owner_and_overship(self):
        for kwargs in [{"buyer":"affiliate"},{"seller":"other"}]:
            with self.assertRaises(MaterialsError):
                run_materials(fixture(month(1,[opened(**kwargs)])))
        with self.assertRaises(MaterialsError):
            run_materials(fixture(month(1,[opened(),delivery(1,"ship","11")])))
