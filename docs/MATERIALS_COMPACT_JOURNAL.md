# Externally anchored compact materials journal

## Scope and trust boundary

The original `baen-materials-store` remains supported, unchanged in storage
format, result format and behavior. The separate
`baen-materials-compact-store` command is an opt-in synthetic/private preview
and historical replay facility, not a canonical database, not a ledger
posting, and not a substitute for authenticating campaign source records.
Do not commit private journals, input periods, seed, or anchors to public Git.

The old journal stored **every cumulative request and result** at every
version. The compact journal stores the frozen opening once, individual
period inputs once, period receipt/roll hashes and an ordered hash chain, and
one current checkpoint. Its full state retains lot identity (including
depleted lots and ancestry), cash, cohort counts/holds, all event/contract
identities, finite recovery records, purchase/contract receipt identities,
and outstanding contract balances. Original physical closing hashes and dice
receipts reproduce exactly. No period input, event identity or closing hash
is discarded. Full historical receipts can be reconstructed by replay.

Fast continuation requires the externally retained SHA-256 checkpoint anchor
from the preceding trusted operation, rather than a value read back from
the same potentially modified database. Store it in a separate trusted
private checkpoint register. The anchor binds the entire compact chain,
opening, calculator source fingerprint, close and current state. It is a
content commitment, not a digital signature or permission to operate on
campaign data. Do not accept caller-provided arbitrary checkpoints.

The fast append scans the entire compact input/commitment chain, checks the
external anchor, reconstructs the authenticated current state, and calculates
only the newly supplied periods. It does not rerun historical calculator
periods or serialize the cumulative receipt history. Append is atomic; stale
competing writers fail. An independent full audit replays all inputs in
bounded 24-period batches and compares every receipt/roll commitment and
the final checkpoint state. Without an external anchor, full audit proves
internal reproducibility, not external identity/authority.

## Commands

Use an explicit local path and a private request file. Example names below
are placeholders; create no campaign-derived input until actual source
preparation and approval:

```sh
python -m baen_economy.materials_compact_store init journal.sqlite opening.json
python -m baen_economy.materials_compact_store append journal.sqlite PRIOR_ANCHOR new-periods.json
python -m baen_economy.materials_compact_store verify journal.sqlite --anchor CURRENT_ANCHOR
python -m baen_economy.materials_compact_store verify journal.sqlite --anchor CURRENT_ANCHOR --include-receipts
```

Save the returned `checkpoint.anchor` in the external register atomically
with your acceptance of the new checkpoint. Initialization/append return
only the receipts and rolls calculated in that operation, not a legacy
cumulative result. Audit defaults to a small summary; `--include-receipts`
returns the entire reconstructed receipt/dice history. The old JSON result
schema is unchanged; a compact result is intentionally a distinct schema.

### Recover a lost command result

Retain the prior external anchor and exact intended period packet until the
new checkpoint is independently verified. JSON is ASCII-escaped on stdout
(including redirected Windows cp1252), preserving Unicode on parsing. If
stdout fails after COMMIT, its nonzero exit is not proof of rollback.

All mutating compact CLI operations accept `--anchor-file NEW_PRIVATE_PATH`
to stage a durable candidate anchor before COMMIT. The file is exclusively
created and flushed/fsynced; its directory is synced where supported.
Failure to write it prevents the transaction from committing. The
`"candidate":true` marker means it is not proof of commit; verify the
resulting journal with its anchor before promoting it to the external
register. Keep the previous trusted anchor separate.

```sh
python -m baen_economy.materials_compact_store init journal.sqlite opening.json --anchor-file first-candidate.json
python -m baen_economy.materials_compact_store append journal.sqlite PRIOR_ANCHOR new-periods.json --anchor-file next-candidate.json
# If stdout failed and no candidate file was retained:
python -m baen_economy.materials_compact_store recover journal.sqlite PRIOR_ANCHOR new-periods.json
python -m baen_economy.materials_compact_store recover-init journal.sqlite opening.json
```

The read-only `recover` independently replays the complete journal and
reconstructs the checkpoint at the end of the claimed retained prefix.
It refuses an incorrect prior anchor or any difference between the exact
committed suffix and the intended packet, and returns the recovered anchor
and extension receipts only. `recover-init` requires the exact original
retained opening and all initial period inputs. It does not create an
unearned external trust assertion. If a candidate file survives a crash
before COMMIT, verify will refuse its uncommitted anchor; preserve the
trusted prior and intended packet and determine whether the append committed
before retrying. Never bypass stale-anchor verification to recover a lost
result.

An existing V1 journal can be independently audited, copied, and then
extended without mutating the original. Retain the exact earlier full
result hash as well as the closing state hash:

```sh
python -m baen_economy.materials_compact_store migrate-v1 legacy.sqlite compact.sqlite PRIOR_CLOSE PRIOR_RESULT_HASH
```

The migration checks every original V1 version, reproduces the same entire
result, and refuses to overwrite a destination. The original V1 remains
authoritative historical evidence, including its exact version boundaries.

## Software upgrades

The checkpoint anchor also binds a fingerprint of the installed material
calculator's source modules, including its dice/contract/stock/codec
dependencies. Even a source-only revision blocks fast resume until checked.
Full audit on a new revision can verify whether outputs still reproduce.
If exact, a rebase creates a separate journal with an updated calculator
fingerprint and new anchor; never overwrite an existing journal:

```sh
python -m baen_economy.materials_compact_store rebase-calculator old.sqlite new.sqlite OLD_ANCHOR
```

It runs the full deterministic audit first. A changed historic input,
receipt, dice result or internal computation state fails; a migration with
changed semantics needs an explicit versioned adjudication. Do not edit
checkpoint rows or strip their guards.

## Current scale and limits

- At most 120 new periods per append, 1,200 total periods per compact journal.
  The old direct materials request and legacy v1 journal still limit a single
  cumulative request to 120 periods.
- One new calculator period per newly appended monthly input. Chain scanning,
  current lot/identity state, and receipt generation still scale with the
  accumulated data; this is not constant-wall-time or constant-size storage.
- Full audit remains intentionally more expensive. Default commitment-only
  audit independently recomputes every exact legacy receipt hash (including
  every lot) without rebuilding historical public result bodies. Explicit
  receipt export still materializes cumulative receipts. All read-only audit
  consumers replay a captured snapshot, bound to the captured anchor rather
  than a moving live head. See [P3 audit follow-up](P3_AUDIT_PERFORMANCE.md).
- Expired/depleted lots and prior identity keys cannot be silently compacted
  away; preserving genealogy and duplicate receipt rejection takes precedence.
- This checkpoint is **materials-only**. The private GM's research callback,
  autonomous biology trajectory, industrial planning proposals and external
  business records require their own authorized state and are not
  implicitly resumed by this file. It is not a live campaign save.
- Retain private backups and the external anchor. If an anchor is lost, audit
  is only evidence of internal consistency; authenticate the correct opening
  and history independently before trusting a new continuation.

## Acceptance

```sh
PYTHONPATH=src:tests python -m unittest test_materials_compact_store test_materials_store test_materials_acceptance test_industrial_contracts
PYTHONPATH=src python tools/benchmark_compact_materials_store.py --periods 72
PYTHONPATH=src python tools/benchmark_compact_materials_store.py --periods 240 --repeats 2
```

The tests use only invented data. They include unchanged legacy receipt/dice
bodies, recurrence/holds, contract escrow and payments, lot genealogy,
duplicate purchase documents, migration, authenticated code-revision
rebase, concurrent appends, adversarial rehashes, and a history beyond 120
periods. Every benchmark append reopens and audits its result and compares
the original 120-period-or-shorter prefix against the legacy calculator.

### Final local synthetic measurements

The exact 72-period input used for the prior V1 benchmark (eight material
events per period), medians of three repetitions:

| Journal | Bytes | Full audit (s) | Append (s) | Calculator periods during append |
|---|---:|---:|---:|---:|
| V1 previous measurement | 126,935,040 | 3.821 | 4.173 | 73 |
| Compact final measurement | 643,072 | 1.783 | 0.125 | 1 |

The expected 72nd close
`c5ff5a006e667965af5944692d3fd6728166bdb6984a80d3c39a0bbfe5e276d2`
and appended close
`b5df8878a99d7029ec5929bf5ff0fbc065ae4f2dd04b0feca0cd9b677f2b15c4`
matched the prior V1 results exactly. Storage is about 197x smaller; local
median append about 33x faster. The comparisons use separate local benchmark
runs under different process load; wall times are not guarantees.

A 240-period synthetic history used 2,084,864 bytes, verified in 17.118 s
and appended the next month in 0.313 s (medians of two repetitions).
Its first 120 receipts matched the direct legacy calculator; all 240
periods and the new 241st were independently audited by the compact
calculator in bounded batches. This is not a test of actual campaign scale.
