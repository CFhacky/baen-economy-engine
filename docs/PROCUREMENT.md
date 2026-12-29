# Autonomous procurement: source-bound preview

The procurement module is a noncanonical, deterministic purchasing planner.
It covers demand generation, stock allocation, supplier comparison and Merchant
negotiation, proposed commitments, evidenced signed order confirmation, and
observed acceptance/payment reconciliation. **It is not a live supplier
connector, binding GM contract authority, or accounting writer.** No private
campaign facts, species parameters, merchant profile, price, budget, or
reserve threshold are built into the module.

## Acceptance contract

* Unknown quantities, absent demand or unqualified material cannot become purchases.
* Opening cash, demand rules, quotes, delegations, and used opening inventory
  require current-actual evidence; technical/projected/future references are not
  implicitly actual.
* The existing exact materials engine independently checks each opening and
  each resulting receipt period.
* Protected/reserved/living inventory does not become saleable or available by
  running a planner. Allocation proposals cannot exceed free stock.
* Prior agreements remain liabilities for all unreceived accepted-on-delivery
  quantities, including outstanding orders unrelated to this period's demand.
  A late or overdue order is reported as a shortage; it is not blindly replaced
  while it remains binding. A signed commitment exceeding headroom is flagged
  by the funding gap and blocks spending.
* Quotes must be net of existing obligations; duplicate supplier supply
  records and duplicate outstanding agreements cannot multiply capacity.
* Restricted and research cash cannot fund procurement. The caller must supply
  the operating floor, budget, mandatory hold, Merchant effective target and
  delegated ceiling from approved sources. The order ceiling also limits
  aggregate new proposed spending per supplier in the same planning cycle
  (conservative anti-order-splitting rule). Unapproved suppliers do not get orders.
* A proposal is **not** a signed agreement. A signed agreement commits funds;
  it does not produce stock or expense. A purchase receipt requires a
  separately evidenced signature, delivery, quality acceptance, and settlement.
  Rejected quantities are documented as returned to the supplier; no fictional
  stock or expense is created for them.
* No float values, implicit unit conversions, posting, Notion writes, campaign
  timeline advancement, or automatic credit from projected arrivals.
* Repeated same-input runs reproduce negotiation dice, IDs, amounts and result
  hashes. Appending the same receipt event to the durable materials history is
  rejected by its existing event-ID uniqueness guard (the event identity binds the supplier and actual delivery document, not a potentially regenerated plan ID).

## Interface

All amounts and physical quantities are exact decimal strings, dates are
integer period indices (not host times), and all source dictionaries use the
existing materials evidence shape. Every product uses the exact tuple of
`owner, site, family, unit, grade, release`. Only grades G1–G4 and releases
C0–C2 are eligible; C2 requires explicit authorization. The family must be
qualified in the supplied material registry with IN flow, owner, destination
site, unit, grade and release.

### Requisition

Use `plan_procurement(materials_request, demands, supplier_offers,
controls=..., existing_orders=...)`. The materials request is one empty
future preview period over an opening source, explicit policy, registry,
inventory and cash. Each demand row contains:

| Field | Meaning |
|---|---|
| id | Stable requisition identity (carry across months) |
| product tuple | Exact eligible identity |
| quantity | Gross requirement before netting free stock and outstanding orders |
| need_by | Latest usable period |
| priority | Integer 1–100, 1 highest |
| maximum_unit_price | Accepted landed-cost ceiling |
| confirmed | true; a ratified purchase requirement, not speculative demand |
| source | Current actual requisition evidence |
| authorization | Required for C2 |

For autonomous generation use
`plan_procurement_from_rules(materials_request, rules, supplier_offers,
controls=..., existing_orders=...)`, or `derive_procurement_demands`.
The rule replaces quantity with explicitly sourced data:

* `kind="reorder_point"`: use `reorder_point` and `target_quantity` plus
  `rule_authority`. Trigger when free inventory plus timely signed inbound
  for this requisition is at or below the reorder point. The gross demand is
  target quantity; the normal planner nets inventory and inbound.
* `kind="production_input"`: `confirmed_batches`, `per_batch`,
  `production_order`, `recipe`, `qualification`, `rule_authority`.
  The derived quantity is confirmed integer batches × exact per-batch input.
  Batches must be authorized, not the result of a speculative production run.

Mixed reorder and production input rules for the same exact product are
rejected: overlapping target inventories would need a separate time-phased
inventory policy. Multiple distinct confirmed production requirements may
compete for the same qualified stock.

### Supplier quote

Each current quote supplies the product tuple, `id`, external `supplier`,
`supply_id` (supplier's unique available resource), `source`,
`quote_reference`, `approved_supplier`, `supplier_authorization` if true,
`valid_until`, `lead_periods`, explicit `available_quantity`,
`minimum_quantity`, `increment`, `unit_price`, `floor_unit_price`,
`payment_terms="on_acceptance"`, and `net_of_existing_orders=true`.
Prices are landed total per declared unit with no modeled hidden fees;
quotes with other financing/advance terms are rejected rather than guessed.

Optional `concession_prices` maps GURPS 3d6 outcome names
(`critical_success`, `success_by_5_plus`, `success`, `exact_target`,
`failure`, `failure_by_5_plus`, `critical_failure`) to documented
supplier prices between floor and initial quote. The planner calls the existing
engine's 3d6 classifier, with one deterministic seeded negotiation per
supplier supply identity, period and scope. It records faces, total, target,
target source, outcome and proposed price. If no schedule was supplied there
is no negotiation roll and the quoted price applies. This proposes terms based
on documented concessions; it does not simulate a supplier signature.

### Controls and previous commitments

`controls`: current-actual `source`, `operating_floor`, `budget`,
`order_ceiling`, `merchant_target` (effective 3–30, including ratified modifiers),
`delegation_authority`. Restricted cash, research reserve, expected sales,
and prospective unearned income are outside headroom.

Each existing order carries `id`, `demand_id`, product tuple, external
`supplier`, `agreement`, `status="signed"`, `remaining_quantity`,
`unit_price`, `due_period`, `payment_terms="on_acceptance"` and fresh
current-actual `source`. Old commitments not linked to a present demand still
reduce headroom. Stale/unsigned records are rejected.

### Selection policy

1. Validate the opening using the exact materials engine and the family registry.
2. Process requisitions by expressly supplied priority, then deadline, then ID.
3. Allocate exact-match unreserved stock, then already committed inbound;
   report late/overdue, excess and unavailable quantities separately.
4. For still-uncovered demand, consider qualified approved offers by
   negotiated price, then arrival period, then stable ID.
5. Buy only whole supplier increments, within confirmed net need, net
   supplier availability, minimum order, date and delegated/operating limits.
6. Report stock allocation/reservation proposals, negotiation receipts,
   procurement proposals, demand balances, and cash commitment/headroom
   reconciliation with zero placed orders.

### Optional exact standalone sourcing

Set `controls.allocation_strategy: "exact_integer_optimizer"` and
`controls.procurement_weights` to a mapping of exactly the confirmed demand
IDs, each with a positive exact and comparable utility per unit. The
standalone API (including demand-rule derivation) then invokes the qualified
joint SciPy/HiGHS model with no manufacturing demands, maximizing weighted
coverage and minimizing purchase commitments among equal-utility solutions.
The same independent procurement reconciliation produces the proposal
receipt; no order is signed, no receipt is fabricated, and no commitment is
paid. All quote minimum increments, lead times, delegation and operating
fund restrictions still apply. A solver error or funding gap fails closed;
there is no greedy fallback pretending to be optimal. Weights cannot be
inferred safely across unlike units or policy priorities; supply them
explicitly. `allocation_solver` and `allocation_objective` expose the
numerical optimizer receipt. The established priority/deadline allocator
remains dependency-free by default and retains its prior receipt format.
The optimized path is also usable from GM controls, subject to the GM's
separate source/authority gates.

The priority policy is deterministic and feasible, not a claim of globally
optimal combinatorial sourcing. Supplier splitting is restricted by aggregate
vendor ceiling; stock excess, expired quotes, missed demand and insufficient
budget become explicit decisions/shortfalls, not disguised purchases.
The GM must reconcile allocation proposals against other uses before executing
production; they are not mutations of physical stock or reservations.

### Signature and receipt boundary

`confirm_procurement_order(plan, order_id, signed_agreement, period=...)`
requires an actual signed agreement containing the exact proposed product
tuple, purchase_id, supplier, quantity, unit_price, due_period,
payment_terms, `signed=true`, agreement identifier, and actual source
dated the ordering period. A changed price, quantity or date requires a
fresh procurement plan instead of exceeding its authorization. The returned
confirmation is content-hashed; it is not a campaign write.

`preview_procurement_receipt(plan, order_id, receipts, signed_order=...,
period=...)` consumes the complete observed receipt history of that signed
order. Each row includes id, purchase_id, supplier, product tuple, agreement,
period, unit_price, accepted/rejected quantities, paid, source,
delivery_receipt and quality_receipt. Nonzero payment requires a payment
receipt. Rejected pieces require rejected_disposition=returned_to_supplier
and return_receipt. Accepted and paid quantities must match the signed price;
the present version supports payment on accepted delivery only and does not
silently finance supplier deposits or unpaid accounts payable.

The reconciliation checks total accepted plus remaining equals contracted
quantity, rejects duplicate IDs or documentation, and rejects over-delivery.
Only accepted-and-paid goods in the requested period become deterministic
materials receipt events; earlier history gives the cumulative balance but
does not re-emit previous purchases. A partially received order returns a
carry record. The latest observed source is attached to that carry; if it
becomes stale, an authorized updated opening commitment record is required.

`reconcile_procurement_period(plan, signed_orders, receipt_histories,
materials_request, period=...)` additionally rejects duplicate receipt
references across agreements, protects existing other commitments from the
source plan, checks current aggregate payments + remaining commitments against
available operating cash and hold, passes the total remaining supplier commitments plus floor
as explicit materials close `protected_operating` (exact cents), and runs the independently validated
materials preview. Supply *every* signed order and its complete history.
The material store's existing append-only event checks can preserve this
result in the user-authorized preview journal. When `protected_operating` is explicitly
supplied the cash waterfall refuses spending into that floor, caps both the
research sweep and audit freeze to cash above it, and rejects a deficient close.
Legacy close inputs omit this field and preserve their historical result hashes.
The optional purchase receipt envelope also checks delivery, assay and payment
reference uniqueness across every period of a single durable materials history,
including receipts emitted by different procurement plans.

Hashes ensure reproducibility and detect drift. They do not authenticate the
source, signature, supplier identity, or completeness of histories. Upstream GM
prepared-source and checkpoint gates remain responsible for those authorities,
cross-plan idempotency, actual journals, and approval. This module never
changes the canonical business or campaign record.

## Verification

Run `PYTHONPATH=src:tests python -m unittest discover -s tests -p
'test_procurement.py' -v`. The synthetic suite exercises autonomous reorder
and approved batch demand, qualification, unit and protected-release rejection,
stable dice, supplier expiry/lead times, priority, budget/authority ceilings,
minimum/increment, late outstanding orders, signature and partial/final receipts,
duplicate cross-order records, unfunded payment, exact stock and expense closes,
and duplicate persisted material event rejection.
