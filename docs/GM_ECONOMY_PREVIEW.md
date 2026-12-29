# GM economy preview handoff — source-bound integration

The public package supplies `baen_economy.gm_preview.evaluate_gm_preview`.
The separate New Path GM workflow calls this function only after its complete
authenticated source and pinned-skill preparation gate. No live campaign data,
Notion credential, canonical ledger writer or game clock is in this module.

## Input and execution

`evaluate_gm_preview(packet, allowed_sources=..., seed=..., gm_opening=...)`
recomputes the preview; it never accepts a supplied closing result as fact.
`packet.schema` is `tnp.economy.gm-preview/1`. Required keys:

- `materials`: a complete materials preview request with a **null** seed
  (private host supplies a seed); actual current opening cash, policy, stock,
  registry and optionally sourced `opening_contracts`. Missing quantities
  remain blockers, not invented zero stock. The materials engine may not also
  commit or spend the GM research reserve in this integrated phase.
- `source_receipts`: exact map of all prepared source role to SHA-256 receipts.
  Each typed evidence reference's `source_id` is the associated role, and
  every opening balance or mandatory conversion/date record needs current
  actual authority. Source receipts attest to read access, not the correctness
  of every human transcription.
- `approval`: existing separate authority token in the GM opening.
- `account_map`: exactly six distinct integer-minor-unit account IDs:
  operating, restricted (excluding audit hold), audit_hold, research
  (uncommitted), commitment (segregated research), advance (customer escrow).
  The GM opening must match exactly; no overlapping cash accounts. The
  restricted account set must be restricted, audit_hold, commitment, advance.
  1 gp = 100 minor units; exact cents only.
- `inventory_map`: each identity (owner, site, family, unit, grade, release)
  maps to a distinct GM item and explicit positive decimal
  `units_per_quantity`, with current actual source. Both total stock and
  reservations must convert exactly. Only detached C0/C1 free stock enters
  usable GM inventory; all detailed lots, living and protected stock remain in
  the economy result. Include mappings for possible qualified outputs, even
  when current quantity is zero. The GM coarse contracts/cohorts must be empty
  in this mode; the richer economy registers are the authority.
- `period_ends`: one explicit {period, day, source} per period, in order, days
  greater than the sourced GM opening clock.
- `audit`: explicit ISO bookkeeping date and currency code for Beancount's
  independent validation of new contract journal rows (not campaign dates).

Optional:
- `biology`: actual-opening autonomous biology request with null seed, same
  scope, opening period, opening lots and registry. No parallel explicit
  materials cohorts or recurring harvests. Its exact feed arrivals and debits,
  harvests and recovery receipts enter the shared materials ledger. Any
  competing mutation of its authoritative feed stream fails; route feed
  arrivals through that biological phase. A blocked due delivery or other
  condition flags adjudication rather than inventing a result.
- `procurement`: one period with `demands` or `demand_rules`,
  `supplier_offers`, `controls`, optional `existing_orders`. The planner
  proposes supplier agreements; it reserves allocated stock in the preview
  and protects the operating floor and all existing/proposed purchase cash
  from expenses and research sweeps. No proposal creates inventory or debt.
  Actual purchases use the separately evidenced signature/receipt lifecycle
  in [PROCUREMENT.md](PROCUREMENT.md); the materials ledger preserves
  purchase-document duplicates across cumulative periods.
- `production`: one period, qualified `candidates` and confirmed `demand`.
  The real SciPy/HiGHS optimizer uses only remaining opening stock and
  unpromised opening operating cash after all other scheduled actions. It
  cannot use speculative incoming goods or duplicate an explicit process
  authority. Its selected process events enter the same material execution;
  acceptance/sale of new outputs is a separately sourced subsequent action.
  The constrained optimizer preview is not a second ledger.

Opening customer contracts: optional `materials.opening_contracts` is an
actual register of id/seller/buyer/family/unit, exact quantity/unit_price,
due_period, delivered/rejected, received/refunded/cleared, closed, agreement,
price_authority, source, documents[{kind, reference}]. A canceled remainder
requires cancellation_authority. Original historical payment, delivery,
quality and refund IDs are obligatory where relevant. Already cleared cash is
not booked again. Unapplied advance is separately reconciled to the GM escrow;
outstanding receivables are not cash. Old document/contract IDs stay blocked
within this history. Cumulative continuation retains all earlier IDs.
Cross-check independently against the controlling source when importing a
new actual checkpoint; hashes alone are not source authentication.

## Output and authority

Exact opening and projected accounts, usable stock, source-bound material
receipts, optional biology/procurement/production projections, contract
audits, cash delta and result hash. No canonical effects, posting or writes.
A separate GM phase may simulate authorized research from the *projected*
close in the same receipt, never adopt it as a canonical opening. Both preview
and timeline APIs also support an optional trusted `before_open` callback
(not a caller packet field). The host runs events from the actual opening day
through the day before the first close using only sourced opening research
or project escrow cash. The underlying materials request and its opening
source/hash remain intact: the explicit `opening_research` adjustment contains
the original cash and projected post-research cash, and is included in the
opening parent hash. The combined preview reports original-opening accounts
and total cash delta inclusive of opening research, not two overlapping
debits. A callback cannot create/release funds or change commercial accounts.
Forecasts remain noncanonical. One-shot mode cannot interleave research
between commercial closes; use the chronological driver instead.

Standalone acceptance tests: `PYTHONPATH=src python -m unittest discover -s tests -p test_gm_preview.py -v`.
The complete public CI includes independent product and journal verification;
the private New Path integration must pin this exact public commit and test
its registered workflow and checkpoint replay before deployment.

## Refinements: chronological research and joint sourcing

Explicit `research_timeline: true` requires the trusted private host to call
`evaluate_gm_timeline(..., after_close=...)`. A normal preview rejects this
flag without the driver. One cumulative materials simulation keeps the
original actual opening, registry, stock, duplicate receipts and cash;
research at each separately dated commercial close receives only exact
projected account/stock values. The host may spend or commit the uncommitted
research reserve and spend already-authorized commitments, never create
funds, release an existing commitment back into uncommitted research, spend
operating/restricted/advance accounts, or mutate material stock. The next
commercial sweep sees the resulting research balances. `research_checkpoints`
and `after_close_research` disclose before/after cash, and hash-bound period
receipts preserve parent continuity. The optional opening research segment
also precedes every commercial close and is counted exactly once; a close-day
research action still runs only after that close. Ordinary material requests and store
replay hashes remain unchanged. Timeline receipts are non-postable and are
reproducible only with the original private GM driver, not as stand-alone
materials journal requests.

Optional `joint` packet provides `production_candidates`, `production_demand`,
`procurement_demands`, `supplier_offers`, `controls`, `procurement_weights`,
optional `existing_orders` and `make_or_buy`. It invokes the real joint HiGHS
planner, applies its exact stock-reserve/process events and protects purchase
commitments in one ledger. The separate procurement/production paths cannot
run alongside it. Currently one empty planning period only, with no competing
material events; do not treat its proposals as deliveries or sales. Separately
observed future checkpoints can be compared with `schedule_joint_periods`.
Optional multiple biological diets are included in the authoritative feed
stream check. No canonical promotion, signature or purchase payment.

### Additional source-bound advisory interfaces

`evaluate_gm_industrial_advisory(packet, scenario, allowed_sources=...,
seed=..., gm_opening=..., forecast_approval=...)` is a **separate** trusted-host
API, not the ordinary economy-then-research execution workflow. It verifies
the standard GM opening, prepared roles and exact cash/stock mapping, requires
one empty opening-check period and independently granted forecast approval,
and returns a nonpostable conditional multi-period schedule. It deliberately
returns no GM closing registers, cash posting, or economy end day; forecast
arrivals and WIP must never be injected as actual stock or clock changes.
See [industrial schedule](INDUSTRIAL_SCHEDULE.md). The private live host is
not wired to this advisory endpoint.

The market planning adapter requires its own private catalogue and independently
granted follow-up records. These private inputs must not enter a player-facing
GM packet; see [market planning](MARKET_PLANNING.md). The ordinary GM preview
continues to protect all biological diet and optional treatment supplies against
overlapping material consumption/reservation. General expiry is only a separate
quality-review diagnostic at this revision.

### Dice-free validation (GM receipt G14)

Trusted hosts call `validate_gm_preview(packet, allowed_sources=..., gm_opening=...)`
before reserving a private attempt. This public preflight accepts no seed,
validates independent inputs across the supplied periods, and follows the same
deterministic evaluation path until a genuine dice boundary. A validation
error propagates with its real reason; the boolean return indicates whether
the deterministic path completed (true) or reached a dice boundary (false).
It neither samples dice nor publishes a projection. Optional trusted
`before_open`, `after_close` and `after_preview` callbacks may validate the
GM's own deterministic continuation. Independent static validation and
reconciliation of original opening accounts and stock occur before invoking
the trusted opening segment. They must be side-effect-free. Conditions whose
truth depends on a stochastic outcome are checked only in the separately
reserved execution; a successful preflight is not a guarantee of execution
success or an approval.
