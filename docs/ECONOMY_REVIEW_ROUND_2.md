# Predeployment review follow-up

This is a candidate implementation, not authorization to settle, advance campaign time, or deploy.

- Production distinguishes fulfilled demand from physical surplus. The default surplus limit allows less than one maximum eligible batch beyond the order; explicit order caps may override it.
- Procurement has an opt-in exact integer objective with explicit comparable weights; the legacy dependency-free greedy strategy remains the default. Native solver work runs in an isolated persistent subprocess with a bounded wall deadline and no automatic retry on failure.
- Biology uses request schema /2 for new work. Exact historical /1 reproduction remains available explicitly. Grouping-invariant cooldown does not make differently identified populations identical stochastic streams; distinct tracked groups remain bounded.
- Business phases identify mechanics revision /2, including independently rolled admitted neglect, source-supported sector conditions and entity-specific complications. Missing facts stay unresolved. Historical receipts are not rewritten.
- Opening-period research may debit opening liquidity before the first commercial close; closing liquidity cannot retrospectively fund it. Inter-close research requires the chronological schedule.
- Explicit SQLite audit checks storage and relations before accepting the authenticated history. New databases are staged in a private sibling file and published with a no-replace hard link after closing and syncing. Filesystems without safe hard links fail closed; interrupted initialization may leave an unreferenced staging file. Recovery and backup target fresh paths, not an existing database, including stale sidecars. Backup verifies the snapshot and its governing anchor. Export is authenticated input and anchor evidence, not migration or replay approval. Source drift is rejected before calculation.
- EXTRA SQLite synchronization is requested; actual sudden power loss, remote filesystems, and storage hardware behavior are not certified by unit tests. Native Windows storage tests are part of CI.
- Receipt readback and duplicate writes check manifests and use transaction-level serialization. Deeply nested HTTP input is rejected before application processing.

All examples and regression inputs are synthetic. No campaign import or canonical posting is implied.
