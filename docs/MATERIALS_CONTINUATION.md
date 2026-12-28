# Local durable materials preview/replay

The existing materials calculator evaluates a caller-supplied period sequence.
This optional local journal extends it across independent CLI invocations. It
uses an append-only SQLite history, an exact expected close hash, and the same
materials calculator/seeded dice semantics. Create the journal in a private
location, not a public repository or ledger tree.

```sh
PYTHONPATH=src python -m baen_economy.materials_store init ./preview.sqlite request.json
PYTHONPATH=src python -m baen_economy.materials_store verify ./preview.sqlite
# Keep both last periods[-1].state_hash and result_hash in a trusted external
# checkpoint register; the latter additionally binds the full request/results.
PYTHONPATH=src python -m baen_economy.materials_store verify ./preview.sqlite \
    --expected-close EXPECTED_CLOSE_HASH --expected-result-hash EXPECTED_RESULT_HASH
# next-periods.json is an array of future period records, not a new full request.
PYTHONPATH=src python -m baen_economy.materials_store append ./preview.sqlite EXPECTED_CLOSE_HASH next-periods.json \
    --expected-result-hash EXPECTED_RESULT_HASH
PYTHONPATH=src python -m unittest discover -s tests -p test_materials_store.py -v
```

Every verify or append performs **one** complete cumulative calculator replay
under its SQLite transaction. Each stored request/result must equal the exact
canonical prefix of that replay, including all historical results, resolved
dice, request/result and parent/close hashes. Appending includes the proposed
future periods in that one replay. Nothing commits unless all old prefixes
and the proposed future operations are valid. No trusted-data shortcut bypasses
the historic audit. See [the measured performance report](PERFORMANCE.md). Existing
transaction, event, contract and finite recovery duplicate checks therefore span
the entire local journal even after restarting the process. SQLite immediate
transactions reject a stale expected close when two continuations compete;
failed validation commits nothing. Frozen opening evidence, mode, scope,
seed, policy and recurrence definition cannot silently change. Files are created
exclusively, with private creation permissions where supported, without
overwriting the prior journal.

The calculation is deterministic and may recompute previous preview die faces
to verify the immutable receipt; it cannot generate fresh faces or alter
history. Replay of observed periods still emits no dice. All results remain
noncanonical, with no authority to post transactions, write Notion, activate
research or advance the campaign. Hashes verify integrity, not external source
authority or a malicious actor's completely replaced database. Opening evidence
must still be independently authorized before use; the journal does not make
unverified information canonical, sign receipts or check external identity.
Trusted backup/close hashes must be preserved outside the file. The optional
externally retained result hash (supported by both the Python and CLI
interfaces) improves this anchor: workflow metadata that has no effect on
the physical close can alter a cumulative request and result hash. The result
anchor detects such a rewritten history even where its physical close is
unchanged. It anchors the cumulative request and calculated receipts, not the
exact partition of those receipts across SQLite version rows. It does not
assert source authenticity or skip any audit. The
existing calculator's 120-period cumulative request bound remains. Changing a frozen
recurrence or policy, or migrating beyond that bound, requires a separately
reviewed versioned state migration; this release rejects such changes.
