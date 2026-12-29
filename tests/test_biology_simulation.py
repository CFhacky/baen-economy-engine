"""Synthetic black-box autonomous biology and materials integration tests."""
from copy import deepcopy
import unittest
from decimal import Decimal

from baen_economy.biology_simulation import SCHEMA, run_biology_simulation
from baen_economy.materials import run_materials
from baen_economy.operator_codec import canonical_hash
from test_materials_acceptance import evidence, lot, month, request


def source(p=0):
    return evidence(p,False)


def cohort(gid,stage,sex,count,reserved=0,lineage=None,stage_since=0):
    return dict(id=gid,owner="collective",site="forge",species="fictional-species",stage=stage,
                sex=sex,lineage=lineage or sex,count=count,reserved=reserved,stage_since=stage_since,source=source())


def family(name,unit,flow,release="C1"):
    return dict(family=name,status="qualified",source=source(),owners=["collective"],sites=["forge"],
                units=[unit],flows=[flow],grades=["G2"],releases=[release],qualification="synthetic-only")


def species(kind="oviparous"):
    return dict(species="fictional-species",source=source(),egg_periods=1 if kind=="oviparous" else 0,
                juvenile_periods=2,adult_periods=None,
                reproduction=dict(kind=kind,gestation_periods=1,offspring_per_mother=2,male_capacity=2,
                                  conception_rate="1",female_fraction=".5",offspring_reserve_fraction=".5",
                                  allow_underfed_birth=False,pairings=[
                                      dict(female_lineage="female",male_lineage="male",
                                           offspring_lineage="new",source=source())]),
                diet=dict(family="feed",unit="kg",eligible_grades=["G2"],
                          per_head=dict(egg="0",juvenile="1",adult="2")),
                mortality={stage:dict(fed="0",underfed="0") for stage in ("egg","juvenile","adult")},
                harvest_actions=[
                    dict(id="renew",kind="renewable",max_heads_per_site_period=3,eligible_sexes=["female","male"],
                         source=source(),outputs=[dict(family="fiber",unit="g",flow="RN",grade="G2",
                                                       release="C1",per_head=".5")]),
                    dict(id="cull",kind="terminal",max_heads_per_site_period=4,eligible_sexes=["female","male"],
                         source=source(),outputs=[dict(family="hide",unit="kg",flow="FR",grade="G2",
                                                       release="C1",per_head="2"),
                                                  dict(family="bone",unit="each",flow="BY",grade="G2",
                                                       release="C3",per_head="1")])
                ])


def policy(actions=()):
    return dict(owner="collective",site="forge",species="fictional-species",source=source(),
                min_adults=2,min_adult_females=1,min_adult_males=1,min_reserved_adults=1,
                max_heads=100,max_mating_females=50,breeding_enabled=True,
                harvest_actions=list(actions))


def period(p,held=False,arrivals=(),release=False):
    return dict(period=p,source=source(p),held_sites=["forge"] if held else [],arrivals=list(arrivals),
                hold_releases=[dict(site="forge",authorization="synthetic release approval",
                                     independent_assay="synthetic assay",source=source(p))] if release else [])


def req(*periods,**fields):
    return dict(dict(schema=SCHEMA,mode="preview",scope="synthetic-biology",seed="fixed",
                     opening_period=0,opening_basis="scenario",opening_held_sites=[],source=source(),species_rules=[species()],
                     stock_policies=[policy()],groups=[cohort("f","adult","female",3,1),
                                                     cohort("m","adult","male",1,1)],
                     pregnancies=[],opening_lots=[lot("feed-a","feed","100",unit="kg",reserve="5",replay=False)],
                     registry=[family("feed","kg","IN"),family("fiber","g","RN"),
                               family("hide","kg","FR"),family("bone","each","BY","C3")],
                     periods=list(periods)),**fields)


def quantity(row,lid):
    return next(l["quantity"] for l in row["lots"] if l["id"]==lid)


class AutonomousBiologyTests(unittest.TestCase):
    def test_egg_lifecycle_mating_capacity_and_finite_feed(self):
        # Only two of three females can mate with one capacity-two male.
        # Two females lay four eggs in month two. Remaining mother mates
        # in month two. Four eggs hatch in month three; juveniles mature in five.
        r=req(*(period(p) for p in range(1,6)))
        before=deepcopy(r)
        out=run_biology_simulation(r)
        self.assertEqual(r,before)
        pp=out["periods"]
        self.assertEqual(len(pp[0]["pregnancies"]),2) # reserved and unreserved segments
        self.assertEqual(sum(p["females"] for p in pp[0]["pregnancies"]),2)
        self.assertEqual(pp[0]["births"],0)
        self.assertEqual(pp[1]["births"],4)
        self.assertEqual(sum(g["count"] for g in pp[1]["groups"] if g["stage"]=="egg"),4)
        self.assertTrue(any(e["op"]=="hatch" for e in pp[2]["biological_events"]))
        self.assertFalse(any(e["op"]=="mature" for p in pp[:4] for e in p["biological_events"]))
        self.assertTrue(any(e["op"]=="mature" for e in pp[4]["biological_events"]))
        self.assertEqual([quantity(p,"feed-a") for p in pp],["92","84","76","64","50"])
        for p in pp:
            self.assertEqual(p["opening_heads"]+p["births"]-p["losses"]-p["terminal_harvest_heads"],p["closing_heads"])
        self.assertEqual(run_biology_simulation(deepcopy(r)),out)
        self.assertEqual(out["result_hash"],canonical_hash({k:v for k,v in out.items() if k!="result_hash"}))
        self.assertFalse(out["canonical"]);self.assertFalse(out["campaign_time_advanced"])
        self.assertFalse(out["ledger"]["postable"]);self.assertFalse(out["notion"]["write_attempted"])

    def test_stochastic_rounding_and_horizon_do_not_reroll(self):
        r=req(period(1),period(2))
        r["species_rules"][0]["reproduction"]["conception_rate"]=".375"
        r["species_rules"][0]["mortality"]["adult"]["fed"]=".125"
        r["species_rules"][0]["mortality"]["adult"]["underfed"]=".25"
        a=run_biology_simulation(r)["periods"]
        r["periods"].append(period(3))
        b=run_biology_simulation(r)["periods"]
        self.assertEqual(a,b[:2])
        for roll in (v for p in b for v in p["rolls"]):
            self.assertGreaterEqual(roll["count"],0)
            self.assertLessEqual(roll["count"],roll["population"])

    def test_hold_keeps_feeding_but_blocks_reproduction_and_harvest(self):
        r=req(period(1),period(2,True),period(3,release=True),stock_policies=[policy(["renew"])])
        p=run_biology_simulation(r)["periods"]
        self.assertEqual(p[1]["births"],0)
        self.assertEqual(quantity(p[1],"feed-a"),"84")
        self.assertTrue(any(e["op"]=="delivery_blocked" for e in p[1]["biological_events"]))
        self.assertTrue(any(e["op"]=="harvest_blocked" for e in p[1]["biological_events"]))
        self.assertFalse(any(e["op"] in {"mate","collection","terminal_harvest"} for e in p[1]["biological_events"]))
        self.assertEqual(p[2]["births"],4)

    def test_feed_priority_shortage_and_reserve_cannot_be_eaten(self):
        r=req(period(1),period(2),opening_lots=[lot("feed-a","feed","9",unit="kg",reserve="5",replay=False)])
        out=run_biology_simulation(r)["periods"]
        self.assertEqual(quantity(out[0],"feed-a"),"5")
        self.assertEqual(quantity(out[1],"feed-a"),"5")
        self.assertEqual(sum(int(f["fully_fed"]) for f in out[0]["feed"]),2)
        self.assertTrue(all(f["fully_fed"]==0 for f in out[0]["feed"] if not f["reserved"]))
        self.assertEqual(sum(p["females"] for p in out[0]["pregnancies"]),1)
        self.assertEqual(out[1]["births"],0)
        self.assertTrue(any(f["shortage"]!="0" for f in out[1]["feed"]))
        self.assertEqual(out[0]["feed_totals"],[dict(owner="collective",site="forge",family="feed",
            unit="kg",required="8",consumed="4",shortage="4")])
        self.assertTrue(any(e["op"]=="delivery_blocked" for e in out[1]["biological_events"]))

    def test_natural_mortality_can_destroy_reserve_and_pregnancy(self):
        r=req(period(1),period(2),opening_lots=[lot("feed-a","feed","8",unit="kg",replay=False)],
              stock_policies=[policy(["renew"])])
        r["species_rules"][0]["mortality"]["adult"]["underfed"]="1"
        p=run_biology_simulation(r)["periods"]
        self.assertEqual(p[1]["losses"],4)
        self.assertEqual(p[1]["closing_heads"],0)
        self.assertEqual(p[1]["pregnancies"],[])
        self.assertFalse(p[1]["reserve_status"][0]["satisfied"])
        self.assertEqual(p[1]["births"],0)
        self.assertEqual(p[1]["terminal_harvest_heads"],0)

    def test_live_birth_has_no_egg_stage(self):
        r=req(period(1),period(2),species_rules=[species("viviparous")])
        p=run_biology_simulation(r)["periods"]
        self.assertEqual(p[1]["births"],4)
        self.assertFalse(any(g["stage"]=="egg" for g in p[1]["groups"]))
        self.assertEqual(sum(g["count"] for g in p[1]["groups"] if g["stage"]=="juvenile"),4)
        self.assertEqual(sum(g["reserved"] for g in p[1]["groups"] if g["stage"]=="juvenile"),2)

    def test_no_unapproved_lineage_mating_and_no_unsexed_breeder_capacity(self):
        for altered in (dict(lineage="unknown-kin"),dict(sex="unsexed")):
            r=req(period(1))
            r["groups"][1].update(altered)
            p=run_biology_simulation(r)["periods"][0]
            self.assertEqual(p["pregnancies"],[])

    def test_terminal_harvest_bounded_by_site_floors_and_one_carcass_multiple_outputs(self):
        r=req(period(1),stock_policies=[policy(["renew","cull"])],
              groups=[cohort("f","adult","female",4,1),cohort("m","adult","male",4,1)])
        # No pairing authorization so all unreserved heads can be harvested.
        r["species_rules"][0]["reproduction"]["pairings"]=[]
        p=run_biology_simulation(r)["periods"][0]
        self.assertEqual(p["terminal_harvest_heads"],4)
        self.assertEqual(p["closing_heads"],4)
        self.assertEqual(sum(g["reserved"] for g in p["groups"]),2)
        self.assertTrue(p["reserve_status"][0]["satisfied"])
        fiber=sum(Decimal(l["quantity"]) for l in p["lots"] if l["family"]=="fiber")
        hide=sum(int(l["quantity"]) for l in p["lots"] if l["family"]=="hide")
        bone=sum(int(l["quantity"]) for l in p["lots"] if l["family"]=="bone")
        self.assertEqual((fiber,hide,bone),(Decimal("1.5"),8,4))
        self.assertTrue(all(l["quantity"]==l["reserved"] for l in p["lots"] if l["family"]=="bone"))
        recover=[e for e in p["materials_events"] if e["op"]=="recover"]
        self.assertEqual(len({(e["recovery_record"],e["lot"]["family"]) for e in recover}),len(recover))
        # Second scenario: strict sex floors permit only one terminal animal.
        r["stock_policies"][0].update(min_adults=7,min_adult_females=4,min_adult_males=3)
        p=run_biology_simulation(r)["periods"][0]
        self.assertEqual(p["terminal_harvest_heads"],1)
        self.assertEqual(p["reserve_status"][0]["female"],4)
        self.assertEqual(p["reserve_status"][0]["male"],3)

    def test_materials_engine_reconciles_arrival_consumption_harvest_and_cost(self):
        delivery=dict(id="feed-delivery",op="receipt",source=source(2),
                      lot=lot("feed-b","feed","12",unit="kg",p=2,replay=False),cost="24",payer="collective")
        r=req(period(1),period(2,arrivals=[delivery]),stock_policies=[policy(["renew","cull"])],
              opening_lots=[lot("feed-a","feed","20",unit="kg",reserve="5",replay=False)])
        r["species_rules"][0]["reproduction"]["pairings"]=[]
        preview=run_biology_simulation(r)
        mr=request(*(month(p["period"],p["materials_events"],replay=False) for p in preview["periods"]),
                   replay=False,scope=r["scope"],seed=r["seed"],registry=r["registry"],opening_lots=r["opening_lots"])
        m=run_materials(mr)
        for b,p in zip(preview["periods"],m["periods"]):
            self.assertEqual({l["id"]:(l["quantity"],l["reserved"]) for l in b["lots"]},
                             {l["id"]:(l["quantity"],l["reserved"]) for l in p["state"]["lots"]})
        self.assertEqual(m["periods"][1]["financial"]["paid"],"24")
        self.assertEqual(m["periods"][1]["state"]["cash"]["free"],"976.00")

    def test_evidence_fail_closed_including_missing_species_and_projections(self):
        for modify in (lambda r:r.update(mode="replay"),
                       lambda r:r["species_rules"].clear(),
                       lambda r:r["registry"][0].update(status="unavailable",reason="no verified figure"),
                       lambda r:r["species_rules"][0]["source"].update(period=2),
                       lambda r:r["species_rules"][0]["diet"].update(per_head={"adult":"2"}),
                       lambda r:r["species_rules"][0]["mortality"]["adult"].update(fed=0.1),
                       lambda r:r["groups"][0].update(reserved=4)):
            r=req(period(1));modify(r)
            with self.subTest(modify=modify),self.assertRaises((ValueError,KeyError,TypeError)):
                run_biology_simulation(r)
        r=req(period(1))
        r["periods"][0]["source"]=evidence(1,True)
        out=run_biology_simulation(r)
        self.assertTrue(all(e["source"]["authority"]=="projection" for e in out["periods"][0]["materials_events"]))

    def test_actual_opening_requires_current_actual_census_and_authoritative_rules(self):
        r=req(period(1),opening_basis="actual")
        with self.assertRaises(ValueError): run_biology_simulation(r)
        def convert(node):
            if isinstance(node,dict):
                if "source" in node: node["source"]=evidence(0,True)
                for v in node.values():convert(v)
            elif isinstance(node,list):
                for v in node:convert(v)
        convert(r)
        out=run_biology_simulation(r)
        self.assertEqual(out["opening_basis"],"actual")
        self.assertFalse(out["canonical"])
        self.assertTrue(all(e["source"]["authority"]=="projection" for e in out["periods"][0]["materials_events"]))
        r["species_rules"][0]["source"]=source()
        with self.assertRaises(ValueError):run_biology_simulation(r)

    def test_site_capacity_and_breeding_ceiling_prevent_overcommit(self):
        r=req(period(1),period(2))
        r["stock_policies"][0].update(max_heads=6,max_mating_females=1)
        p=run_biology_simulation(r)["periods"]
        self.assertEqual(sum(x["females"] for x in p[0]["pregnancies"]),1)
        self.assertEqual(p[1]["closing_heads"],6)
        self.assertTrue(p[1]["reserve_status"][0]["within_capacity"])
        self.assertEqual(p[1]["pregnancies"],[])
        r["stock_policies"][0].update(max_heads=100,max_mating_females=0)
        self.assertEqual(run_biology_simulation(r)["periods"][0]["pregnancies"],[])
        r["stock_policies"][0].update(max_mating_females=100,breeding_enabled=False)
        self.assertEqual(run_biology_simulation(r)["periods"][0]["pregnancies"],[])

    def test_existing_pregnancy_that_exceeds_capacity_remains_pending(self):
        r=req(period(1),period(2))
        r["stock_policies"][0].update(max_heads=5,max_mating_females=5)
        r["pregnancies"]=[dict(id="known",female_group="f",male_group="m",male_lineage="male",
                               offspring_lineage="new",females=1,reserved_females=1,
                               conceived_period=0,due_period=1,source=source())]
        p=run_biology_simulation(r)["periods"]
        self.assertEqual([x["births"] for x in p],[0,0])
        self.assertEqual([x["pregnancies"][0]["females"] for x in p],[1,1])
        self.assertTrue(all(any(e["op"]=="delivery_blocked" and e["reason"]=="site capacity"
                                for e in x["biological_events"]) for x in p))
        self.assertEqual(p[-1]["closing_heads"],4)

    def test_held_site_cannot_reopen_without_assay_and_authority(self):
        r=req(period(1),opening_held_sites=["forge"])
        with self.assertRaises(ValueError):run_biology_simulation(r)
        r["periods"]=[period(1,release=True)]
        self.assertEqual(run_biology_simulation(r)["periods"][0]["held_sites"],[])
        r["periods"][0]["hold_releases"][0]["independent_assay"]=""
        with self.assertRaises(ValueError):run_biology_simulation(r)

    def test_pregnant_mothers_are_not_harvested(self):
        r=req(period(1),stock_policies=[policy(["cull"])],
              groups=[cohort("f","adult","female",3,0),cohort("m","adult","male",2,1)])
        p=run_biology_simulation(r)["periods"][0]
        self.assertEqual(sum(x["females"] for x in p["pregnancies"]),3)
        self.assertEqual(next(g["count"] for g in p["groups"] if g["id"]=="f"),3)
        self.assertFalse(any(e.get("group")=="f" and e["op"]=="terminal_harvest" for e in p["biological_events"]))

    def test_fifo_grade_filter_and_no_quarantine_feed(self):
        r=req(period(1),opening_lots=[
            lot("a-restricted","feed","9",unit="kg",release="C3",reserve="9",replay=False),
            lot("b-free","feed","2",unit="kg",replay=False),
            lot("c-free","feed","20",unit="kg",replay=False)])
        r["registry"][0]["releases"].append("C3")
        p=run_biology_simulation(r)["periods"][0]
        self.assertEqual(quantity(p,"a-restricted"),"9")
        self.assertEqual(quantity(p,"b-free"),"0")
        self.assertEqual(quantity(p,"c-free"),"14")
        consumption=[e["lot_id"] for e in p["materials_events"] if e["op"]=="consume"]
        self.assertEqual(consumption[0],"b-free")
        self.assertNotIn("a-restricted",consumption)

    def test_duplicate_arrival_rejected(self):
        delivery=dict(id="feed-delivery",op="receipt",source=source(1),
                      lot=lot("feed-b","feed","10",unit="kg",p=1,replay=False),cost="0")
        r=req(period(1,arrivals=[delivery,delivery]))
        with self.assertRaises(ValueError):run_biology_simulation(r)


if __name__=="__main__":
    unittest.main()
