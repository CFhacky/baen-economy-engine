"""Private subprocess protocol for SciPy 1.17.0; never a GM entry point."""
from __future__ import annotations
import json
import sys

from .production_planner import SCIPY_VERSION
from .solver_runtime import MAX_MODEL_BYTES


def main():
    import numpy as np
    import scipy
    from scipy.optimize import milp, Bounds, LinearConstraint
    from scipy.sparse import csc_array
    if scipy.__version__!=SCIPY_VERSION:
        return 3
    for line in iter(lambda:sys.stdin.buffer.readline(MAX_MODEL_BYTES+1),b""):
        if len(line)>MAX_MODEL_BYTES or not line.endswith(b"\n"):
            return 4
        try:
            envelope=json.loads(line);m=envelope["model"];ident=envelope["id"]
            bound=Bounds(np.asarray(m["lower"],dtype=float),np.asarray(m["upper"],dtype=float))
            rows=m["constraints"]
            constraint=None
            if rows is not None:
                matrix=csc_array((np.asarray(rows["data"],dtype=float),
                                  np.asarray(rows["indices"],dtype=np.int32),
                                  np.asarray(rows["indptr"],dtype=np.int32)),
                                 shape=tuple(rows["shape"]))
                constraint=LinearConstraint(matrix,np.asarray(rows["lb"],dtype=float),
                                            np.asarray(rows["ub"],dtype=float))
            opts=m["options"]
            if not (opts["presolve"] is False and opts["mip_rel_gap"]==0.0 and 0<opts["time_limit"]<=60):
                return 4
            # SciPy forwards the HiGHS-native threads option (warning goes to
            # stderr), preventing a worker from multiplying host CPU pools.
            result=milp(c=np.asarray(m["c"],dtype=float),integrality=np.asarray(m["integrality"],dtype=int),
                        bounds=bound,constraints=constraint,options=dict(opts,threads=1))
            response=dict(id=ident,success=bool(result.success),status=int(result.status),
                          x=result.x.tolist() if result.x is not None else None)
            sys.stdout.buffer.write(json.dumps(response,separators=(",",":"),allow_nan=False).encode("ascii")+b"\n")
            sys.stdout.buffer.flush()
        except Exception:
            # Never emit model contents or internal/native partial output.
            # Parent sees EOF, discards this worker and fails closed.
            return 5
    return 0


if __name__=="__main__":
    sys.exit(main())
