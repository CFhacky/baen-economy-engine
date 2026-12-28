"""Matched whole-economy causal acceptance with independent known-value checks."""
from decimal import Decimal
import unittest

from baen_economy.supply_shock_acceptance import compare


def D(x): return Decimal(x)


def ref(rows,*stable_id):
    row,=[r for r in rows if r["stable_id"]==list(stable_id)]
    return row


class SupplyShockAcceptance(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report=compare()

    def test_same_opening_and_draws_balanced_three_months(self):
        self.assertEqual(self.report,compare())
        self.assertTrue(self.report["matched_opening_state"])
        self.assertIsNone(self.report["shared_synthetic_credit_request"])
        self.assertFalse(self.report["campaign_time_advanced"])
        self.assertFalse(self.report["canonical"])
        self.assertEqual(self.report["notion_writes"],0)
        self.assertEqual(self.report["canonical_ledger_postings"],0)
        expected=[("93771.44","93239.46"),("73394.34","71150.07"),("69619.63","74971.32")]
        for row,(baseline,disrupted) in zip(self.report["months"],expected):
            self.assertTrue(row["same_seed_and_shock_draws"])
            self.assertTrue(row["both_physical_conservation_pass"])
            self.assertTrue(row["both_ledger_balance_pass"])
            self.assertTrue(row["both_bank_balance_pass"])
            for label,value in [("baseline",baseline),("disrupted",disrupted)]:
                data=row["journal_totals"][label]
                self.assertEqual(D(data["credits"]),D(value))
                self.assertEqual(data["credits"],data["debits"])

    def test_supplier_stock_payroll_price_and_household_shortage_propagate(self):
        m1,m2,m3=self.report["months"]
        producer=ref(m1["supply_chain"],"recipe:nw-grain")
        self.assertEqual(producer["baseline"]["outputs"]["grain"],"200")
        self.assertEqual(producer["disrupted"]["outputs"]["grain"],"24")
        self.assertEqual(D(producer["delta"]["payroll"]),D("-7.92"))
        dependent=ref(m1["supply_chain"],"recipe:blacklake-fish")
        self.assertEqual(dependent["baseline"]["inputs"]["grain"],dependent["disrupted"]["inputs"]["grain"])
        inventory=ref(m1["stock"],"neverwinter","entity:blacklake-aquaculture","fish")
        self.assertGreater(D(inventory["baseline"]["quantity"]),D("85"))
        self.assertLess(D(inventory["disrupted"]["quantity"]),D("15"))
        wage=ref(m1["wages"],"neverwinter","commoners","farm")
        self.assertEqual(D(wage["delta"]["worker_days"]),D("-26.4"))
        self.assertLess(D(wage["disrupted"]["wage_after"]),D(wage["baseline"]["wage_after"]))
        price=ref(m1["prices"],"neverwinter","grain")
        self.assertGreater(D(price["disrupted"]["price"]),D(price["baseline"]["price"]))
        demand=ref(m2["household_and_business_demand"],"demand:2:neverwinter:commoners:grain")
        self.assertEqual(D(demand["baseline"]["shortage_primary_equivalent"]),D(0))
        self.assertGreater(D(demand["disrupted"]["shortage_primary_equivalent"]),D(45))
        freight=ref(m2["freight"],"route:wd-to-nw-road","grain")
        self.assertGreater(D(freight["disrupted"]["dispatched_quantity"]),D(135))
        self.assertEqual(D(freight["delta"]["carrier_fee"]),D("22.98"))
        payroll=ref(m1["journal_by_account_kind"],"Assets:entity:agricultural-shelter-zones:Funds","payroll")
        self.assertEqual(D(payroll["delta"]["credit"]),D("-7.92"))

    def test_credit_headroom_changes_but_unexposed_existing_loans_do_not(self):
        m1,m2,m3=self.report["months"]
        bank=ref(m2["bank_reserves_and_credit_headroom"],"entity:ncf-neverwinter")
        self.assertEqual(D(bank["delta"]["reserves"]),D("-2190.86"))
        self.assertEqual(D(bank["delta"]["reserve_surplus"]),D("-1752.688"))
        for row in (m1,m2,m3):
            self.assertTrue(row["credit_actions_unchanged"])
            self.assertTrue(all(loan["baseline"]==loan["disrupted"] for loan in row["loans"]))

    def test_exposed_borrower_same_shared_request_collateral_denial(self):
        report=compare(credit_exposure=True)
        row=report["months"][1]
        request=report["shared_synthetic_credit_request"]
        self.assertEqual(request["collateral_quantity"],"30")
        self.assertEqual(request["amount"],"300")
        self.assertTrue(report["matched_opening_state"])
        self.assertFalse(row["credit_actions_unchanged"])
        loan=ref(row["loans"],request["loan_id"])
        self.assertEqual(loan["baseline"]["principal"],"300")
        self.assertIsNone(loan["disrupted"])
        self.assertFalse(any(d["decision_id"]=="credit:"+request["loan_id"]
                             for d in row["credit_decisions"]["baseline"]))
        denial,=[d for d in row["credit_decisions"]["disrupted"]
                 if d["decision_id"]=="credit:"+request["loan_id"]]
        self.assertIn("collateral",denial["reason"])
        # A loan asset exists only in approved arm; no fabricated loan or posting.
        account="Assets:entity:ncf-neverwinter:Loans:"+request["loan_id"]
        line=ref(row["journal_by_account_kind"],account,"loan-origination")
        self.assertEqual(D(line["baseline"]["debit"]),D(300))
        self.assertIsNone(line["disrupted"])
        for month in report["months"]:
            self.assertTrue(month["both_ledger_balance_pass"])
            self.assertTrue(month["both_physical_conservation_pass"])
