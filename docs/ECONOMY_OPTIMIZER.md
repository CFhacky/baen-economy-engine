# Coordinated economic optimization and observed checkpoints

This optional standalone preview uses the **actual pinned SciPy/HiGHS** integer
solver already used by production planning. It shares the existing procurement
source/quote/negotiation machinery and independently reconciles the result
through the materials engine. There is no second stock/cash ledger, no invented
campaign source, no new direct dependencies, no purchases placed and no
canonical changes.

## One-period operation

`baen_economy.economy_optimizer.plan_joint_period(materials_request,
production_candidates, production_demand, procurement_demands, supplier_offers,
controls=..., procurement_weights=..., existing_orders=(), make_or_buy=None)`

Use the existing **single empty materials period**, actual opening cash, policy,
qualified registry and physical stock records, existing qualified supplier quote
and procurement control shapes, and production candidate / confirmed net
demand shapes. See [PROCUREMENT.md](PROCUREMENT.md) and
[PRODUCTION_PLANNER.md](PRODUCTION_PLANNER.md). In joint mode all opening lots,
their registry entries, and candidate recipe evidence must be actual at the
opening period. Output metadata may be explicitly forward-scenario evidence.
No future observation is promoted to a current source.

`procurement_weights` must explicitly provide a positive utility per quantity
unit for every procurement demand ID. These weights must use the **same
comparable scale as production priority_per_batch (prorated to credited units where surplus is possible)**. Unlike the dependency-free standalone procurement
priority/deadline greedy allocator, the joint model permits explicit
cross-demand tradeoffs using these comparable utilities. Do not compare kilograms,
head counts or monetary amounts as interchangeable raw quantities; set a justified
relative utility. Strategic mandates outside tradeoff scope belong in protected
reserves and explicit policies.

Optional `make_or_buy` pairs an existing procurement demand ID to a production
demand ID. The exact owner, site, material family, unit, grade, release, and
confirmed quantity must match. Each pair shares one fulfillment cap, so external
purchasing, direct stock allocation and manufacturing cannot each satisfy the
same order independently. The net cap also includes outstanding signed purchases
even if those will be late. For an equal utility per finished quantity, the
secondary objective chooses the cheaper feasible mix. Gross output in a
whole production batch is not itself a fulfillment claim: separate credited
units share the cap with sourcing and the exact surplus remains stock.
The same default bounded surplus policy and optional `surplus_cap` as
`plan_production` apply. In surplus-enabled cases, after utility and cost
have been fixed, batch count is minimized, and `production_fulfillment`
and `objective_exact` distinguish gross quantity, credited quantity and the
exact rational utility from any rounded display decimal.

The model maximizes supplied utility, then minimizes combined manufacturing
cost and purchase commitments without reducing the achieved primary utility.
It accounts for:

- Finite unreserved qualified opening stock; protected stock is never available.
- Shared recipe/site labor capacity and integer batch bounds.
- Existing signed purchase obligations, dated quote availability, lead time,
  exact quote increments and minimum quantities, source-bound negotiation,
  maximum authorized price, shared vendor capacity and aggregate delegation cap.
- One shared free operating cash cap, operating hold/floor and existing
  commitments; research/restricted balances never fund production or procurement.
- No use of material from a merely proposed inbound shipment. Only previously
  observed accepted material in the opening inventory may be manufactured.
- Qualified output, exact decimal resource reconciliation and independent
  materials execution.

HiGHS uses exact-integer encoded coefficients but numerical optimization; the
engine independently checks the rounded integer result against exact original
decimal rows, verifies primary utility is preserved in cost selection and
reconciles the physical/financial events. It does not claim a formal exact
global optimality proof. Very large or excessively fine-grained inputs exceed
the audited coefficient/model bounds and fail clearly instead of silently
rounding or overallocating.

Returned fields include `events` (actual preview reserve/process operations
only), `protected_operating` (floor to carry into the one shared materials
close), `planned_batches`, compatible ordinary `procurement` plan,
`make_or_buy_fulfillment`, `resource_audit`, the independently reproduced
`materials_result`, and a decision queue. Procurement's nested demand balances
are the sourcing-only view; for make-or-buy use the combined fulfillment report.
Routine affordable proposals are routed to the authorized delegate for separately
evidenced agreement; actual shortages go to operations review. This does not
invent player approval, supplier acceptance, sales, revenue, signing, payment,
or a purchase receipt. Ordinary procurement's confirmation and receipt APIs
remain the sole route to signed purchases and their physical settlement.

**Illustrative tested case:** five confirmed units of one finished material;
three units can be manufactured from finite available raw stock for two currency
units each. A matching external quote at three per unit led to a plan of three
manufactured and two purchased, total manufacturing cost plus commitment of
twelve. Dropping the quote to one per unit chose five externally sourced units,
no manufacturing. No money was paid for the unsigned purchases and no quoted
material appeared as stock in either preview.

## Observed checkpoint series

`schedule_joint_periods(checkpoints, observed_transitions)` executes each
checkpoint's `plan_joint_period(**packet)` in sequence. Each pair requires one
independently evidenced transition of shape:

    {
      "observed_period": <actual materials period envelope>,
      "signed_agreements": [<optional actual agreement rows for prior proposals>]
    }

The actual period's operations are replayed, not replaced by selected preview
events. A new purchase signature must match a previous proposal exactly via the
normal procurement confirmation API; carried commitments must reconcile and
cannot disappear. Accepted supplier receipts must match a known signed purchase
and cannot exceed the remainder. Paid generic supplier receipts without known
purchase agreement are rejected by this scheduler.

Supply only consecutive same-scope checkpoints, with fresh observed source
references. The cumulative historical replay retains event/document duplicate
detection and verifies new current opening balances against the preceding
observed close: cash, lots, cohorts, customer contract balances and document
identities, and outstanding supplier commitments. Policy/consolidation perimeter
and registry definition changes require a separate explicitly reconciled series.
There is no implicit promotion of a forecast into actuals, no silent arbitrary
revision of opening balances and no future source acquisition. The last
checkpoint remains a proposal.

This is an **observed checkpoint scheduling and reconciliation interface**,
not a fully prospective multi-period simulation with invented quotes or
automatic counterparty settlements. New independent off-plan supplier purchases,
cancellation/renegotiation of existing purchase obligations and policy/registry
changes require a separately authorized checkpoint. The current model assumes
one-period process templates; cross-period work-in-progress recipe networks,
market elasticity, dynamic quote discovery, labor transfer and automatic market
sales remain outside this implementation. No live campaign access was used.

## Regression evidence

```sh
PYTHONPATH=src:tests python -m unittest test_economy_optimizer test_procurement test_production_planner -v
```

Synthetic acceptance includes a brute-force independent small exact oracle;
stock scarcity and shared cash; minimum-order constraints; make-or-buy;
deterministic replay; signed purchase and lead-time carry; tampered solver
result rejection; projection, qualification and funding gates; observed
three-period receipt history, and omitted-commitment/changed-opening rejection.

The standalone legacy procurement allocator also now indexes qualified lots and
quotes by exact product identity and keeps supplier totals incrementally. It
retains the former sorting and selection rules. A synthetic distinct-product
benchmark against the immediately prior implementation showed equal complete
result hashes and faster allocation at scale:

| Lots, demand rows and supplier quotes (each) | Prior median | Indexed median | Speedup |
|---:|---:|---:|---:|
| 100 | 0.0867 s | 0.0811 s | 1.07× |
| 500 | 0.6104 s | 0.4294 s | 1.42× |
| 1,200 | 2.1472 s | 1.0206 s | 2.10× |

Three local iterations per configuration; these timings are machine/workload
specific, not claims about campaign performance. With many identical products,
the remaining lot/demand contention is not eliminated by indexing.

## Follow-on public tooling review

Checked the upstream repositories and README files of
[OR-Tools](https://github.com/google/or-tools), [Polars](https://github.com/pola-rs/polars),
[Desmod](https://github.com/SanDisk-Open-Source/desmod), and
[Hypothesis](https://github.com/HypothesisWorks/hypothesis). OR-Tools' CP-SAT
may merit a future job-shop/WIP benchmark, but a second solver is not warranted
for the currently measured MILP; the joint planner uses the already pinned
SciPy/HiGHS in real execution. Polars is a candidate for large reporting/import
workloads, not an automatic replacement for the indexed decimal ledgers. Desmod's
SimPy event kernel is useful for finer manufacturing queues, but the existing
period/receipt engine is required for deterministic canonical-boundary checks.
No code from those three packages was copied or installed in this revision.
Hypothesis 6.179.0 was actually installed and used in two deterministic
property tests (80 generated examples each) for procurement and cash
conservation; pinned in CI as a test-only dependency, not a campaign/runtime
requirement. No external package supplies campaign prices, entities or laws.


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
