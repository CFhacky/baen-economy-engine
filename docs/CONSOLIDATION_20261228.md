# Consolidated standalone economy recovery — 28 December 2026

This candidate combines both prior branches without dropping either history:
standalone restoration `4c25415cccb507359548bf91859526c471f7626f` and
industrial materials `b2a033d54ac41c6e15972db49d1c53c3c4e1f824`.
No live campaign data, live Notion export, private source map or historical
receipt files are part of the new public changes.

## Acceptance status

| Gate | Candidate result | Remaining conditions |
|---|---|---|
| Branch recovery | Both prior histories retained; full public standalone suite | Review/CI and release approval |
| Registry | Strict, evidence-bound family/owner/site/unit/grade/release validation | Private source records must establish qualified actual lots; taxonomy alone is not stock |
| Biology | Dated sex/stage, feeding, reserve, pedigree, age and conservation checks | Actual source parameters/dated cohorts; automated breeding/mortality/harvest decisions and feed-lot debit interop |
| Commercial | External contract agreement, advance escrow, partial QC, quarantine, arrears, refunds, settlement | Supplier sourcing/negotiation and demand decisions, actual source receipts and authority |
| Manufacturing | Actual pinned SciPy/HiGHS optimizer selects qualified batches with exact stock/cash/labor/capacity/demand check | Actual recipe qualification, site labor calendars and confirmed net order evidence |
| Fiscal | Exact cash waterfall, separated escrow, balanced contract journal, actual Beancount validation | Actual entity account chart, costs, liabilities and independently authorized canonical posting |
| Continuation | Local append-only SQLite; historical receipt prefix, stale heads and duplicate rejection | Private source identity and trusted backup/close hashes; migration after 120 periods or revised policy |
| GM | Result hashes, non-postable receipts and read-only calculation boundaries | Separate source/authorization/research workflow, GM delivery adapter and host deployment remain unaccepted |

The existing New Path Enterprise Operations workflow is separately maintained at
[PR 421](https://github.com/CFhacky/the-new-path-engine/pull/421).
It requires prepared source reads and source receipts, a controlling checkpoint,
integer minor-unit accounts, explicit inventory-unit conversion, and authorization
for research/other actions. Do not convert this preview output into an authorized
GM opening, or use the same receipts to post transactions twice. No live connector
rollout or campaign month advance is performed here.

## Actual external products

See [fresh public tool evaluation](UPSTREAM_TOOL_EVALUATION_20261228.md) and
[prior upstream integration register](UPSTREAM_PRODUCT_INTEGRATION.md).
This work exercised pinned Mesa, SciPy 1.17.0 and Beancount 3.2.3 locally;
the other prior product paths are retained and remain subject to their full CI
checks. The synthetic matched [supply shock acceptance](WHOLE_ECONOMY_SUPPLY_SHOCK_ACCEPTANCE.md)
exercises population demand, dependent production, payroll, prices, freight,
bank reserves and collateral-dependent credit.

## Run

```sh
python -m pip install -e '.[mesa,optimizer]'
python -m pip install beancount==3.2.3
PYTHONPATH=src python tools/run_standalone_tests.py
PYTHONPATH=src python -m unittest discover -s tests -p test_industrial_end_to_end.py -v
```

Run the authorized private S113 replay only in a private workspace with private
receipt inputs. Public CI uses synthetic fixtures and the existing public
regional test scenario. Historical source completeness remains IN_PROGRESS:
the reconciled source-body review keeps 60 records without genuine body
receipts unresolved, rather than treating property hashes as body hashes.

### Local test evidence

The combined public standalone runner executed 698 tests using Python 3.12,
the pinned Mesa commit, SciPy 1.17.0 and Beancount 3.2.3: 695 passed,
three conditional product skips, zero failures/errors. Existing explicit
private-corpus and monorepo-only exclusions remain printed by the runner.
The subsequent append-only hardening also passed its seven focused tests.
This is not a clean run of unavailable private tests, a live host integration
test, or a fresh rebuild of every external product.

## Continuation: autonomous operations and GM handoff

The follow-on candidate implements:
- [Autonomous procurement](PROCUREMENT.md): confirmed reorder/production
  rules, stock allocation, bounded 3d6 supplier negotiation, lead times,
  affordability, signed purchase confirmation and complete observed receipt
  reconciliation, including cross-plan duplicate documentation.
- [Autonomous biology](AUTONOMOUS_BIOLOGY.md): source-parameterized population
  transitions, finite feed, lineage compatibility, capacities, reserve
  floors, holds/independent releases, renewable and terminal output.
- [Source-bound GM preview](GM_ECONOMY_PREVIEW.md): exact account/stock
  reconciliation, opening contract import without rebilling historical
  receipts, protected supplier commitments, autonomous plans sharing one
  materials execution, independent Beancount checks and same-receipt GM
  research. No live data or canonical posting.

Original consolidated head `0ffa145860b55df367d68e0ce9a63388abef9336`
passed GitHub Actions run [52336982349](https://github.com/CFhacky/baen-economy-engine/actions/runs/52336982349):
four successful jobs, all six actual product adapters USED_IN_RUN, seven
physical and accounting integrity checks PASS. The new workflow strengthens
failure detection and runs three individually deferred upstream product
tests after building their pinned checkouts. A new head requires its own CI.
