"""Synthetic adversarial regressions for E8/E9/E12; no campaign source or rolls."""
from copy import deepcopy
import unittest

from baen_economy.biology_simulation import run_biology_simulation
from baen_economy.operator_codec import canonical_hash
from test_biology_simulation import cohort, period, policy, req, source, species
from test_biology_refinements import disease_rule, expose, materials_reconciled
from test_materials_acceptance import lot


def zero_policy(actions=()):
    p = policy(actions)
    p.update(min_adults=0, min_adult_males=0, min_adult_females=0, min_reserved_adults=0)
    return p


def cooldown_request(split):
    p = zero_policy(["renew"])
    p["breeding_enabled"] = False
    s = species("viviparous")
    s["diet"]["per_head"] = dict.fromkeys(("egg", "juvenile", "adult"), "0")
    s["harvest_actions"][0]["cooldown_periods"] = 3
    groups = [dict(cohort(f"herd-{i}", "adult", "female", 3 if split else 18),
                   last_collections={}) for i in range(6 if split else 1)]
    return req(*(period(i) for i in range(1, 7)), species_rules=[s], stock_policies=[p], groups=groups)


def growth_request(n=120, heads=2):
    p = zero_policy()
    p.update(max_heads=100000, max_mating_females=100000)
    s = species("viviparous")
    s["diet"]["per_head"] = dict.fromkeys(("egg", "juvenile", "adult"), "0")
    s["reproduction"].update(offspring_reserve_fraction="0",
        pairings=[dict(female_lineage="same", male_lineage="same",
                      offspring_lineage="same", source=source())])
    groups = [cohort("f", "adult", "female", heads//2, lineage="same"),
              cohort("m", "adult", "male", heads//2, lineage="same")]
    return req(*(period(i) for i in range(1, n+1)), species_rules=[s], stock_policies=[p], groups=groups)


def collected(p, action="renew"):
    return sum(e["count"] for e in p["biological_events"]
               if e["op"] == "collection" and e["action"] == action)


class BiologyReviewTests(unittest.TestCase):
    def test_e9_exact_partition_cooldown(self):
        for split in (False, True):
            with self.subTest(split=split):
                r = cooldown_request(split)
                out = run_biology_simulation(r)
                self.assertEqual([collected(p) for p in out["periods"]], [3]*6)
                self.assertTrue(all(p["closing_heads"] == 18 for p in out["periods"]))
                self.assertTrue(all(len(p["groups"]) <= 4 for p in out["periods"]))
                materials_reconciled(r, out)

    def test_e8_same_state_cohorts_run_full_advertised_horizon(self):
        r = growth_request()
        out = run_biology_simulation(r)
        self.assertEqual(len(out["periods"]), 120)
        self.assertGreater(out["periods"][-1]["closing_heads"], 1000)
        self.assertLess(max(len(p["groups"]) for p in out["periods"]), 300)
        self.assertTrue(any(event["op"] == "cohort_merge" for p in out["periods"]
                            for event in p["biological_events"]))
        for p in out["periods"]:
            self.assertEqual(p["opening_heads"] + p["births"] - p["losses"]
                             - p["terminal_harvest_heads"], p["closing_heads"])
            self.assertLessEqual(p["closing_heads"], 100000)
        # Same inputs up to a prior horizon must produce byte-identical periods,
        # including all normalized identities and hash-chain receipts.
        self.assertEqual(run_biology_simulation(growth_request(18))["periods"], out["periods"][:18])

    def test_cooldown_does_not_move_reserved_or_pregnant_heads(self):
        r = cooldown_request(False)
        r["groups"] = [dict(cohort("f", "adult", "female", 8, 2), last_collections={})]
        s = r["species_rules"][0]
        s["reproduction"]["gestation_periods"] = 10
        r["pregnancies"] = [dict(id="known", female_group="f", male_group="absent-sire",
                male_lineage="male", offspring_lineage="new", females=2, reserved_females=0,
                conceived_period=0, due_period=10, source=source())]
        out = run_biology_simulation(r)
        pp = out["periods"]
        self.assertEqual([collected(p) for p in pp], [3, 1, 0, 3, 1, 0])
        for p in pp:
            self.assertEqual(sum(g["reserved"] for g in p["groups"]), 2)
            self.assertEqual(sum(g["count"] for g in p["groups"]), 8)
            self.assertEqual(sum(preg["females"] for preg in p["pregnancies"]), 2)
            by_id = {g["id"]: g for g in p["groups"]}
            for preg in p["pregnancies"]:
                self.assertFalse(by_id[preg["female_group"]].get("last_collections"))
                self.assertEqual(preg["male_group"], "absent-sire")

    def test_compaction_preserves_parent_references_and_mother_link(self):
        r = cooldown_request(True)
        r["periods"] = r["periods"][:1]
        r["species_rules"][0]["harvest_actions"][0]["max_heads_per_site_period"] = 0
        r["species_rules"][0]["reproduction"]["gestation_periods"] = 10
        for i,g in enumerate(r["groups"]):
            g["parent_groups"] = [f"parent-{i}"]
        r["pregnancies"] = [dict(id="p", female_group="herd-2", male_group="sire", male_lineage="male",
            offspring_lineage="new", females=1, reserved_females=0, conceived_period=0, due_period=10,source=source())]
        p = run_biology_simulation(r)["periods"][0]
        self.assertEqual(len(p["groups"]), 1)
        merged = p["groups"][0]
        self.assertEqual(merged["count"], 18)
        self.assertEqual(set(merged["parent_groups"]), {f"parent-{i}" for i in range(6)})
        self.assertEqual(p["pregnancies"][0]["female_group"], merged["id"])
        self.assertEqual(p["pregnancies"][0]["male_group"],"sire")
        self.assertIn("herd-2", p["pregnancies"][0]["conceived_female_groups"])
        self.assertTrue(any(e["op"] == "cohort_merge" for e in p["biological_events"]))

    def test_e12_acute_infection_is_from_survivors_not_total_opening_segment(self):
        p = zero_policy()
        p["breeding_enabled"] = False
        s = species("viviparous")
        s["diet"]["per_head"]["adult"] = "1"
        s["mortality"]["adult"] = dict(fed=".25", underfed="1")
        s["acute_diseases"] = [disease_rule(".5", quarantine=False)]
        r = req(expose(period(1)), species_rules=[s], stock_policies=[p],
                groups=[cohort("f", "adult", "female", 10)],
                opening_lots=[lot("feed-a", "feed", "8", unit="kg", replay=False)])
        out = run_biology_simulation(r)["periods"][0]
        cases = [e for e in out["biological_events"] if e["op"] == "acute_disease"]
        self.assertEqual([(e["at_risk"],e["infected"],e["deaths"]) for e in cases], [(6,6,3)])
        self.assertEqual(out["losses"], 7)
        self.assertEqual(out["closing_heads"], 3)

    def test_result_explicit_algorithm_version_and_hash(self):
        r = cooldown_request(False)
        out = run_biology_simulation(r)
        self.assertEqual(out["schema"], "tnp.economy.biology-simulation-result/2")
        self.assertEqual(out["simulation_algorithm"], "biology-v2")
        self.assertTrue(all(roll["coordinate"][0] == "biology-v2"
                            for p in out["periods"] for roll in p["rolls"]))
        self.assertEqual(out["result_hash"],canonical_hash({k:v for k,v in out.items() if k!="result_hash"}))
        self.assertEqual(run_biology_simulation(deepcopy(r)),out)
