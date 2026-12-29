# Generalized material shelf life and deterioration — proposed design

Status: general expiry enforcement is design only; a read-only intake diagnostic is implemented below. The existing biological simulation can
reconcile expressly dated feed expiry and protected-stock exceptions. Extending
expiry to every material class changes the shared material lot state and
historical journal contracts. Do not add isolated implicit `expiry` behavior
that bypasses the material engine or checkpoint integrity.

## Source and authority

- Source a named, qualified shelf-life/storage rule per exact material family,
  grade, release, condition and storage method. No default shelf life from a
  generic creature or material name. Missing data means unknown, not perpetual
  usability or automatic spoilage.
- Record production/harvest date, sealed/unsealed condition, ascertained expiry
  or quality-review date, preservation method and custody chain independently.
  Preserve these properties through transfers and splitting; no resetting age
  or converting protected stock to expendable stock merely by moving it.
- A validated process may create a new descendant lot with a separately sourced
  expiry rule (e.g. preservation transforms the material). It must not silently
  rejuvenate all stock. Grades and releases remain separate from deterioration.
- Explicit observed storage/assay data can qualify, downgrade, quarantine or
  release a lot. These transitions require a source reference and material
  authority. Unobserved deterioration may be a scenario forecast, not an
  historical/canonical event.

## Proposed resolution sequence

1. At opening, check provenance, dates, physical condition and applicable
   storage record. Reject contradictory dates. Track quality review pending
   separately from actual expired/discarded quantities.
2. Before each period's physical allocation, block unqualified expired or review
   due stock from ordinary procurement, processing and sale. Track whether
   reservations, orders or protected stock are affected. Existing contractual
   obligations survive as exceptions, rather than being silently erased.
3. Allocate ordinary qualified unreserved stock oldest/earliest expiry first
   only if the explicit governing allocation policy requests that rule; scarce
   materials, deadline or quality requirements may override FIFO/FEFO. Ensure
   expiry constraints continue across manufacturing work-in-progress and transit.
4. Record deterioration/disposition once per lot/date/source. Where exact
   quantities are established, separate salvage, down-grade, quarantine and
   waste. Protected or reserved materials require adjudication and cannot be
   auto-discarded or released; document resolved authority before a subsequent
   action. No double use of a lot or conversion of scrap into new qualified stock.
5. Reconcile the exact physical mass/units, lot ancestry, custody, protected
   reservations and inventory valuation. No fake revenue, cash, or new supply.

## Engineering implications

A versioned lot schema and event rules will be needed. Old requests/receipt
hashes must remain reproducible by their old version. Adding fields to existing
serialized lots can alter journal prefix hashes; explicitly migrate with
versioned audit linkage or preserve v1 history unchanged. Incremental
checkpoints must retain exact expiry-state and duplicate event identities, not
just aggregate quantities. Existing biological feed-specific expiration should
route through the same general material rule only after equivalence testing,
so feed does not spoil twice. Use synthetic qualification sources until real
campaign records are available.

Suggested acceptance tests: lot splitting/transfer preserves inherited age;
confirmed preserved material uses its explicit new rule; expiry boundary and
same-date operations are deterministic; reservations and protected stock block
implicit disposal, including transit or WIP cases; missing source/date never
invents a rule; quality-review/assay before expiration properly changes
eligibility; material, stock, category, cash, and event-ID reconciliation;
legacy replay unchanged; tampered expiry/date or duplicate disposition detected;
separate preview/actual state and chronological continuation with checkpoints.

## Implemented interim diagnostic

`baen_economy.material_quality_review.review_material_quality(materials_request,
review, allowed_sources=...)` is an actual-opening preflight only. Supply a
qualified, explicitly sourced family scope and per-lot dated records at the
current opening: production and last-review periods, next review due period,
expiry deadline (explicit null means unknown), storage reference and current
actual source. It checks prepared source identities, actual opening lot
classification, consistent dates, and duplicate/missing records. Report rows
distinguish unknown expiry, due review, reached expiry deadline, upcoming
deadline and no dated deadline currently due, explicitly retaining reserved
and protected quantities. No expired quantity, new quality result, physical
release, disposal, or financial write is calculated or authorized.

The report **does not enforce expiry in normal material processing**; it is
an intake/adjudication aid, not a simulation or an inventory availability
source. Automatic shelf-life enforcement, preservation and inherited dates
through WIP/transit remain the versioned shared-engine design above.
