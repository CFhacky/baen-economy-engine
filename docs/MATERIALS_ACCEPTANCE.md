# Industrial materials acceptance contract

Purpose: establish whether a repeatable production and accounting run matches
an independent ledger, prevents stock/cash inflation, handles interruptions,
and can be repeated without rerolling history. All test data in the repository
are invented, not campaign data. These are tests of a calculation and
validation workflow, not authorization to advance a campaign.

## Execute

From the repository root (Python 3.11+; no third-party runtime dependencies):

```sh
PYTHONPATH=src python -m unittest discover -s tests -p 'test_materials*.py' -v
PYTHONPATH=src python -m unittest discover -s tests -p 'test_stockflow.py' -v
PYTHONPATH=src python -m baen_economy.materials fixtures/materials/synthetic-two-month.json
```

The acceptance tests are in `tests/test_materials_acceptance.py`. Test A01 has
an independent exact-cent ledger and a closed set of quantities, rather than
using the engine's result as its expected value. A12 independently recomputes
each yield from the reported faces and census, then reconciles the year's
stock. A19 enumerates the complete 3d6 sample space at skills 12, 15 and 16.

## Cases and oracle

| ID | Input/behavior tested | Acceptance condition |
| --- | --- | --- |
| A01 | Three months: purchase feedstock, harvest, manufacture with scrap, sale, finite recovery, research spend and audit failure | Exact closing cash, restricted, research, commitment, audit hold, named allocation and every physical lot; no double-counting or posting; result/period hash evidence |
| A02 | Confirmed farm-to-factory shipment | Debit source and create destination lot with same legal owner and classification; no earned revenue |
| A03 | Reclassify two units from ten where eight reserved | Eight remain reserved; cannot reclassify three |
| A04 | Same finite part recovered twice under different units | Reject duplicate recovery record and family |
| A05 | Unconfirmed authority disguised as permissible layer | Reject source |
| A06 | Controlled C2 internal issue | Reject without authorization; accept documented issue |
| A07 | Append a future month to same seed and scope | Earlier roll receipts remain identical |
| A08 | Ward closes a cohort during otherwise active commerce | Scheduled collection held with no yield/roll/cost; independent service remains earned; explicit prohibited collection rejected |
| A09 | Observed quarantine mortality | Census records actual losses, without authorizing renewed harvesting |
| A10 | Two recipes exceed same-site labor; then two separate facilities | Reject shared overbooking; allow separately evidenced capacity |
| A11 | Partial or unaccepted sale, affiliate, wrong unit, oversell, unfunded material purchase | Refuse every invalid operation |
| A12 | Twelve-month seeded harvest run (144 collection checks) | Dice, independent quantity calculation, ending stock and repeatable results reconcile |
| A13 | Fractions of gold, named share inside reserve sweep | Exact cents, floor rounding, no additional named transfer |
| A14 | Run actual CLI twice into same file | Usable JSON, no posting, refuse overwriting original result |
| A15 | Sealed lot transported with custody restrictions | Authorization required, reserves and ownership preserved, wrong unit/overship refused |
| A16 | Ward release in month two | Independent assay required; month-one harvest remains held |
| A17 | Two different part families from one finite recovery | Valid separate lots; protected part cannot be sold |
| A18 | Canonical mode, unimplemented order, unknown evidence, malformed perimeter | Fail closed rather than invent capability |
| A19 | Enumerate all 216 3d6 combinations at each of three effective skills | Exact critical and success counts; natural 17 fails even at high skill |

## Defects detected against the original materials proposal

Run A01 through A14 against the original proposal: 6 passed, 5 failed,
3 errored (8 blocking defects). Corrections: add explicit same-owner site
transport; preserve reserved ordinary stock on reclassification; deduplicate
finite recovery by record/family independently of unit; reject unconfirmed
authority; require C2 internal approval; stabilize roll coordinates when
appending months; skip held scheduled harvests; permit observed census updates
during a hold. The additional tests A15 through A19 check their boundaries
and inherited dice mechanics.

## Independent live-data acceptance (private; not bundled)

Before using the module for any actual play:
1. Load a dated, authorized census and one actual opening inventory/balance.
2. Reconcile accepted supplier quantities, actual consumption and closing
   lots against archived records; keep unknown units/properties unknown.
3. Sum every contract's deposit plus settlement minus refund and every paid
   cost independently. Compare to actual monthly cleared gross, paid costs,
   holds, sweep, named attribution, research commitments and closing balances.
4. Replay observed renewable harvest and finite recoveries without any new
   dice. Compare physical closing stocks using recorded precision.
5. Keep private source and receipt records outside the public repository;
   discrepancies block the affected source adapter, not the acceptance test.

## Still-blocking gates for unattended economy operation

These are not asserted as passing capabilities by this test suite:

| Future gate | What a passing end-to-end test must demonstrate |
| --- | --- |
| Live material registry | Each family maps to dated authorized sources, ownership, units, grades, release and recipe; missing species or census causes explicit unknown, no invented yield |
| Biological model | Species-specific age, sex, feed, environment, breeding and recovery cadence conservation from actual cohorts; mature/immature subjects never counted twice; ward/history restrictions apply |
| Commercial operations | Supplier negotiation and actual finite stock/delivery/QC, price and demand rules with correct skill rolls; reconcilable deposits, partial receipts, refunds, arrears and partner entitlements |
| Autonomous manufacturing | Real recipe qualification and labour calendars; choose feasible batch counts within inventory and delivery/order constraints, instead of receiving a caller-declared batch |
| Fiscal integration | Actual legal-entity accounts, book-versus-cash treatment, named programme attributable net, committed research expenditures and restricted reserve releases, separate accounting approval |
| Durable continuation | Authorized opening snapshot plus durable transaction/recovery IDs; reject duplicate receipts across separate runs, preserve prior rolls and opening hash, resume from a trusted close |
| Research and GM delivery | Fund and mechanically resolve research gates under the accepted research rules; output decision brief and source-bound receipts; only approved GM writes; verify private permissions |

Until these gates are implemented and tested, the materials module is
preview/replay only. Passing these 19 acceptance cases means the supported
calculation paths pass, not that the entire economy can run unattended.
