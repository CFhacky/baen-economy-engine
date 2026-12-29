# Campaign recovery: offline acceptance before import

This tool checks **private staging**, not campaign writes and not approval.
Use it after the Windows recovery has delivered the following eight JSON
records (plus supporting files and source index), before turning any actual
observation into an opening checkpoint:

- SOURCE_MANIFEST.json
- FINANCIAL_STATE.json
- BIOLOGICAL_COHORTS.json
- MATERIAL_INVENTORY.json
- PROCUREMENT_REGISTER.json
- MANUFACTURING_RECIPES.json
- RESEARCH_STATE.json
- GM_CHECKPOINT_MAP.json

Leave original documents in their own folders; work from private copies
and never add that recovered bundle to this public repository.

## 1. Independently admit one checkpoint and source receipts

Compare the recovered files, dated transaction records and original
source reads against the controlling campaign authorities. Keep actual
states separate from forecasts, historical observations, and pending
triggers. Cash, lots, cohorts and contracts must come from the *same*
selected universe, lane and checkpoint. Do not treat a historical
closing snapshot as a current opening or a forecast as inventory.

The operator supplies **trusted.json** from its independent preparation
gate (not from the incoming recovery package):

```json
{
  "checkpoint": {
    "universe": "synthetic-example",
    "lane": "synthetic-lane",
    "checkpoint_id": "fixture",
    "campaign_date": "fixture date",
    "scope": "synthetic",
    "opening_period": 0,
    "gm_clock": 0
  },
  "prepared_sources": {
    "example-read": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
  }
}
```

These are placeholders, not campaign identifiers or real receipt hashes.
The campaign date is the selected campaign checkpoint label, not the
ISO bookkeeping date required by the economy packet's audit field.
`prepared_sources` maps independently established read roles to SHA-256
digests of the exact admitted source-copy bytes. Different genuine
receipts may require new roles; do not assign one by guessing. If original
source bytes are unavailable, retain them as unresolved rather than
manufacture a digest. The gate cannot prove a host's trusted.json was
prepared honestly: it must be independent of the recovery agent.

## 2. Normalize explicitly for this version of the engine

The raw record formats may vary. No automatic guessed transform is
provided. Determine exactly which actual observations go into the
current engine schema; compare each transcribed field to its cited
evidence and leave unresolved inputs missing or null. In the **private
recovery directory** prepare a separate staging manifest (do not
overwrite the supplied source manifest):

```json
{
  "schema": "tnp.economy.recovery-acceptance/1",
  "checkpoint": {"universe":"synthetic-example","lane":"synthetic-lane","checkpoint_id":"fixture","campaign_date":"fixture date","scope":"synthetic","opening_period":0,"gm_clock":0},
  "files": {
    "SOURCE_MANIFEST.json": "<sha256>",
    "FINANCIAL_STATE.json": "<sha256>",
    "BIOLOGICAL_COHORTS.json": "<sha256>",
    "MATERIAL_INVENTORY.json": "<sha256>",
    "PROCUREMENT_REGISTER.json": "<sha256>",
    "MANUFACTURING_RECIPES.json": "<sha256>",
    "RESEARCH_STATE.json": "<sha256>",
    "GM_CHECKPOINT_MAP.json": "<sha256>"
  },
  "source_files": {"example-read": "sources/example-original.md"},
  "fragments": [{
    "field":"packet.materials.cash",
    "value":{"free":"100.00","restricted":"20.00","research":"10.00","committed":"0.00"},
    "source_role":"example-read",
    "source_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
    "origin_file":"FINANCIAL_STATE.json",
    "checkpoint":{"universe":"synthetic-example","lane":"synthetic-lane","checkpoint_id":"fixture","campaign_date":"fixture date","scope":"synthetic","opening_period":0,"gm_clock":0}
  }]
}
```

This incomplete synthetic example must be BLOCKED. Fill only
source-supported whitelisted fields, once per field; consult
[CAMPAIGN_INTAKE.md](CAMPAIGN_INTAKE.md) and
[GM_ECONOMY_PREVIEW.md](GM_ECONOMY_PREVIEW.md) for precise schema and
semantics. Source copies are relative paths beneath `sources/`, not
the original Windows absolute paths. Keep original paths and citations
in the recovery SOURCE_MANIFEST.json. Hash exact UTF-8 JSON/source bytes
using Get-FileHash (Windows) or an equivalent SHA-256 tool. Stage JSON
as UTF-8; floats, duplicate object keys and non-finite numeric literals
are rejected. Preserve decimal measurements as strings, integer
counts as integers, and unresolved fields as null. Historical raw
source copies can preserve their exact original encoding and bytes.

Suggested mapping and decision points:

| Recovery file | Normalize only these eligible sections | Stop if |
|---|---|---|
| Financial state | materials.cash, policy, opening contracts; account_map; GM opening accounts/restricted_accounts | reserve/escrow title unknown, currency conversion incomplete, account differences or duplicate receipt IDs |
| Material inventory | materials.opening_lots, registry; inventory_map; GM inventory | owner/site/family/unit/grade/release/reservations or exact conversion lacking; duplicate lot identity |
| Biological cohorts | materials.cohorts **or** autonomous biology opening | independent branch or date, unknown cohort size/classification; overlapping simulation authorities |
| Procurement | optional procurement demand/offers/controls/orders | quotes confused with signed/purchased stock; duplicate delivery or unpaid obligation; no owner/supplier authority |
| Manufacturing recipes | optional production or joint plan | unapproved recipe, qualification or quantity; double-counted raw inputs |
| Research | source records for host-controlled projects and GM accounts | spent/committed money duplicated by economy; progress/approval inferred |
| GM checkpoint map | materials.scope/opening_period/seed, source, authorized preview, policy source, period_ends, GM clock, authorization set, contracts/cohorts and inventory/account maps | checkpoint or timeline mismatch; historical snapshot is not currently selected opening |
| Source manifest | independent prepared receipts and exact original source copies | missing bytes, mismatched hash, or ambiguous provenance |

The fragment's source role identifies the controlling original read;
`origin_file` identifies the intermediate recovered record. A hash and
field mapping do not prove the content was correctly interpreted.
Unmapped recovered files are reported for follow-up, never silently
accepted as completed imports; some may legitimately supply only
historical/reference data.

## 3. Execute and interpret

From the economy repo (existing approved runtime, no package installation
is required for this preflight):

```powershell
$env:PYTHONPATH = "src"
python -m baen_economy.recovery_intake "C:\path\to\private-recovery" --manifest "C:\path\to\private-recovery\RECOVERY_ACCEPTANCE.json" --trusted "C:\path\to\independent\trusted.json"
```

`BLOCKED` exits 2 and describes missing evidence, integrity, scope or
opening reconciliation defects. A successful check verifies the eight
staged JSON digests and original prepared read hashes, assembles the
explicit fragments, and runs the existing exact opening reconciliation
while removing future events, spending and optional engines. It
returns `OPENING_PREFLIGHT_PASS` only if that core opening gate passes.

**A passing opening is not a full data import, completeness claim or
authorization.** The returned `optional_payloads_unvalidated` names
optional simulation inputs that have not been run. Independently reconcile
those actual opening inputs, their history and receipt identities before
an approved future simulation; review the report's `retained_not_mapped`
list and all unresolved discrepancies. Do not use a preview closing as
a new actual opening. If needed, separately replay archived historical
transactions against their original receipts, without rerolling or
booking previously posted transactions. Only a separately authorized GM
driver may decide the scope and simulation seed of a future preview.

The checker reads only files: no campaign modifications, writes, posting,
dice, clock advancement or live imports; it prints a diagnostic report
without echoing the raw recovery records. Its report is GM-only if supplied
with private data. Keep all normalized manifests and results in the private
vault; public tests use synthetic fixtures only.

Run the synthetic acceptance tests:

```
PYTHONPATH=src python -m unittest discover -s tests -p test_recovery_intake.py -v
```

The test suite proves a complete synthetic opening and deliberate refusal
of missing/tampered source files, unsafe paths, duplicate JSON keys,
non-finite/float JSON, wrong lanes/dates/scopes, unresolved amounts,
forecast inventory, duplicate lots/contract receipts, unreconciled escrow
and a one-minor-unit mismatch. The real recovered files remain pending.
