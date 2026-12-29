import copy
from decimal import Decimal as D
import importlib.util
import unittest
from unittest.mock import patch
from importlib.metadata import PackageNotFoundError

from baen_economy.contract_journal_validator import validate_contract_journal, BEANCOUNT_VERSION
from baen_economy.materials import MaterialsError, run_materials
from test_industrial_contracts import fixture,opened,pay,delivery,refund
from test_materials_acceptance import month


def periods():
    return run_materials(fixture(month(1,[opened(),pay(1,"advance","70")]),
        month(2,[delivery(2,"ship1","5","2"),refund(2,"refund","20")]),
        month(3,[delivery(3,"ship2","2")]),month(4,[pay(4,"final","20")])))["periods"]


def check(p): return validate_contract_journal(p,audit_date="2026-01-01",currency="GP")

class GateTests(unittest.TestCase):
    def test_missing_checker_refuses(self):
        with patch("baen_economy.contract_journal_validator.version",side_effect=PackageNotFoundError):
            with self.assertRaisesRegex(MaterialsError,"external validator requires"): check(periods()[0])

    def test_wrong_chart_and_float_refuse(self):
        p=periods()[0];p["state"]["contract_journal"][0]["postings"][0]["account"]="Assets:OtherCash"
        with self.assertRaisesRegex(MaterialsError,"unapproved"): check(p)
        p=periods()[0];p["state"]["contract_journal"][0]["postings"][0]["amount"]=70.0
        with self.assertRaises(ValueError): check(p)

    def test_wrong_or_injectable_date_currency_refuse(self):
        p=periods()[0]
        for day,unit in [("1509 Hammer", "GP"),("2026-01-01","GP\n"),("20260101","GP")]:
            with self.assertRaises(MaterialsError): validate_contract_journal(p,audit_date=day,currency=unit)

    def test_duplicate_posting_refuses(self):
        p=periods()[0];p["state"]["contract_journal"].append(p["state"]["contract_journal"][0])
        with self.assertRaisesRegex(MaterialsError,"duplicate contract journal"): check(p)

@unittest.skipUnless(importlib.util.find_spec("beancount"),"optional external Beancount not installed")
class ExternalCheckerTests(unittest.TestCase):
    def test_actual_contract_workflow_four_periods(self):
        original=periods();saved=copy.deepcopy(original)
        out=[check(p) for p in original]
        self.assertEqual(original,saved)
        self.assertEqual([x["transaction_count"] for x in out],[1,3,1,2])
        self.assertEqual([x["posting_count"] for x in out],[2,8,2,6])
        self.assertTrue(all(x["checker"]["passed"] and x["checker"]["version"]==BEANCOUNT_VERSION and not x["postable"] for x in out))
        for a in out:self.assertEqual(sum(D(v) for v in a["account_balance_changes"].values()),D(0))
        self.assertEqual(check(original[0]),out[0])
        totals={}
        for a in out:
            for k,v in a["account_balance_changes"].items():totals[k]=totals.get(k,D(0))+D(v)
        self.assertEqual(totals,{"Assets:Seller00001:EscrowCash":D(0),"Liabilities:Seller00001:CustomerAdvances":D(0),
                                 "Assets:Seller00001:OperatingCash":D(70),"Assets:Seller00001:Receivable":D(0),
                                 "Income:Seller00001:AcceptedSales":D(-70)})

    def test_actual_checker_catches_unbalanced_amount(self):
        p=periods()[0];p["state"]["contract_journal"][0]["postings"][0]["amount"]="69.00"
        with self.assertRaisesRegex(MaterialsError,"Beancount checker rejected"): check(p)

    def test_independent_decimal_audit_catches_balanced_wrong_transfer(self):
        p=periods()[1];r=next(x for x in p["state"]["contract_journal"] if x["kind"]=="clear_accepted_receivable")
        r["postings"][0]["amount"]="49.00";r["postings"][1]["amount"]="-49.00"
        with self.assertRaisesRegex(MaterialsError,"magnitudes"): check(p)

if __name__=="__main__": unittest.main()
