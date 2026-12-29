# Market discovery to procurement and production planning

This is a synthetic-tested, read-only trusted-host adapter for the existing
market survey and joint SciPy/HiGHS optimizer. It adds no market prices, clients,
supplier capacity, actual orders, stock, money, campaign records, or service
endpoints. Market discovery reveals an opportunity. A separate verified quote
or confirmed external order is required before that opportunity can inform a
plan. Execution, settlement and actual campaign state use their existing gates.

## Operator flow

1. Freeze the actual materials opening for period `P` with one empty future
   period (`P+1`); use a null `seed` so the trusted host owns dice. Prepare source
   roles and exact SHA-256 read receipts from the controlling records. Validate
   the inventory, classifications, cash, reserve floors and outstanding purchase
   commitments independently. Actual campaign intake remains a separate task.
2. Run `market_discovery.survey_market` for a current, authorized channel set at
   one site/family/side. Market contacts are represented by their visibility
   result, not a purchase or confirmed customer order. Use the same private
   seed for this survey and the later adapter run. Re-running the survey does
   not roll again: each channel uses its same coordinate-bound dice.
3. If a visible lead merits further action, independently obtain a current
   source-backed supplier quote or confirmed external customer order. The
   adapter accepts only exact product identity and the same counterparty. An
   independent source entry can be a different file or separately referenced
   entry in the same source role. The exact quote's price may differ from the
   indicative lead price; its terms—not the indicative price—are passed to the
   ordinary planner. Proposed or confirmed quantities cannot exceed the visible
   lead's finite quantity; larger confirmed quantities require refreshing the
   lead. One follow-up per lead, no repeated confirmed source entries, document
   identities or planner record IDs. Quote capacity must still be net of
   existing orders, and supplier capacity aggregation remains in the optimizer.
4. The host independently verifies those records and grants authorization for
   the **exact** follow-up. The host must not issue grants for arbitrary player
   payloads. The approval binds the tested visible survey result, actual opening,
   source read-receipt digests and entire follow-up record. A stale or edited
   record, changed opening, changed visible view or changed prepared receipt
   requires a new grant. Independent commercial approval and protected-material
   permissions still apply.
5. Call `baen_economy.market_planning.plan_from_market`. It actually recalculates
   every survey from the trusted private catalogue; accepting a caller's alleged
   visibility result or self-computed hash would be insecure. It checks selected
   leads against the recalculated visible view, then calls `plan_joint_period`
   with verified quoted offers and confirmed net-unfilled customer orders.
   Internal requisitions, recipe templates, budgets, make-or-buy links and
   comparable weights are explicitly supplied; none are inferred from leads.
6. Inspect the decision queue, selected manufacturing and proposed purchase
   quantities. This is a preview: a proposed purchase must still undergo exact
   signed-agreement, receipt, quality and payment checks. Production must still
   be independently observed before a real material or ledger record changes.
   A customer order is evidence that a commercial obligation exists, not that
   goods have sold or that money has been received.

## API shape

`surveys` is a list of `{"request": survey_request, "catalogue": host_private_catalogue}`.
One survey per `(site, family, side)` at the exact materials opening period and
scope. A follow-up contains:

```python
followup = {
    "survey": {"site": site, "family": family, "side": "supply"},
    "survey_result_hash": visible_survey["result_hash"],
    "lead_id": selected_lead["id"],
    "approval": trusted_grant_id,
    "record": independent_current_supplier_quote,
    "record_source_sha256": prepared_sources[quote_source_role],
    "lead_source_sha256": prepared_sources[lead_source_role],
}
```

For the demand side, `record` is the existing production planner's confirmed
external order (`confirmed: True`, explicitly net-unfilled quantity, exact
owner, site, family, unit, grade and release, independent source) **plus** a
stable `order_reference` to the actual document. A supply follow-up is the
ordinary `procurement` quote shape, including `approved_supplier: True`,
`supplier_authorization`, `quote_reference`, and the rest of its source-backed
terms. No facility, seller, grade, release or other record field is filled by
the adapter. All hashes are full lowercase SHA-256 strings.

```python
from baen_economy.market_planning import followup_grant_hash, plan_from_market
from baen_economy.operator_codec import canonical_hash

host_grants = {
    row["approval"]: followup_grant_hash(
        row, scope=materials["scope"], period=materials["opening_period"],
        opening_request_hash=canonical_hash(materials)
    )
    for row in independently_verified_and_approved_followups
}
result = plan_from_market(
    materials, host_surveys, requested_followups,
    allowed_sources=prepared_sources,
    authorizations=trusted_current_authority_ids,
    approved_followups=host_grants,
    seed=private_seed,
    controls=actual_procurement_controls,
    procurement_demands=confirmed_internal_requisitions,
    procurement_weights=explicit_comparable_utility,
    production_candidates=qualified_process_templates,
    existing_orders=actual_outstanding_purchases,
    make_or_buy=explicit_links_or_none,
)
```

`authorizations` must be trusted host values for each authorized search
channel, procurement delegation, each selected approved supplier and any
applicable C2 permission. The read-receipt map authenticates the prepared source
roles, not the correctness of a transcription. The host must inspect source
records and authority before granting. The hash is a binding identity, not a
signature, and **not** authority by itself. Never accept `approved_followups`,
`authorizations`, `allowed_sources`, `seed` or `catalogue` from the player.

## Visibility and output boundary

A hidden, stale, nonexistent or ungranted lead fails with the same generic
follow-up message. Valid inaccessible catalogue additions do not change the
visible receipts, optimizer result or result hash within the bounded input
contract. The survey validates source disclosure only for actually visible
leads; inaccessible unprepared source roles do not influence output. Hidden
IDs, names, counts, catalogue hash, grants and private seed are not included
in results. The private catalogue must have valid structural data; validate
it as a host-side operation rather than exposing validation errors for invalid
private input to players. A maximum of 100 surveys with 100,000 total catalogue
rows and 1,000 follow-ups limits input size. Existing exact optimizer limits
still apply.

`result.plan` is an ordinary joint optimizer result, including enterprise
opening, projected inventory/financial state and evidence references. It is
**trusted host output**, not automatically a player-visible report; apply the
GM's ordinary information-access rules to any such report. Only the
`survey_results` and appropriately authorized selected-follow-up receipts are
market-visibility-limited. The adapter has no private-vault retrieval, network
connector, persisted grant store, cross-user permission layer, or GM route.
It does not support a separate baseline customer-order feed; the ordinary joint
planner is still available when market visibility is not the controlling gate.
Quotes/orders beyond the selected lead's original size are not automatically
accepted even if new market circumstances make them plausible. Multiple
planning copies are mutually alternative previews, not jointly authoritative
commitments. This adapter is for one period and does not itself create a
multi-period price or transport model.

`tests/test_market_planning.py` exercises the actual pinned SciPy/HiGHS planner
against direct independent planning, absence of postings, visibility
noninterference, forged/rehashed/expired or altered views and grants, stale
source receipts, changed opening, duplicate commercial document/reference
checks, exact quantity/counterparty/units, distinct confirmed records, current
actual permissions and zero-budget constraints.
