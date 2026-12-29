# Evidence-bound materials and industrial workflow (preview/replay)

The existing economy engine's stock availability, exact-decimal source values,
canonical hashes and seeded 3d6 resolver are reused. This is a **sidecar**, not
a change to the frozen canonical month gate. No real campaign inputs are
bundled. Use this locally with authorized input sources.

## Run

```sh
PYTHONPATH=src python -m baen_economy.materials fixtures/materials/synthetic-two-month.json
PYTHONPATH=src python -m unittest discover -s tests -p 'test_materials*.py' -v
PYTHONPATH=src python -m unittest discover -s tests -p 'test_stockflow.py' -v
```

The installed command is `baen-materials REQUEST [--output NEW_FILE]`.
The CLI refuses overwriting an existing result. It returns all period states,
dice faces, quantities, financial closures and hashes. All quantities and money
are exact decimal strings (money has at most two fractional digits). Periods are
consecutive caller-supplied integer indices, not real dates or an instruction to
advance a campaign. Store the original request with its result; hashes are integrity identifiers,
not signatures or proof of provenance. Dice coordinates are stable when
future periods are appended to a fixed seed and scope (event ID, period and
collection must be unchanged). This fixes the original preview coordinate
scheme: older preview dice are not to be silently recomputed. Historical
replays are still roll-free.

## Material registry

Each physical lot records family, owner, site, unit, flow, grade, release class,
renewable/living flags, quantity, reserved quantity and source. Classification
codes are configurable campaign vocabulary, interpreted here as:

- IN purchased inputs; BR living breeding stock; RN renewable detached output;
  FR finite recovery; BY byproduct; PR processed; FG finished goods; SV service;
  W waste.
- G0 reject, G1–G4 increasing caller-defined quality; G0 stays quarantined.
- C0/C1 ordinary released material; C2 controlled sale (buyer authorization
  required); C3 strategic or protected internal use; C4 sealed; Q quarantine.
  C3/C4/Q and living stock must be fully reserved. A C3 internal issue or recipe
  consumption requires explicit authorization; C4 cannot be reclassified or
  processed; Q cannot be directly consumed or sold.
- No stock lot produces more stock automatically. A renewable, detached
  collection may use an explicitly recurring harvest rule; a finite recovery
  is one-off and must carry its unique record/family combination, regardless of quantity unit.
Aggregate one specimen's same-family recoveries into a single receipt;
different anatomical families may reference the same recovery record.
Processing debits inputs and
  records parent lot IDs on outputs. Any lowering of release class needs a
  separate authorization and independent assay. Units cannot be silently
  changed within a lot; recipe coefficients are supplied in declared units.

## Request contract

Use `tnp.economy.materials-request/1`. See the synthetic input for exact fields.
`eligible_owners` declares the consolidation perimeter: sales and service
receipts only count if their seller belongs to it and buyer is outside. Each
nonzero paid expense identifies its payer in that perimeter. Keep distinct
legal owners as distinct lots; don't count intercompany issues as income.

Each source contains source_id, source_path, period, authority, layer as in
the existing evidence type. Replay requires observed/ratified actual evidence
for the exact period; it takes already resolved quantities and emits no rolls.
Preview requires a frozen seed and only explicit, non-future assumptions.
The engine validates these claims and their structure, not the external
documents or the identity/authenticity of the stated authorizations.

Operations:
- receipt, recover, harvest_observed: add separately identified lots.
- harvest_rule: count unreserved adults at the matching owner/site; per-adult
  output times a defined d6 factor; 3d6 target and failure multiplier supplied
  by the caller. Recurring harvest rules run after the period's explicit
  events; no recurrence in historical replay. A held scheduled collection
  yields a held receipt with no quantity, charge or roll; unrelated business
  proceeds. Explicit attempts to harvest held cohorts still fail.
- cohort_update: recorded laid/hatched/matured/egg_loss/juvenile_loss/loss
  and reserve; stages cannot debit more than their opening census; one update
  per cohort per period. Cohort hold/release needs authorization and an assay
  for release. Held cohorts cannot be advanced in a preview or harvested through
  a linked rule. Observed census changes during a hold are allowed in replay
  so mortality is not erased.
- Coarse preview maturation additionally requires opening cohort
  `maturity_schedule`: an optional list of unique earliest eligible
  `{"period": 2, "count": 3, "source": {...}}` tranches. Dates and counts must
  be exact integers and the summed dated count cannot exceed opening
  juveniles. For current actual opening cohorts the tranche source must
  be current actual at the opening checkpoint. The schedule remains in
  the closing cohort (and compact continuation) with only unconsumed
  dated counts. Missing/partial schedule means the undated remainder
  cannot mature in preview; it does not mean the animals are absent.
  Unallocated juvenile losses conservatively debit earliest dated stock
  before maturation, so uncertainty cannot overstate eligible survivors.
  New hatchlings remain undated in this coarse model; use separately
  qualified autonomous biology for prospective life-cycle tracking, or a
  freshly reconciled, source-dated opening when available. No event may
  introduce/amend a maturity schedule. Legacy dated-observation replay
  without a schedule remains unchanged; run pre-existing preview journals
  through explicit reconciliation if the calculator fingerprint has changed.
  The GM bridge additionally requires exact canonical equality with a
  separately prepared trusted host opening `cohort_maturity` mapping
  (cohort ID to sorted tranche list, not a value derived from the submitted
  packet); receipt hashes authenticate source reads, not transcribed claims.
  Both preflight and direct execution validate the entire coarse cohort
  horizon before stochastic operations or research callbacks. This only
  establishes earliest eligibility, not automatic maturation or authority
  to breed, collect or release protected stock. Real ecology, diet,
  sex-specific fecundity, ward and location-specific hazards still require
  independently specified and authorized evidence.
- reserve, consume, discard, sale, internal_issue: quantity in lot unit.
  Sale records a unique accepted and fully settled contract, buyer and unit
  price. No living/strategic/sealed/quarantined commercial release.
  Controlled C2 internal consumption, issue or disposal needs authorization.
- transfer: confirmed same-owner delivery between sites; provide lot_id, unit,
  quantity, destination_site, new_lot_id and transport_receipt. Controlled,
  strategic, sealed or quarantined transfers require authorization; protected
  lots retain all restrictions and reserves. Living stock is not transferable
  by this operation. The source lot is debited, the destination lot has parent
  provenance, and no cash revenue is created.
- process: site, recipe, qualification, batches, batch_cap, labor_per_batch,
  labor_available, input/output quantities per batch. Aggregate recipe
  capacity and site labor checked across all events in a period.
- reclassify: creates a distinct lot with the same identity/unit/site/owner,
  parent reference, existing quantity debit and assay/authorization.
  Reclassification cannot debit contractual/operational reservations on
  C0/C1/C2. Authorized assay/release of C3/Q remains an explicit exception.
- expense, settled_service: explicit actual costs and external cleared
  service receipts. No inferred demand, orders, deposit or partial payment
  recognition. Settlement is recorded only once. Supplier/refund/advance
  detail must be reconciled beforehand.

## Cash close

Cash is separated into free, restricted, research and committed research.
Paid costs cannot exceed available free cash plus cleared receipts. Paid
acquisitions are cash uses, not automatically recognized accrual COGS.
The monthly close uses gross cleared receipts minus paid costs and restricted
holds; an explicit policy sets sweep proportion/cap and the research and
operating targets. Named programme R&D allocation comes **within** the
aggregate sweep, not as extra revenue; failed controller clearance reserves
the candidate separately and makes no R&D sweep. Research spending requires
opening cash and commitment coverage before the close; no borrowing against
forecasted production. The result checks exact lot and cash conservation.
The research fund must not be counted as free cash.

The result cannot post transactions or update Notion. Keep legal-entity
accounts, advances, inventory valuation, source signatures, authorizations,
wards, staged biology, narrative and canonical archival approval as separate
source/GM duties. Until those interfaces are accepted, this is a source-bound
calculation and validation engine, not an autonomous campaign simulator.

## Acceptance and release gates

See [Materials acceptance contract](MATERIALS_ACCEPTANCE.md). All automated
fixtures are synthetic. They do not certify species schedules or the live
campaign's books. For a later batch, re-run a frozen append-only preview
request, not a purported canonical checkpoint. A cross-request durable
continuation adapter with transaction identity and source reconciliation
remains required before unattended monthly campaign posting.

## Versioned continuation and explicit contract lifecycle

Optional strict `registry` rows must specify a family, qualified mapping of legal
owners/sites/units/flows/grades/release classes, dated evidence and a qualification
reference, or mark the family `unavailable` with a reason. Unmapped families fail
closed. Structural source validation is not external authentication. Quarantine
cannot be blocked by a narrower normal release class.

Contract events use `contract_open`, `contract_pay`, `contract_delivery`,
`contract_refund`, and `contract_close`. Explicit seller and external buyer,
agreement, price authority, quantity, unit, deadline and family define a contract.
Payments need unique receipts, delivery needs independent delivery/QC receipts.
Only accepted delivery earns revenue and only cleared receivables contribute to
operating cash, preventing customer advances from funding R&D. Rejected goods
return into a separate quarantined lot; later release or disposal requires an
independent operation. Refunds debit unapplied advance escrow only; cancellation
requires authorization and cannot erase outstanding balances. Contract journals
are balanced synthetic preview records, never actual postings. Legacy fully
settled sale/service operations remain supported.

Use [append-only local state](MATERIALS_CONTINUATION.md) and the [qualified batch
planner](PRODUCTION_PLANNER.md) for separately authorized previews. Neither makes
the engine a live campaign posting system.

### Biological census and independent accounting

`biology.run_biology` checks explicit species-specific incubation, maturation,
fecundity, feed and sex/stage schedules. Dated cohort receipts conserve headcount
and reserves, prevent premature maturation or duplicate events, require explicit
pedigree authority, and block forecast reproduction/transitions during holds or
feed shortages. Rates and event counts are sourced inputs, not an invented
species simulator. Feed requirement summaries do not debit material stock by
themselves; reconcile actual feed-lot issues in the materials journal. Fully
automated species breeding decisions, random mortality, and dated facility
biology remain gated on verified source models.

[Independent Beancount](CONTRACT_JOURNAL_VALIDATION.md) validates the contract
journal with the actual external checker and an exact-cent event chart. This
is a secondary audit, not a canonical ledger posting.

### Independently prepared GM authority boundary

The GM bridge (`validate_gm_preview`, `evaluate_gm_preview`, and
`evaluate_gm_timeline`) accepts host-only keyword arguments:

- `trusted_material_authority`: `{"schema":"tnp.gm.material-authority/1",
  "entries":[{"period":1,"kind":"material_event","record":{...},"source":{...}}]}`.
  The record is the exact independently admitted caller record, not a hash
  prepared from that caller's packet. The host evidence is current actual
  at its documented checkpoint (not after the covered period) and references
  an independently prepared source role. Missing, forged, extra, duplicated,
  or stale proof is refused before a callback, solver, or die. A rooted
  source-read receipt by itself does not authenticate a transcription.
- `trusted_purchase_events`: exact materials receipt records independently
  recomputed from signed agreements and complete accepted/paid receipt
  histories by the trusted procurement-close route. Missing or incomplete
  purchase identity/cost cannot be relabelled as an unproved free receipt.
- `trusted_cohort_maturity`: independently prepared exact opening maturity
  mapping, separate from both the submitted cohort schedule and claimed GM
  opening. Identical forged dates in both submitted locations still fail.

The controlled record kinds are `material_event`, `production_candidate`,
`recurring_harvest_rule` (template at first applicable period),
`biology_arrival`, `biology_hold_release` and `biology_expiry`. The check
covers every explicit receipt, finite recovery and observed harvest;
non-purchase observed inputs require current-actual event and lot evidence.
It also covers every direct discard, reclassification, cash hold release,
unhold, cohort reserve reduction or adult loss in a cohort with any
reserved adults (aggregate headcounts cannot identify the victims), and
all direct use of restricted C2/C3/C4/Q, living or unknown lots. Every
process, including those using only C0/C1 stock, and every production or
joint optimizer candidate must carry an exact independently prepared recipe
record. Direct processes are `material_event`; planner candidates are
`production_candidate` (the exact event template, before solver-selected
batch count). Each must declare `yield_limits` for all output units and
`yield_authority`. The existing per-batch yield checker enforces the limits
and comparable same-unit mass/loss balance; cross-unit conversions still
need the host's independently qualified input/output rates and units, not
an inferred physical equivalence. Packet-provided limits alone never
constitute authority. The chronological classifier tracks newly created/transferred,
rejected and recurring lots; unknown identities are never presumed freely
released. Explicit or recurring coarse harvest forecasts require an exact
authorized rule, not an alleged observed receipt. The generated outcomes
are still projections, not current stock. Biology arrivals and site hold
releases are controlled at their own inputs, including expiry records;
paid biological arrivals additionally require purchase reconciliation.
Engine-generated biological production and feeding remain derived from the
qualified autonomous model, not caller-supplied observed-harvest receipts.

The raw `run_materials`, `run_biology_simulation`, planner and historical
journal APIs are deterministic calculation/simulation tools: they do not
discover or authenticate a source or host authority register and must
never be treated as an independently authorized GM execution. They preserve
legacy replay hashes and synthetic scenario use. For source-authorized
campaign-derived projections use the independently prepared GM bridge,
not a raw calculator result; no API here posts transactions or advances
campaign time. The GM result includes a host-authority commitment hash when
proof is supplied, but that hash is not a signature or deployment authority.

Forecast service and sales income remain scenario assumptions in the noncanonical
preview; they are not independently authorized posted cash receipts.
