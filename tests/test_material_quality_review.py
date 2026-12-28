from copy import deepcopy
import unittest
from baen_economy.material_quality_review import SCHEMA,review_material_quality
from test_procurement import opening,current
from baen_economy.operator_codec import canonical_hash

SOURCES={"fixture":"a"*64}

def fixture():
    r=opening(10)
    # Two physically distinct lots of the same qualified family.
    r["opening_lots"].append(dict(r["opening_lots"][0],id="other",quantity="3",reserved="3"))
    q=dict(schema=SCHEMA,source=current(10),
           families=[dict(family="fibrous material",qualification="explicit-perishable-scope",source=current(10))],
           records=[dict(lot_id="a",produced_period=1,last_review_period=8,review_due_period=10,
                         expiry_period=10,source=current(10),storage_reference="verified-bin")])
    return r,q

class MaterialQualityReviewTests(unittest.TestCase):
    def test_reached_deadline_and_missing_dates_are_not_disposal_or_stock(self):
        r,q=fixture();before=deepcopy((r,q))
        result=review_material_quality(r,q,allowed_sources=SOURCES)
        self.assertEqual((r,q),before)
        self.assertEqual([x["status"] for x in result["rows"]],["expiry_deadline_reached","missing_lot_dates"])
        self.assertEqual(result["rows"][0]["physically_unreserved"],"6")
        self.assertEqual(result["rows"][1]["reserved"],"3")
        self.assertTrue(all(x["requires_adjudication"] and not x["automatic_disposal_authorized"] for x in result["rows"]))
        self.assertFalse(result["postable"] or result["expiry_enforced_by_materials_engine"])
        self.assertNotIn("events",result)
        self.assertEqual(result["result_hash"],canonical_hash({k:v for k,v in result.items() if k!="result_hash"}))

    def test_unknown_expiry_upcoming_and_review_due_distinct(self):
        for expiry,due,expected in [(None,11,"expiry_unknown"),(12,10,"quality_review_due"),
                                    (11,20,"deadline_next_period"),(12,12,"no_dated_deadline_due")]:
            r,q=fixture();q["records"][0].update(expiry_period=expiry,review_due_period=due)
            out=review_material_quality(r,q,allowed_sources=SOURCES)
            self.assertEqual(out["rows"][0]["status"],expected)

    def test_duplicate_unprepared_future_or_unsupported_dates_rejected(self):
        for problem in ("duplicate","missing_source","future","contradictory","unknown_family"):
            r,q=fixture()
            if problem=="duplicate":q["records"].append(deepcopy(q["records"][0]))
            if problem=="missing_source":q["records"][0]["source"]["source_id"]="absent"
            if problem=="future":q["records"][0]["produced_period"]=11
            if problem=="contradictory":q["records"][0]["review_due_period"]=7
            if problem=="unknown_family":q["families"][0]["family"]="not-qualified"
            with self.subTest(problem=problem),self.assertRaises(ValueError):
                review_material_quality(r,q,allowed_sources=SOURCES)
