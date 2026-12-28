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

### Recover a lost command result

Retain both prior external hashes and the exact submitted input until the
new checkpoint has been independently verified. Output is ASCII-escaped JSON
(Unicode survives parsing, including on a redirected Windows console).
A failed stdout write after SQLite commits is **not** evidence of rollback.
Do not retry a potentially committed append with a different period packet or
adopt a database-local head without authentication.

For init and append, specify a **new**, separate private candidate file with
`--anchor-file` to stage the close and result hashes before SQLite COMMIT.
The file is exclusively created and flushed/fsynced; its directory is synced
where a directory fd is available. Failure to create or sync it prevents
commit. It deliberately contains `"candidate":true`: a crash can occur after
staging but before database commit, so verify the journal against these
hashes before promoting them to the external register. Never overwrite
the old anchor.

```sh
python -m baen_economy.materials_store init preview.sqlite opening.json --anchor-file first-candidate.json
python -m baen_economy.materials_store append preview.sqlite PRIOR_CLOSE next-periods.json --expected-result-hash PRIOR_RESULT --anchor-file next-candidate.json
# If stdout failed and no candidate file was retained:
python -m baen_economy.materials_store recover preview.sqlite PRIOR_CLOSE next-periods.json --expected-result-hash PRIOR_RESULT
python -m baen_economy.materials_store recover-init preview.sqlite opening.json
```

Recovery is read-only. Append recovery replays every version, authenticates
both hashes of the immediately preceding version, and requires the latest
version's full new period list to equal the independently retained intended
packet. Init recovery requires the entire retained opening request and
exactly one committed version. Neither command accepts a wrong prior,
changed packet, or additional committed extension. Treat an unexpected
recovery failure as a stop for independent verification, not permission to
replace the journal.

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
