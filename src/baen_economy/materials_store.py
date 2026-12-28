"""Durable local materials preview/replay continuation.

The store is append-only, with one frozen opening, mode, scope, policy and
recurrence definition. Each append names the trusted prior close and supplies
only new periods. The cumulative request is revalidated using the original
calculator; existing period states and resolved dice must be byte-equivalent
before a new version commits. This extends the calculator's duplicate receipt,
finite recovery and contract identity checks across separate invocations.

No canonical approval, posting, Notion mutation or campaign advance is exposed.
A hash detects accidental changes; it is not a signature of source authority.
"""
from __future__ import annotations

import argparse
import json
import os
from contextlib import closing
from pathlib import Path
import sqlite3
from typing import Any

from .materials import run_materials
from .operator_codec import canonical_dumps, canonical_hash


class MaterialsStoreError(ValueError):
    """Unsafe, invalid or stale material continuation."""


SCHEMA = """
CREATE TABLE metadata (
    singleton INTEGER PRIMARY KEY CHECK(singleton=1),
    version INTEGER NOT NULL CHECK(version=1),
    kind TEXT NOT NULL CHECK(kind='materials_preview_replay'),
    opening_hash TEXT NOT NULL CHECK(length(opening_hash)=64)
);
CREATE TABLE versions (
    seq INTEGER PRIMARY KEY CHECK(seq>0),
    parent_close TEXT,
    close_hash TEXT NOT NULL UNIQUE CHECK(length(close_hash)=64),
    request_json TEXT NOT NULL,
    request_hash TEXT NOT NULL CHECK(length(request_hash)=64),
    result_json TEXT NOT NULL,
    result_hash TEXT NOT NULL CHECK(length(result_hash)=64)
);
CREATE TRIGGER metadata_no_insert BEFORE INSERT ON metadata
WHEN EXISTS(SELECT 1 FROM metadata)
BEGIN SELECT RAISE(ABORT,'immutable metadata'); END;
CREATE TRIGGER metadata_no_update BEFORE UPDATE ON metadata
BEGIN SELECT RAISE(ABORT,'immutable metadata'); END;
CREATE TRIGGER metadata_no_delete BEFORE DELETE ON metadata
BEGIN SELECT RAISE(ABORT,'immutable metadata'); END;
CREATE TRIGGER versions_no_update BEFORE UPDATE ON versions
BEGIN SELECT RAISE(ABORT,'append-only versions'); END;
CREATE TRIGGER versions_no_delete BEFORE DELETE ON versions
BEGIN SELECT RAISE(ABORT,'append-only versions'); END;
CREATE TRIGGER versions_append BEFORE INSERT ON versions
WHEN NEW.seq != (SELECT COALESCE(MAX(seq),0)+1 FROM versions)
  OR EXISTS(SELECT 1 FROM versions WHERE close_hash=NEW.close_hash)
  OR (NEW.seq=1 AND NEW.parent_close IS NOT NULL)
  OR (NEW.seq>1 AND NOT (NEW.parent_close IS
        (SELECT close_hash FROM versions ORDER BY seq DESC LIMIT 1)))
BEGIN SELECT RAISE(ABORT,'nonlinear version history'); END;
"""


def _need(ok: bool, message: str) -> None:
    if not ok:
        raise MaterialsStoreError(message)


def _schema_objects() -> dict[tuple[str, str], str]:
    with closing(sqlite3.connect(":memory:")) as db:
        db.executescript(SCHEMA)
        return _actual_schema(db)


def _actual_schema(db: sqlite3.Connection) -> dict[tuple[str, str], str]:
    return {
        (kind, name): sql
        for kind, name, sql in db.execute(
            "SELECT type,name,sql FROM sqlite_master WHERE sql IS NOT NULL "
            "AND name NOT LIKE 'sqlite_%'"
        )
    }


def _connect(path: Path, *, create: bool = False) -> sqlite3.Connection:
    # Mode rw fails if the intended private file has disappeared.
    if create:
        return sqlite3.connect(path, isolation_level=None)
    uri = path.resolve().as_uri() + "?mode=rw"
    try:
        db = sqlite3.connect(uri, uri=True, isolation_level=None)
        try:
            _need(_actual_schema(db) == _schema_objects(),
                  "materials store schema or append-only protections changed")
        except BaseException:
            db.close()
            raise
        return db
    except sqlite3.Error as exc:
        raise MaterialsStoreError(f"cannot open materials store: {exc}") from exc


def _opening(request: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in request.items() if k != "periods"}


def _close(result: dict[str, Any]) -> str:
    return result["periods"][-1]["state_hash"]


def _prefix_matches(old_request, old_result, request, result):
    n = len(old_request["periods"])
    _need(len(request["periods"]) > n, "append must add one or more future periods")
    _need(canonical_dumps(_opening(old_request)) == canonical_dumps(_opening(request)),
          "opening source, policy, mode, seed or recurrence definition changed")
    _need(canonical_dumps(request["periods"][:n]) == canonical_dumps(old_request["periods"]),
          "historical request prefix changed")
    _need(result["periods"][:n] == old_result["periods"],
          "historical period receipts changed")
    prior_rolls = [r for r in result["rolls"] if r["period"] <= old_result["periods"][-1]["period"]]
    _need(prior_rolls == old_result["rolls"], "historical roll receipts changed")


def _validate_result(request, result):
    _need(result == run_materials(request), "persisted result does not reproduce from frozen request")
    _need(result["request_hash"] == canonical_hash(request), "request hash mismatch")
    _need(result["result_hash"] == canonical_hash({k:v for k,v in result.items() if k != "result_hash"}),
          "result hash mismatch")
    _need(not result["canonical"] and not result["campaign_time_advanced"]
          and not result["ledger"]["postable"] and not result["notion"]["write_attempted"],
          "canonical or writeable result cannot be stored")


def _verify(db: sqlite3.Connection) -> tuple[dict, dict, int]:
    meta = db.execute("SELECT singleton,version,kind,opening_hash FROM metadata").fetchall()
    _need(len(meta)==1 and meta[0][:3]==(1,1,"materials_preview_replay"),
          "materials store identity missing or malformed")
    opening_hash = meta[0][3]
    previous_request = previous_result = None
    count = 0
    for row in db.execute("SELECT seq,parent_close,close_hash,request_json,request_hash,"
                          " result_json,result_hash FROM versions ORDER BY seq"):
        seq, parent, close, request_json, request_hash, result_json, result_hash = row
        count += 1
        try:
            request, result = json.loads(request_json), json.loads(result_json)
        except ValueError as exc:
            raise MaterialsStoreError("stored JSON malformed") from exc
        _need(seq == count, "missing or reordered version")
        _need(parent == (_close(previous_result) if previous_result else None),
              "stored version parent close changed")
        _need(canonical_dumps(request) == request_json and canonical_hash(request) == request_hash,
              "stored request hash or serialization changed")
        _need(canonical_dumps(result) == result_json and result["result_hash"] == result_hash,
              "stored result hash or serialization changed")
        _need(canonical_hash(_opening(request)) == opening_hash, "frozen opening changed")
        _validate_result(request, result)
        _need(_close(result) == close, "stored close hash changed")
        if previous_result is not None:
            _prefix_matches(previous_request, previous_result, request, result)
        previous_request, previous_result = request, result
    _need(count > 0, "materials store has no committed opening")
    return previous_request, previous_result, count


def _insert(db, seq, parent, request, result):
    db.execute("INSERT INTO versions VALUES(?,?,?,?,?,?,?)",
               (seq,parent,_close(result),canonical_dumps(request),canonical_hash(request),
                canonical_dumps(result),result["result_hash"]))


def initialize(path: Path | str, request: dict[str, Any]) -> dict:
    """Create a new journal from an explicitly supplied preview/replay opening."""
    path = Path(path)
    result = run_materials(request)   # Unfunded/unsupported opening leaves no file.
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        os.close(fd)
    except FileExistsError as exc:
        raise MaterialsStoreError("refusing to replace an existing store") from exc
    try:
        db = _connect(path, create=True)
        try:
            db.executescript(SCHEMA)
            db.execute("BEGIN IMMEDIATE")
            db.execute("INSERT INTO metadata VALUES(1,1,'materials_preview_replay',?)",
                       (canonical_hash(_opening(request)),))
            _insert(db,1,None,request,result)
            db.execute("COMMIT")
        finally:
            db.close()
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    return result


def verify(path: Path | str, expected_close: str | None = None) -> dict:
    """Revalidate every version, optionally enforcing an externally trusted head."""
    db = _connect(Path(path))
    try:
        db.execute("BEGIN")
        _, result, _ = _verify(db)
        if expected_close is not None:
            _need(expected_close == _close(result), "stale or wrong expected close hash")
        return result
    finally:
        db.close()


def append(path: Path | str, expected_close: str, periods: list[dict]) -> dict:
    """Continue a committed close without accepting duplicate or historical receipts."""
    _need(isinstance(periods, list) and bool(periods), "append requires new periods")
    db = _connect(Path(path))
    try:
        db.execute("BEGIN IMMEDIATE")
        old_request, old_result, seq = _verify(db)
        _need(expected_close == _close(old_result), "stale or wrong expected close hash")
        request = dict(old_request, periods=[*old_request["periods"], *periods])
        result = run_materials(request)
        _prefix_matches(old_request, old_result, request, result)
        _insert(db,seq+1,_close(old_result),request,result)
        db.execute("COMMIT")
        return result
    finally:
        db.close()  # No commit on error: SQLite rolls back the transaction.


def main() -> int:
    parser = argparse.ArgumentParser(description="Append-only noncanonical materials journal")
    subparsers = parser.add_subparsers(dest="command", required=True)
    init = subparsers.add_parser("init")
    init.add_argument("store", type=Path)
    init.add_argument("request", type=Path)
    add = subparsers.add_parser("append")
    add.add_argument("store", type=Path)
    add.add_argument("expected_close")
    add.add_argument("periods", type=Path, help="JSON array containing future periods only")
    check = subparsers.add_parser("verify")
    check.add_argument("store", type=Path)
    check.add_argument("--expected-close")
    args = parser.parse_args()
    try:
        if args.command == "init":
            result = initialize(args.store,json.loads(args.request.read_text(encoding="utf-8")))
        elif args.command == "append":
            result = append(args.store,args.expected_close,json.loads(args.periods.read_text(encoding="utf-8")))
        else:
            result = verify(args.store,args.expected_close)
    except (ValueError, KeyError, TypeError, OSError, sqlite3.Error) as exc:
        parser.exit(2,f"materials-store: {exc}\n")
    print(json.dumps(result,indent=2,ensure_ascii=False,allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
