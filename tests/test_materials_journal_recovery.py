"""Regression reproductions for P1/P2; all source packets are synthetic."""
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from baen_economy import materials_store as v1, materials_compact_store as v2
from test_materials_acceptance import event, month, request


class JournalRecovery(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1] / "src"),
                        PYTHONIOENCODING="cp1252")
        self.request = request(month(1, [event(1, "expense", "\u16a0", cost="1", payer="collective")]))
        self.periods = [month(2, [event(2, "expense", "\u16a2", cost="2", payer="collective")])]
        self.request_file = self.root / "opening.json"
        self.periods_file = self.root / "next.json"
        self.request_file.write_text(json.dumps(self.request), encoding="utf-8")
        self.periods_file.write_text(json.dumps(self.periods), encoding="utf-8")

    def call(self, store, *args, sink=None):
        cmd = [sys.executable, "-m", store.__name__, *map(str, args)]
        return subprocess.run(cmd, env=self.env, stdout=subprocess.PIPE if sink is None else sink,
                              stderr=subprocess.PIPE, timeout=15)

    def expected(self, store, result):
        if store is v2:
            return [result["checkpoint"]["anchor"]]
        return [result["periods"][-1]["state_hash"]]

    def append_args(self, store, first):
        return [*self.expected(store, first), self.periods_file] + (
            [] if store is v2 else ["--expected-result-hash", first["result_hash"]])

    def recover_args(self, store, first):
        return self.append_args(store, first)

    def test_cp1252_stdout_init_and_append(self):
        for store in (v1, v2):
            with self.subTest(store=store.__name__):
                path = self.root / (store.__name__ + ".sqlite")
                init = self.call(store, "init", path, self.request_file)
                self.assertEqual(init.returncode, 0, init.stderr)
                first = json.loads(init.stdout)
                out = self.call(store, "append", path, *self.append_args(store, first))
                self.assertEqual(out.returncode, 0, out.stderr)
                second = json.loads(out.stdout)
                verified = store.verify(path, *self.expected(store, second))
                self.assertEqual(verified["historical_periods"] if store is v2 else
                                 len(verified["periods"]), 2)

    @unittest.skipUnless(Path("/dev/full").exists(), "requires a failing stdout sink")
    def test_failed_stdout_append_recovers_only_exact_intended_tail(self):
        for store in (v1, v2):
            with self.subTest(store=store.__name__):
                path = self.root / (store.__name__ + ".sqlite")
                first = store.initialize(path, self.request)
                with open("/dev/full", "wb") as sink:
                    failed = self.call(store, "append", path, *self.append_args(store, first), sink=sink)
                self.assertNotEqual(failed.returncode, 0)
                # The original append committed despite stdout failure.  Recover
                # anchors only with intentionally retained prior and packet.
                recovered = self.call(store, "recover", path, *self.recover_args(store, first))
                self.assertEqual(recovered.returncode, 0, recovered.stderr)
                result = json.loads(recovered.stdout)
                final = store.verify(path, *self.expected(store, result))
                self.assertEqual(final["historical_periods"] if store is v2 else len(final["periods"]), 2)
                wrong = self.root / "wrong.json"
                wrong.write_text(json.dumps([month(2)]), encoding="utf-8")
                args = self.recover_args(store, first)
                args[1] = wrong
                self.assertNotEqual(self.call(store, "recover", path, *args).returncode, 0)
                args[0] = "0" * 64
                args[1] = self.periods_file
                self.assertNotEqual(self.call(store, "recover", path, *args).returncode, 0)
                if store is v1:
                    args = self.recover_args(store, first)
                    args[-1] = "0" * 64
                    self.assertNotEqual(self.call(store, "recover", path, *args).returncode, 0)
                store.append(path, *self.expected(store, result), [month(3)])
                self.assertNotEqual(self.call(store, "recover", path, *self.recover_args(store, first)).returncode, 0)

    @unittest.skipUnless(Path("/dev/full").exists(), "requires a failing stdout sink")
    def test_failed_stdout_init_has_exact_request_recovery(self):
        for store in (v1, v2):
            with self.subTest(store=store.__name__):
                path = self.root / (store.__name__ + ".sqlite")
                with open("/dev/full", "wb") as sink:
                    failed = self.call(store, "init", path, self.request_file, sink=sink)
                self.assertNotEqual(failed.returncode, 0)
                recovered = self.call(store, "recover-init", path, self.request_file)
                self.assertEqual(recovered.returncode, 0, recovered.stderr)
                result = json.loads(recovered.stdout)
                store.verify(path, *self.expected(store, result))
                changed = self.root / "changed-opening.json"
                changed.write_text(json.dumps(request(month(1))), encoding="utf-8")
                self.assertNotEqual(self.call(store, "recover-init", path, changed).returncode, 0)

    def test_anchor_file_precedes_commit_and_refuses_overwrite(self):
        for store in (v1, v2):
            with self.subTest(store=store.__name__):
                path = self.root / (store.__name__ + ".sqlite")
                first = store.initialize(path, self.request)
                anchor_file = self.root / (store.__name__ + ".anchor.json")
                anchor_file.write_text("unrelated", encoding="utf-8")
                bad = self.call(store, "append", path, *self.append_args(store, first), "--anchor-file", anchor_file)
                self.assertNotEqual(bad.returncode, 0)
                self.assertEqual(anchor_file.read_text(encoding="utf-8"), "unrelated")
                store.verify(path, *self.expected(store, first))
                anchor_file.unlink()
                out = self.call(store, "append", path, *self.append_args(store, first), "--anchor-file", anchor_file)
                self.assertEqual(out.returncode, 0, out.stderr)
                saved = json.loads(anchor_file.read_text(encoding="utf-8"))
                result = json.loads(out.stdout)
                self.assertEqual(saved["anchor"] if store is v2 else saved["close_hash"], self.expected(store, result)[0])
                if store is v1:
                    self.assertEqual(saved["result_hash"], result["result_hash"])
                store.verify(path, *self.expected(store, result))

    def test_precommit_fsync_failure_rolls_back_both_stores(self):
        for store in (v1, v2):
            with self.subTest(store=store.__name__):
                path = self.root / (store.__name__ + ".sqlite")
                first = store.initialize(path, self.request)
                anchor_file = self.root / (store.__name__ + ".candidate.json")
                with patch.object(v1.os, "fsync", side_effect=OSError("simulated full disk")):
                    with self.assertRaisesRegex(OSError, "full disk"):
                        store.append(path, *self.expected(store, first),
                                     self.periods, anchor_file=anchor_file)
                self.assertFalse(anchor_file.exists())
                checked = store.verify(path, *self.expected(store, first))
                self.assertEqual(checked["historical_periods"] if store is v2 else
                                 len(checked["periods"]), 1)

    def test_recovery_crosses_audit_batch_boundary(self):
        path = self.root / "long.sqlite"
        original = request(*[month(n) for n in range(1,28)])
        first = v2.initialize(path, original)
        periods = [month(28),month(29)]
        second = v2.append(path, first["checkpoint"]["anchor"], periods)
        recovered = v2.recover(path, first["checkpoint"]["anchor"], periods)
        self.assertEqual(recovered["checkpoint"], second["checkpoint"])
        self.assertEqual(recovered["periods"], second["periods"])
        self.assertTrue(recovered["external_anchor_verified"])
        self.assertTrue(recovered["full_history_replayed"])
        with self.assertRaisesRegex(ValueError, "prior"):
            v2.recover(path, "f"*64, periods)

    def tamper(self, store, path):
        with closing(sqlite3.connect(path)) as db:
            if store is v2:
                db.execute("CREATE TRIGGER sqliteX1 BEFORE INSERT ON periods BEGIN SELECT RAISE(IGNORE); END")
                db.execute("CREATE TRIGGER sqliteX2 BEFORE UPDATE ON checkpoint BEGIN SELECT RAISE(IGNORE); END")
            else:
                db.execute("CREATE TRIGGER sqliteX1 BEFORE INSERT ON versions BEGIN SELECT RAISE(IGNORE); END")
            db.commit()

    def test_sqlite_lookalike_trigger_rejected(self):
        for store in (v1, v2):
            with self.subTest(store=store.__name__):
                path = self.root / (store.__name__ + ".sqlite")
                first = store.initialize(path, self.request)
                self.tamper(store, path)
                with self.assertRaisesRegex(ValueError, "protections"):
                    store.verify(path, *self.expected(store, first))
                with self.assertRaisesRegex(ValueError, "protections"):
                    store.append(path, *self.expected(store, first), self.periods)

    def test_persisted_head_check_catches_suppressed_writes_even_if_schema_check_bypassed(self):
        # Isolate the second guard: simulate a schema checker falsely accepting
        # an ignored insert/update.  No new anchor may be returned.
        for store in (v1, v2):
            with self.subTest(store=store.__name__):
                path = self.root / (store.__name__ + ".sqlite")
                first = store.initialize(path, self.request)
                good_schema = store._schema_objects()
                self.tamper(store, path)
                with patch.object(v1, "_actual_schema", return_value=good_schema):
                    with self.assertRaisesRegex(ValueError, "persisted"):
                        store.append(path, *self.expected(store, first), self.periods)
                with closing(sqlite3.connect(path)) as db:
                    self.assertEqual(db.execute("SELECT COUNT(*) FROM " +
                                                ("periods" if store is v2 else "versions")).fetchone()[0], 1)
