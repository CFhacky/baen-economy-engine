import unittest
from copy import deepcopy
from baen_economy.biology import run_biology
from test_materials_acceptance import evidence


def g(id,stage,sex,count,reserve=0,stage_since=0):
    return dict(id=id,stage=stage,sex=sex,count=count,reserved=reserve,stage_since=stage_since,
        species="synthetic-animal",site="farm",owner="operator",lineage="line",
        source=evidence(0,False))


def e(p,op,id,group,count,**fields):
    return dict(op=op,id=id,group=group,count=count,source=evidence(p,False),**fields)


def m(p,events,feed="500",held=()):
    return dict(period=p,source=evidence(p,False),events=events,held_sites=list(held),
        feed=[dict(owner="operator",site="farm",unit="kg",available=feed,source=evidence(p,False))])


def req(*periods):
    return dict(mode="preview",opening_period=0,source=evidence(0,False),species_rules=[
        dict(species="synthetic-animal",egg_periods=1,juvenile_periods=2,
        max_offspring_per_female=4,feed_per_head=dict(egg="0",juvenile="2",adult="5"),
        feed_unit="kg",source=evidence(0,False))],
        groups=[g("f","adult","female",3),g("m","adult","male",1,1)],
        periods=list(periods))


class BiologyTests(unittest.TestCase):
    def test_age_feed_sex_and_reserve_conservation(self):
        r=req(m(1,[e(1,"lay","lay","f",8,male_group="m",females=2,
                    pedigree_authority="record",new_group="eggs",reserved=0)]),
              m(2,[e(2,"hatch","h1","eggs",5,new_group="young-f",sex="female",reserved=0),
                   e(2,"hatch","h2","eggs",3,new_group="young-m",sex="male",reserved=0)]),
              m(3,[]),m(4,[e(4,"mature","m1","young-f",5,new_group="new-f",sex="female",reserved=0),
                          e(4,"mature","m2","young-m",3,new_group="new-m",sex="male",reserved=0)]))
        o=run_biology(r)["periods"]
        self.assertEqual([x["closing_heads"] for x in o],[12,12,12,12])
        self.assertEqual([x["feed"][0]["required"] for x in o],["20","20","36","36"])
        self.assertEqual(sum(x["count"] for x in o[-1]["groups"] if x["stage"]=="adult"),12)
        self.assertEqual(run_biology(r),run_biology(deepcopy(r)))

    def test_forecast_held_or_underfed_prevents_reproduction(self):
        lay=e(1,"lay","lay","f",4,male_group="m",females=1,pedigree_authority="proof",new_group="eggs",reserved=0)
        for period in [m(1,[lay],held=["farm"]),m(1,[lay],feed="19")]:
            with self.assertRaises(ValueError): run_biology(req(period))

    def test_premature_hatching_and_reserve_leak_rejected(self):
        r=req(m(1,[e(1,"lay","lay","f",4,male_group="m",females=1,
                    pedigree_authority="proof",new_group="eggs",reserved=0),
                  e(1,"hatch","h1","eggs",4,new_group="young",sex="female",reserved=0)]))
        with self.assertRaises(ValueError): run_biology(r)
        r=req(m(1,[e(1,"loss","bad","m",1,reserved=0,loss_authority="scenario")]))
        with self.assertRaises(ValueError): run_biology(r)
