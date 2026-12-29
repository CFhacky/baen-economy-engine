# Optional qualified production batch planner

Install `pip install '.[optimizer]'` (SciPy 1.17.0). Calls real upstream
`scipy.optimize.milp` (HiGHS); there is no fallback simulation pretending to be
upstream output. `plan_production(request, candidates, demand)` is a preview
only, selecting **integer** qualified process batches, not generating orders.

- `request`: an existing materials preview request with one empty future period
  and no recurring events, with an independently reconciled opening snapshot.
- `candidates`: objects with `event` (an existing qualified `process` template,
  excluding `batches` and `cost`), `demand_id`, exact decimal `cost_per_batch`,
  and positive exact decimal `priority_per_batch`. The last is caller-supplied
  utility, not projected revenue. Each template has one primary PR/FG output and
  can have BY/W outputs. Inputs must be exact identified lots at the same site
  and legal owner. C2 requires documented authorization; C3/C4/Q/living inputs
  are never automatically allocated.
- `demand`: independently-confirmed orders from genuine external buyers with ID,
  buyer, owner, site, family, unit, grade, release, `confirmed: true`,
  `net_unfilled` in exact decimal text, and source with actual authority,
  `current_actual` layer and opening period. C2 orders require individual buyer
  authorization. Net unfilled demand must already account for existing finished
  inventory assigned to this order. Order evidence is checked structurally; the
  adapter does not authenticate external source systems.

Shared constraints include unreserved input quantity, site labour, recipe/site
capacity, unfilled demand per order, and opening operating cash less the
required hold. No assumption of future receipts or access to research cash.
Exact decimal rows are integerized by common scaling and GCD reduction. Out of
range coefficients fail closed; don't silently round small measurements.
Returned integer counts and all resource totals are checked in Decimal. The
proposed process events are then exercised against the existing materials core
in-memory, including its release/assay and duplicate lot gates. The result
includes input/result hashes, events, exact resource audit, the independently
validated materials preview, and the upstream solver version. Numerical solver
optimality is not a formal global optimum proof. No demand, sale, ledger, time
or campaign state is committed; future contracts and replenishment remain a
separate sourced workflow. The caller chooses priority weights. Multi-stage
work using intermediate outputs requires separately reconciled stages, not
implicit speculative inventory.

Synthetic tests: `PYTHONPATH=src python -m unittest discover -s tests -p 'test_production_planner.py' -v`.


### Solver reliability and CI oracle

The pinned SciPy 1.17.0/HiGHS presolve is disabled because the adversarial
review reproduced both incorrect optima and a native crash. Each individual
solve has a 60-second solver time limit and zero requested relative gap;
non-success is rejected, not returned as a feasible best effort. Zero
constraints are omitted only if they are satisfied at zero; an impossible
zero constraint fails closed. Resource upper bounds above the maximum
possible activity of the bounded nonnegative variables are clipped before
integerization (never round quantities or objective locks). Returned
counts are independently reconciled against the original unmodified exact
resources. Status `solver_reported_optimal` means the numerical upstream
solver reported success; exact feasibility is checked, but formal global
optimality is **not independently proven** for arbitrary large models. The
bounded synthetic oracle enumerates every allocation and compares all three
public planners on 1,024 seeded random models each in full-profile CI.
The upstream calls remain in-process; unrelated future native faults are
not isolated by the solver time limit.
