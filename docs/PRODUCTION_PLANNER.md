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
  adapter does not authenticate external source systems. Optional nonnegative
  exact decimal `surplus_cap` is the maximum unallocated output for that
  order; zero restores a hard demand cap. If omitted, the planner permits
  bounded unavoidable stock surplus smaller than one maximum candidate
  batch (one exact quantity lattice step less). Zero unfilled demand never
  authorizes surplus-only manufacturing.

Shared constraints include unreserved input quantity, site labour, recipe/site
capacity, credited unfilled demand and its bounded unallocated stock surplus per order, and opening operating cash less the
required hold. No assumption of future receipts or access to research cash.
When the order admits surplus, each candidate has distinct integral batch
and credited-quantity columns. A credit cannot exceed that candidate's
gross output, and total credits cannot exceed confirmed demand. The exact
difference between gross output and credits is constrained as surplus; it
remains projected stock rather than a confirmed sale or payment.
Priority per batch is prorated in exact rational arithmetic only to
credited units. After maximizing credited utility, the optimizer minimizes
cost and then batch count, preventing arbitrary zero-cost surplus-only
batches. The optional cap limits unavoidable output even if equal-valued
batch recipes yield different surplus. `production_fulfillment` reports
gross, credited, surplus, cap, and unfilled quantities; `objective_exact`
reports the numerator / denominator when credited utility may not have a
terminating decimal (the existing decimal objective is the 64-digit
projection of that exact rational). In zero-surplus models the original
batch-only planner and receipt shape are retained. Five units of demand
with a six-unit batch now credits five and reports one unallocated stock
unit, rather than returning zero batches.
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
The three upstream planner call sites now share one dedicated local native
solver subprocess per Python interpreter. The parent passes the audited
integerized matrix and bounds over a length-bounded private pipe; the child
imports the exact pinned SciPy and uses one HiGHS solver thread and a bounded
BLAS/OpenMP pool. Native optimizer time is limited to 60 seconds, and the
driver allows a 75-second wall-clock response bound (including model pipe
write and process startup/import overhead), also bounding the wait for the
shared worker lock. The parent bounds coefficient count and transfer size
rather than attempting an unsafe model. An abnormal worker exit, malformed
response or timeout is a failed solve, not an incumbent or an automatic
retry. The child is torn down on failure; an explicitly later request can
start a fresh worker. Parent Decimal checks and material reconciliation still
apply. The worker has distinct stdin/stdout from GM stdio; launch does not
require multiprocessing fork or import of a host's main script. Portable
tests exercise real child death and timeout cleanup, while Linux full-profile
random exact oracles test all three planners. Native Windows acceptance is
still required before a live release.
