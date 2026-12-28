# Offline source intake and market discovery

No live data is included. Prepared source-role hashes attest only to the
source reads, not to whether a transcription is correct. The operator must
compare against controlling records before accepting actual balances.

`python -m baen_economy.campaign_intake candidate.json --manifest prepared.json`
checks a `tnp.economy.campaign-intake/1` object with `packet` (GM economy
packet) and `gm_opening` (opening registers). Manifest: prepared role ->
SHA-256. It collects missing fields, unresolved nulls, binary floats,
invalid/unprepared source references, nonconsecutive periods and bad actual
boundary evidence. It then exercises the existing authoritative GM opening
reconciliation without future events, expenses or dice. `OPENING_PREFLIGHT_PASS`
is **not** a validated future plan, a campaign record, or authority to post.
`BLOCKED` exits with status 2. Do not replace missing values with zero.

`--assemble` instead takes a list of `{"field": "packet.materials.cash",
"value": {...}, "source_role": "fund", "source_sha256": "..."}` fragments.
Each fragment can fill one whitelisted named top-level packet, materials or
GM-opening section, once. Unprepared roles, duplicates and arbitrary nested
patches fail; actual typed evidence within sections is still separately
validated. The tool returns an assembled **draft** and its preflight, not a
write or import into campaign storage. Keep private input/output files in the
private workspace; do not commit them to the public repository.

## Market visibility

`baen_economy.market_discovery.survey_market(request, catalogue,
allowed_sources=..., seed=...)` takes a **trusted-host private catalogue**
of typed same-date sourced potential suppliers or clients, finite quantities,
indicative prices, dates, channel and required discovery margin. A survey
selects one site/family/side, explicitly authorized search channels and
evidenced already-known contact IDs. One coordinate-bound 3d6 result per
channel resolves visibility. Hidden identifiers, counts and details are not
returned; adding an inaccessible lead does not change visible results. Never
send a hidden catalogue in a player-facing packet.

A returned lead is a preview of known or discovered opportunity only, not an
accepted requisition, available stock, accepted customer order, authority to
pay, or revenue. Use independent evidence and the existing contract/procurement
lifecycle to act. No generated clients, prices, demand, or source records.
The existing regional and whole-economy simulators continue to model price,
transport and trade; this is an information-access layer, not a new price
formation model or a deployed GM route.
