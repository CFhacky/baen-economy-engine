# Conditional multi-period industrial schedule

This module models prospective interdependent workshops, manufacturing batches,
supplier lead times, existing unfinished production, and competing demand. It
does not replace the chronological **observed** [joint checkpoint
scheduler](ECONOMY_OPTIMIZER.md). The latter is the route for actual
reconciliation. No campaign data or canonical transactions were read or written
to create or test this module.

## Running

With the existing pinned optimizer extra installed:

```sh
python -m baen_economy.industrial_schedule opening.json scenario.json
```

or:

```python
from baen_economy.industrial_schedule import plan_industrial_schedule

result = plan_industrial_schedule(materials_request, scenario)
```

Use the existing materials-preview schema with one **empty** future period to
supply the opening. The existing materials engine validates its body; the
planner requires current-actual source evidence for the opening boundary,
financial policy, qualified material registry and physical opening lots.
Opening research spend, new research commitments, named profit and recurring
material events are not allowed in this envelope. The period's opening
`hold` and `protected_operating` values cannot be reduced by the forecast.

The second JSON object is `tnp.economy.industrial-schedule/1`. All future
conditions are explicit caller-supplied assumptions, identified as such by
opening-dated projection or technical-design evidence. Current actual evidence
may describe a known recipe, quote, delegation basis, or current net target;
it does not turn the resulting schedule into an actual receipt or transaction.

## Scenario request fields

All decimal values are **exact decimal strings**. Period coordinates, recipe
duration, offsets and counts of whole manufacturing batches are integers.
All lists below are explicit (an empty list is acceptable only where no such
records exist). Unknown fields, duplicate identities, unmapped product
classifications and missing required constraints fail closed.

| Field | Description |
|---|---|
| `schema` | `tnp.economy.industrial-schedule/1` |
| `source` | Opening-dated forward-scenario/technical-design evidence |
| `periods` | One to 36 consecutive future periods, with explicit cash protection and resource capacity |
| `recipes` | Qualified recipes with fixed start windows, duration, resource occupancy and input/output coefficients |
| `offers` | Explicit conditional supplier offers, order windows, costs, quantity and dated delivery assumptions |
| `demands` | Deadline-constrained net target quantities and comparable utility weights |
| `opening_wip` | Currently observed unfinished work with inputs already issued, remaining cost and explicit completion assumptions |
| `opening_orders` | Current signed general-stock obligations, quantity, price, and optional **conditional** arrival dates |
| `other_opening_claims` | Explicit additional opening operating-cash obligations not counted in the previous two lists or operating floor/hold |
| `purchase_controls` | Explicit aggregate new-procurement budget, order value ceiling and supplier commitment ceilings |

The common `source` evidence format includes `source_id`, `source_path`,
`period`, `authority` and `layer`. Actual rows require
`observed_operating_state` or `ratified_campaign_state` authority and
`current_actual` layer at the opening period. Forecast rows require
`projection` or `technical_design` authority and an appropriate
`forward_scenario`, `projection` or `technical_design` layer at the opening.
No future observation is supplied or manufactured.

### Product identity

A product descriptor contains `owner`, `site`, `family`, `unit`, `grade`,
`release` and `flow`. Each product descriptor must match the supplied
material registry. C2 additionally requires an explicit `authorization`
reference. Living, rejected/quarantined, reserved and C3/C4 stock is never
available to the forecast. Owners and sites cannot be mixed in manufacturing.
Output flows are FG, PR, BY or W. The available-stock bucket key is identical
to existing procurement's six-part identity (flow is a validated
classification, not an additional matching key). Different units, grades,
release classes, owners and sites do not satisfy one another's targets.

### Capacity and manufacturing

A period row contains:

```json
{
  "period": 1,
  "source": {"source_id": "synthetic-plan", "source_path": "synthetic/plan",
             "period": 0, "authority": "projection", "layer": "forward_scenario"},
  "operating_hold": "10",
  "operating_floor": "20",
  "resources": [
    {"site": "workshop", "resource": "staff", "unit": "hours", "capacity": "8"}
  ]
}
```

Holds are cumulative cash set-asides; the floor is the minimum unencumbered
balance required **each** period. Capacity rows are exact identities
(site, resource, unit), shared across competing recipes and all active WIP.
Do not declare the same resource under separate aliases.

A recipe row includes:

- `id`, `site`, `owner`, `source`, `qualification`.
- `duration` in positive whole periods, `cost_per_batch` in exact currency.
- `inputs` and `outputs` lists, each of
  `{"product": <descriptor>, "per_batch": "2"}`.
- `phases`: one row for each consecutive offset 0 through duration−1.
  Each row has `offset` and `resources`, the latter a list of
  `{"site":"workshop","resource":"staff","unit":"hours","per_batch":"3"}`.
  Explicitly empty phase resources represent a scenario assumption of no
  capacity requirement. Missing declared shared capacity is rejected.
- `starts`: allowed `{"period":1,"max_batches":4}` rows. Starts not
  specified are unavailable. Starts completing after the horizon are disabled;
  there is no terminal-value objective or unbudgeted future resource use.

A start in period 1 with duration 2 withdraws all specified inputs in period 1,
uses offset 0 capacity in period 1 and offset 1 capacity in period 2, and only
produces conditional output at the beginning of period 3. That output may
supply another recipe starting in period 3, not before. Whole costs are
**reserved** at start; no actual expenditure is generated. A recipe may
produce intermediate and byproduct material for other qualified uses, but no
automatic recycling, yield, transfer or sale is inferred.

An opening WIP row contains `id`, `recipe_id` (must reference a recipe
with current-actual evidence), positive integer `batches`,
`started_period` at or before the opening, current-actual `source`,
`inputs_already_issued: true`, `remaining_cost_per_batch` (exact already
outstanding cost) and `completion_assumption` (opening-dated forecast
evidence). Its completion must fall after the opening; its remaining
resource phases compete for current forecast capacity. No inputs are issued
twice. Existing unfinished items completing beyond the chosen horizon carry
as WIP, not free inventory.

### Sourcing, funding and targets

An offer row contains:

- `id`, `supplier`, `supply_id` (one record per supplier's supply pool).
- `source`, `supplier_eligibility_basis` (explicit scenario eligibility
  basis, not automatic supplier approval).
- `product`, `unit_price`, `available_quantity`, positive `increment`,
  positive `minimum_quantity` (multiples of the same increment), and
  `net_of_existing_orders: true`.
- `windows`: `{"period":1,"arrival_period":3,"max_quantity":"5",
  "delivery_assumption":<forecast evidence>}`. Each arrival coordinate and
  its assumption are explicit. Arrival must be strictly after the order;
  a selected window's quantity must meet minimum order, window and overall
  supply caps. No same-period arrival or lookahead to an unknown vendor.

Purchase controls contain `source`, `budget`, `max_order_value`, and
`supplier_caps` rows `{"supplier":"vendor","max_commitment":"30"}`.
Commitment encumbrance is the full proposed order value at the order period,
not a payment, and never released prospectively. No speculative revenue,
loan, return, or inventory value finances another purchase.

An opening signed **general-stock** order must contain `id`,
`agreement`, `status:"signed"`, `supplier`, current-actual `source`,
`product`, `remaining_quantity`, `unit_price`,
`general_stock:true`, and `expected_arrival_period` (integer future period
or null). If a date is supplied, explicit `delivery_assumption` evidence is
required; no date = no projected arrival at all. Each outstanding signed value
remains protected for the whole horizon; duplicate agreements are rejected.
Dedicated target-specific signed orders require separate target/commitment
reconciliation through the existing procurement engine; do not misclassify
them as general stock. Their still-outstanding financial obligations can be
included under separately reconciled other claims, but no corresponding
inventory is assumed in this case. Existing, unknown, or delayed general
stock is visible in pending inbound; the model cannot authorize duplicate or
backup agreements.

Each other opening claim contains unique `id`, current actual `source`,
and exact `value`. Callers must reconcile these claims against WIP,
signed obligations, holds and floor; overlapping opaque real-world source
claims cannot be automatically identified from labels alone.

Each demand row has:

- `id`, `kind` (`confirmed_net` with current actual evidence, or
  `forecast_target` with forecast evidence), `source`, `product`.
- `quantity`, positive `increment`, `minimum_fulfillment`, and
  positive `utility_per_unit`.
- `earliest_period`, `need_by`, `net_of_existing_allocations: true`.

Quantity and minimum fulfillment must be exact multiples of the increment.
Target allocations subtract available material once. No sales, revenue or
buyer settlement is generated. Utility weights must explicitly share a
comparable scale, not compare different physical units as if equivalent.
The achieved quantity can be lower than the target (decision queue); a
mandatory positive minimum that cannot be met makes the model infeasible.

## Optimization and acceptance

Uses actual pinned SciPy 1.17.0/HiGHS through the existing production
planner's solver adapter. The sparse integer MILP contains cumulative material
and cash availability at every period, explicit time-indexed WIP/phase
occupancy, budget and supplier commitment limits, whole-start bounds, exact
purchasing increments and minimum-order activations, and individual target
caps/timing. The objectives are lexicographic:

1. Maximize total explicitly weighted conditional on-time fulfillment.
2. Minimize manufacturing cost reserved plus new purchase commitments without
   altering the achieved utility.
3. Minimize number of speculative activity increments (tie-break only, so
   zero-cost meaningless production is not introduced).

All matrix rows are scaled exactly and their numerical optimizer output
rechecked against the original Decimal inequality. Its selected counts then
undergo a **second chronological accounting implementation**: completions and
conditional arrivals before starts/target allocations, every available-stock
balance, cumulative protected cash, offer consumption, mandatory target
fulfillment, and the occupancy of each unfinished work item. Both objectives
must independently reconcile. This does not constitute mathematical proof of
exact global optimality beyond the numerical solver; unsupported coefficient
ranges, models over 3,000 variables/12,000 resource rows and horizons over
36 periods fail closed.

The result schema is `tnp.economy.industrial-schedule-result/1`, not the
material-request schema. Its opening/complete-input hashes, conditional period
source, input issue, WIP, completion, proposed order, assumed arrival,
allocation, stock/capacity/cash report, shortages and result hash are designed
for audit and planning. It has no postable events, receipts, agreements,
settlements, write commands or campaign-clock update. Actual execution must
replan and reconcile against fresh evidence with existing authorized APIs.
The model does not predict actual supplier behavior, manufacturing failures,
transport routes, market prices, sales, labour transfers, or probabilistic
production delay. It aggregates released material by product, not lot identity
after the opening. It is not yet wired into the GM runtime or canonical ledger.
Separate hold and cash input policy must be appropriate to the actual opening.

### Synthetic tests

```sh
PYTHONPATH=src:tests python -m unittest test_industrial_schedule -v
```

Acceptance cases cover a two-stage manufacturing chain, release only at
completion, simultaneous shared capacity occupation, delayed supplier
availability, already issued opening WIP, signed-but-undated orders,
restricted/research cash exclusion, supplier shared commitment caps,
minimum-order discontinuities, distinct products and reserved stock, invalid
opening/forecast authority, missing/duplicate constraints, exact decimal
increments, independent chronology, deterministic replay, malicious optimizer
result rejection and the direct JSON CLI. Sixty-four independent exhaustive
small make-or-buy instances check achieved weighted fulfillment and minimum
cost against brute force.

The separate public trusted-host `evaluate_gm_industrial_advisory` API now
reconciles the actual GM opening and prepared scenario roles, with a separate
forecast authorization. It deliberately omits realized GM closing registers
and the engine end day. The private hosted execution route is not changed
to accept conditional schedules as commercial outcomes.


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
