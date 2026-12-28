# Materials journal performance and build cache

## Acceptance boundary

This change only affects synthetic/noncanonical materials continuation. It
does not load private campaign data or create ledger postings. Existing
SQLite v1 stores, their frozen request/result bytes, historic dice, hashes and
append-only guards are unchanged.

Previously the store replayed each cumulative request version separately and
then replayed the appended request again. An uninterrupted 24-version
history therefore executed 300 calculator periods to audit 24 months, and
325 to append month 25. This was avoidable: the materials-result/1 contract
is horizon-prefix-stable (the frozen opening defines registry coverage,
period receipts are independent of future periods and dice coordinates are
event-local).

The store now runs the same calculator **once** over the latest/proposed
cumulative request and independently confirms every persisted byte of each
historical request and calculated result against the corresponding prefix.
Row order, schema, frozen opening hash, request/result hashes, parent/close
hashes, period receipts and dice still have to match exactly. All events,
purchases, recoveries, contracts and reservations are replayed with their
full cross-period duplicate-identity constraints. A newly introduced result
schema field that changes the prefix contract is rejected rather than
assumed invariant. Competing append and rollback protections still apply.

Optional externally retained result-hash anchors complement physical-close
anchors without changing the audit. A test rewrites a history's otherwise
unused metadata and recalculates its hashes: the physical close remains
unchanged, but the retained original result hash detects the rewrite. Other
tests forge and rehash an early die or historic request and confirm that an
unchanged final close does not make the corrupt journal acceptable.

## Reproducible benchmark

Run from a checkout:

```sh
PYTHONPATH=src python tools/benchmark_materials_store.py --periods 12 --receipts 4 --repeats 3
PYTHONPATH=src python tools/benchmark_materials_store.py --periods 24 --receipts 4 --repeats 3
```

The tool builds temporary synthetic journals, with 4 intake receipts and
4 consumption events per month, then independently times verification and
one-period continuation three times. Every measured operation must match a
fresh calculator result; the continued journal must also reopen and verify.
It reports median elapsed time and measured calculator calls/periods.
For older code, copy only this benchmark tool into a worktree at the
previous public CI-verified head `33784e571f1400eed29f542b7350da6010d32a62`.

### Local measurements

Linux x86-64, Python 3.12.16, synthetic data, medians of 3 repetitions.
Wall time varies with hardware, process concurrency and I/O; calculator
period counts are deterministic for the stated fixture and journal layout.

| Existing journal | Operation | Before (s) | After (s) | Measured speedup | Calculator periods before → after |
|---|---|---:|---:|---:|---:|
| 12 versions / 96 events | Full verify | 0.631 | 0.103 | 6.1× | 78 → 12 |
| 12 versions / 96 events | Append one month | 0.579 | 0.117 | 4.9× | 91 → 13 |
| 24 versions / 192 events | Full verify | 2.724 | 0.405 | 6.7× | 300 → 24 |
| 24 versions / 192 events | Append one month | 3.029 | 0.449 | 6.7× | 325 → 25 |

24-version verified close, before and after:
`178f2659a58ffa22c0ce21c3eb4e03f3d82059597eee75ce3be78853efb38586`.
After continuation:
`f1ee7c55fefc8ccdd25d9d852444e28b945f2b021f3d34b3e2cfb8cff98133be`.
The journals retain the same respective 1,204,224-byte and 6,541,312-byte
sizes. No rows were discarded for the performance gain. A test journal
created and extended by the prior implementation was opened and extended
by this candidate, then reopened by the prior implementation: both
verified the exact same final result hash.

Unit tests enforce the deterministic one-replay contract, not fragile
timing thresholds. CI records this benchmark's timing JSON on Python 3.12
so future runs can compare like for like.

## CI cache safety

The workflow caches pip package downloads, Cargo registry/download sources,
and OpenTTD compiler objects via ccache. The Cargo dependency and compiler
caches have exact keys tied to operating system, machine architecture,
toolchain identity and the relevant pinned product-preparation script.
There is no broad restore fallback for a different compiler or patch.
Compiler content verification is enabled. The workflow does **not** cache
prepared product checkouts, finished executables, patch markers, reports,
simulation receipts, acceptance results or campaign data.

Product acquisition/build and all real product tests still run and must
pass; the sandbox's physical/accounting integrity checks and exactly three
direct product regression checks are unchanged. The workflow prints ccache
hit/miss statistics to permit an actual warm-run comparison. A cache can
initially increase first-run work; no remote warm-run acceleration has yet
been measured in these local-only changes.

## Remaining complexity and future checkpoint boundary

This is a full integrity audit with reduced redundant calculator execution,
**not** a constant-time append, trusted-cache shortcut, or 120-period-bound
removal. Reading and comparing cumulative stored receipts gets more
expensive with history size. A genuinely incremental restart requires a
separately versioned migration contract that persists all continuation
state (not just a close hash or inventory summary):

- Complete material lots, classifications, reservation and source data;
- Cash, commitments, live cohort and outstanding contract state;
- Every consumed event, recovery, purchase document and contract identity
  required to reject duplicates across checkpoint boundaries;
- Frozen rules, seed and registry identity; stable period/dice coordinates;
- An externally retained request/result/close anchor and ordered audit
  receipts for complete independent replay on demand.

Do not bridge the horizon limit or parallelise transactions sharing
financial or physical stock by discarding that state. Independent enterprises
can be benchmarked separately only after explicit ownership and shared-input
constraints are represented by the orchestrator.

## Independent scenario comparison

The bounded [scenario comparison runner](SCENARIO_COMPARISON.md) uses the
existing deterministic materials calculator in independent spawned processes.
It does not parallelize enterprises with shared resources or commit a
portfolio of alternative results. In a measured local synthetic workload
(8 alternatives, each 12 months and 16 events/month), the median of 3 runs
was 1.189 s sequentially and 0.849 s with 4 workers: 1.40× speedup, and the
complete result hash was identical. Tiny workloads can be slower in parallel
due to process startup and serialization.
