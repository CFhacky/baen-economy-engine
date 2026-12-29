"""Compact, externally anchored materials continuation, not campaign authority.

V1 keeps every cumulative request/result. V2 keeps one frozen opening, one
input and cryptographic receipt/roll commitments per period, and one current
state including all duplicate identities. Fast append checks the full compact
hash chain against a separately retained anchor, then computes ONLY new
periods. Full audit independently reproduces all historic receipts/dice and
the final state from the original opening. No canonical writes.
"""
from __future__ import annotations

import argparse
from contextlib import closing
from decimal import Context, localcontext
from functools import lru_cache
import hashlib
import json
import os
from pathlib import Path
import sqlite3

from . import materials_store as v1
from .materials import _run
from .materials_checkpoint_state import SCHEMA as STATE_SCHEMA
from .operator_codec import canonical_dumps, canonical_hash

SCHEMA = "tnp.economy.materials-compact-journal/1"
MAX_TOTAL_PERIODS = 1200  # 100 years of monthly closes; actual period units are caller-defined.
MAX_APPEND_PERIODS = 120
AUDIT_BATCH = 24

SCHEMA_SQL = """
CREATE TABLE metadata (
 singleton INTEGER PRIMARY KEY CHECK(singleton=1),
 schema TEXT NOT NULL,
 opening_json TEXT NOT NULL,
 opening_hash TEXT NOT NULL CHECK(length(opening_hash)=64),
 calculator_hash TEXT NOT NULL CHECK(length(calculator_hash)=64)
);
CREATE TABLE periods (
 seq INTEGER PRIMARY KEY CHECK(seq>0),
 period INTEGER NOT NULL UNIQUE,
 input_json TEXT NOT NULL,
 input_hash TEXT NOT NULL CHECK(length(input_hash)=64),
 parent_close TEXT NOT NULL CHECK(length(parent_close)=64),
 close_hash TEXT NOT NULL UNIQUE CHECK(length(close_hash)=64),
 rolls_hash TEXT NOT NULL CHECK(length(rolls_hash)=64),
 chain_hash TEXT NOT NULL UNIQUE CHECK(length(chain_hash)=64)
);
CREATE TABLE checkpoint (
 singleton INTEGER PRIMARY KEY CHECK(singleton=1),
 seq INTEGER NOT NULL REFERENCES periods(seq),
 state_json TEXT NOT NULL,
 state_hash TEXT NOT NULL CHECK(length(state_hash)=64),
 anchor TEXT NOT NULL CHECK(length(anchor)=64)
);
CREATE TRIGGER metadata_no_insert BEFORE INSERT ON metadata
 WHEN EXISTS(SELECT 1 FROM metadata) BEGIN SELECT RAISE(ABORT,'immutable opening'); END;
CREATE TRIGGER metadata_no_update BEFORE UPDATE ON metadata
 BEGIN SELECT RAISE(ABORT,'immutable opening'); END;
CREATE TRIGGER metadata_no_delete BEFORE DELETE ON metadata
 BEGIN SELECT RAISE(ABORT,'immutable opening'); END;
CREATE TRIGGER periods_no_update BEFORE UPDATE ON periods
 BEGIN SELECT RAISE(ABORT,'append-only periods'); END;
CREATE TRIGGER periods_no_delete BEFORE DELETE ON periods
 BEGIN SELECT RAISE(ABORT,'append-only periods'); END;
CREATE TRIGGER periods_append BEFORE INSERT ON periods
 WHEN NEW.seq != (SELECT COALESCE(MAX(seq),0)+1 FROM periods)
 OR EXISTS(SELECT 1 FROM periods WHERE period=NEW.period OR close_hash=NEW.close_hash OR chain_hash=NEW.chain_hash)
 OR (NEW.seq>1 AND NOT (NEW.parent_close IS (SELECT close_hash FROM periods ORDER BY seq DESC LIMIT 1)))
 BEGIN SELECT RAISE(ABORT,'nonlinear period chain'); END;
CREATE TRIGGER checkpoint_no_insert BEFORE INSERT ON checkpoint
 WHEN EXISTS(SELECT 1 FROM checkpoint) OR NEW.seq != (SELECT MAX(seq) FROM periods)
 BEGIN SELECT RAISE(ABORT,'invalid checkpoint insert'); END;
CREATE TRIGGER checkpoint_move_forward BEFORE UPDATE ON checkpoint
 WHEN NEW.singleton!=OLD.singleton OR NEW.seq<=OLD.seq OR NEW.seq!=(SELECT MAX(seq) FROM periods)
 BEGIN SELECT RAISE(ABORT,'invalid checkpoint advance'); END;
CREATE TRIGGER checkpoint_no_delete BEFORE DELETE ON checkpoint
 BEGIN SELECT RAISE(ABORT,'checkpoint cannot be deleted'); END;
"""

Error = v1.MaterialsStoreError
need = v1._need
digest = v1._digest


@lru_cache(maxsize=1)
def _schema_objects():
    with closing(sqlite3.connect(":memory:")) as db:
        db.executescript(SCHEMA_SQL)
        return v1._actual_schema(db)


def _connect(path, create=False):
    db = sqlite3.connect(path if create else path.resolve().as_uri()+"?mode=rw",
                         uri=not create, isolation_level=None, timeout=5.0)
    try:
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA synchronous=EXTRA")
        if not create:
            need(v1._actual_schema(db) == _schema_objects(), "compact journal schema or protections changed")
    except BaseException:
        db.close()
        raise
    return db


def _hash_string(value):
    need(type(value) is str and len(value) == 64 and all(c in "0123456789abcdef" for c in value),
         "invalid SHA-256 commitment")
    return value


def _decode(raw, hash_value):
    need(type(raw) is str and digest(raw) == _hash_string(hash_value), "stored input or checkpoint hash mismatch")
    try:
        obj = json.loads(raw)
    except (TypeError, ValueError) as exc:
        raise Error("malformed compact journal JSON") from exc
    need(canonical_dumps(obj) == raw, "noncanonical compact journal JSON")
    return obj


def _genesis(opening_hash):
    return canonical_hash({"schema": SCHEMA, "opening_hash": opening_hash})


def _chain(previous, seq, period, input_hash, parent, close, rolls_hash):
    return canonical_hash(dict(previous=previous, seq=seq, period=period, input_hash=input_hash,
                               parent_close=parent, close_hash=close, rolls_hash=rolls_hash))


def _source_fingerprint():
    # Bind installed source bytes for all material-state/dice/contract
    # dependencies. Universal newline normalization makes ordinary Git
    # CRLF checkouts match the same source on Linux. A code change is a
    # fail-closed fast-resume boundary, even if the change is harmless.
    root=Path(__file__).resolve().parent
    names=("materials.py","materials_checkpoint_state.py","materials_compact_store.py",
           "materials_store.py","industrial_contracts.py","industrial_registry.py",
           "operator_dice.py","operator_codec.py","source_values.py","stockflow.py","domain.py","events.py")
    return canonical_hash({name:hashlib.sha256((root/name).read_text(encoding="utf-8").encode("utf-8")).hexdigest()
                           for name in names})


# Capture at module import, not the first calculation or write.
_LOADED_CALCULATOR_HASH=_source_fingerprint()


def calculator_hash():
    return _LOADED_CALCULATOR_HASH


def _assert_source_unchanged():
    need(_source_fingerprint()==_LOADED_CALCULATOR_HASH,
         "calculator source changed since import; restart with a reviewed immutable source tree")


def _anchor(opening_hash, seq, chain_hash, close, state_hash, calc):
    return canonical_hash(dict(schema=SCHEMA, state_schema=STATE_SCHEMA, opening_hash=opening_hash,
                               calculator_hash=calc,
                               seq=seq, chain_hash=chain_hash, close_hash=close, state_hash=state_hash))


def _segment(opening, periods, state=None):
    _assert_source_unchanged()
    need(type(periods) is list and 1 <= len(periods) <= MAX_APPEND_PERIODS, "invalid segment length")
    captured = []
    with localcontext(Context(prec=64)):
        result = _run(dict(opening, periods=periods), _resume=state, _capture=captured.append)
    need(len(captured)==1 and not result["canonical"] and not result["campaign_time_advanced"]
         and not result["ledger"]["postable"] and not result["notion"]["write_attempted"],
         "invalid calculator checkpoint or postable result")
    return result, captured[0]


def _rows(periods, result, seq, chain_hash):
    rolls = {}
    for row in result["rolls"]:
        rolls.setdefault(row["period"], []).append(row)
    need(len(periods)==len(result["periods"]), "calculator period count mismatch")
    for i, (request, body) in enumerate(zip(periods, result["periods"]), seq+1):
        raw = canonical_dumps(request)
        ih = digest(raw)
        rh = canonical_hash(rolls.get(body["period"], []))
        close, parent = body["state_hash"], body["parent_hash"]
        chain_hash = _chain(chain_hash, i, body["period"], ih, parent, close, rh)
        yield (i, body["period"], raw, ih, parent, close, rh, chain_hash)


def _write_segment(db, opening_hash, periods, result, state, seq, chain_hash, calc):
    rows = list(_rows(periods, result, seq, chain_hash))
    db.executemany("INSERT INTO periods VALUES(?,?,?,?,?,?,?,?)", rows)
    last = rows[-1]
    raw = canonical_dumps(state)
    sh = digest(raw)
    anchor = _anchor(opening_hash, last[0], last[7], last[5], sh, calc)
    if seq == 0:
        db.execute("INSERT INTO checkpoint VALUES(1,?,?,?,?)", (last[0], raw, sh, anchor))
    else:
        db.execute("UPDATE checkpoint SET seq=?,state_json=?,state_hash=?,anchor=? WHERE singleton=1",
                   (last[0], raw, sh, anchor))
    # A trigger can silently ignore an INSERT/UPDATE. Verify actual rows and
    # the complete new checkpoint inside the transaction, before COMMIT.
    persisted=db.execute("SELECT * FROM periods WHERE seq>? ORDER BY seq", (seq,)).fetchall()
    heads=db.execute("SELECT * FROM checkpoint").fetchall()
    need(persisted==rows and heads==[(1,last[0],raw,sh,anchor)] and
         db.execute("SELECT COUNT(*) FROM periods").fetchone()[0]==last[0],
         "persisted compact period or checkpoint head mismatch")
    return anchor


def _read(db, expected_anchor=None):
    # Do not filter the singleton key: even an ignored extra row is invalid
    # journal structure, and a restored SQL trigger cannot prove none exist.
    # Repeat the connection-time guard against the actual transaction snapshot.
    need(v1._actual_schema(db) == _schema_objects(), "compact journal schema or protections changed")
    meta = db.execute("SELECT singleton,schema,opening_json,opening_hash,calculator_hash "
                      "FROM metadata LIMIT 2").fetchall()
    need(len(meta)==1 and meta[0][:2]==(1,SCHEMA), "invalid compact opening singleton")
    _, _, opening_raw, opening_hash, calc = meta[0]
    calc = _hash_string(calc)
    opening = _decode(opening_raw, opening_hash)
    need(type(opening) is dict and "periods" not in opening, "invalid compact opening")
    heads = db.execute("SELECT singleton,seq,state_json,state_hash,anchor "
                       "FROM checkpoint LIMIT 2").fetchall()
    need(len(heads)==1 and heads[0][0]==1, "invalid compact checkpoint singleton")
    _, seq, raw, sh, anchor = heads[0]
    _hash_string(anchor)
    if expected_anchor is not None:
        need(_hash_string(expected_anchor)==anchor, "stale or wrong external checkpoint anchor")
    need(type(seq) is int and 1<=seq<=MAX_TOTAL_PERIODS, "invalid compact checkpoint count")
    state = _decode(raw, sh)
    need(type(state) is dict and state.get("schema")==STATE_SCHEMA and state.get("opening_hash")==opening_hash,
         "checkpoint state schema or opening mismatch")
    # Check the *whole* compact input/commitment chain even on fast append.
    # No historical simulation or cumulative receipt serialization is needed.
    chain = _genesis(opening_hash)
    previous_close = None
    count = 0
    for count, entry in enumerate(db.execute("SELECT * FROM periods ORDER BY seq"), 1):
        n, p, event_raw, ih, parent, close, rh, claimed_chain = entry
        need(n==count and p==opening["opening_period"]+count and count<=seq,
             "period chain missing or reordered")
        need(type(event_raw) is str and digest(event_raw)==_hash_string(ih),
             "historical period input hash or type mismatch")
        _hash_string(parent); _hash_string(close); _hash_string(rh)
        need(previous_close is None or parent==previous_close, "historical parent close mismatch")
        chain = _chain(chain, n, p, ih, parent, close, rh)
        need(chain==claimed_chain, "historical chain commitment mismatch")
        previous_close = close
    need(count==seq and state.get("close_hash")==previous_close
         and state.get("period")==opening["opening_period"]+seq, "checkpoint head mismatch")
    need(anchor==_anchor(opening_hash, seq, chain, previous_close, sh, calc), "checkpoint anchor mismatch")
    return opening, opening_hash, state, seq, chain, anchor, calc


def _output(operation, state, seq, anchor, calc, *, result=None, audited=False,
            authenticated=False, periods=None, rolls=None):
    return dict(schema=SCHEMA, operation=operation, canonical=False, campaign_time_advanced=False,
                ledger_postable=False, notion_write_attempted=False,
                historical_periods=seq, full_history_replayed=audited,
                external_anchor_verified=authenticated,
                calculator_hash=calc, running_calculator_matches=calc==calculator_hash(),
                checkpoint=dict(anchor=anchor, period=state["period"], close_hash=state["close_hash"]),
                periods=(result["periods"] if result is not None else periods or []),
                rolls=(result["rolls"] if result is not None else rolls or []))


def _stage_anchor_file(path, state, anchor):
    v1._write_anchor_file(path, dict(anchor=anchor, period=state["period"], close_hash=state["close_hash"]))


def _create(path, opening, periods, result, state, *, anchor_file=None):
    v1._validate_anchor_destination(path,anchor_file)
    with v1._staged_database(Path(path)) as staged, closing(_connect(staged, create=True)) as db:
        db.executescript(SCHEMA_SQL)
        db.execute("BEGIN IMMEDIATE")
        raw=canonical_dumps(opening); oh=digest(raw); calc=calculator_hash()
        db.execute("INSERT INTO metadata VALUES(1,?,?,?,?)", (SCHEMA,raw,oh,calc))
        anchor=_write_segment(db,oh,periods,result,state,0,_genesis(oh),calc)
        _stage_anchor_file(anchor_file,state,anchor)
        db.execute("COMMIT")
    return _output("initialize",state,len(periods),anchor,calc,result=result,audited=True)

def initialize(path, request, *, anchor_file=None):
    """Validate a new declarative opening and compute its first segment."""
    need(type(request) is dict and type(request.get("periods")) is list, "invalid material request")
    opening={k:v for k,v in request.items() if k!="periods"}
    periods=request["periods"]
    result,state=_segment(opening,periods)
    return _create(Path(path),opening,periods,result,state,anchor_file=anchor_file)


def append(path, expected_anchor, periods, *, anchor_file=None):
    """Fast append; caller MUST supply independently retained prior anchor."""
    _hash_string(expected_anchor)
    need(type(periods) is list and 1<=len(periods)<=MAX_APPEND_PERIODS, "invalid append period count")
    try:
        with closing(_connect(Path(path))) as db:
            db.execute("BEGIN IMMEDIATE")
            opening,oh,state,seq,chain,_,calc=_read(db,expected_anchor)
            need(calc==calculator_hash(), "calculator revision changed; fast resume refused")
            need(seq+len(periods)<=MAX_TOTAL_PERIODS, "compact journal horizon exceeded")
            result, next_state=_segment(opening,periods,state)
            anchor=_write_segment(db,oh,periods,result,next_state,seq,chain,calc)
            _stage_anchor_file(anchor_file,next_state,anchor)
            db.execute("COMMIT")
            return _output("append",next_state,seq+len(periods),anchor,calc,result=result,authenticated=True)
    except sqlite3.OperationalError as exc:
        raise Error("compact journal append could not complete") from exc


def _audit(db, read, expected_anchor, include_receipts, *, prefix_anchor=None):
    return _audit_rows(db.execute("SELECT * FROM periods ORDER BY seq").fetchall(),
                       read, expected_anchor, include_receipts, prefix_anchor=prefix_anchor)


def _audit_rows(snapshot, read, expected_anchor, include_receipts, *, prefix_anchor=None):
    opening,oh,stored,seq,chain,anchor,calc=read
    audit_state=None
    audit_chain=_genesis(oh)
    all_periods=[]; all_rolls=[]
    offset=0
    # Recovery independently recomputes the prior checkpoint in the same
    # replay, stopping a batch exactly at the externally anchored boundary.
    while True:
        size=AUDIT_BATCH
        if prefix_anchor is not None and offset<prefix_anchor[0]:
            size=min(size,prefix_anchor[0]-offset)
        rows=snapshot[offset:offset+size]
        if not rows:
            break
        inputs=[_decode(row[2],row[3]) for row in rows]
        result,audit_state=_segment(opening,inputs,audit_state)
        reproduced=list(_rows(inputs,result,offset,audit_chain))
        need(reproduced==rows,"historical receipt or dice does not reproduce")
        offset+=len(rows); audit_chain=reproduced[-1][7]
        if prefix_anchor is not None and offset==prefix_anchor[0]:
            prior=_anchor(oh,offset,audit_chain,audit_state["close_hash"],
                          canonical_hash(audit_state),calc)
            need(prior==prefix_anchor[1], "stale or wrong retained prior checkpoint anchor")
        if include_receipts:
            all_periods.extend(result["periods"]); all_rolls.extend(result["rolls"])
    need(offset==seq and audit_chain==chain and canonical_dumps(audit_state)==canonical_dumps(stored),
         "checkpoint calculation state does not reproduce")
    return _output("verify",audit_state,seq,anchor,calc,audited=True,authenticated=expected_anchor is not None,
                   periods=all_periods,rolls=all_rolls)


def verify(path, expected_anchor=None, *, include_receipts=False):
    """Independently replay ALL history; default output excludes old receipts.

    An external anchor proves continuity with the retained journal identity;
    without one this verifies internal reproducibility, not external trust.
    Optional receipt export reproduces exact historical period bodies and dice.
    """
    try:
        # Capture an internally consistent, anchor-authenticated immutable read
        # snapshot under a short transaction. The long deterministic replay
        # neither touches the live DB nor prevents a concurrent writer.
        with closing(_connect(Path(path))) as db:
            db.execute("BEGIN")
            read=_read(db,expected_anchor)
            v1._integrity(db)
            snapshot=db.execute("SELECT * FROM periods ORDER BY seq").fetchall()
            db.execute("COMMIT")
        return _audit_rows(snapshot,read,expected_anchor,include_receipts)
    except sqlite3.OperationalError as exc:
        raise Error("compact journal audit could not capture snapshot") from exc


def recover(path, expected_anchor, periods):
    """Recover lost output only for an exact, independently anchored append.

    A self-consistent database-local tail does not authenticate itself. The
    entire prior anchor (including reconstructed state) is independently
    replayed and the intended suffix must be the entire committed extension.
    """
    _hash_string(expected_anchor)
    need(type(periods) is list and 1<=len(periods)<=MAX_APPEND_PERIODS,
         "recover requires intended append periods")
    with closing(_connect(Path(path))) as db:
        db.execute("BEGIN")
        read=_read(db)
        opening,_,_,seq,*_=read
        prefix=seq-len(periods)
        need(prefix>0, "no committed append after retained prior checkpoint")
        tail=db.execute("SELECT input_json FROM periods WHERE seq>? ORDER BY seq", (prefix,)).fetchall()
        need(tail==[(canonical_dumps(p),) for p in periods],
             "committed tail does not equal intended append packet")
        out=_audit(db,read,None,True,prefix_anchor=(prefix,expected_anchor))
        out["operation"]="recover"
        out["external_anchor_verified"]=True
        out["periods"]=out["periods"][prefix:]
        out["rolls"]=[r for r in out["rolls"] if r["period"]>opening["opening_period"]+prefix]
        return out


def recover_init(path, request):
    """Recover initialization output from the independently retained opening."""
    need(type(request) is dict and type(request.get("periods")) is list and
         1<=len(request["periods"])<=MAX_APPEND_PERIODS, "invalid intended opening request")
    with closing(_connect(Path(path))) as db:
        db.execute("BEGIN")
        read=_read(db)
        opening,_,_,seq,*_=read
        need(canonical_dumps(opening)==canonical_dumps(v1._opening(request)) and
             seq==len(request["periods"]) and
             db.execute("SELECT input_json FROM periods ORDER BY seq").fetchall()==
             [(canonical_dumps(p),) for p in request["periods"]],
             "committed journal does not equal intended opening request")
        out=_audit(db,read,None,True)
        out["operation"]="recover-init"
        return out


def rebase_calculator(source, destination, expected_anchor, *, anchor_file=None):
    """Audit every close on the running calculator before creating a new journal.

    Never amend the old journal. Changed outputs or internal state require
    independent adjudication; they are not silently accepted as migration.
    The new anchor binds the new exact calculator fingerprint to the same
    frozen inputs and reproduced receipt commitments.
    """
    _hash_string(expected_anchor)
    destination=Path(destination)
    v1._validate_anchor_destination(destination,anchor_file)
    with closing(_connect(Path(source))) as old:
        old.execute("BEGIN")
        v1._integrity(old)
        read=_read(old,expected_anchor)
        opening,oh,state,seq,chain,prior_anchor,prior_calc=read
        _audit(old,read,expected_anchor,False)
        calc=calculator_hash()
        need(calc!=prior_calc,"calculator revision unchanged; rebase unnecessary")
        with v1._staged_database(destination) as staged, closing(_connect(staged,create=True)) as new:
            new.executescript(SCHEMA_SQL)
            new.execute("BEGIN IMMEDIATE")
            new.execute("INSERT INTO metadata VALUES(1,?,?,?,?)", (SCHEMA,canonical_dumps(opening),oh,calc))
            new.executemany("INSERT INTO periods VALUES(?,?,?,?,?,?,?,?)",old.execute("SELECT * FROM periods ORDER BY seq"))
            raw=canonical_dumps(state); sh=digest(raw)
            anchor=_anchor(oh,seq,chain,state["close_hash"],sh,calc)
            new.execute("INSERT INTO checkpoint VALUES(1,?,?,?,?)",(seq,raw,sh,anchor))
            _read(new,anchor)
            _stage_anchor_file(anchor_file,state,anchor)
            new.execute("COMMIT")
        out=_output("rebase-calculator",state,seq,anchor,calc,audited=True)
        out["prior_anchor_verified"]=True
        out["prior_anchor"]=prior_anchor
        out["prior_calculator_hash"]=prior_calc
        return out

def migrate_v1(source, destination, expected_close, expected_result_hash, *, anchor_file=None):
    """Independently verify old journal and copy its exact history, never overwrite it."""
    _hash_string(expected_close); _hash_string(expected_result_hash)
    with closing(v1._connect(Path(source))) as db:
        db.execute("BEGIN")
        v1._integrity(db)
        request, original, _, _ = v1._verify(db, expected_close=expected_close,
                                             expected_result_hash=expected_result_hash)
    opening={k:v for k,v in request.items() if k!="periods"}
    result,state=_segment(opening,request["periods"])
    need(result==original,"legacy result did not reproduce during migration")
    out=_create(Path(destination),opening,request["periods"],result,state,anchor_file=anchor_file)
    out["operation"]="migrate-v1"
    out["legacy_result_hash"]=expected_result_hash
    out["legacy_anchor_verified"]=True
    return out


def backup(source, destination, expected_anchor):
    """SQLite snapshot backup to a new path; no replay or inferred approval.

    Verify physical structure and the externally anchored logical head in
    both source and staged copy before publishing. A preexisting destination
    or journal/WAL/SHM sidecar is never overwritten.
    """
    _hash_string(expected_anchor)
    with closing(_connect(Path(source))) as old:
        old.execute("BEGIN")
        v1._integrity(old)
        read=_read(old,expected_anchor)
        _,_,state,seq,_,anchor,calc=read
        with v1._staged_database(Path(destination)) as stage:
            with closing(sqlite3.connect(stage,isolation_level=None)) as copy:
                copy.execute("PRAGMA synchronous=EXTRA")
                old.backup(copy)
                v1._integrity(copy)
                _read(copy,expected_anchor)
        old.execute("COMMIT")
    return _output("backup",state,seq,anchor,calc,authenticated=True)


def export_inputs(path, expected_anchor):
    """Export anchor-authenticated inputs even if the calculator has changed.

    Not a replay, equivalence claim, canonical ledger or migration. A new
    calculator must be independently adjudicated against these saved inputs.
    """
    _hash_string(expected_anchor)
    with closing(_connect(Path(path))) as db:
        db.execute("BEGIN")
        v1._integrity(db)
        opening,_,state,seq,_,anchor,calc=_read(db,expected_anchor)
        periods=[_decode(raw,h) for raw,h in db.execute("SELECT input_json,input_hash FROM periods ORDER BY seq")]
    return dict(schema="tnp.economy.materials-anchored-input-export/1",request=dict(opening,periods=periods),
                prior_anchor=anchor,prior_calculator_hash=calc,external_anchor_verified=True,
                full_history_replayed=False,canonical=False,ledger_postable=False,campaign_time_advanced=False,
                historical_periods=seq,prior_close_hash=state["close_hash"])



def main():
    p=argparse.ArgumentParser(description=__doc__)
    sub=p.add_subparsers(dest="command",required=True)
    init=sub.add_parser("init"); init.add_argument("store",type=Path);init.add_argument("request",type=Path)
    add=sub.add_parser("append");add.add_argument("store",type=Path);add.add_argument("anchor");add.add_argument("periods",type=Path)
    rec=sub.add_parser("recover");rec.add_argument("store",type=Path);rec.add_argument("anchor");rec.add_argument("periods",type=Path)
    rec_init=sub.add_parser("recover-init");rec_init.add_argument("store",type=Path);rec_init.add_argument("request",type=Path)
    check=sub.add_parser("verify");check.add_argument("store",type=Path);check.add_argument("--anchor");check.add_argument("--include-receipts",action="store_true")
    migrate=sub.add_parser("migrate-v1");migrate.add_argument("source",type=Path);migrate.add_argument("destination",type=Path)
    migrate.add_argument("expected_close");migrate.add_argument("expected_result_hash")
    bak=sub.add_parser("backup");bak.add_argument("source",type=Path);bak.add_argument("destination",type=Path);bak.add_argument("anchor")
    exp=sub.add_parser("export-inputs");exp.add_argument("store",type=Path);exp.add_argument("anchor")
    rebase=sub.add_parser("rebase-calculator");rebase.add_argument("source",type=Path);rebase.add_argument("destination",type=Path);rebase.add_argument("anchor")
    for cli in (init,add,migrate,rebase):
        cli.add_argument("--anchor-file",type=Path,help="exclusive durable candidate anchor before commit")
    args=p.parse_args()
    try:
        if args.command=="init": result=initialize(args.store,json.loads(args.request.read_text(encoding="utf-8")),anchor_file=args.anchor_file)
        elif args.command=="append": result=append(args.store,args.anchor,json.loads(args.periods.read_text(encoding="utf-8")),anchor_file=args.anchor_file)
        elif args.command=="recover": result=recover(args.store,args.anchor,json.loads(args.periods.read_text(encoding="utf-8")))
        elif args.command=="recover-init": result=recover_init(args.store,json.loads(args.request.read_text(encoding="utf-8")))
        elif args.command=="verify": result=verify(args.store,args.anchor,include_receipts=args.include_receipts)
        elif args.command=="backup": result=backup(args.source,args.destination,args.anchor)
        elif args.command=="export-inputs": result=export_inputs(args.store,args.anchor)
        elif args.command=="migrate-v1": result=migrate_v1(args.source,args.destination,args.expected_close,args.expected_result_hash,anchor_file=args.anchor_file)
        else: result=rebase_calculator(args.source,args.destination,args.anchor,anchor_file=args.anchor_file)
    except (ValueError,KeyError,TypeError,OSError,sqlite3.Error) as exc:
        p.exit(2,f"materials-compact-store: {exc}\n")
    v1._emit_result(p,result)
    return 0


if __name__=="__main__": raise SystemExit(main())
