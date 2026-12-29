# Post-PR #4 industrial preview review follow-up

This is a non-canonical planning-only change. It neither authenticates source
documents, posts a ledger, moves campaign time nor authorizes deployment.
No source policy or campaign quantities are supplied by the calculator.

- **E4:** Processing cannot relabel output renewable if every consumed input
  is finite. Recipes can declare per-batch `yield_limits` (one maximum per
  output unit), with `yield_authority` and `losses` (per comparable unit).
  In a wholly same-unit process, output (including byproducts/waste) plus
  explicit loss must equal input. Bounds for mixed units are source-supplied,
  not a mass-conversion inference. Legacy recipes without limits retain their
  historical input API; same-unit expansion produces an explicit
  `unverified_same_unit_yield` receipt warning, not a conservation claim.
  Missing cross-unit equivalences still require a reviewed recipe specification.
- **E5:** A source-backed contract may record exact `grade` and `release`
  together at opening; acceptance of nonmatching stock is refused, though
  rejected goods can be quarantined. No natural-language agreement is parsed:
  historical contracts that omit these fields remain legacy/unqualified.
  Supply both from the actual agreement before claiming quality compliance.
- **E6:** Optional `invoice_rounding: "half_even"` and a nonempty
  `rounding_authority` identify an explicit invoice policy. The default remains
  exact-cent settlement. Contract invoice earnings are the difference between
  rounded cumulative accepted value and previous rounded cumulative value, so
  partial invoices sum to the signed rounded total. Direct sale uses the same
  policy, opt-in only. The campaign controller must approve any policy used;
  the engine has not inferred one. Purchase rounding stays exact-only.
- **E10:** Optional `controls.assume_overdue_not_arriving: true` excludes late
  signed orders from expected inbound availability but keeps their cash
  commitments. A current actual carried supplier order can have status
  `cancelled` or `defaulted`, documentary `closure_authority` /
  `closure_receipt`, and an explicit `remaining_commitment` (including zero
  only when evidenced). Remaining cash liability is still protected; there is
  no cash inflow or stock receipt on discharge. The closed row and prior
  commitment stay in the hashed report. `hold_release` is an explicit materials
  event requiring amount, release authority, a unique release receipt and
  event source. It transfers only existing non-audit restricted cash to free
  cash, never earns revenue or releases research/audit obligations.
- **E14:** Only one prospective harvest schedule per cohort per period.
  Multiple collections belong inside that single rule; explicit and recurring
  rules share the check. Duplicate schedules fail before sampling that period,
  and GM static preflight checks the full supplied horizon before sampling.
- **P3:** Compact journal verification snapshots rows plus the independently
  anchored state in one short transaction; deterministic replay runs after the
  connection closes. A concurrent writer may advance the journal during
  verification, but the returned audit remains bound to the captured anchor,
  not the new head. Lock errors become explicit store errors; SQLite uses a
  five-second busy timeout. The subsequent P3 optimization and corresponding
  V1/recovery/rebase locking fixes are documented in
  [P3 audit follow-up](docs/P3_AUDIT_PERFORMANCE.md).

Existing compact checkpoints bind the calculator revision. Do not fast-resume
a checkpoint produced by older code; use a reviewed migration/reconciliation.
Historical invalid duplicate-harvest or finite-to-renewable recipes now fail
closed; unbounded expanding recipe receipts have changed hashes. No historical
replay or private data repair has been performed. E7/E8/E9 and the other
remaining optimization, biological, durability and solver isolation findings
are independent work; do not treat this patch as a complete review pass.
