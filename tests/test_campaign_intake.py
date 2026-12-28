import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from baen_economy.campaign_intake import assemble_intake, preflight, SCHEMA_INTAKE
from test_gm_preview import fixture, SOURCES


def candidate():
    p,o=fixture()
    return dict(schema=SCHEMA_INTAKE,packet=p,gm_opening=o)


class CampaignIntakeTests(unittest.TestCase):
    def test_clean_opening_validates_without_resolving_scenario(self):
        c=candidate();before=copy.deepcopy(c)
        c["packet"]["materials"]["periods"][0]["events"][0]["quantity"]="999999" # infeasible future sale
        before=copy.deepcopy(c);out=preflight(c,allowed_sources=SOURCES)
        self.assertEqual(c,before);self.assertTrue(out["opening_ready"])
        self.assertFalse(out["future_simulation_validated"]);self.assertEqual(out["issues"],[])
        self.assertEqual(out["dice_rolled"],0);self.assertEqual(out["writes"],0)

    def test_multiple_missing_unknown_conflict_and_future_source_are_visible(self):
        c=candidate();m=c["packet"]["materials"]
        del m["cash"]["free"];m["cash"]["restricted"]=None
        m["opening_lots"][0]["source"]["period"]=1
        m["opening_lots"][0]["quantity"]=3.5
        c["packet"]["source_receipts"]={"ledger":"c"*64}
        result=preflight(c,allowed_sources=SOURCES)
        self.assertFalse(result["opening_ready"])
        self.assertTrue({"MISSING","UNKNOWN","FLOAT","SOURCE","ACTUAL_SOURCE"}<={i["code"] for i in result["issues"]})

    def test_exact_cash_reconciliation_and_missing_register_blocked(self):
        c=candidate();c["gm_opening"]["accounts"]["operating"]+=1
        result=preflight(c,allowed_sources=SOURCES)
        self.assertFalse(result["opening_ready"])
        self.assertEqual(result["issues"][0]["code"],"RECONCILIATION")
        result=preflight({"schema":SCHEMA_INTAKE},allowed_sources=SOURCES)
        self.assertFalse(result["opening_ready"]);self.assertGreater(len(result["issues"]),10)

    def test_fragment_assembly_preserves_explicit_null_and_rejects_overwrite(self):
        c=candidate();p=c["packet"];m=p["materials"]
        def fragment(field,value):return dict(field=field,value=value,source_role="ledger",source_sha256=SOURCES["ledger"])
        fr=[fragment("packet."+k,v) for k,v in p.items() if k not in {"materials","source_receipts"}]
        fr += [fragment("packet.materials."+k,v) for k,v in m.items()]
        fr += [fragment("gm_opening."+k,v) for k,v in c["gm_opening"].items()]
        a=assemble_intake(fr,allowed_sources=SOURCES)
        self.assertEqual(a["packet"],p);self.assertEqual(a["gm_opening"],c["gm_opening"])
        self.assertTrue(preflight(a,allowed_sources=SOURCES)["opening_ready"])
        with self.assertRaisesRegex(ValueError,"conflicting"):assemble_intake(fr+[fr[0]],allowed_sources=SOURCES)
        with self.assertRaisesRegex(ValueError,"unprepared"):assemble_intake([dict(fr[0],source_sha256="c"*64)],allowed_sources=SOURCES)
        with self.assertRaisesRegex(ValueError,"unknown"):assemble_intake([fragment("packet.materials.cash.free","100")],allowed_sources=SOURCES)
        partial=assemble_intake([fragment("packet.materials.cash",{"free":None})],allowed_sources=SOURCES)
        self.assertIsNone(partial["packet"]["materials"]["cash"]["free"])
        self.assertFalse(preflight(partial,allowed_sources=SOURCES)["opening_ready"])

    def test_real_cli_reports_nonzero_for_blocked_candidate(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp);m=p/"manifest.json";m.write_text(json.dumps(SOURCES));f=p/"candidate.json"
            f.write_text(json.dumps(candidate()))
            command=[sys.executable,"-m","baen_economy.campaign_intake",str(f),"--manifest",str(m)]
            proc=subprocess.run(command,capture_output=True,text=True,check=True)
            self.assertTrue(json.loads(proc.stdout)["opening_ready"])
            f.write_text(json.dumps({"schema":SCHEMA_INTAKE}))
            bad=subprocess.run(command,capture_output=True,text=True)
            self.assertEqual(bad.returncode,2);self.assertFalse(json.loads(bad.stdout)["opening_ready"])

if __name__=="__main__":unittest.main()
