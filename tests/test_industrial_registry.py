import unittest
from baen_economy.materials import run_materials, MaterialsError
from test_materials_acceptance import request, month, event, lot, evidence

def row(**override):
    return dict(dict(family="silk",status="qualified",source=evidence(0),
        owners=["collective"],sites=["forge"],units=["g"],flows=["IN","RN"],
        grades=["G2"],releases=["C1","C2"],qualification="verified-test-fixture"),**override)

class RegistryTests(unittest.TestCase):
    def test_known_and_unknown_remain_distinct(self):
        req=request(month(1),opening_lots=[lot("silk","silk","1")],
            registry=[row(),{"family":"eye","status":"unavailable","reason":"no source"}])
        self.assertEqual(run_materials(req)["registry_coverage"]["unavailable_count"],1)
        req["opening_lots"].append(lot("eye","eye","2"))
        with self.assertRaises(MaterialsError): run_materials(req)

    def test_identity_unit_grade_override_refused(self):
        for changes in [{"units":["kg"]},{"owners":["other"]},{"sites":["farm"]},{"grades":["G1"]},
                        {"releases":["C3"]},{"flows":["FR"]}]:
            with self.subTest(changes=changes):
                with self.assertRaises(MaterialsError):
                    run_materials(request(month(1),opening_lots=[lot("silk","silk","1")],registry=[row(**changes)]))

    def test_no_new_recovery_family_without_source(self):
        r=request(month(1,[event(1,"recover","new",recovery_record="a",
            lot=lot("eye","eye","1",flow="FR",p=1))]),registry=[row()])
        with self.assertRaises(MaterialsError): run_materials(r)
