"""Pure synthetic regressions for source-dated coarse cohort maturation."""
from copy import deepcopy
import unittest
from unittest.mock import patch
from baen_economy.gm_preview import evaluate_gm_preview, validate_gm_preview
from baen_economy.materials import run_materials
from test_gm_preview import fixture, src, SOURCES, SEED
from test_materials_acceptance import request, month, event, census, evidence

def update(period, mature=0, *, lost=0, hatch=0, replay=False, **kw):
    return event(period,"cohort_update","update-"+str(period),replay=replay,
                 cohort="colony",laid=0,hatched=hatch,matured=mature,egg_loss=0,
                 juvenile_loss=lost,loss=0,reserve=2,**kw)

def tranche(period, count, *, replay=False):
    return dict(period=period,count=count,source=evidence(0,replay))

def material(*events, schedule=None, replay=False):
    c=census(replay=replay)
    if schedule is not None: c["maturity_schedule"]=schedule
    return request(*(month(i,[] if e is None else [e],replay=replay) for i,e in enumerate(events,1)),
                   replay=replay,cohorts=[c])

def gm(*events, schedule=None):
    p,o=fixture()
    c=census(replay=False);c.update(owner="farm",site="workshop",source=src())
    if schedule is not None:
        c["maturity_schedule"]=[dict(period=due,count=n,source=src()) for due,n in schedule]
        o["cohort_maturity"]={"colony":deepcopy(c["maturity_schedule"])}
    p["materials"]["cohorts"]=[c]
    p["materials"]["periods"]=[]
    p["period_ends"]=[]
    for i,e in enumerate(events,1):
        p["materials"]["periods"].append(dict(month(i,replay=False),
             source=src(i),events=[] if e is None else [dict(e,source=src(i))]))
        p["period_ends"].append(dict(period=i,day=i*30,source=src()))
    return p,o

class CohortMaturityTests(unittest.TestCase):
    def test_no_authority_no_maturity(self):
        r=material(update(1,3))
        with self.assertRaisesRegex(ValueError,"source-dated eligible"):
            run_materials(r)

    def test_date_boundary_and_undated_remainder(self):
        r=material(update(1,1),schedule=[tranche(2,2)])
        with self.assertRaisesRegex(ValueError,"source-dated eligible"):
            run_materials(r)
        r=material(None,update(2,3),schedule=[tranche(2,2)])
        with self.assertRaisesRegex(ValueError,"source-dated eligible"):
            run_materials(r)
        r=material(None,update(2,2),schedule=[tranche(2,2)])
        before=deepcopy(r);out=run_materials(r);self.assertEqual(before,r)
        a,b=[p["state"]["cohorts"]["colony"] for p in out["periods"]]
        self.assertEqual(a["maturity_schedule"],[tranche(2,2)])
        self.assertEqual((a["adults"],a["juveniles"]),(12,3))
        self.assertEqual((b["adults"],b["juveniles"],b["maturity_schedule"]),(14,1,[]))
        self.assertEqual(out["rolls"],[])

    def test_eligible_tranche_used_once_and_hatches_remain_undated(self):
        r=material(update(1,1,hatch=1),update(2,1),update(3,1),schedule=[tranche(1,1),tranche(2,1)])
        with self.assertRaisesRegex(ValueError,"source-dated eligible"):
            run_materials(r)
        r["periods"].pop()
        out=run_materials(r);c=out["periods"][-1]["state"]["cohorts"]["colony"]
        self.assertEqual((c["juveniles"],c["adults"],c["maturity_schedule"]),(2,14,[]))

    def test_unallocated_juvenile_loss_cannot_leave_unsupported_maturity(self):
        r=material(update(1,lost=1),update(2,2),schedule=[tranche(2,2),tranche(3,1)])
        with self.assertRaisesRegex(ValueError,"source-dated eligible"):
            run_materials(r)
        r["periods"][1]["events"][0]["matured"]=1
        c=run_materials(r)["periods"][-1]["state"]["cohorts"]["colony"]
        self.assertEqual(c["maturity_schedule"],[tranche(3,1)])

    def test_malformed_or_overallocated_opening_rejected_even_no_action(self):
        bad=([tranche(2,4)],[tranche(2,1),tranche(2,1)],
             [tranche(True,1)],[tranche(2,0)], [tranche(2,1)|{"extra":"bad"}],
             [tranche(2,1)|{"source":evidence(1,False)}])
        for schedule in bad:
            with self.subTest(schedule=schedule),self.assertRaises(ValueError):
                run_materials(material(None,schedule=schedule))

    def test_legacy_actual_replay_preserves_historical_observation(self):
        r=material(update(1,1,replay=True),replay=True)
        out=run_materials(r)
        c=out["periods"][0]["state"]["cohorts"]["colony"]
        self.assertNotIn("maturity_schedule",c)
        self.assertEqual((c["adults"],c["juveniles"]),(13,2))
        self.assertEqual(out["rolls"],[])

    def test_event_cannot_introduce_schedule(self):
        r=material(update(1,maturity_schedule=[tranche(1,1)]))
        with self.assertRaisesRegex(ValueError,"cannot introduce"):
            run_materials(r)

    def test_gm_trusted_map_exact_and_date_rejects_before_callback(self):
        p,o=gm(update(1,1),schedule=[(2,2)])
        for entrypoint in (validate_gm_preview,evaluate_gm_preview):
            kwargs={"trusted_cohort_maturity":deepcopy(o["cohort_maturity"])}
            if entrypoint!=validate_gm_preview: kwargs["seed"]=SEED
            with self.subTest(entrypoint=entrypoint.__name__),self.assertRaisesRegex(ValueError,"source-dated eligible"):
                entrypoint(p,allowed_sources=SOURCES,gm_opening=o,
                           before_open=lambda _: self.fail("research callback reached"),**kwargs)
        p["materials"]["cohorts"][0]["maturity_schedule"][0]["period"]=1
        with self.assertRaisesRegex(ValueError,"independently prepared"):
            evaluate_gm_preview(p,allowed_sources=SOURCES,seed=SEED,gm_opening=o,
                                trusted_cohort_maturity=deepcopy(o.get("cohort_maturity",{})))
        p,o=gm(None,update(2,2),schedule=[(2,2)])
        self.assertTrue(validate_gm_preview(p,allowed_sources=SOURCES,gm_opening=o,
                                                 trusted_cohort_maturity=deepcopy(o.get("cohort_maturity",{}))))
        result=evaluate_gm_preview(p,allowed_sources=SOURCES,seed=SEED,gm_opening=o,
                                trusted_cohort_maturity=deepcopy(o.get("cohort_maturity",{})))
        self.assertEqual(result["materials"]["periods"][-1]["state"]["cohorts"]["colony"]["adults"],14)
        self.assertFalse(result["canonical"]);self.assertFalse(result["postable"])

    def test_gm_maturity_map_cannot_be_omitted_or_use_projection(self):
        p,o=gm(update(1,1),schedule=[(1,1)])
        del o["cohort_maturity"]
        with self.assertRaisesRegex(ValueError,"independently prepared"):
            validate_gm_preview(p,allowed_sources=SOURCES,gm_opening=o,
                                                 trusted_cohort_maturity=deepcopy(o.get("cohort_maturity",{})))
        p,o=gm(update(1,1),schedule=[(1,1)])
        p["materials"]["cohorts"][0]["maturity_schedule"][0]["source"]["authority"]="projection"
        o["cohort_maturity"]=deepcopy({"colony":p["materials"]["cohorts"][0]["maturity_schedule"]})
        with self.assertRaisesRegex(ValueError,"current actual"):
            validate_gm_preview(p,allowed_sources=SOURCES,gm_opening=o,
                                                 trusted_cohort_maturity=deepcopy(o.get("cohort_maturity",{})))

    def test_both_sides_forged_rejected_by_independent_host_map(self):
        p,o=gm(update(1,1),schedule=[(2,2)])
        independent=deepcopy(o["cohort_maturity"])
        p["materials"]["cohorts"][0]["maturity_schedule"][0]["period"]=1
        o["cohort_maturity"]["colony"][0]["period"]=1
        for fn in (validate_gm_preview,evaluate_gm_preview):
            kw={"seed":SEED} if fn==evaluate_gm_preview else {}
            with self.assertRaisesRegex(ValueError,"independently prepared host"):
                fn(p,allowed_sources=SOURCES,gm_opening=o,trusted_cohort_maturity=independent,**kw)
            with self.assertRaisesRegex(ValueError,"independently prepared host"):
                fn(p,allowed_sources=SOURCES,gm_opening=o,**kw)

    def test_compact_resume_spent_tranche_is_not_reused(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        from baen_economy import materials_compact_store as store
        r=material(update(1,1),update(2,1),schedule=[tranche(1,2)])
        expected=run_materials(r)
        with TemporaryDirectory() as tmp:
            path=Path(tmp)/"test.sqlite"
            first=store.initialize(path,dict(r,periods=r["periods"][:1]))
            final=store.append(path,first["checkpoint"]["anchor"],r["periods"][1:])
            self.assertEqual(expected["periods"],first["periods"]+final["periods"])
            audit=store.verify(path,final["checkpoint"]["anchor"],include_receipts=True)
            self.assertEqual(audit["periods"],expected["periods"])
            with self.assertRaisesRegex(ValueError,"source-dated eligible"):
                store.append(path,final["checkpoint"]["anchor"],[month(3,[update(3,1)],replay=False)])
            self.assertEqual(store.verify(path,final["checkpoint"]["anchor"])["checkpoint"],final["checkpoint"])

    def test_later_invalid_maturity_precedes_first_dice(self):
        from test_materials import harvest, cohort, request as old_request
        r=old_request([harvest()])
        r["cohorts"]=[dict(cohort(),maturity_schedule=[tranche(3,1)])]
        r["periods"].append(month(2,[dict(update(2,1),cohort="c")],replay=False))
        with patch("baen_economy.materials._die",side_effect=AssertionError("dice reached before horizon validation")):
            with self.assertRaisesRegex(ValueError,"source-dated eligible"):
                run_materials(r)

if __name__=="__main__":
    unittest.main()
