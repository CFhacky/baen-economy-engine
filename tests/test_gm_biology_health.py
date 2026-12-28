"""GM preview cannot double spend fictional husbandry treatment supplies."""
import copy
import unittest

from test_biology_persistent import chronic, illness, named, treatment_plan
from test_biology_simulation import family, period
from test_gm_preview import combined_fixture, run, src
from test_materials_acceptance import lot


def health_fixture():
    p,o=combined_fixture()
    b=p["biology"]
    b["groups"]=[illness(named("f","female",reserved=1)),named("m","male")]
    b["groups"][1]["chronic_condition"]=None
    b["species_rules"][0]["reproduction"]["offspring_tracking"]="individual"
    b["species_rules"][0]["chronic_diseases"]=[chronic()]
    b["registry"].append(family("fictional-care","each","IN"))
    b["opening_lots"].append(lot("care-a","fictional-care","5",unit="each",reserve="1",replay=False))
    b["opening_held_sites"]=["forge"]
    b["periods"]=[treatment_plan(period(1,held=True),1)]
    def bind(node):
        if isinstance(node,dict):
            if "source_id" in node:
                at=node["period"];node.clear();node.update(src(at))
            else:
                for v in node.values():bind(v)
        elif isinstance(node,list):
            for v in node:bind(v)
    bind(b)
    p["materials"]["opening_lots"]=copy.deepcopy(b["opening_lots"])
    p["materials"]["registry"]=copy.deepcopy(b["registry"])
    p["inventory_map"].append(dict(owner="collective",site="forge",family="fictional-care",unit="each",grade="G2",
                                   release="C1",item="fictional-care",units_per_quantity="10",source=src()))
    o["inventory"]["fictional-care"]=40
    return p,o


class GMHealthTests(unittest.TestCase):
    def test_fictional_treatment_debits_once_at_shared_material_close(self):
        p,o=health_fixture();out=run(p,o)
        self.assertEqual(out["projected_inventory"]["fictional-care"],20)
        self.assertEqual(out["biology"]["periods"][0]["chronic_status"],[])
        self.assertEqual(len([e for e in out["biology"]["periods"][0]["biological_events"]
                              if e["op"]=="chronic_treatment"]),1)
        self.assertFalse(out["postable"])

    def test_other_operations_cannot_consume_or_reserve_treatment_stream(self):
        for op in ("consume","reserve"):
            p,o=health_fixture()
            p["materials"]["periods"][0]["events"].append(dict(id="extra-care",op=op,lot_id="care-a",
                                                                  quantity="1",unit="each",source=src(1)))
            with self.subTest(op=op),self.assertRaisesRegex(ValueError,"authoritative biological feed stream or treatment stock"):
                run(p,o)


if __name__=="__main__":unittest.main()
