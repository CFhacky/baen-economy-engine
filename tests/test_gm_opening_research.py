"""The trusted opening research seam cannot relabel or create opening funds."""
import copy
from decimal import Decimal
import unittest

from baen_economy.gm_preview import evaluate_gm_preview, evaluate_gm_timeline, validate_gm_preview
from baen_economy.operator_codec import canonical_hash
from baen_economy.materials import _run
from test_gm_preview import fixture, SEED, SOURCES


class OpeningResearchTests(unittest.TestCase):
    def test_opening_adjustment_keeps_original_material_request_hash(self):
        for timeline in (False,True):
            with self.subTest(timeline=timeline):
                p,o=fixture()
                # Opening research exactly fills the target; a 1-gp debit is
                # replenished only after the subsequent accepted sale.
                p["materials"]["policy"].update(research_target="20",long_target="20")
                if timeline:p["research_timeline"]=True
                before=(copy.deepcopy(p),copy.deepcopy(o))
                observed=[]
                def research(view):
                    observed.append(copy.deepcopy(view))
                    a=view["accounts"];a["research"]-=100
                    return a
                args=dict(allowed_sources=SOURCES,seed=SEED,gm_opening=o,before_open=research)
                if timeline:
                    result=evaluate_gm_timeline(p,after_close=lambda v:v["accounts"],**args)
                else:
                    result=evaluate_gm_preview(p,**args)
                self.assertEqual((p,o),before)
                self.assertEqual(observed[0]["accounts"],o["accounts"])
                self.assertEqual(observed[0]["first_commercial_day"],30)
                self.assertEqual(result["opening_accounts"],o["accounts"])
                self.assertEqual(result["packet_hash"],canonical_hash(p))
                request=copy.deepcopy(p["materials"]);request["seed"]=SEED
                self.assertEqual(result["materials"]["request_hash"],canonical_hash(request))
                self.assertEqual(result["opening_research"]["post_research_accounts"]["research"],900)
                adjustment=result["materials"]["opening_research"]
                self.assertEqual(Decimal(adjustment["opening_cash"]["research"]),Decimal("20"))
                self.assertEqual(Decimal(adjustment["post_research_cash"]["research"]),Decimal("19"))
                self.assertEqual(Decimal(adjustment["research_spent"]),Decimal("1"))
                self.assertEqual(result["projected_accounts"]["research"],1000)
                self.assertEqual(result["projected_accounts"]["operating"],11900)
                self.assertEqual(result["cash_delta_minor"],1900)
                self.assertFalse(result["postable"])

    def test_opening_callback_cannot_create_release_or_spend_commercial_funds(self):
        for mutation in (
            {"research":1001}, {"operating":9999}, {"advance":1},
            {"research":1100,"commitment":900}, {"commitment":1001},
            {"research":-1}, {"research":True},
        ):
            with self.subTest(mutation=mutation):
                p,o=fixture()
                def forged(view):
                    return view["accounts"] | mutation
                with self.assertRaises(ValueError):
                    evaluate_gm_preview(p,allowed_sources=SOURCES,seed=SEED,gm_opening=o,before_open=forged)
        p,o=fixture()
        p["before_open"]={"research":0}
        with self.assertRaisesRegex(ValueError,"invalid GM economy packet fields"):
            evaluate_gm_preview(p,allowed_sources=SOURCES,seed=SEED,gm_opening=o)

    def test_static_validation_precedes_opening_research_and_actual_mode_disallows_hook(self):
        p,o=fixture()
        p["materials"]["periods"][0]["events"][0]["op"]="salle"
        def should_not_call(_):
            self.fail("opening research executed before static material validation")
        with self.assertRaisesRegex(ValueError,"unknown material operation"):
            validate_gm_preview(p,allowed_sources=SOURCES,gm_opening=o,before_open=should_not_call)
        p,o=fixture()
        r=p["materials"];r["mode"]="replay"
        with self.assertRaisesRegex(ValueError,"research hook requires preview mode"):
            _run(r,_opening_research_cash=r["cash"])
        with self.assertRaisesRegex(ValueError,"materials-only checkpoint"):
            _run(dict(r,mode="preview"),_opening_research_cash=r["cash"],_resume={})


if __name__=="__main__":
    unittest.main()
