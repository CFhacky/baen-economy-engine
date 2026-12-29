"""Synthetic acceptance of recovered files only; never actual campaign data."""
import copy
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from baen_economy.recovery_intake import check_recovery, RECOVERY_FILES, SCHEMA
from test_gm_preview import fixture, src


def write_json(path, obj):
    data = json.dumps(obj, ensure_ascii=True).encode("utf-8")
    path.write_bytes(data)
    return hashlib.sha256(data).hexdigest()


def bottle(root):
    """Independent synthetic read receipts and scope, not a public campaign snapshot."""
    p, o = fixture()
    cp = dict(universe="test-universe", lane="test-lane", checkpoint_id="fixture",
              campaign_date="test date", scope="synthetic", opening_period=0, gm_clock=0)
    sources = root / "sources"
    sources.mkdir()
    filenames = {"ledger": "sources/precedent.txt", "husbandry": "sources/cohorts.txt"}
    for role, path in filenames.items():
        (root / path).write_text(f"synthetic original: {role}", encoding="utf-8")
    receipts = {role: hashlib.sha256((root / path).read_bytes()).hexdigest()
                for role, path in filenames.items()}
    payloads = {file: dict(records=[]) for file in RECOVERY_FILES}
    payloads["FINANCIAL_STATE.json"] = {"cash": p["materials"]["cash"]}
    payloads["MATERIAL_INVENTORY.json"] = {"lots": p["materials"]["opening_lots"]}
    files = {file: write_json(root / file, payload) for file, payload in payloads.items()}
    trusted = dict(checkpoint=cp, prepared_sources=receipts)

    def fragment(field, val, file="GM_CHECKPOINT_MAP.json"):
        return dict(field=field, value=val, source_role="ledger", source_sha256=receipts["ledger"],
                    origin_file=file, checkpoint=copy.deepcopy(cp))
    fr = [fragment("packet."+k, v) for k,v in p.items() if k not in {"materials","source_receipts"}]
    domains = {"cash": "FINANCIAL_STATE.json", "policy": "FINANCIAL_STATE.json",
               "opening_lots": "MATERIAL_INVENTORY.json", "registry": "MATERIAL_INVENTORY.json",
               "cohorts": "BIOLOGICAL_COHORTS.json"}
    fr += [fragment("packet.materials."+k, v, domains.get(k, "GM_CHECKPOINT_MAP.json"))
           for k,v in p["materials"].items()]
    fr += [fragment("gm_opening."+k, v) for k,v in o.items()]
    manifest = dict(schema=SCHEMA, checkpoint=copy.deepcopy(cp), files=files,
                    source_files=filenames, fragments=fr)
    return manifest, trusted


class RecoveryAcceptance(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.m, self.t = bottle(self.root)

    def check(self):
        return check_recovery(self.root, self.m, trusted=self.t)

    def section(self, field):
        return next(f for f in self.m["fragments"] if f["field"] == field)

    def assertBlocked(self, code):
        r = self.check()
        self.assertEqual(r["status"], "BLOCKED", r)
        self.assertIn(code, {i["code"] for i in r["issues"]})
        self.assertEqual((r["dice_rolled"], r["writes"], r["campaign_time_advanced"]), (0, 0, False))
        self.assertFalse(r["opening_ready"])

    def test_complete_package_reconciles_no_future_simulation(self):
        self.section("packet.materials.periods")["value"][0]["events"][0]["quantity"] = "99999"
        snap = {f.name: f.read_bytes() for f in self.root.rglob("*") if f.is_file()}
        before = copy.deepcopy(self.m)
        r = self.check()
        self.assertEqual(r["status"], "OPENING_PREFLIGHT_PASS", r)
        self.assertTrue(r["opening_ready"])
        self.assertFalse(r["canonical"])
        self.assertFalse(r["future_simulation_validated"])
        self.assertEqual(r["dice_rolled"], 0)
        self.assertEqual(r["writes"], 0)
        self.assertEqual(snap, {f.name: f.read_bytes() for f in self.root.rglob("*") if f.is_file()})
        self.assertEqual(self.m, before)
        self.assertIn("MANUFACTURING_RECIPES.json", r["retained_not_mapped"])

    def test_missing_recovered_file_blocks(self):
        (self.root/"RESEARCH_STATE.json").unlink()
        self.assertBlocked("FILE")

    def test_recovered_file_hash_mismatch_blocks(self):
        (self.root/"FINANCIAL_STATE.json").write_text("{}", encoding="utf-8")
        self.assertBlocked("FILE_HASH")

    def test_original_read_hash_mismatch_blocks_even_if_fragment_changed(self):
        path = self.root / self.m["source_files"]["ledger"]
        path.write_text("a replacement claim", encoding="utf-8")
        self.assertBlocked("SOURCE_HASH")

    def test_original_path_escape_blocks(self):
        for candidate in ("../precedent.txt", "C:/outside", "sources/../../outside", "sources/a\\b"):
            self.m["source_files"]["ledger"] = candidate
            with self.subTest(candidate=candidate):
                self.assertBlocked("SOURCE_PATH")

    def test_source_symlink_blocks(self):
        path = self.root / self.m["source_files"]["ledger"]
        replacement = self.root/"actual.txt"
        path.rename(replacement)
        try:
            path.symlink_to(replacement)
        except OSError:
            self.skipTest("host lacks symbolic-link creation permission")
        self.assertBlocked("SOURCE_PATH")

    def test_duplicate_json_key_and_nonfinite_raw_numbers_block(self):
        path = self.root/"FINANCIAL_STATE.json"
        for raw in (b'{"cash": 1, "cash": 2}', b'{"cash": NaN}', b'{"cash": 0.3}'):
            path.write_bytes(raw)
            self.m["files"][path.name] = hashlib.sha256(raw).hexdigest()
            with self.subTest(raw=raw):
                self.assertBlocked("JSON")

    def test_unknown_and_projection_do_not_become_current_opening(self):
        self.section("packet.materials.cash")["value"]["free"] = None
        self.section("packet.materials.opening_lots")["value"][0]["source"]["authority"] = "projection"
        self.assertBlocked("UNKNOWN")
        self.assertBlocked("ACTUAL_SOURCE")

    def test_scope_date_or_period_are_not_mergeable(self):
        for field, new in (("lane","other"), ("universe","other"), ("campaign_date","earlier"),
                           ("checkpoint_id","other"), ("opening_period",1)):
            obj = self.section("packet.materials.cash")["checkpoint"]
            old = obj[field]
            obj[field] = new
            with self.subTest(field=field):
                self.assertBlocked("CHECKPOINT")
            obj[field] = old
        self.section("packet.materials.scope")["value"] = "wrong-lane"
        self.assertBlocked("CHECKPOINT")

    def test_duplicate_fragments_and_lots_rejected(self):
        self.m["fragments"].append(copy.deepcopy(self.m["fragments"][0]))
        self.assertBlocked("ASSEMBLY")
        self.m["fragments"].pop()
        lots = self.section("packet.materials.opening_lots")["value"]
        lots.append(copy.deepcopy(lots[0]))
        self.assertBlocked("RECONCILIATION")

    def test_exact_account_and_inventory_reconciliation(self):
        balance = self.section("gm_opening.accounts")["value"]
        balance["operating"]+=1
        self.assertBlocked("RECONCILIATION")
        balance["operating"]-=1
        self.section("gm_opening.inventory")["value"]["fibres"]+=1
        self.assertBlocked("RECONCILIATION")
        self.section("gm_opening.inventory")["value"]["fibres"]-=1
        self.section("packet.materials.cash")["value"]["free"]="100.001"
        self.assertBlocked("RECONCILIATION")

    def test_opening_contract_receipts_and_escrow_are_reconciled_not_rebooked(self):
        old=dict(id="prior-order",seller="farm",buyer="external",family="fibrous material",
                 unit="g",quantity="4",unit_price="5",due_period=1,delivered="0",
                 rejected="0",received="20",refunded="0",cleared="0",closed=False,
                 agreement="agreement",price_authority="quote",
                 documents=[dict(kind="payment",reference="unique-deposit")],source=src())
        self.m["fragments"].append(dict(self.m["fragments"][0],
            field="packet.materials.opening_contracts",value=[old],
            origin_file="FINANCIAL_STATE.json"))
        self.assertBlocked("RECONCILIATION")
        self.section("gm_opening.accounts")["value"]["advance"] = 2000
        self.assertTrue(self.check()["opening_ready"])
        self.section("gm_opening.accounts")["value"]["advance"] = 4000
        other = copy.deepcopy(old)
        other["id"] = "other-order"
        self.section("packet.materials.opening_contracts")["value"].append(other)
        self.assertBlocked("RECONCILIATION")

    def test_future_dice_and_optional_engines_are_not_validated_as_actual(self):
        self.m["fragments"].append(dict(self.m["fragments"][0],
            field="packet.biology", value={"seed":None},
            origin_file="BIOLOGICAL_COHORTS.json"))
        r = self.check()
        self.assertTrue(r["opening_ready"],r)
        self.assertEqual(r["optional_payloads_unvalidated"], ["biology"])
        self.assertFalse(r["future_simulation_validated"])

    def test_cli_blocks_invalid_json_without_writing_or_printing_raw_records(self):
        manifest = self.root/"recovery-acceptance.json"
        trusted = self.root/"trusted.json"
        write_json(manifest,self.m)
        write_json(trusted,self.t)
        command=[sys.executable,"-m","baen_economy.recovery_intake",str(self.root),
                 "--manifest",str(manifest),"--trusted",str(trusted)]
        result=subprocess.run(command,capture_output=True,text=True,check=True)
        self.assertTrue(json.loads(result.stdout)["opening_ready"])
        manifest.write_text('{"SECRET_RECORD": 1, "SECRET_RECORD": 2}', encoding="utf-8")
        result=subprocess.run(command,capture_output=True,text=True)
        self.assertEqual(result.returncode,2)
        self.assertNotIn("SECRET_RECORD", result.stdout+result.stderr)
        self.assertEqual(json.loads(result.stdout)["status"],"BLOCKED")


if __name__ == "__main__":
    unittest.main()
