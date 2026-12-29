"""Durable local materials preview/replay continuation.

The store is append-only, with one frozen opening, mode, scope, policy and
recurrence definition. Each append names the trusted prior close and supplies
only new periods. The original calculator replays the full cumulative request
once under the same transaction. Every stored historical request and result
must then match the exact canonical prefix of that replay before a new
version commits. This extends the calculator's duplicate receipt,
finite recovery and contract identity checks across separate invocations.

No canonical approval, posting, Notion mutation or campaign advance is exposed.
A hash detects accidental changes; it is not a signature of source authority.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from contextlib import closing, contextmanager
from functools import lru_cache
from pathlib import Path
import sqlite3
import tempfile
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


@lru_cache(maxsize=1)
def _schema_objects() -> dict[tuple[str, str], str]:
    with closing(sqlite3.connect(":memory:")) as db:
        db.executescript(SCHEMA)
        return _actual_schema(db)


def _actual_schema(db: sqlite3.Connection) -> dict[tuple[str, str], str]:
    return {
        (kind, name): sql
        for kind, name, sql in db.execute(
            "SELECT type,name,sql FROM sqlite_master WHERE sql IS NOT NULL "
            "AND substr(name,1,7) <> 'sqlite_'"
        )
    }


def _connect(path: Path, *, create: bool = False) -> sqlite3.Connection:
    # Mode rw fails if the intended private file has disappeared.
    uri = path.resolve().as_uri() + "?mode=rw"
    try:
        db = sqlite3.connect(path if create else uri, uri=not create, isolation_level=None, timeout=5.0)
        try:
            db.execute("PRAGMA synchronous=EXTRA")
            if not create:
                _need(_actual_schema(db) == _schema_objects(),
                      "materials store schema or append-only protections changed")
        except BaseException:
            db.close()
            raise
        return db
    except sqlite3.Error as exc:
        raise MaterialsStoreError(f"cannot open materials store: {exc}") from exc


def _integrity(db):
    """Physical pages, all indexes and foreign keys, not just logical hashes."""
    try:
        _need(db.execute("PRAGMA integrity_check").fetchall() == [("ok",)],
              "SQLite integrity check failed")
        _need(not db.execute("PRAGMA foreign_key_check").fetchall(),
              "SQLite integrity foreign key check failed")
    except sqlite3.Error as exc:
        raise MaterialsStoreError("SQLite integrity check could not complete") from exc


@contextmanager
def _audit_snapshot(path: Path):
    """Copy the consistent V1 snapshot to private temporary SQLite storage.

    Legacy results are potentially large cumulative JSON, so use a file-backed
    SQLite backup rather than keeping all copies in RAM. Source integrity is
    verified under the same read transaction as the copy. The long independent
    replay then runs only on the temporary copy, allowing live appends.
    """
    with tempfile.TemporaryDirectory(prefix="materials-v1-audit-") as directory:
        with closing(sqlite3.connect(Path(directory)/"snapshot.sqlite",isolation_level=None,
                                     timeout=5.0)) as snapshot:
            try:
                with closing(_connect(path)) as source:
                    source.execute("BEGIN")
                    _integrity(source)
                    source.backup(snapshot)
                    source.execute("COMMIT")
                _integrity(snapshot)
            except sqlite3.OperationalError as exc:
                raise MaterialsStoreError("materials store audit could not capture snapshot") from exc
            yield snapshot


def _destination_available(path):
    # A stale journal/WAL can change the contents of a newly published DB.
    _need(not path.exists() and not path.is_symlink(), "refusing to replace an existing journal")
    for suffix in ("-journal", "-wal", "-shm"):
        sidecar=Path(str(path)+suffix)
        _need(not sidecar.exists() and not sidecar.is_symlink(), "destination has stale SQLite sidecar")


def _validate_anchor_destination(path,anchor_file):
    if anchor_file is not None:
        target=Path(anchor_file).resolve()
        base=Path(path).resolve()
        _need(target not in {base,*(Path(str(base)+s) for s in ("-journal","-wal","-shm"))},
              "anchor file must not be the journal or its sidecar")


def _sync_directory(directory):
    if os.name != "nt":
        fd=os.open(directory,os.O_RDONLY|getattr(os,"O_DIRECTORY",0))
        try:os.fsync(fd)
        finally:os.close(fd)


@contextmanager
def _staged_database(path):
    """Private sibling staging; publish complete DB atomically without replacement.

    A process kill can leave a uniquely named partial stage, never a partial
    destination. No fallback to overwriting rename on unsupported filesystems.
    """
    path=Path(path)
    _destination_available(path)
    fd,name=tempfile.mkstemp(prefix="."+path.name+".stage-",dir=path.parent)
    os.close(fd); stage=Path(name)
    try:
        yield stage
        _destination_available(path)
        with stage.open("rb+") as stream:os.fsync(stream.fileno())
        try:os.link(stage,path)
        except FileExistsError as exc:
            raise MaterialsStoreError("refusing to replace an existing journal") from exc
        except OSError as exc:
            raise MaterialsStoreError("atomic no-replace journal publication unavailable") from exc
        _sync_directory(path.parent)
    finally:
        # Only our stage, never the destination or an unrelated sidecar.
        stage.unlink(missing_ok=True)
        for suffix in ("-journal","-wal","-shm"):
            Path(str(stage)+suffix).unlink(missing_ok=True)
        _sync_directory(path.parent)



def _opening(request: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in request.items() if k != "periods"}


def _close(result: dict[str, Any]) -> str:
    return result["periods"][-1]["state_hash"]


def _digest(serialized: str) -> str:
    _need(type(serialized) is str, "stored input or result must be JSON text")
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def _calculated_dumps(value: dict) -> str:
    """Serialize only a tree already normalized by run_materials.

    The calculator emits JSON-safe data and its own content hash. Avoid the
    repeated recursive normalization of historical result prefixes; the
    output encoding is exactly operator_codec.canonical_dumps for that tree.
    Never apply this shortcut to a caller's unvalidated request.
    """
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=True, allow_nan=False)


def _request_from_json(raw: str) -> dict:
    try:
        request = json.loads(raw)
    except (ValueError, TypeError) as exc:
        raise MaterialsStoreError("stored request JSON malformed") from exc
    _need(isinstance(request, dict) and isinstance(request.get("periods"), list),
          "stored request malformed")
    _need(1 <= len(request["periods"]) <= 120, "invalid stored period count")
    return request


def _replayed_prefix(replayed: dict, request_hash: str, periods: int,
                     roll_count: int) -> dict:
    """Reconstruct the exact historic output from the validated current run.

    The materials-result/1 contract is prefix-stable: period receipts,
    including their state hashes and contract entries, are independent of
    the final planning horizon; dice coordinates depend only on the event.
    The optional registry_coverage depends solely on the frozen opening
    registry. Only request hash, result hash, periods and rolls vary with
    the prefix. Reject a changed result contract rather than assuming new
    fields would also be prefix-stable.
    """
    fixed_keys = {"schema", "mode", "scope", "canonical", "campaign_time_advanced",
                  "ledger", "notion"}
    all_keys = fixed_keys | {"request_hash", "result_hash", "periods", "rolls"}
    _need(replayed["schema"] == "tnp.economy.materials-result/1"
          and set(replayed) in (all_keys, all_keys | {"registry_coverage"}),
          "unsupported materials result prefix contract")
    if periods == len(replayed["periods"]):
        _need(replayed["request_hash"] == request_hash
              and len(replayed["rolls"]) == roll_count, "replayed head mismatch")
        return replayed
    expected = {k: replayed[k] for k in fixed_keys}
    if "registry_coverage" in replayed:
        expected["registry_coverage"] = replayed["registry_coverage"]
    expected.update(request_hash=request_hash, periods=replayed["periods"][:periods],
                    rolls=replayed["rolls"][:roll_count])
    expected["result_hash"] = _digest(_calculated_dumps(expected))
    return expected


def _verify(db: sqlite3.Connection, *, expected_close: str | None = None,
            expected_result_hash: str | None = None,
            future_periods: list[dict] | None = None) -> tuple[dict, dict, int, str]:
    """Verify all immutable rows against a single deterministic full replay.

    A pre-existing cached close or a database-local hash is never accepted
    as proof of past computation. For an append the one replay includes the
    proposed extension, but nothing is inserted until all existing rows
    reproduce exactly. Duplicate-identity checks still span all periods.
    """
    # Confirm the schema under the same transaction snapshot as the rows;
    # a second connection must not race the initial connection-time check.
    _need(_actual_schema(db) == _schema_objects(),
          "materials store schema or append-only protections changed")
    meta = db.execute("SELECT singleton,version,kind,opening_hash FROM metadata").fetchall()
    _need(len(meta)==1 and meta[0][:3]==(1,1,"materials_preview_replay"),
          "materials store identity missing or malformed")
    opening_hash = meta[0][3]
    head = db.execute("SELECT seq,close_hash,request_json,result_hash FROM versions "
                      "ORDER BY seq DESC LIMIT 1").fetchone()
    _need(head is not None, "materials store has no committed opening")
    _need(expected_close is None or expected_close == head[1],
          "stale or wrong expected close hash")
    _need(expected_result_hash is None or expected_result_hash == head[3],
          "stale or wrong expected result hash")
    head_request = _request_from_json(head[2])
    _need(canonical_hash(_opening(head_request)) == opening_hash, "frozen opening changed")
    stored_periods = len(head_request["periods"])
    request = head_request if future_periods is None else dict(
        head_request, periods=[*head_request["periods"], *future_periods])
    replayed = run_materials(request)
    _need(replayed["request_hash"] == canonical_hash(request), "replayed request hash mismatch")
    _need(replayed["result_hash"] == _digest(_calculated_dumps({
          k: v for k, v in replayed.items() if k != "result_hash"})),
          "replayed result hash mismatch")
    _need(not replayed["canonical"] and not replayed["campaign_time_advanced"]
          and not replayed["ledger"]["postable"] and not replayed["notion"]["write_attempted"],
          "canonical or writeable result cannot be stored")
    previous_close = None
    previous_periods = count = roll_count = 0
    for row in db.execute("SELECT seq,parent_close,close_hash,request_json,request_hash,"
                          " result_json,result_hash FROM versions ORDER BY seq"):
        seq, parent, close, request_json, request_hash, result_json, result_hash = row
        count += 1
        _need(seq == count, "missing or reordered version")
        _need(parent == previous_close, "stored version parent close changed")
        historic = _request_from_json(request_json)
        periods = len(historic["periods"])
        _need(previous_periods < periods <= stored_periods,
              "historical period count changed or reordered")
        expected_request = dict(head_request, periods=head_request["periods"][:periods])
        expected_json = canonical_dumps(expected_request)
        _need(expected_json == request_json and _digest(expected_json) == request_hash,
              "stored request hash or historical prefix/serialization changed")
        end = replayed["periods"][periods-1]["period"]
        while (roll_count < len(replayed["rolls"])
               and replayed["rolls"][roll_count]["period"] <= end):
            roll_count += 1
        expected_result = _replayed_prefix(replayed, request_hash, periods, roll_count)
        _need(_calculated_dumps(expected_result) == result_json
              and expected_result["result_hash"] == result_hash,
              "persisted result does not reproduce from frozen request (result hash or serialization changed)")
        _need(_close(expected_result) == close, "stored close hash changed")
        previous_periods, previous_close = periods, close
    _need(count == head[0] and previous_periods == stored_periods
          and previous_close == head[1], "stored head changed")
    return request, replayed, count, previous_close


def _insert(db, seq, parent, request, result):
    row = (seq,parent,_close(result),canonical_dumps(request),canonical_hash(request),
           canonical_dumps(result),result["result_hash"])
    db.execute("INSERT INTO versions VALUES(?,?,?,?,?,?,?)", row)
    # An execution without an exception is not proof of persistence:
    # SQLite can suppress an INSERT using RAISE(IGNORE).
    actual = db.execute("SELECT * FROM versions ORDER BY seq DESC LIMIT 1").fetchone()
    count = db.execute("SELECT COUNT(*) FROM versions").fetchone()[0]
    _need(actual == row and count == seq, "persisted version head mismatch")


def _write_anchor_file(path: Path | str | None, body: dict) -> None:
    """Optionally durably stage a candidate anchor before committing the DB.

    Exclusive creation prevents replacement of a trusted prior anchor. A
    staged file alone never proves commit: verify/recover the journal after
    interruption, using the retained prior and exact request.
    """
    if path is None:
        return
    path = Path(path)
    raw = (canonical_dumps(dict(body, candidate=True)) + "\n").encode("ascii")
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    try:
        with os.fdopen(fd, "wb") as file:
            file.write(raw)
            file.flush()
            os.fsync(file.fileno())
        # Persist the directory entry as well on platforms exposing a
        # directory fd. Windows supports fsync of the file itself.
        if hasattr(os, "O_DIRECTORY"):
            parent_fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(parent_fd)
            finally:
                os.close(parent_fd)
    except BaseException:
        path.unlink(missing_ok=True)
        raise


def _stage_v1_anchor(path, result):
    _write_anchor_file(path, dict(close_hash=_close(result), result_hash=result["result_hash"]))


def _emit_result(parser, result):
    # ASCII escaping is independent of console encoding (including cp1252).
    # Flush before returning so a failure on redirected output is explicit.
    try:
        print(json.dumps(result, indent=2, ensure_ascii=True, allow_nan=False), flush=True)
    except OSError:
        parser.exit(2, "journal output failed; write may already be committed; "
                    "use the retained prior anchor and exact input with recover/recover-init "
                    "or verify a previously staged --anchor-file candidate.\n")


def initialize(path: Path | str, request: dict[str, Any], *, anchor_file=None) -> dict:
    """Create a new journal from an explicitly supplied preview/replay opening."""
    path = Path(path)
    result = run_materials(request)   # Unfunded/unsupported opening leaves no file.
    _validate_anchor_destination(path,anchor_file)
    with _staged_database(path) as staged, closing(_connect(staged,create=True)) as db:
        db.executescript(SCHEMA)
        db.execute("BEGIN IMMEDIATE")
        db.execute("INSERT INTO metadata VALUES(1,1,'materials_preview_replay',?)",
                   (canonical_hash(_opening(request)),))
        _insert(db,1,None,request,result)
        _stage_v1_anchor(anchor_file, result)
        db.execute("COMMIT")
    return result


def verify(path: Path | str, expected_close: str | None = None, *,
           expected_result_hash: str | None = None) -> dict:
    """Audit every version, optionally enforcing externally retained head hashes.

    The result hash additionally binds the full request, including frozen
    policy and provenance that may not change the physical close. Neither
    optional expected hash replaces the deterministic integrity audit.
    """
    with _audit_snapshot(Path(path)) as db:
        _, result, _, _ = _verify(db, expected_close=expected_close,
                                 expected_result_hash=expected_result_hash)
        return result


def append(path: Path | str, expected_close: str, periods: list[dict], *,
           expected_result_hash: str | None = None, anchor_file=None) -> dict:
    """Continue a committed close without accepting duplicate or historical receipts."""
    _need(isinstance(periods, list) and bool(periods), "append requires new periods")
    db = _connect(Path(path))
    try:
        db.execute("BEGIN IMMEDIATE")
        _need(isinstance(expected_close, str), "expected close hash required")
        request, result, seq, previous_close = _verify(
            db, expected_close=expected_close, expected_result_hash=expected_result_hash,
            future_periods=periods)
        _insert(db,seq+1,previous_close,request,result)
        _stage_v1_anchor(anchor_file, result)
        db.execute("COMMIT")
        return result
    except sqlite3.OperationalError as exc:
        raise MaterialsStoreError("materials store append could not complete") from exc
    finally:
        db.close()  # No commit on error: SQLite rolls back the transaction.


def recover(path: Path | str, expected_close: str, periods: list[dict], *,
            expected_result_hash: str) -> dict:
    """Recover an append's lost output, proving its exact intended final version.

    Both externally retained V1 anchors are mandatory: the physical close
    alone does not bind all prior request metadata. Never recover from an
    arbitrary internally consistent tail.
    """
    _need(type(periods) is list and bool(periods), "recover requires intended new periods")
    _need(type(expected_close) is str and type(expected_result_hash) is str,
          "recover requires both prior close and result hash")
    with _audit_snapshot(Path(path)) as db:
        head_request, result, seq, _ = _verify(db)
        _need(seq > 1, "no appended version to recover")
        prior = db.execute("SELECT close_hash,result_hash,request_json FROM versions WHERE seq=?",
                           (seq-1,)).fetchone()
        _need(prior is not None and prior[:2] == (expected_close,expected_result_hash),
              "stale or wrong retained prior anchors")
        prefix_count = len(_request_from_json(prior[2])["periods"])
        _need(canonical_dumps(head_request["periods"][prefix_count:]) == canonical_dumps(periods),
              "committed tail does not equal intended append packet")
        return result


def recover_init(path: Path | str, request: dict) -> dict:
    """Recover lost initialization output from the independently retained request."""
    with _audit_snapshot(Path(path)) as db:
        head_request, result, seq, _ = _verify(db)
        _need(seq == 1 and canonical_dumps(head_request) == canonical_dumps(request),
              "committed journal does not equal intended opening request")
        return result


def main() -> int:
    parser = argparse.ArgumentParser(description="Append-only noncanonical materials journal")
    subparsers = parser.add_subparsers(dest="command", required=True)
    init = subparsers.add_parser("init")
    init.add_argument("store", type=Path)
    init.add_argument("request", type=Path)
    init.add_argument("--anchor-file", type=Path, help="exclusive durable candidate anchor before commit")
    add = subparsers.add_parser("append")
    add.add_argument("store", type=Path)
    add.add_argument("expected_close")
    add.add_argument("periods", type=Path, help="JSON array containing future periods only")
    add.add_argument("--expected-result-hash")
    add.add_argument("--anchor-file", type=Path, help="exclusive durable candidate anchor before commit")
    rec = subparsers.add_parser("recover")
    rec.add_argument("store", type=Path)
    rec.add_argument("expected_close")
    rec.add_argument("periods", type=Path)
    rec.add_argument("--expected-result-hash", required=True)
    rec_init = subparsers.add_parser("recover-init")
    rec_init.add_argument("store", type=Path)
    rec_init.add_argument("request", type=Path)
    check = subparsers.add_parser("verify")
    check.add_argument("store", type=Path)
    check.add_argument("--expected-close")
    check.add_argument("--expected-result-hash")
    args = parser.parse_args()
    try:
        if args.command == "init":
            result = initialize(args.store,json.loads(args.request.read_text(encoding="utf-8")),
                                anchor_file=args.anchor_file)
        elif args.command == "append":
            result = append(args.store,args.expected_close,
                            json.loads(args.periods.read_text(encoding="utf-8")),
                            expected_result_hash=args.expected_result_hash,
                            anchor_file=args.anchor_file)
        elif args.command == "recover":
            result = recover(args.store,args.expected_close,
                             json.loads(args.periods.read_text(encoding="utf-8")),
                             expected_result_hash=args.expected_result_hash)
        elif args.command == "recover-init":
            result = recover_init(args.store,json.loads(args.request.read_text(encoding="utf-8")))
        else:
            result = verify(args.store,args.expected_close,
                            expected_result_hash=args.expected_result_hash)
    except (ValueError, KeyError, TypeError, OSError, sqlite3.Error) as exc:
        parser.exit(2,f"materials-store: {exc}\n")
    _emit_result(parser, result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
