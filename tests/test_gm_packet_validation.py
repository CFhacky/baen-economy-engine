"""G14: validate without sampling and preserve the ordinary executable path."""
import copy
import unittest
from unittest.mock import patch

from baen_economy.gm_preview import validate_gm_preview, evaluate_gm_preview
from baen_economy import operator_dice
from test_gm_preview import fixture, combined_fixture, SOURCES, SEED, src


class PacketValidationTests(unittest.TestCase):
    def validate(self,p,o,**kw):
        return validate_gm_preview(p,allowed_sources=SOURCES,gm_opening=o,**kw)

    def test_valid_and_review_errors(self):
        p,o=fixture();before=copy.deepcopy((p,o))
        self.assertTrue(self.validate(p,o));self.assertEqual((p,o),before)
        for case, mutate, reason in (
            ("cash",lambda p,o:o["accounts"].update(operating=10001),"opening cash does not reconcile"),
            ("stock",lambda p,o:o["inventory"].update(fibres=81),"opening usable stock does not reconcile"),
            ("type",lambda p,o:p["materials"].update(cash="100"),"cash must be an object"),
            ("operation",lambda p,o:p["materials"]["periods"][0]["events"][0].update(op="salle"),"unknown material operation"),
        ):
            with self.subTest(case=case):
                p,o=fixture();mutate(p,o)
                with self.assertRaisesRegex(ValueError,reason):self.validate(p,o)

    def test_stochastic_boundary_never_samples_and_static_later_errors_are_checked(self):
        p,o=fixture()
        m=p["materials"]
        m["cohorts"]=[dict(id="herd",site="workshop",owner="farm",adults=1,reserve=0,eggs=0,juveniles=0,held=False,source=src())]
        lot=copy.deepcopy(m["opening_lots"][0]);lot.update(id="harvest",quantity="0",reserved="0",source=src(1))
        # The synthetic host establishes the exact husbandry rule before
        # accepting a separate copy into the submitted plan.
        permitted=dict(id="collection",op="harvest_rule",source=src(1),
            cohort="herd",target=30,collections=1,per_adult="1",factor_base="1",factor_step="1",failure_factor="1",lot=lot)
        authority=dict(schema="tnp.gm.material-authority/1",entries=[
            dict(period=1,kind="material_event",record=permitted,source=src())])
        m["periods"][0]["events"].insert(0,copy.deepcopy(permitted))
        before=copy.deepcopy(p)
        with patch.object(operator_dice.hmac,"new",side_effect=AssertionError("preflight sampled")):
            self.assertFalse(self.validate(p,o,trusted_material_authority=authority))
            m["periods"][0]["events"][1]["op"]="salle"
            with self.assertRaisesRegex(ValueError,"unknown material operation"):
                self.validate(p,o,trusted_material_authority=authority)
        self.assertEqual(before["materials"]["periods"][0]["events"][0],m["periods"][0]["events"][0])
        # Context-local barrier is reset; real execution still samples.
        m["periods"][0]["events"][1]["op"]="sale"
        out=evaluate_gm_preview(p,allowed_sources=SOURCES,seed=SEED,gm_opening=o,
                                trusted_material_authority=authority)
        self.assertTrue(out["materials"]["rolls"])

    def test_independent_procurement_validated_before_biology(self):
        p,o=combined_fixture()
        self.assertFalse(self.validate(p,o))
        p["procurement"]["supplier_offers"][0]["minimum_quantity"]="not-a-number"
        with self.assertRaises(ValueError):self.validate(p,o)
