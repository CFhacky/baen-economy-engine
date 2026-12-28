"""Synthetic RED/GREEN solver review regressions; random, exact enumeration."""
from decimal import Decimal as D
from itertools import product
import importlib.util
import os
import random
import subprocess
import sys
import unittest

from baen_economy.economy_optimizer import plan_joint_period
from baen_economy.industrial_schedule import plan_industrial_schedule
from baen_economy.production_planner import plan_production, _upper_row
from baen_economy.materials import MaterialsError
from test_procurement import controls, current, opening
from test_production_planner import candidate, order
from test_industrial_schedule import fixture, recipe, line, demand, starts


def production_case(stock, labor, cash, candidates):
    request = opening()
    request["opening_lots"][0].update(quantity=str(stock), reserved="0")
    request["cash"]["free"] = str(cash)
    recipes, orders = [], []
    for i, (raw, labour, cost, value, cap) in enumerate(candidates):
        ident = f"c{i}"
        request["registry"].append(dict(request["registry"][0], family=ident, flows=["FG"]))
        c = candidate(ident, ident, str(raw), str(labour), str(value),
                      cap=str(cap), labor_cap=str(labor), cost=str(cost))
        c["event"]["source"] = current(0)
        recipes.append(c)
        orders.append(order(ident, ident, qty=str(cap)))
    return request, recipes, orders


def joint_case(stock, labor, cash, candidates):
    r, recipes, orders = production_case(stock, labor, cash, candidates)
    return plan_joint_period(r, recipes, orders, [], [],
                             controls=controls(operating_floor="0"),
                             procurement_weights={})


def industrial_case(stock, labor, cash, candidates):
    r, s = fixture(2)
    r["opening_lots"][0].update(quantity=str(stock), reserved="0")
    r["cash"]["free"] = str(cash + D(10))
    s["periods"][0]["resources"][0]["capacity"] = str(labor)
    s["recipes"] = []
    s["demands"] = []
    for i, (raw, labour, cost, value, cap) in enumerate(candidates):
        ident = f"c{i}"
        r["registry"].append(dict(r["registry"][0], family=ident, flows=["FG"]))
        s["recipes"].append(recipe(ident, [line("fibrous material", raw)], [line(ident, 1, "FG")],
                                    cap=cap, cost=str(cost), labor=str(labour)))
        s["demands"].append(demand(ident, ident, quantity=str(cap), earliest=2, due=2,
                                   utility=str(value)))
    return plan_industrial_schedule(r, s)


def oracle(stock, labor, cash, candidates):
    """Entirely separate exhaustive integer search, not the optimizer's rows."""
    results = []
    for counts in product(*(range(c[-1] + 1) for c in candidates)):
        raw, labour, cost, value = [sum((q * c[j] for q, c in zip(counts, candidates)), D(0))
                                    for j in range(4)]
        if raw <= stock and labour <= labor and cost <= cash:
            results.append((value, -cost))
    return max(results)


@unittest.skipUnless(importlib.util.find_spec("scipy"), "optional optimizer not installed")
class SolverReviewRegressions(unittest.TestCase):
    def test_e1_joint_wrong_optimum(self):
        model = [(3, 0, 9, 9, 8), (2, 6, 2, 4, 5), (3, 2, 0, 3, 8)]
        out = joint_case(35, 16, 15, model)
        self.assertEqual((D(out["objective"]), -D(out["planned_spend_and_commitments"])),
                         (D(33), -D(9)))

    def test_e1_joint_rejects_feasible_problem(self):
        # Recovered by independently enumerating seed 95113 on the old
        # solver: this feasible problem raised "did not establish a solution".
        model = [(7,6,1,3,4),(7,6,1,3,4),(3,5,8,10,5)]
        out = joint_case(48,26,31,model)
        self.assertEqual((D(out["objective"]),-D(out["planned_spend_and_commitments"])),
                         (D(33),-D(25)))

    def test_e1_industrial_wrong_optimum(self):
        model = [(*map(D, ("4003.41", "1.1", "880.09", "4823.72")), 4),
                 (*map(D, ("1987.18", "7.4", "1349.96", "384.92")), 5)]
        out = industrial_case(D("9964.95"), D("26.6"), D("7570.24"), model)
        self.assertEqual((D(out["conditional_utility"]), -D(out["total_projected_cost_and_commitments"])),
                         (D("9647.44"), -D("1760.18")))

    def test_e2_zero_row_segmentation_fault_regression(self):
        # Keep a potential native SIGSEGV out of the test-runner process.
        p = subprocess.run([sys.executable, "-c", """
from decimal import Decimal as D
from baen_economy.economy_optimizer import _solve
cols = [dict(use=dict(zip(("zero", "a", "b"), map(D, row))), utility=D(u), cost=D(c), upper=n)
        for row,u,c,n in zip([(0,0,0),(0,8,6),(0,8,4)], (4,9,6), (6,5,5), (3,5,8))]
counts, utility, cost, _ = _solve(cols, {"zero": D(0), "a": D(32), "b": D(16)})
assert utility == D(36) and cost == D(33), (counts, utility, cost)
"""], capture_output=True, text=True, timeout=30)
        self.assertEqual(p.returncode, 0, (p.returncode, p.stdout, p.stderr))

    def test_e2_zero_rows_retain_infeasibility(self):
        self.assertIsNone(_upper_row([D(0), D(0)], D("10000000.01"), [1,2]))
        with self.assertRaisesRegex(MaterialsError,"infeasible"):
            _upper_row([D(0),D(0)], D(-1), [1,2])
        # Negative coefficients cannot increase activity. Clipping this
        # huge cap to 2*3 preserves the row exactly for all bounded variables.
        self.assertEqual(_upper_row([D(2),D(-7)], D("10000000.01"), [3,4]), [2,-7,6])

    def test_e3_large_nonbinding_cash_and_unused_stock(self):
        model = [(2, 1, 2, 5, 3)]
        for stock,cash in [(D(10),D("10000000.01")), (D("1234567.891"), D("10000000.01"))]:
            with self.subTest(stock=stock,cash=cash):
                r, cs, ds = production_case(stock, 8, cash, model)
                self.assertEqual(plan_production(r, cs, ds)["planned_batches"], {"c0":3})
                self.assertEqual(joint_case(stock, 8, cash, model)["planned_batches"], {"c0":3})
                self.assertEqual(starts(industrial_case(stock,D(8),cash,model)), [(1,"c0",3)])

    def test_randomized_brute_force_public_planners(self):
        # Fixed seed makes CI failures exactly reproducible. Mix integer and
        # fractional raw/labour rows, large nonbinding capacities and tight
        # shared costs; bound enumeration to small independent exact cases.
        rng = random.Random(422004)
        # A dedicated full-profile CI step runs 1,024 random models for
        # EACH public planner; routine suites exercise at least 160.
        n = max(160, int(os.getenv("BAEN_SOLVER_ORACLE_CASES","160")))
        for k in range(n):
            fractional = k % 2
            scale = (D("0.001") if k % 4 == 1 else D("137.891")) if fractional else D(1)
            cash_scale = (D("0.01") if k % 4 == 1 else D("137.89")) if fractional else D(1)
            value_scale = (D("0.01") if k % 4 == 1 else D("191.13")) if fractional else D(1)
            model = [(D(rng.randint(1,20))*scale,
                      D(rng.randint(1,18))*scale,
                      D(rng.randint(0,28))*cash_scale,
                      D(rng.randint(1,50))*value_scale,
                      rng.randint(1,5)) for _ in range(rng.randint(2,3))]
            stock = D(rng.randint(2,50))*scale
            labor = D(rng.randint(1,45))*scale
            cash = D(rng.randint(0,70))*cash_scale
            if k % 8 == 0:
                stock += D("1234567.891")
                cash += D("10000000.01")
            expected = oracle(stock,labor,cash,model)
            with self.subTest(k=k,stock=stock,labor=labor,cash=cash,model=model):
                r, cs, ds = production_case(stock,labor,cash,model)
                out = plan_production(r,cs,ds)
                self.assertEqual(D(out["objective"]),expected[0],"production")
                self.assertEqual(out["solver"]["status"],"solver_reported_optimal")
                self.assertFalse(out["solver"]["exact_global_optimality_proof"])
                out = joint_case(stock,labor,cash,model)
                self.assertEqual((D(out["objective"]),-D(out["planned_spend_and_commitments"])),expected,"joint")
                out = industrial_case(stock,labor,cash,model)
                self.assertEqual((D(out["conditional_utility"]),-D(out["total_projected_cost_and_commitments"])),expected,"industrial")
