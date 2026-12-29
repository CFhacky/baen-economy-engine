"""Exercise the new boundaries together with actual SciPy and Beancount."""
from decimal import Decimal as D
from pathlib import Path
from tempfile import TemporaryDirectory
import importlib.util
import unittest
from baen_economy.production_planner import plan_production
from baen_economy.materials_store import initialize, append, verify
from baen_economy.materials import MaterialsError
from baen_economy.contract_journal_validator import validate_contract_journal
from test_production_planner import scenario
from test_materials import source
from test_materials_acceptance import month, event


def registry_row(family, flow):
    return dict(family=family,status="qualified",source=source(0),qualification="synthetic-fixture",
                sites=["workshop"],owners=["farm"],units=["g"],flows=[flow],grades=["G2"],
                releases=["C1"])

@unittest.skipUnless(importlib.util.find_spec("scipy") and importlib.util.find_spec("beancount"),
                     "both optional upstream products required")
class IndustrialEndToEnd(unittest.TestCase):
    def test_registry_optimizer_durable_contract_and_real_journal(self):
        r,c,d=scenario()
        r["registry"]=[registry_row("fibrous material","RN"),registry_row("cloth-a","FG"),
                       registry_row("cloth-b","FG")]
        plan=plan_production(r,c,d)
        self.assertEqual(plan["planned_batches"],{"a":4,"b":2})
        with TemporaryDirectory() as tmp:
            path=Path(tmp)/"industrial.sqlite"
            first=initialize(path,plan["request"])
            self.assertEqual(first,plan["materials_result"])
            # Confirmed order now reconciled with actual specified payment and delivery.
            p=month(2,[
                event(2,"contract_open","contract-open",replay=False,contract_id="a",seller="farm",
                      buyer="external",family="cloth-a",unit="g",quantity="4",unit_price="10",
                      due_period=2,agreement="contract-1",price_authority="quote-1"),
                event(2,"contract_pay","deposit",replay=False,contract_id="a",amount="40",
                      payment_receipt="receipt-1"),
                event(2,"contract_delivery","deliver",replay=False,contract_id="a",lot_id="aout",
                      unit="g",accepted="4",rejected="0",delivery_receipt="delivered",
                      quality_receipt="assay"),
                event(2,"contract_close","close",replay=False,contract_id="a")],replay=False)
            second=append(path,first["periods"][-1]["state_hash"],[p])
            self.assertEqual(second,verify(path))
            self.assertEqual(second["periods"][0],first["periods"][0])
            result=second["periods"][-1]
            self.assertEqual(D(result["financial"]["gross"]),40)
            # Opening 86 operating + cleared 40 = 126; 10 to research target, then 6 above operating target.
            self.assertEqual(D(result["state"]["cash"]["free"]),110)
            self.assertEqual(D(result["state"]["cash"]["research"]),36)
            self.assertEqual(D(result["state"]["customer_advance_escrow"]),0)
            self.assertEqual(D(result["state"]["contract_receivables"]),0)
            journal=validate_contract_journal(result,audit_date="2026-01-01",currency="GP")
            self.assertEqual(journal["transaction_count"],3)
            self.assertEqual(journal["posting_count"],8)
            self.assertTrue(journal["checker"]["passed"])
            self.assertFalse(second["ledger"]["postable"])
