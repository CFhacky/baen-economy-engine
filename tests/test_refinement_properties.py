"""Property checks using the actual upstream Hypothesis test library."""
from decimal import Decimal as D
import unittest

from baen_economy.procurement import plan_procurement
from baen_economy.materials import Cash,Policy,close_cash
from test_procurement import opening,demand,quote,controls

try:
    from hypothesis import given, settings, strategies as st
except ImportError:
    class MissingHypothesis(unittest.TestCase):
        @unittest.skip("optional Hypothesis test dependency; mandatory full CI installs it")
        def test_missing_property_runner(self):pass
else:
    class RefinementProperties(unittest.TestCase):
        @settings(max_examples=80,derandomize=True,deadline=None,database=None)
        @given(st.integers(1,30),st.integers(1,30),st.integers(0,25),st.integers(0,100),st.integers(1,8))
        def test_procurement_conserves_stock_cash_and_demand(self,d1,d2,capacity,budget,price):
            r=opening();ds=[demand("first",quantity=str(d1)),demand("second",quantity=str(d2),priority=2)]
            qs=[quote(available_quantity=str(capacity),minimum_quantity="1",unit_price=str(price),floor_unit_price=str(price),concession_prices={})]
            ctl=controls(budget=str(budget));out=plan_procurement(r,ds,qs,controls=ctl)
            self.assertEqual(out,plan_procurement(r,ds,qs,controls=ctl))
            self.assertLessEqual(sum(D(x["quantity"]) for x in out["stock_allocations"]),D(6))
            self.assertLessEqual(sum(D(x["quantity"]) for x in out["proposed_orders"]),D(capacity))
            f=out["funding"]
            self.assertLessEqual(D(f["proposed_commitments"]),min(D(budget),D(50)))
            for row in out["demands"]:
                self.assertEqual(D(row["requested"]),sum(D(row[k]) for k in
                    ("stock_allocated","timely_inbound","late_or_overdue_inbound","proposed_inbound","uncovered")))
                self.assertGreaterEqual(D(row["on_time_shortage"]),D(0))
            self.assertEqual(out["placed_orders"],0)

        @settings(max_examples=80,derandomize=True,deadline=None,database=None)
        @given(st.integers(0,100),st.integers(0,100),st.integers(0,50),st.integers(0,50),st.booleans())
        def test_cash_waterfall_conservation_and_protection(self,gross,paid,hold,protection,controller):
            cash=Cash(D(200),D(20),D(40),D(10))
            policy=Policy(D('.5'),D(100),D('.1'),D(50),D(100),D(120))
            after,detail=close_cash(cash,policy,gross=D(gross),paid=D(paid),hold=D(hold),
                 research_spend=D(5),new_commitment=D(0),named_profit=D(0),controller_pass=controller,
                 protected_operating=D(protection))
            self.assertEqual(after.free+after.restricted+after.research,
                 cash.free+cash.restricted+cash.research+D(gross)-D(paid)-D(5))
            self.assertGreaterEqual(after.free,D(protection))
            self.assertGreaterEqual(after.research,after.committed)
            self.assertGreaterEqual(after.restricted,after.audit_hold)
            self.assertEqual(after.committed,D(5))

if __name__=="__main__":unittest.main()
