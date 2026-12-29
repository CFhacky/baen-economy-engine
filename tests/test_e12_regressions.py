"""E12 independent multi-period hold and refund-boundary oracles.

All balances and biology inputs are fictional. These are behavioural oracles,
not comparisons of two executions of the same potentially mutated calculator.
"""
from copy import deepcopy
from decimal import Decimal as D
import importlib.util
import unittest

from baen_economy.biology_simulation import run_biology_simulation
from baen_economy.materials import MaterialsError, run_materials
from baen_economy.industrial_schedule import plan_industrial_schedule
from baen_economy.validation_boundary import VALIDATING
from test_biology_simulation import req, period, policy, quantity
from test_industrial_contracts import fixture, opened, pay, delivery, refund
from test_industrial_schedule import fixture as schedule_fixture, offer, demand, purchases
from test_materials_acceptance import census, event, harvest, month, request


class E12MutationRegressions(unittest.TestCase):
    def test_biology_hold_persists_across_multiple_periods_until_authorized(self):
        # A hold introduced in month 2 persists in 3 and 4. The existing
        # pregnancies are fed but their deliveries and all harvests are held.
        data = req(period(1), period(2, held=True), period(3, held=True),
                   period(4, held=True), period(5, release=True),
                   stock_policies=[policy(["renew"])])
        rows = run_biology_simulation(data)["periods"]
        self.assertEqual([row["held_sites"] for row in rows],
                         [[], ["forge"], ["forge"], ["forge"], []])
        self.assertEqual([row["births"] for row in rows], [0, 0, 0, 0, 4])
        self.assertEqual([quantity(row, "feed-a") for row in rows],
                         ["92", "84", "76", "68", "60"])
        for row in rows[1:4]:
            ops = {e["op"] for e in row["biological_events"]}
            self.assertIn("delivery_blocked", ops)
            self.assertIn("harvest_blocked", ops)
            self.assertTrue(ops.isdisjoint({"mate", "collection", "terminal_harvest"}))
        # Dropping the hold after several periods without a release, or
        # supplying a release for which assay evidence is missing, must fail
        # both actual preview and the dice-free validation boundary.
        for invalid in (period(4), period(4, release=True)):
            if invalid["hold_releases"]:
                invalid["hold_releases"][0]["independent_assay"] = ""
            bad = deepcopy(data)
            bad["periods"] = [*bad["periods"][:3], invalid]
            for preflight in (False, True):
                with self.subTest(release=invalid["hold_releases"], preflight=preflight):
                    token = VALIDATING.set(preflight)
                    try:
                        reason = ("invalid identifier" if invalid["hold_releases"] else
                                  "site hold must not disappear without authorization and independent assay")
                        with self.assertRaisesRegex(MaterialsError, reason):
                            run_biology_simulation(bad)
                    finally:
                        VALIDATING.reset(token)

    def test_material_cohort_hold_survives_empty_periods_until_release(self):
        # Schedule an automatic harvest every period, hold after the first,
        # then release after three held periods. No backdated output or dice.
        data = request(
            month(1, replay=False),
            month(2, [event(2, "cohort_hold", "hold", replay=False,
                            cohort="colony", held=True, authorization="ward")], replay=False),
            month(3, replay=False), month(4, replay=False),
            month(5, [event(5, "cohort_hold", "release", replay=False,
                            cohort="colony", held=False, authorization="ward",
                            independent_assay="assay")], replay=False),
            replay=False, cohorts=[census(False)],
            recurring=[dict(id="scheduled", start_period=1, end_period=5,
                            event=harvest())])
        result = run_materials(data)
        rows = result["periods"]
        self.assertEqual([row["state"]["cohorts"]["colony"]["held"] for row in rows],
                         [False, True, True, True, False])
        self.assertEqual([roll["period"] for roll in result["rolls"]], [1, 1, 5, 5])
        self.assertEqual([row["entries"][-1]["status"] for row in rows[1:4]],
                         ["held", "held", "held"])
        self.assertEqual([[l["id"] for l in row["state"]["lots"]] for row in rows],
                         [["scheduled:1:lot"]] * 4 + [["scheduled:1:lot", "scheduled:5:lot"]])
        # This is not just an automatic schedule rule: an explicit harvest
        # during the third held period is refused rather than silently skipped.
        bad = deepcopy(data)
        bad["recurring"][0]["end_period"] = 3
        bad["periods"][3]["events"] = [harvest(4, "unauthorized")]
        with self.assertRaisesRegex(MaterialsError, "cohort held"):
            run_materials(bad)

    @unittest.skipUnless(importlib.util.find_spec("scipy"), "optional optimizer not installed")
    def test_industrial_period_holds_are_cumulative_for_model_and_replay(self):
        # Three fixed operating holds, not a rolling reserve: 3 + 4 + 2 = 9.
        # Protected operating floor 10, total free 22, hence just 3 left;
        # the supplier's minimum two units cost 4. The quote must not execute.
        opening, schedule = schedule_fixture(3)
        opening["cash"].update(free="22", research="1000", restricted="500")
        opening["opening_lots"][0]["reserved"] = "10"
        for row, hold in zip(schedule["periods"], ("3", "4", "2")):
            row["operating_hold"] = hold
        schedule["offers"] = [offer(quantity="6", minimum="2", windows=((1, 2, 6),))]
        schedule["demands"] = [demand("stock", "fibrous material", quantity="6", due=3, flow="IN")]
        for free, qty, headroom in ((22, 0, (9, 5, 3)), (23, 2, (6, 2, 0))):
            with self.subTest(free=free):
                opening["cash"]["free"] = str(free)
                result = plan_industrial_schedule(opening, schedule)
                self.assertEqual(purchases(result), [(1, "fiber-offer", D(qty))] if qty else [])
                self.assertEqual(D(result["targets"][0]["conditional_fulfillment"]), D(qty))
                funding = [row["funding"] for row in result["periods"]]
                self.assertEqual([D(row["cumulative_fixed_holds"]) for row in funding],
                                 [D(3), D(7), D(9)])
                self.assertEqual([D(row["remaining_forecast_headroom_after_floor"]) for row in funding],
                                 list(map(D, headroom)))
                self.assertEqual([D(row["cumulative_commitments_proposed"]) for row in funding],
                                 [D(2*qty)] * 3)

    def test_refund_limit_is_remaining_unearned_advance_not_total_received(self):
        # Deposit 80, accept 30, refund 20: just 30 remain in escrow even
        # though 80 were received and 50 were never earned before refunding.
        data = fixture(month(1, [opened(), pay(1, "advance", "80")]),
                       month(2, [delivery(2, "ship", "3")]),
                       month(3, [refund(3, "partial", "20")]),
                       month(4, [refund(4, "remainder", "30")]))
        rows = run_materials(data)["periods"]
        self.assertEqual([D(row["state"]["customer_advance_escrow"]) for row in rows],
                         [D(80), D(50), D(30), D(0)])
        self.assertEqual([D(row["financial"]["gross"]) for row in rows],
                         [D(0), D(30), D(0), D(0)])
        for index, (received, cleared, refunded, advance) in enumerate((
                (80, 0, 0, 80), (80, 30, 0, 50), (80, 30, 20, 30), (80, 30, 50, 0))):
            c = rows[index]["state"]["contracts"][0]
            self.assertEqual(tuple(D(c[k]) for k in ("received", "cleared", "refunded", "advance")),
                             tuple(map(D, (received, cleared, refunded, advance))))
        last = rows[-1]["state"]["contract_journal"]
        self.assertEqual(len(last), 1)
        self.assertEqual(last[0]["kind"], "refund_advance")
        self.assertEqual({p["account"]: D(p["amount"]) for p in last[0]["postings"]},
                         {"Liabilities:CustomerAdvances": D(30), "Assets:EscrowCash": D(-30)})
        # A one-cent over-refund must fail at the contractual limit, not rely
        # on a later cash conservation or downstream reconciliation check.
        for value in ("30.01", "50", "80", "0"):
            bad = deepcopy(data)
            bad["periods"][-1]["events"][0]["amount"] = value
            with self.subTest(refund=value), self.assertRaisesRegex(
                    MaterialsError, "refund exceeds unearned customer advance"):
                run_materials(bad)
