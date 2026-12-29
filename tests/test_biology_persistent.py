"""Persistent fictional husbandry conditions and abstract inherited markers."""
from copy import deepcopy
from decimal import Decimal
import json
from pathlib import Path
import unittest

from baen_economy.biology_simulation import run_biology_simulation
from test_biology_refinements import materials_reconciled
from test_biology_simulation import cohort, family, period, policy, quantity, req, source
from test_materials_acceptance import evidence, lot


def stage_rate(v):
    return dict.fromkeys(("egg","juvenile","adult"),v)


def named(gid, sex, *, reserved=0, stage="adult", genotype=None):
    group=cohort(gid,stage,sex,1,reserved)
    group["individual_id"]=f"head-{gid}"
    if genotype is not None:
        group["genotype"]=genotype
    return group


def chronic(quarantine=True, fatality="0", recovery="0", treatment=True):
    d=dict(id="fantasy-condition",course="persistent_individual",source=source(),
           quarantine_required=quarantine,infection_rates=stage_rate("1"),
           untreated_fatality_rates=stage_rate(fatality),untreated_recovery_rates=stage_rate(recovery))
    if treatment:
        d["treatment"]=dict(source=source(),family="fictional-care",unit="each",eligible_grades=["G2"],
                             per_head="2",treated_fatality_rates=stage_rate("0"),treated_recovery_rates=stage_rate("1"))
    return d


def expose(row):
    row["chronic_disease_exposures"]=[dict(owner="collective",site="forge",species="fictional-species",
                                          disease="fantasy-condition",source=source(row["period"]))]
    return row


def treatment_plan(row, cap):
    row["treatment_plans"]=[dict(owner="collective",site="forge",species="fictional-species",
                                 disease="fantasy-condition",max_heads=cap,source=source(row["period"]))]
    return row


def illness(g):
    g["chronic_condition"]=dict(disease="fantasy-condition",onset_period=0,source=source())
    return g


def persistent(*periods, rule=None, groups=None, **kwargs):
    d=chronic() if rule is None else rule
    r=req(*periods,groups=groups if groups is not None else [named("f","female",reserved=1),named("m","male")],**kwargs)
    r["species_rules"][0]["reproduction"]["offspring_tracking"]="individual"
    r["species_rules"][0]["chronic_diseases"]=[d]
    for g in r["groups"]:g.setdefault("chronic_condition",None)
    if "treatment" in d:
        r["registry"].append(family("fictional-care","each","IN"))
        r["opening_lots"].append(lot("care-a","fictional-care","5",unit="each",reserve="1",replay=False))
    return r


def inherited(*periods, groups=None, **kwargs):
    if groups is None:
        groups=[named("f","female",reserved=1,genotype={"mark":["bright","bright"]}),
                named("m","male",reserved=1,genotype={"mark":["plain","plain"]})]
    r=req(*periods,groups=groups,**kwargs)
    rule=r["species_rules"][0]
    rule["reproduction"]["offspring_tracking"]="individual"
    rule["inheritance"]=dict(source=source(),loci=[dict(id="mark",alleles=["plain","bright"])])
    return r


class PersistentBiologyTests(unittest.TestCase):
    def test_checked_combined_fixture_preserves_exact_material_and_population_receipts(self):
        path=Path(__file__).resolve().parent.parent/"fixtures"/"biology"/"autonomous-persistent-synthetic.json"
        r=json.loads(path.read_text());out=run_biology_simulation(r)
        self.assertEqual(out["result_hash"],"b0f56b0fa0c36790a28bfbd2ee9c8b38ac3e37a1f905a018f8d45332a9ea606d")
        self.assertEqual([p["closing_heads"] for p in out["periods"]],[2,2,2,4,4,6])
        self.assertEqual([sum(s["active"] for s in p["chronic_status"]) for p in out["periods"]],[0,2,0,0,0,0])
        materials_reconciled(r,out)

    def test_persistent_onset_bounded_treatment_and_authorized_release(self):
        r=persistent(expose(period(1,held=True)),treatment_plan(period(2,held=True),1),
                     treatment_plan(period(3,held=True),2),period(4,release=True),stock_policies=[policy(["renew"])])
        before=deepcopy(r);out=run_biology_simulation(r);p=out["periods"]
        self.assertEqual(before,r)
        self.assertEqual([sum(s["active"] for s in x["chronic_status"]) for x in p],[2,1,0,0])
        self.assertEqual([quantity(x,"care-a") for x in p],["5","3","1","1"])
        self.assertEqual([x["losses"] for x in p],[0,0,0,0])
        self.assertTrue(all(not x["pregnancies"] for x in p[:3]))
        self.assertTrue(p[3]["pregnancies"])
        self.assertEqual(len([e for e in p[1]["biological_events"] if e["op"]=="chronic_treatment"]),1)
        self.assertTrue(all(g["id"]!="f" for g in p[1]["groups"] if "chronic_condition" in g))
        self.assertTrue(any(e.get("untreated_reason")=="treatment capacity" for e in p[1]["biological_events"]))
        self.assertEqual(run_biology_simulation(deepcopy(r)),out)
        self.assertFalse(out["canonical"]);self.assertFalse(out["ledger"]["postable"])
        materials_reconciled(r,out)
        r["periods"].append(period(5))
        self.assertEqual(run_biology_simulation(r)["periods"][:4],p)

    def test_active_quarantine_blocks_early_release_even_if_treatment_planned(self):
        r=persistent(expose(period(1,held=True)),treatment_plan(period(2,release=True),2))
        with self.assertRaisesRegex(ValueError,"continued hold"):
            run_biology_simulation(r)
        r["periods"][0]=expose(period(1))
        with self.assertRaisesRegex(ValueError,"exposure requires a site hold"):
            run_biology_simulation(r)
        r=persistent(period(1,held=True),groups=[illness(named("f","female")),named("m","male")])
        with self.assertRaisesRegex(ValueError,"opening chronic condition requires"):
            run_biology_simulation(r)

    def test_chronic_death_removes_pregnant_reserved_mother(self):
        r=persistent(period(1),expose(period(2)),period(3),rule=chronic(quarantine=False,fatality="1",treatment=False))
        p=run_biology_simulation(r)["periods"]
        self.assertEqual(sum(x["females"] for x in p[0]["pregnancies"]),1)
        self.assertTrue(any(e.get("reason")=="active chronic condition" for e in p[1]["blocked_deliveries"]))
        self.assertEqual(p[1]["births"],0)
        self.assertEqual(p[2]["losses"],2)
        self.assertEqual(p[2]["pregnancies"],[])
        self.assertEqual(p[2]["closing_heads"],0)
        self.assertEqual(p[2]["reserve_status"][0]["reserved"],0)
        self.assertEqual(p[2]["chronic_status"],[])

    def test_untreated_source_defined_recovery_without_guessed_treatment(self):
        r=persistent(expose(period(1)),period(2),rule=chronic(quarantine=False,recovery="1",treatment=False))
        p=run_biology_simulation(r)["periods"]
        self.assertFalse(p[0]["pregnancies"])
        self.assertEqual(sum(x["active"] for x in p[0]["chronic_status"]),2)
        self.assertEqual(p[1]["chronic_status"],[])
        self.assertTrue(p[1]["pregnancies"])
        self.assertEqual(sum(e["recovered"] for e in p[1]["biological_events"] if e["op"]=="chronic_progress"),2)
        self.assertFalse(any(e["op"]=="chronic_treatment" for x in p for e in x["biological_events"]))

    def test_treatment_stock_reservation_and_partial_course_do_not_spend(self):
        r=persistent(expose(period(1,held=True)),treatment_plan(period(2,held=True),2))
        r["opening_lots"][-1]["quantity"]="2.5" # only 1.5 available of 2 required
        out=run_biology_simulation(r);p=out["periods"][1]
        self.assertEqual(quantity(p,"care-a"),"2.5")
        self.assertEqual(sum(s["active"] for s in p["chronic_status"]),2)
        self.assertTrue(all(e.get("untreated_reason")=="treatment stock" for e in p["biological_events"]
                            if e["op"]=="chronic_progress"))
        self.assertEqual([v["stock_gap_at_attempt"] for v in p["treatment_report"]],["0.5","0.5"])
        self.assertFalse(any(e["op"]=="consume" and e["lot_id"]=="care-a" for e in p["materials_events"]))
        materials_reconciled(r,out)

    def test_treatment_arrival_finance_multiple_lots_and_protected_remainder(self):
        r=persistent(expose(period(1,held=True)),treatment_plan(period(2,held=True,arrivals=[{
            "id":"care-arrives","op":"receipt","source":source(2),"cost":"4","payer":"collective",
            "lot":lot("care-b","fictional-care","3",unit="each",p=2,replay=False)}]),2))
        r["opening_lots"][-1]["quantity"]="2" # 1 free; treatment must span lots
        out=run_biology_simulation(r);p=out["periods"][1]
        self.assertEqual(quantity(p,"care-a"),"1");self.assertEqual(quantity(p,"care-b"),"0")
        self.assertEqual(p["chronic_status"],[])
        debits=[e for e in p["materials_events"] if e["op"]=="consume" and e["lot_id"].startswith("care-")]
        self.assertEqual(len(debits),3)
        self.assertEqual(sum(Decimal(e["quantity"]) for e in debits),4)
        self.assertEqual(materials_reconciled(r,out)["periods"][1]["financial"]["paid"],"4")

    def test_chronic_active_head_cannot_produce_despite_no_quarantine(self):
        r=persistent(expose(period(1)),period(2),rule=chronic(quarantine=False,treatment=False),
                     groups=[named("f","female",reserved=1),named("m","male"),named("spare","female")],
                     stock_policies=[policy(["renew","cull"])])
        p=run_biology_simulation(r)["periods"]
        self.assertEqual([x["terminal_harvest_heads"] for x in p],[0,0])
        self.assertFalse(any(e["op"] in ("collection","terminal_harvest","mate") for x in p for e in x["biological_events"]))

    def test_explicit_contact_rate_is_limited_to_opening_same_site_cases(self):
        rule=chronic(quarantine=False,treatment=False)
        rule["infection_rates"]=dict(egg="1",juvenile="0",adult="0")
        rule["contact_exposure"]=dict(infection_rates=stage_rate("1"),source=source())
        outside=named("outside","male");outside["site"]="other"
        r=persistent(expose(period(1)),period(2),period(3),rule=rule,
                     groups=[named("f","female"),named("m","male"),named("egg","unsexed",stage="egg"),outside])
        p=policy();p["site"]="other";r["stock_policies"].append(p)
        for record in r["registry"]:record["sites"].append("other")
        result=run_biology_simulation(r)["periods"]
        self.assertEqual([sum(x["active"] for x in p["chronic_status"]) for p in result],[1,3,3])
        onset=[e for e in result[1]["biological_events"] if e["op"]=="chronic_onset"]
        self.assertEqual({e["group"] for e in onset},{"f","m"})
        self.assertTrue(all(e["exposure_mode"]=="within_site" and e["opening_active_cases"]==1 for e in onset))
        self.assertFalse(any("chronic_condition" in g for g in result[-1]["groups"] if g["id"]=="outside"))

    def test_explicit_exposure_precedes_contact_without_double_draw(self):
        rule=chronic(quarantine=False,treatment=False)
        rule["infection_rates"]=stage_rate("0")
        rule["contact_exposure"]=dict(infection_rates=stage_rate("1"),source=source())
        r=persistent(expose(period(1)),period(2),rule=rule,
                     groups=[illness(named("f","female")),named("m","male")])
        p=run_biology_simulation(r)["periods"]
        self.assertEqual([sum(x["active"] for x in x["chronic_status"]) for x in p],[1,2])
        onset=[v for v in p[0]["rolls"] if v["coordinate"][3] in ("chronic-onset","chronic-contact-onset")]
        self.assertEqual(len(onset),1);self.assertEqual(onset[0]["coordinate"][3],"chronic-onset")
        self.assertEqual(p[1]["treatment_report"],[])

    def test_chronic_rules_fail_closed_for_missing_identity_rates_and_duplicate_plans(self):
        r=persistent(expose(period(1,held=True)),treatment_plan(period(2,held=True),2))
        modifications=[lambda x:x["groups"][0].pop("individual_id"),
                       lambda x:x["groups"][0].update(count=2),
                       lambda x:x["groups"][0].pop("chronic_condition"),
                       lambda x:x["species_rules"][0]["reproduction"].update(offspring_tracking="cohort"),
                       lambda x:x["species_rules"][0]["chronic_diseases"][0]["infection_rates"].pop("egg"),
                       lambda x:x["species_rules"][0]["chronic_diseases"][0]["treatment"].update(family="unknown"),
                       lambda x:x["periods"][1]["treatment_plans"].append(deepcopy(x["periods"][1]["treatment_plans"][0])),
                       lambda x:x["periods"][1]["treatment_plans"][0].update(max_heads=101),
                       lambda x:x["periods"][0]["chronic_disease_exposures"].append(deepcopy(x["periods"][0]["chronic_disease_exposures"][0]))]
        for mutate in modifications:
            bad=deepcopy(r);mutate(bad)
            with self.assertRaises(ValueError):run_biology_simulation(bad)

    def test_actual_opening_requires_condition_and_treatment_and_inheritance_evidence(self):
        r=persistent(period(1,held=True),groups=[illness(named("f","female",reserved=1)),named("m","male")],
                     opening_basis="actual",opening_held_sites=["forge"])
        def convert(node):
            if isinstance(node,dict):
                if "source" in node:node["source"]=evidence(0,True)
                for value in node.values():convert(value)
            elif isinstance(node,list):
                for value in node:convert(value)
        convert(r)
        self.assertFalse(run_biology_simulation(r)["canonical"])
        for record in (r["species_rules"][0]["chronic_diseases"][0],
                       r["species_rules"][0]["chronic_diseases"][0]["treatment"],r["groups"][0]["chronic_condition"]):
            old=record["source"];record["source"]=source()
            with self.assertRaises(ValueError):run_biology_simulation(r)
            record["source"]=old
        contact=r["species_rules"][0]["chronic_diseases"][0]
        contact["contact_exposure"]=dict(infection_rates=stage_rate("0"),source=source())
        with self.assertRaises(ValueError):run_biology_simulation(r)
        contact["contact_exposure"]["source"]=evidence(0,True)
        self.assertFalse(run_biology_simulation(r)["canonical"])
        r=inherited(period(1),opening_basis="actual");convert(r)
        self.assertFalse(run_biology_simulation(r)["canonical"])
        r["species_rules"][0]["inheritance"]["source"]=source()
        with self.assertRaises(ValueError):run_biology_simulation(r)


class MarkerInheritanceTests(unittest.TestCase):
    def test_homozygous_parents_lifecycle_and_deterministic_marker_receipts(self):
        r=inherited(*(period(p) for p in range(1,6)))
        out=run_biology_simulation(r);p=out["periods"]
        eggs=[g for g in p[1]["groups"] if g["stage"]=="egg"]
        self.assertEqual(len(eggs),2)
        self.assertTrue(all(g["genotype"]=={"mark":["bright","plain"]} for g in eggs))
        ids={g["individual_id"] for g in eggs}
        for i in [1,2,4]:
            self.assertEqual({g["individual_id"] for g in p[i]["groups"] if g["individual_id"] in ids},ids)
            self.assertTrue(all(g["genotype"]=={"mark":["bright","plain"]} for g in p[i]["groups"] if g["individual_id"] in ids))
        rolls=[v for v in p[1]["rolls"] if v["coordinate"][3]=="inheritance"]
        self.assertEqual(len(rolls),4)
        self.assertEqual(len({tuple(v["coordinate"]) for v in rolls}),4)
        self.assertEqual(p[0]["pregnancies"][0]["parent_genotypes"],
                         {"mother":{"mark":["bright","bright"]},"father":{"mark":["plain","plain"]}})
        self.assertEqual(run_biology_simulation(deepcopy(r)),out)
        later=deepcopy(r);later["periods"].append(period(6))
        self.assertEqual(run_biology_simulation(later)["periods"][:5],p)

    def test_heterozygous_parents_generate_only_valid_pairs_for_many_seeds(self):
        groups=[named("f","female",genotype={"mark":["bright","plain"]}),
                named("m","male",genotype={"mark":["plain","bright"]})]
        r=inherited(period(1),period(2),groups=groups)
        seen=set()
        for seed in range(40):
            r["seed"]=str(seed)
            p=run_biology_simulation(r)["periods"][1]
            seen.update(tuple(g["genotype"]["mark"]) for g in p["groups"] if g["stage"]=="egg")
        self.assertEqual(seen,{("bright","bright"),("bright","plain"),("plain","plain")})
        reordered=deepcopy(r);reordered["groups"][0]["genotype"]["mark"].reverse()
        self.assertEqual(run_biology_simulation(reordered)["periods"],run_biology_simulation(r)["periods"])

    def test_sire_selection_is_limited_to_qualified_crosses_and_capacity(self):
        groups=[named("f","female",genotype={"mark":["bright","plain"]}),
                named("a","male",genotype={"mark":["plain","plain"]}),
                named("z","male",genotype={"mark":["bright","bright"]})]
        r=inherited(period(1),period(2),groups=groups)
        r["stock_policies"][0]["preferred_sire_markers"]=[dict(locus="mark",allele="bright")]
        p=run_biology_simulation(r)["periods"]
        self.assertEqual(p[0]["pregnancies"][0]["male_group"],"z")
        self.assertTrue(all("bright" in g["genotype"]["mark"] for g in p[1]["groups"] if g["stage"]=="egg"))
        r["groups"][2]["lineage"]="unapproved"
        self.assertEqual(run_biology_simulation(r)["periods"][0]["pregnancies"][0]["male_group"],"a")

    def test_opening_pregnancy_frozen_paternal_genotype_even_if_sire_absent(self):
        f=named("f","female",reserved=1,genotype={"mark":["bright","bright"]})
        p=dict(id="old-pregnancy",female_group="f",male_group="absent-father",male_lineage="male",
               offspring_lineage="new",females=1,reserved_females=1,conceived_period=0,due_period=1,source=source(),
               parent_individual_ids=["head-f","head-absent-father"],
               parent_genotypes={"mother":{"mark":["bright","bright"]},"father":{"mark":["plain","plain"]}})
        r=inherited(period(1),groups=[f],pregnancies=[p])
        closing=run_biology_simulation(r)["periods"][0]
        self.assertEqual(closing["births"],2)
        self.assertTrue(all(g["genotype"]=={"mark":["bright","plain"]} for g in closing["groups"] if g["stage"]=="egg"))
        no_snapshot=deepcopy(r);no_snapshot["pregnancies"][0].pop("parent_genotypes")
        with self.assertRaises(ValueError):run_biology_simulation(no_snapshot)
        bad=deepcopy(r);bad["pregnancies"][0]["parent_genotypes"]["mother"]["mark"]=["plain","plain"]
        with self.assertRaises(ValueError):run_biology_simulation(bad)
        wrong=deepcopy(r);wrong["groups"].append(named("absent-father","male",genotype={"mark":["bright","bright"]}))
        with self.assertRaises(ValueError):run_biology_simulation(wrong)

    def test_inheritance_invalid_missing_or_unsourced_marker_inputs_fail_closed(self):
        r=inherited(period(1))
        modifications=[lambda x:x["groups"][0].pop("genotype"),
                       lambda x:x["groups"][0].pop("individual_id"),
                       lambda x:x["groups"][0]["genotype"].update(mark=["unknown","plain"]),
                       lambda x:x["species_rules"][0]["reproduction"].update(offspring_tracking="cohort"),
                       lambda x:x["species_rules"][0]["inheritance"]["loci"][0].update(alleles=["plain","plain"]),
                       lambda x:x["species_rules"][0]["inheritance"].update(source=source(1)),
                       lambda x:x["stock_policies"][0].update(preferred_sire_markers=[dict(locus="mark",allele="unlisted")])]
        for mutate in modifications:
            bad=deepcopy(r);mutate(bad)
            with self.assertRaises(ValueError):run_biology_simulation(bad)


if __name__=="__main__":
    unittest.main()
