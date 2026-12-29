"""Synthetic reproductions for storage and HTTP review P4–P12 and E15."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import hashlib
import http.client
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

from baen_economy import materials_compact_store as compact
from baen_economy import materials_store as v1
from baen_economy.empire_ops_store import EmpireOpsStore, EmpireOpsStoreError
from baen_economy.empire_ops_server import start_server
from test_materials_acceptance import request, month


class PersistenceReview(unittest.TestCase):
    def setUp(self):
        self.folder=tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.root=Path(self.folder.name)
        self.path=self.root/"journal.sqlite"

    def init(self):
        return compact.initialize(self.path,request(month(1)))["checkpoint"]["anchor"]

    def test_p4_index_damage_rejected_by_verify(self):
        anchor=self.init()
        with closing(sqlite3.connect(self.path)) as db:
            root=db.execute("SELECT rootpage FROM sqlite_master WHERE name='sqlite_autoindex_periods_2'").fetchone()[0]
            size=db.execute("PRAGMA page_size").fetchone()[0]
            close=db.execute("SELECT close_hash FROM periods").fetchone()[0].encode()
        raw=bytearray(self.path.read_bytes())
        start=(root-1)*size
        pos=raw.find(close,start,start+size)
        self.assertGreaterEqual(pos,start)
        raw[pos] = ord('a') if raw[pos]!=ord('a') else ord('b')
        self.path.write_bytes(raw)
        with closing(sqlite3.connect(self.path)) as db:
            self.assertNotEqual(db.execute("PRAGMA integrity_check").fetchall(),[("ok",)])
        with self.assertRaisesRegex(v1.MaterialsStoreError,"integrity"):
            compact.verify(self.path,anchor)

    def test_p5_killed_initialization_leaves_destination_reusable(self):
        payload=self.root/"request.json"; payload.write_text(json.dumps(request(month(1))))
        script="""import json,os,sys
from unittest.mock import patch
from baen_economy import materials_compact_store as store
with patch.object(store,'_write_segment',side_effect=lambda *a,**k:os._exit(77)):
    store.initialize(sys.argv[1],json.load(open(sys.argv[2])))
"""
        child=subprocess.run([sys.executable,"-c",script,str(self.path),str(payload)],timeout=20)
        self.assertEqual(child.returncode,77)
        self.assertFalse(self.path.exists())
        self.init()
        self.assertEqual(compact.verify(self.path)["historical_periods"],1)

    def test_p5_killed_v1_and_rebase_leave_destination_absent(self):
        payload=self.root/"request.json"; payload.write_text(json.dumps(request(month(1))))
        legacy=self.root/"legacy.sqlite"
        script="""import json,os,sys
from unittest.mock import patch
from baen_economy import materials_store as store
with patch.object(store,'_insert',side_effect=lambda *a,**k:os._exit(77)):
    store.initialize(sys.argv[1],json.load(open(sys.argv[2])))
"""
        child=subprocess.run([sys.executable,"-c",script,str(legacy),str(payload)],timeout=20)
        self.assertEqual(child.returncode,77);self.assertFalse(legacy.exists())
        v1.initialize(legacy,request(month(1)))
        old=self.init(); other=self.root/"rebased.sqlite"
        script="""import os,sys
from unittest.mock import patch
from baen_economy import materials_compact_store as store
with patch.object(store,'calculator_hash',return_value='f'*64),patch.object(store,'_stage_anchor_file',side_effect=lambda *a,**k:os._exit(77)):
    store.rebase_calculator(sys.argv[1],sys.argv[2],sys.argv[3])
"""
        child=subprocess.run([sys.executable,"-c",script,str(self.path),str(other),old],timeout=20)
        self.assertEqual(child.returncode,77);self.assertFalse(other.exists())
        self.assertEqual(compact.verify(self.path,old)["checkpoint"]["anchor"],old)
        with patch.object(compact,"calculator_hash",return_value="f"*64):
            new=compact.rebase_calculator(self.path,other,old)
        self.assertTrue(other.exists())
        self.assertEqual(new["prior_anchor"],old)

    def test_init_cannot_publish_anchor_as_database(self):
        with self.assertRaisesRegex(v1.MaterialsStoreError,"anchor file"):
            compact.initialize(self.path,request(month(1)),anchor_file=self.path)
        self.assertFalse(self.path.exists())

    def test_p6_extra_durability(self):
        self.init()
        for module in (compact,v1):
            path=self.path
            if module is v1:
                path=self.root/"v1.sqlite";v1.initialize(path,request(month(1)))
            with closing(module._connect(path)) as db:
                self.assertEqual(db.execute("PRAGMA synchronous").fetchone()[0],3)

    def test_p7_backup_new_path_only_and_stale_sidecar_refused(self):
        anchor=self.init(); dest=self.root/"backup.sqlite"
        sidecar=Path(str(dest)+"-journal");sidecar.write_bytes(b"stale")
        with self.assertRaisesRegex(v1.MaterialsStoreError,"sidecar"):
            compact.backup(self.path,dest,anchor)
        self.assertFalse(dest.exists()); self.assertEqual(sidecar.read_bytes(),b"stale")
        sidecar.unlink()
        result=compact.backup(self.path,dest,anchor)
        self.assertEqual(result["checkpoint"]["anchor"],anchor)
        self.assertEqual(compact.verify(dest,anchor)["checkpoint"]["anchor"],anchor)
        with self.assertRaisesRegex(v1.MaterialsStoreError,"existing"):
            compact.backup(self.path,dest,anchor)

    def test_p8_old_process_cannot_stamp_changed_source(self):
        root=self.root/"source"
        source=Path(compact.__file__).resolve().parent
        shutil.copytree(source,root/"baen_economy",ignore=shutil.ignore_patterns("__pycache__"))
        script="""import sys
from pathlib import Path
from baen_economy import materials_compact_store as store
root=Path(store.__file__).parent
p=root/'operator_codec.py'
p.write_text(p.read_text()+chr(10)+'# changed after import'+chr(10))
print(store.calculator_hash())
"""
        env=dict(os.environ,PYTHONPATH=str(root))
        child=subprocess.run([sys.executable,"-c",script],cwd=self.root,env=env,capture_output=True,text=True,timeout=20)
        self.assertEqual(child.returncode,0,child.stderr)
        self.assertEqual(child.stdout.strip(),compact.calculator_hash())

    def test_p9_export_inputs_no_recalculation_on_calculator_drift(self):
        anchor=self.init()
        with patch.object(compact,"calculator_hash",return_value="f"*64),              patch.object(compact,"_segment",side_effect=AssertionError("export replayed")):
            export=compact.export_inputs(self.path,anchor)
        self.assertEqual(export["prior_anchor"],anchor)
        self.assertTrue(export["external_anchor_verified"])
        self.assertFalse(export["full_history_replayed"])
        self.assertFalse(export["canonical"] or export["ledger_postable"])
        self.assertEqual(export["request"],request(month(1)))

    def test_p10_concurrent_same_save_atomic_and_hash_checked(self):
        dbpath=self.root/"empire.sqlite"
        stores=[EmpireOpsStore(dbpath),EmpireOpsStore(dbpath)]
        for s in stores:self.addCleanup(s.close)
        # Separate connections; synchronize pre-transaction reads to reproduce
        # the original check-then-insert race without timing assumptions.
        barrier=threading.Barrier(2)
        armed=True
        class RacingConnection(sqlite3.Connection):
            def execute(self,sql,parameters=()):
                cursor=super().execute(sql,parameters)
                if armed and sql.strip().startswith("SELECT * FROM runs WHERE run_id=") and not self.in_transaction:
                    barrier.wait(timeout=5)
                return cursor
        for s in stores:
            s._db.close();s._db=sqlite3.connect(dbpath,check_same_thread=False,factory=RacingConnection)
            s._db.row_factory=sqlite3.Row
        def save(s):
            return s.save(run_id="id",label="label",request={},result={"seed_fingerprint":"example"},report="report")
        with ThreadPoolExecutor(max_workers=2) as pool:
            results=list(pool.map(save,stores))
        armed=False
        self.assertEqual(sorted(x["replayed_existing_save"] for x in results),[False,True])
        self.assertEqual(results[0]["manifest_hash"],results[1]["manifest_hash"])
        # Tamper with result but not manifest; all read paths must refuse.
        with closing(sqlite3.connect(dbpath)) as db,db:
            db.execute("UPDATE runs SET result_json='{}' WHERE run_id='id'")
        with self.assertRaisesRegex(EmpireOpsStoreError,"manifest"):
            stores[0].get("id")
        with self.assertRaisesRegex(EmpireOpsStoreError,"manifest"):
            stores[0].list_runs()
        with self.assertRaisesRegex(EmpireOpsStoreError,"manifest"):
            save(stores[0])

    def test_p11_blob_input_is_typed_failure(self):
        anchor=self.init()
        with closing(sqlite3.connect(self.path)) as db,db:
            trigger=db.execute("SELECT sql FROM sqlite_master WHERE name='periods_no_update'").fetchone()[0]
            db.execute("DROP TRIGGER periods_no_update")
            db.execute("UPDATE periods SET input_json=CAST(input_json AS BLOB)")
            db.execute(trigger)
        with self.assertRaisesRegex(v1.MaterialsStoreError,"input|integrity"):
            compact.verify(self.path,anchor)

    def test_e15_deep_json_returns_400_then_health_still_works(self):
        with start_server(port=0,store_path=self.root/"web.sqlite") as running:
            body=b'{"seed":"synthetic-depth","nested":'+b'['*5000+b'0'+b']'*5000+b'}'
            c=http.client.HTTPConnection("127.0.0.1",running.port,timeout=10)
            try:
                c.request("POST","/api/preview",body=body,headers={"Content-Type":"application/json"})
                res=c.getresponse(); data=json.loads(res.read())
                self.assertEqual(res.status,400)
                self.assertEqual(data["error"]["code"],"invalid_request")
            finally:
                c.close()
            c=http.client.HTTPConnection("127.0.0.1",running.port,timeout=10)
            try:
                c.request("GET","/api/health");res=c.getresponse()
                self.assertEqual(res.status,200);res.read()
            finally:
                c.close()
