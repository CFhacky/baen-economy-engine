"""E11 exact source-authority mechanics without actual campaign rolls or writes."""
from unittest.mock import patch
import unittest
from baen_economy import empire_operations as ops

class E11(unittest.TestCase):
    def test_failure_by_five_routes_complication_to_one_same_sector_entity(self):
        # Force a recorded valid GURPS result in the relevant sector. No actual
        # campaign source or die is modified; the original path omitted this event.
        original=ops._roll_3d6
        def check(**kw):
            if kw["roll_key"]=="sector:Banking:revenue":
                return {"dice":[6,5,5],"total":16,"effective_target":11,
                        "margin":-5,"outcome":"failure_by_5_plus"}
            return original(**kw)
        with patch.object(ops,"_roll_3d6",side_effect=check):
            out=ops.run_empire_business_turn(seed="synthetic-review-sector")
        sector=next(r for r in out["sector_results"] if r["sector"]=="Banking")
        self.assertEqual(sector["revenue_factor"],"0.80")
        events=[r for r in out["sector_events"] if r["sector"]=="Banking"]
        self.assertEqual(len(events),1)
        self.assertEqual(events[0]["final_outcome"],"complication")
        self.assertEqual(events[0]["trigger"],"failure_by_5_plus")
        self.assertIsNone(events[0]["raw_d20"])
        self.assertFalse(out["canonical"] or out["campaign_time_advanced"])

    def test_every_known_neglected_or_critical_entity_gets_independent_roll(self):
        rows=[{"source_record_id":str(n),"entity":f"fixture-{n}","sector":"Trade",
               "neglect_status":status} for n,status in enumerate(["Neglected","Critical","Current",None,"Neglected","Critical"])]
        with patch.object(ops,"_die",return_value=7):
            extra=ops._neglect_complications(rows,seed="s",snapshot_hash="h",month_label="preview")
        self.assertEqual({r["source_record_id"] for r in extra},{"0","1","4","5"})
        self.assertTrue(all(r["raw_d20"]==7 for r in extra))
        self.assertEqual([r["adjusted_d20"] for r in extra if r["neglect_status"]=="Neglected"],[3,3])
        self.assertEqual([r["final_outcome"] for r in extra if r["neglect_status"]=="Critical"],["complication","complication"])

    def test_monopoly_and_competent_manager_cap_require_declared_authority(self):
        base=ops.run_empire_business_turn(seed="synthetic-caps")
        out=ops.run_empire_business_turn(seed="synthetic-caps",
            sector_conditions={"Banking":{"monopoly":True,"competent_managers":5,"authority":"synthetic:user-rule"}})
        a=next(r for r in base["sector_results"] if r["sector"]=="Banking")
        b=next(r for r in out["sector_results"] if r["sector"]=="Banking")
        self.assertEqual(b["roll"]["effective_target"]-a["roll"]["effective_target"],5)
        self.assertIn("synthetic:user-rule",[x["authority"] for x in b["modifiers"]])
        with self.assertRaisesRegex(ops.EmpireBusinessError,"authority"):
            ops.run_empire_business_turn(seed="synthetic-caps",sector_conditions={"Banking":{"monopoly":True,"competent_managers":5,"authority":""}})
