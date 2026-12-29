import copy
import unittest
from baen_economy.market_discovery import survey_market, SCHEMA
from test_gm_preview import src,SOURCES,SEED


def fixture():
    r=dict(schema=SCHEMA,scope="synthetic-market",period=0,site="workshop",family="fibre",side="demand",source=src(),
           channels=[dict(id="guild",target=30,authority="survey-approved",source=src())],known=[])
    row=dict(id="known-lead",site="workshop",family="fibre",side="demand",channel="guild",margin_required=0,
             valid_from=0,valid_until=3,counterparty="fixture-client",quantity="4",unit="g",indicative_unit_price="5",source=src())
    rows=[row,dict(row,id="concealed-only",counterparty="hidden-name",channel="secret",margin_required=27),
          dict(row,id="future",valid_from=1),dict(row,id="irrelevant",family="other")]
    return r,rows

class MarketDiscoveryTests(unittest.TestCase):
    def test_visibility_and_nonposting(self):
        r,c=fixture();before=copy.deepcopy((r,c));o=survey_market(r,c,allowed_sources=SOURCES,seed=SEED)
        self.assertEqual((r,c),before);self.assertEqual([x["id"] for x in o["visible_leads"]],["known-lead"])
        self.assertNotIn("hidden-name",str(o));self.assertNotIn("concealed-only",str(o))
        self.assertFalse(o["visible_leads"][0]["confirmed_order"]);self.assertFalse(o["postable"])
        self.assertEqual(o,survey_market(r,list(reversed(c)),allowed_sources=SOURCES,seed=SEED))
        # Adding an inaccessible candidate does not alter the public response or roll.
        self.assertEqual(o,survey_market(r,c+[dict(c[1],id="another-secret")],allowed_sources=SOURCES,seed=SEED))
    def test_known_contact_requires_prepared_evidence_and_remains_explicit(self):
        r,c=fixture();r["known"]=[dict(id="concealed-only",source=src())]
        o=survey_market(r,c,allowed_sources=SOURCES,seed=SEED)
        self.assertEqual(o["visible_leads"][0]["visibility"],"known")
        r["known"][0]["source"]["period"]=1
        with self.assertRaises(ValueError):survey_market(r,c,allowed_sources=SOURCES,seed=SEED)
    def test_rejects_duplicate_or_source_unknown(self):
        r,c=fixture()
        with self.assertRaises(ValueError):survey_market(r,c+[c[0]],allowed_sources=SOURCES,seed=SEED)
        r["channels"][0]["source"]["source_id"]="unknown"
        with self.assertRaises(ValueError):survey_market(r,c,allowed_sources=SOURCES,seed=SEED)

if __name__=="__main__":unittest.main()
