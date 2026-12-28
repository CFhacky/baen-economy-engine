"""Synthetic acceptance of optional nutrition, pedigree and husbandry refinements."""
from copy import deepcopy
from decimal import Decimal
import json
from pathlib import Path
import unittest

from baen_economy.biology_simulation import run_biology_simulation
from baen_economy.materials import run_materials
from test_biology_simulation import cohort, family, period, policy, quantity, req, source
from test_materials_acceptance import evidence, lot, month, request


def multi_component(r, quantity="2"):
    rule = r["species_rules"][0]
    rule["diets"] = [
        dict(rule.pop("diet"),source=source()),
        dict(family="water",unit="litre",eligible_grades=["G2"],
             per_head=dict(egg="0",juvenile=".5",adult="1"), source=source()),
    ]
    r["registry"].append(family("water","litre","IN"))
    r["opening_lots"].append(lot("water-a","water",quantity,unit="litre",replay=False))
    return r


def disease_rule(fatality="1", quarantine=True):
    return dict(id="synthetic-acute",course="acute_in_period",quarantine_required=quarantine,
                infection_rates=dict.fromkeys(("egg","juvenile","adult"),"1"),
                case_fatality_rates=dict.fromkeys(("egg","juvenile","adult"),fatality),source=source())


def expose(row):
    row["disease_exposures"] = [dict(owner="collective",site="forge",species="fictional-species",
                                     disease="synthetic-acute",source=source(row["period"]))]
    return row


def materials_reconciled(r, result):
    mr=request(*(month(p["period"],p["materials_events"],replay=False) for p in result["periods"]),
               replay=False,scope=r["scope"],seed=r["seed"],registry=r["registry"],opening_lots=r["opening_lots"])
    m=run_materials(mr)
    for b,p in zip(result["periods"],m["periods"]):
        assert {l["id"]:(l["quantity"],l["reserved"]) for l in b["lots"]} == {
            l["id"]:(l["quantity"],l["reserved"]) for l in p["state"]["lots"]}
    return m


class BiologicalRefinementTests(unittest.TestCase):
    def test_all_diet_components_required_and_keep_quantities_separate(self):
        r=multi_component(req(period(1)))
        result=run_biology_simulation(r)
        p=result["periods"][0]
        self.assertEqual(quantity(p,"feed-a"),"92")
        self.assertEqual(quantity(p,"water-a"),"0")
        self.assertEqual(sum(f["fully_fed"] for f in p["feed"]),2)
        self.assertEqual(sum(x["females"] for x in p["pregnancies"]),1)
        self.assertEqual(p["feed_totals"],[
            dict(owner="collective",site="forge",family="feed",unit="kg",required="8",consumed="8",shortage="0"),
            dict(owner="collective",site="forge",family="water",unit="litre",required="4",consumed="2",shortage="2")])
        self.assertTrue(all(len(f["components"])==2 for f in p["feed"]))
        self.assertEqual(len({e["id"] for e in p["materials_events"]}),len(p["materials_events"]))
        materials_reconciled(r,result)

    def test_second_component_arrival_is_costed_and_funds_not_invented(self):
        arrival=dict(id="water-delivery",op="receipt",source=source(1),
                     lot=lot("water-b","water","2",unit="litre",p=1,replay=False),
                     cost="6",payer="collective")
        r=multi_component(req(period(1,arrivals=[arrival])))
        result=run_biology_simulation(r)
        self.assertEqual(sum(f["fully_fed"] for f in result["periods"][0]["feed"]),4)
        m=materials_reconciled(r,result)
        self.assertEqual(m["periods"][0]["financial"]["paid"],"6")

    def test_multi_component_rejects_duplicate_unknown_and_inconsistent_shapes(self):
        r=multi_component(req(period(1)))
        for modify in (
            lambda x:x["species_rules"][0]["diets"].append(deepcopy(x["species_rules"][0]["diets"][0])),
            lambda x:x["species_rules"][0]["diets"][1].update(family="not-qualified"),
            lambda x:x["species_rules"][0].update(diet=x["species_rules"][0]["diets"][0]),
            lambda x:x["species_rules"][0]["diets"][1].update(source=source(2)),
        ):
            bad=deepcopy(r);modify(bad)
            with self.assertRaises(ValueError):
                run_biology_simulation(bad)

    def test_season_only_restricts_conception_not_existing_gestation(self):
        r=req(*(period(p) for p in range(1,5)))
        r["species_rules"][0]["reproduction"]["season"]=dict(cycle_periods=3,origin_period=0,
                                                               mating_offsets=[2],source=source())
        pp=run_biology_simulation(r)["periods"]
        self.assertEqual(pp[0]["pregnancies"],[])
        self.assertEqual(sum(p["females"] for p in pp[1]["pregnancies"]),2)
        self.assertEqual(pp[2]["births"],4)
        self.assertFalse(any(e["op"]=="mate" for p in (pp[0],pp[2],pp[3]) for e in p["biological_events"]))
        self.assertTrue(any(e.get("reason")=="breeding season" for e in pp[0]["biological_events"]))

    def test_individual_offspring_and_explicit_traits_persist_through_stage_transitions(self):
        f=cohort("f","adult","female",1,1)
        m=cohort("m","adult","male",1,1)
        f.update(individual_id="f-individual",parent_individual_ids=["f-dam","f-sire"])
        m.update(individual_id="m-individual",parent_individual_ids=["m-dam","m-sire"])
        r=req(*(period(p) for p in range(1,6)),groups=[f,m])
        rule=r["species_rules"][0]
        rule["reproduction"].update(offspring_tracking="individual",require_known_unrelated_individuals=True)
        rule["lineage_traits"]=[dict(lineage="new",traits={"coat":"striped","growth":"rapid"},source=source())]
        out=run_biology_simulation(r)
        eggs=[g for g in out["periods"][1]["groups"] if g["stage"]=="egg"]
        self.assertEqual(len(eggs),2)
        self.assertTrue(all(g["count"]==1 for g in eggs))
        ids={g["individual_id"] for g in eggs}
        self.assertEqual(len(ids),2)
        self.assertEqual(sum(g["reserved"] for g in eggs),1)
        for tick,stage in ((1,"egg"),(2,"juvenile"),(4,"adult")):
            individuals=[g for g in out["periods"][tick]["groups"] if g.get("individual_id") in ids]
            self.assertEqual({g["individual_id"] for g in individuals},ids)
            self.assertTrue(all(g["stage"]==stage and g["lineage_traits"]["traits"]=={"coat":"striped","growth":"rapid"}
                                and g["parent_individual_ids"]==["f-individual","m-individual"] for g in individuals))
        self.assertEqual(run_biology_simulation(deepcopy(r)),out)

    def test_named_individuals_do_not_hide_multiple_bodies_or_duplicate_ids(self):
        r=req(period(1))
        r["groups"][0]["individual_id"]="f-id"
        with self.assertRaises(ValueError):
            run_biology_simulation(r)
        r["groups"][0].update(count=1,individual_id="same")
        r["groups"][1]["individual_id"]="same"
        with self.assertRaises(ValueError):
            run_biology_simulation(r)

    def test_optional_pedigree_guard_blocks_siblings_parent_child_and_missing_identity(self):
        f=cohort("f","adult","female",1,1)
        m=cohort("m","adult","male",1,1)
        f.update(individual_id="f-id",parent_individual_ids=["shared-parent","other-f"])
        m.update(individual_id="m-id",parent_individual_ids=["shared-parent","other-m"])
        r=req(period(1),groups=[f,m])
        r["species_rules"][0]["reproduction"]["require_known_unrelated_individuals"]=True
        for parents,reason in ((["shared-parent","other-m"],"known parent-child or sibling pairing"),
                               (["f-id","other-m"],"known parent-child or sibling pairing"),
                               (["other-m"],"insufficient individual pedigree")):
            m["parent_individual_ids"]=parents
            p=run_biology_simulation(r)["periods"][0]
            self.assertEqual(p["pregnancies"],[])
            self.assertTrue(any(e.get("reason")==reason for e in p["biological_events"]))
        m["parent_individual_ids"]=["m-sire","m-dam"]
        self.assertEqual(sum(x["females"] for x in run_biology_simulation(r)["periods"][0]["pregnancies"]),1)

    def test_selective_breeding_uses_sourced_preference_not_unqualified_cross(self):
        f=cohort("f","adult","female",1,1)
        male_a=cohort("a-m","adult","male",1,1,lineage="male")
        male_b=cohort("z-m","adult","male",1,1,lineage="premium-male")
        r=req(period(1),period(2),groups=[f,male_a,male_b])
        r["species_rules"][0]["reproduction"]["pairings"].append(
            dict(female_lineage="female",male_lineage="premium-male",offspring_lineage="preferred",source=source()))
        r["stock_policies"][0]["preferred_offspring_lineages"]=["preferred"]
        p=run_biology_simulation(r)["periods"]
        self.assertEqual(p[0]["pregnancies"][0]["male_group"],"z-m")
        self.assertTrue(all(g["lineage"]=="preferred" for g in p[1]["groups"] if g["stage"]=="egg"))
        r["stock_policies"][0]["preferred_offspring_lineages"]=["unapproved"]
        with self.assertRaises(ValueError):
            run_biology_simulation(r)

    def test_acute_disease_deaths_conserve_reserves_and_existing_pregnancies(self):
        r=req(period(1),expose(period(2,held=True)),stock_policies=[policy(["renew"])])
        r["species_rules"][0]["acute_diseases"]=[disease_rule()]
        pp=run_biology_simulation(r)["periods"]
        self.assertTrue(pp[0]["pregnancies"])
        p=pp[1]
        self.assertEqual(p["losses"],4)
        self.assertEqual(p["pregnancies"],[])
        self.assertEqual(p["closing_heads"],0)
        self.assertEqual(p["births"],0)
        self.assertEqual(sum(e["deaths"] for e in p["biological_events"] if e["op"]=="acute_disease"),4)
        self.assertEqual(p["reserve_status"][0]["reserved"],0)

    def test_required_disease_quarantine_cannot_be_ignored_or_silently_released(self):
        r=req(expose(period(1,held=False)))
        r["species_rules"][0]["acute_diseases"]=[disease_rule("0")]
        with self.assertRaises(ValueError):run_biology_simulation(r)
        r["periods"]=[expose(period(1,held=True)),period(2)]
        with self.assertRaises(ValueError):run_biology_simulation(r)
        r["periods"][1]=period(2,release=True)
        p=run_biology_simulation(r)["periods"]
        self.assertEqual(p[0]["losses"],0)
        self.assertFalse(p[0]["pregnancies"])
        self.assertEqual(sum(e["recovered"] for e in p[0]["biological_events"] if e["op"]=="acute_disease"),4)
        self.assertTrue(p[1]["pregnancies"])
        r["periods"][0]["disease_exposures"].append(deepcopy(r["periods"][0]["disease_exposures"][0]))
        with self.assertRaises(ValueError):run_biology_simulation(r)

    def test_renewable_recovery_age_yields_and_exact_material_debits(self):
        r=req(period(1),period(2),period(3),stock_policies=[policy(["renew"])])
        rule=r["species_rules"][0]
        rule["reproduction"]["pairings"]=[]
        action=rule["harvest_actions"][0]
        action["cooldown_periods"]=2
        action["outputs"][0]["adult_age_yields"]=[
            dict(min_adult_periods=1,per_head=".75",source=source()),
            dict(min_adult_periods=3,per_head="1.25",source=source())]
        with self.assertRaises(ValueError):run_biology_simulation(r)
        for g in r["groups"]:
            g["last_collections"]={}
        out=run_biology_simulation(r)
        pp=out["periods"]
        collected=[sum(Decimal(e["lot"]["quantity"]) for e in p["materials_events"] if e["op"]=="harvest_observed")
                   for p in pp]
        self.assertEqual(collected,[Decimal("1.5"),0,Decimal("2.5")])
        self.assertTrue(any(e["op"]=="collection_recovering" for e in pp[1]["biological_events"]))
        self.assertTrue(all("biological_yield_source" in e for p in pp for e in p["materials_events"]
                            if e["op"]=="harvest_observed"))
        materials_reconciled(r,out)

    def test_expiry_disposes_free_feed_before_care_without_touching_reservations(self):
        a=dict(id="feed-delivery",op="receipt",source=source(1),
               lot=lot("feed-b","feed","10",unit="kg",p=1,replay=False),cost="4",payer="collective")
        p1=period(1,arrivals=[a]);p1["feed_expiries"]=[dict(lot_id="feed-b",expiry_period=2,source=source(1))]
        r=req(p1,period(2),opening_feed_expiries=[dict(lot_id="feed-a",expiry_period=1,source=source())])
        out=run_biology_simulation(r)
        pp=out["periods"]
        self.assertEqual([quantity(p,"feed-a") for p in pp],["5","5"])
        self.assertEqual([quantity(p,"feed-b") for p in pp],["2","0"])
        self.assertEqual([sum(Decimal(e["quantity"]) for e in p["materials_events"] if e["op"]=="discard")
                          for p in pp],[95,2])
        self.assertTrue(all(p["requires_adjudication"] and p["expiry_exceptions"] for p in pp))
        materials_reconciled(r,out)
        r["periods"].append(period(3))
        self.assertEqual(run_biology_simulation(r)["periods"][:2],pp)

    def test_actual_opening_extensions_require_static_source_authority(self):
        r=multi_component(req(period(1),opening_basis="actual"))
        rule=r["species_rules"][0]
        rule["lineage_traits"]=[dict(lineage="new",traits={"coat":"striped"},source=source())]
        rule["acute_diseases"]=[disease_rule()]
        rule["reproduction"]["season"]=dict(cycle_periods=3,origin_period=0,mating_offsets=[1],source=source())
        rule["harvest_actions"][0]["outputs"][0]["adult_age_yields"]=[
            dict(min_adult_periods=1,per_head="3",source=source())]
        r["opening_feed_expiries"]=[dict(lot_id="feed-a",expiry_period=5,source=source())]
        def convert(node):
            if isinstance(node,dict):
                if "source" in node:node["source"]=evidence(0,True)
                for value in node.values():convert(value)
            elif isinstance(node,list):
                for value in node:convert(value)
        convert(r)
        self.assertFalse(run_biology_simulation(r)["canonical"])
        for record in (rule["diets"][1],rule["lineage_traits"][0],rule["acute_diseases"][0],
                       rule["reproduction"]["season"],rule["harvest_actions"][0]["outputs"][0]["adult_age_yields"][0],
                       r["opening_feed_expiries"][0]):
            original=record["source"]
            record["source"]=source()
            with self.assertRaises(ValueError):run_biology_simulation(r)
            record["source"]=original

    def test_legacy_fixture_hash_unchanged_and_extended_fixture_materials_reconcile(self):
        fixtures=Path(__file__).resolve().parent.parent/"fixtures"/"biology"
        r=json.loads((fixtures/"autonomous-synthetic.json").read_text())
        self.assertEqual(run_biology_simulation(r)["result_hash"],
                         "0041e2978d843e979d64902f516565bb23e1dc8e45c3fbc3fd7a48ef71246aff")
        r=json.loads((fixtures/"autonomous-refined-synthetic.json").read_text())
        result=run_biology_simulation(r)
        self.assertEqual([p["closing_heads"] for p in result["periods"]],[4,4,6,6,8,8])
        materials_reconciled(r,result)

    def test_expiry_never_applied_to_unknown_or_unreceived_lots(self):
        r=req(period(1),opening_feed_expiries=[dict(lot_id="unknown",expiry_period=1,source=source())])
        with self.assertRaises(ValueError):run_biology_simulation(r)
        r["opening_feed_expiries"]=[]
        r["periods"][0]["feed_expiries"]=[dict(lot_id="feed-a",expiry_period=1,source=source(1))]
        with self.assertRaises(ValueError):run_biology_simulation(r)


if __name__=="__main__":
    unittest.main()
