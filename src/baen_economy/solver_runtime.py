"""Run pinned native integer optimization in one bounded child per interpreter.

Model exchange is internal JSON, never a campaign receipt. Native errors,
pipe failures, malformed responses and timeouts fail closed; no result or
automatic replay is allowed after an abnormal solve. Existing Decimal
feasibility and independent material execution checks remain authoritative.
"""
from __future__ import annotations

import atexit
import json
import math
import os
import queue
import subprocess
import sys
import threading
from types import SimpleNamespace
from pathlib import Path

from .materials import MaterialsError, need

# A solve's native budget remains 60s. The extra wall-clock grace covers
# worker launch, model serialization/IPC, and orderly exit, including Windows.
WALL_TIMEOUT_SECONDS = 75
MAX_NONZEROS = 4_000_000
MAX_MODEL_BYTES = 128 * 1024 * 1024
MAX_RESPONSE_BYTES = 1 * 1024 * 1024
_FAILURE = object()
_lock = threading.Lock()
_worker = None


def _worker_command():
    return [sys.executable, "-P", "-u", "-m", "baen_economy._highs_worker"]


def _bounds(values):
    out=[]
    for x in values:
        need(not math.isnan(x),"invalid native optimizer bound")
        out.append(float(x) if math.isfinite(x) else ("+inf" if x>0 else "-inf"))
    return out


def _encode_model(c, integrality, bounds, constraints, options):
    from scipy.sparse import csc_array
    need(options.get("presolve") is False and options.get("mip_rel_gap")==0.0
         and 0 < options.get("time_limit",0)<=60,
         "native optimizer requires audited zero-gap and bounded no-presolve options")
    matrix = None
    if constraints is not None:
        a=csc_array(constraints.A)
        need(a.nnz<=MAX_NONZEROS,"native optimizer IPC exceeds supported coefficient count")
        matrix=dict(shape=list(a.shape),indptr=a.indptr.tolist(),
                    indices=a.indices.tolist(),data=a.data.tolist(),
                    lb=_bounds(constraints.lb),ub=_bounds(constraints.ub))
    return dict(c=c.tolist(),integrality=integrality.tolist(),
                lower=_bounds(bounds.lb),upper=_bounds(bounds.ub),
                constraints=matrix,options=options)


class _Worker:
    def __init__(self):
        self.owner=os.getpid()
        env=dict(os.environ)
        # One solver per interpreter, one native numerical worker thread.
        # Do not inherit an oversized BLAS/OpenMP pool on a busy GM host.
        root=str(Path(__file__).resolve().parent.parent)
        env["PYTHONPATH"]=root+(os.pathsep+env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
        env.update(OMP_NUM_THREADS="1",OPENBLAS_NUM_THREADS="1",
                   MKL_NUM_THREADS="1",NUMEXPR_NUM_THREADS="1")
        self.proc=subprocess.Popen(_worker_command(),stdin=subprocess.PIPE,
                                   stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                                   env=env,bufsize=0)
        self.replies=queue.Queue(maxsize=2)
        self.counter=0
        self.reader=threading.Thread(target=self._read,daemon=True,
                                     name="baen-highs-replies")
        self.reader.start()

    def _read(self):
        try:
            while True:
                reply=self.proc.stdout.readline(MAX_RESPONSE_BYTES+1)
                if not reply or len(reply)>MAX_RESPONSE_BYTES or not reply.endswith(b"\n"):
                    break
                # At most one response per request is legitimate. Never block
                # a cleanup thread on an unexpectedly chatty child.
                self.replies.put_nowait(reply)
        except (OSError,ValueError,queue.Full):
            pass
        finally:
            try:self.replies.put_nowait(_FAILURE)
            except queue.Full:pass

    def send(self, model):
        self.counter+=1
        ident=self.counter
        payload=json.dumps(dict(id=ident,model=model),allow_nan=False,
                           separators=(",",":")).encode("ascii")+b"\n"
        need(len(payload)<=MAX_MODEL_BYTES,"native optimizer IPC exceeds supported transfer size")
        # Pipe writes can block as well as reads. A wall-clock timeout must
        # also encompass writing a large matrix to an unresponsive child.
        def write():
            try:
                view=memoryview(payload)
                while view:
                    sent=self.proc.stdin.write(view)
                    if not sent:raise BrokenPipeError("native solver pipe closed")
                    view=view[sent:]
            except (OSError,ValueError):
                try:self.replies.put_nowait(_FAILURE)
                except queue.Full:pass
        writer=threading.Thread(target=write,daemon=True,name="baen-highs-request")
        writer.start()
        try:
            reply=self.replies.get(timeout=WALL_TIMEOUT_SECONDS)
        except queue.Empty as exc:
            raise MaterialsError("native optimizer worker exceeded wall-clock deadline; no solution") from exc
        if reply is _FAILURE:
            raise MaterialsError("native optimizer worker exited or pipe failed; no solution")
        try:
            out=json.loads(reply)
            need(type(out) is dict and out.get("id")==ident and
                 set(out)=={"id","success","status","x"},
                 "invalid or failed native optimizer worker response; no solution")
            need(type(out["success"]) is bool and type(out["status"]) is int,
                 "invalid native optimizer status")
            x=out["x"]
            need(x is None or (type(x) is list and len(x)==len(model["c"]) and
                 all(type(v) in (int,float) and math.isfinite(v) for v in x)),
                 "invalid native optimizer vector")
            need(not out["success"] or (out["status"]==0 and x is not None),
                 "native optimizer reported inconsistent success")
            return SimpleNamespace(success=out["success"],status=out["status"],x=x)
        except (ValueError,TypeError,KeyError) as exc:
            raise MaterialsError("invalid native optimizer response; no solution") from exc

    def stop(self, *, graceful=False):
        if self.owner!=os.getpid():
            # After fork, these are inherited descriptors, not our child.
            # Never terminate or wait for the parent's active solver.
            for stream in (self.proc.stdin,self.proc.stdout):
                try:stream.close()
                except (OSError,ValueError):pass
            return
        if graceful:
            try:self.proc.stdin.close()
            except (OSError,ValueError):pass
            try:self.proc.wait(timeout=1)
            except subprocess.TimeoutExpired:pass
        if self.proc.poll() is None:
            try:self.proc.kill()
            except OSError:pass
        try:self.proc.wait(timeout=5)
        except (OSError,subprocess.TimeoutExpired):pass
        for stream in (self.proc.stdin,self.proc.stdout):
            try:stream.close()
            except (OSError,ValueError):pass


def isolated_milp(*, c, integrality, bounds, constraints, options):
    """The SciPy-compatible subset used by all three exact public planners."""
    global _worker
    model=_encode_model(c,integrality,bounds,constraints,options)
    need(_lock.acquire(timeout=WALL_TIMEOUT_SECONDS),
         "native optimizer worker busy beyond deadline; no solution")
    try:
        if _worker is None or _worker.proc.poll() is not None:
            if _worker is not None:_worker.stop()
            try:_worker=_Worker()
            except OSError as exc:raise MaterialsError("native optimizer worker failed to start; no solution") from exc
        try:
            return _worker.send(model)
        except BaseException:
            # In particular, a solver process failure cannot become a partial
            # successful preview, and cannot rerun a reserved stochastic attempt.
            _worker.stop()
            _worker=None
            raise
    finally:
        _lock.release()


def _shutdown():
    global _worker
    if _worker is not None:
        _worker.stop(graceful=True)
        _worker=None


def _after_fork():
    global _worker,_lock
    if _worker is not None:
        _worker.stop()
    _worker=None
    _lock=threading.Lock()


atexit.register(_shutdown)
if hasattr(os,"register_at_fork"):
    os.register_at_fork(after_in_child=_after_fork)
