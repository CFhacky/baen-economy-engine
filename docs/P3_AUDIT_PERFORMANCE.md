# P3: exact-history verification and read-only replay locking

This candidate addresses [Claude's P3 review](https://github.com/CFhacky/baen-economy-engine/pull/4#discussion_r5079771651). It does not authorize deployment, calculation migration, posting, or campaign advancement.

## Mechanism and compatibility

- Default compact verification checks SQLite physical integrity and all immutable chain records under one read transaction, captures a consistent snapshot, then independently replays **every historical input**, checks each exact legacy period/roll commitment, reconstructs any required prior checkpoint, and compares the entire calculated final checkpoint to the stored canonical state.
- The independent calculation's internal commitment-only path avoids building and repeatedly normalizing full historical receipt bodies and a cumulative result hash that are not needed for that verification. Unchanged lot objects have their exact canonical JSON bytes cached within a bounded replay segment. Changed objects are re-encoded. Only the independently replayed private snapshot is used; no external caches, persisted hash shortcuts or caller-supplied commitments are accepted for the calculation. Each receipt SHA-256 still covers the original canonical byte sequence. Explicit receipt exports retain the public result contract.
- Compact verification, recovery, initialization recovery and calculator rebase use the same short snapshot boundary. V1 (legacy journal) explicit verification, recovery, initialization recovery, and migration to compact use file-backed private temporary SQLite snapshot backups. Live appends can commit during independent replay; a result always attests the exact captured snapshot, not any later head. Recovery must still match its exact intended prefix, tail and externally retained prior anchors. Appends themselves retain transaction-level checks and serialization.
- This source revision changes the calculator fingerprint. Existing anchors and receipt hashes are not rewritten. Old compact journals can be verified; fast resume requires the original reviewed source or an explicit successful calculator rebase to a **new** journal with its own anchor. A source drift in the running process is still refused. Backup and export do not approve migration.
- The source snapshot copy and integrity check themselves still take a read lock; the long deterministic replay does not. Legacy V1 full cumulative-result verification remains inherently expensive and needs sufficient temporary disk space. Explicit full receipt export can be intrinsically quadratic in total output size; the legacy cumulative SHA-256 commitments still require hashing the accumulated bytes and conservation still checks every retained lot. This optimization removes redundant Python serialization work and materially accelerates existing histories, but is **not** an asymptotically linear commitment scheme. A different commitment format would require a separately reviewed, explicitly versioned migration design.

## Measured synthetic audit (same host and old journals)

Four receipts and four consumes per period, with the exact same journals created by draft commit `866cd09baeb66ccc268a04b79cf9afcfb830839e`. Independently retained anchors and close hashes matched in every baseline and candidate audit. Timing includes instrumentation counting calls to marshal a Lot dataclass, one repetition; it is comparative evidence, not a latency guarantee.

| Periods | Baseline seconds | Candidate seconds | Baseline Lot serializations | Candidate Lot serializations |
|---:|---:|---:|---:|---:|
| 72 | 1.362 | 0.280 | 11,088 | 576 |
| 240 | 14.156 | 0.935 | 120,960 | 2,880 |
| 480 | 69.588 | 2.854 | 481,920 | 9,600 |

The 480-period synthetic audit is approximately 24.4 times faster in this instrumented measurement, with about 50 times fewer Lot marshaling operations.

## Reproduce

```sh
PYTHONPATH=src:tests python -m unittest test_p3_audit_scaling test_materials_compact_store test_materials_store test_remaining_review_persistence -v
PYTHONPATH=src python tools/benchmark_p3_audit.py --directory /tmp/p3-synthetic --build
PYTHONPATH=src python tools/benchmark_p3_audit.py --directory /tmp/p3-synthetic
```

To compare revisions without rewriting any journal, run the benchmark tool with the **baseline** checkout's `PYTHONPATH` during `--build`, then with the candidate's `PYTHONPATH` for the second command. Use a new directory and synthetic data only. Tests prove a bounded Lot marshaling count, seven independently paused replay/writer races, an exact complex contract/decimal/Unicode/provenance continuation and recovery, and the existing exported receipt, dice, tamper, rebase and source drift boundaries. The first older candidate failed the work-count oracle and all seven race tests; the corrected candidate passes. Native Windows CI exercises these tests as well.
