# Whole-economy matched supply shock acceptance

The existing north-regional **noncanonical scenario fixture** was run for three
months with its existing deterministic seed coordinates. The comparison helper
checks that all inputs match after restoring exactly one changed field, that the
opening states match apart from scenario/close hashes, and that every shock
draw and seed fingerprint remains equal across the paired runs.

```sh
PYTHONPATH=src python -m baen_economy.supply_shock_acceptance --output matched-shock.json
PYTHONPATH=src python -m baen_economy.supply_shock_acceptance --credit-exposure --output matched-shock-credit.json
PYTHONPATH=src python -m unittest discover -s tests -p test_supply_shock_acceptance.py -v
```

## Existing fixture comparison

Existing M1 harvest shock `shock:harvest:poor-nw-yield` at Neverwinter: baseline
production multiplier **0.85**, disruption **0.10**. All other assumptions and
shock effects remain unchanged. Baseline is the existing fixture with a mild
harvest shock, not a world without weather or other pressures. Figures below
are outcomes in the test model, not observed or ratified campaign data.
Quantities/price displays are rounded here; JSON receipts retain exact strings.

| Stable domain ID / metric | Month | Baseline | Disrupted |
|---|---:|---:|---:|
| `recipe:nw-grain`: grain produced (tons) | 1 | 200 | 24 |
| Same recipe: payroll gp | 1 | 9.00 | 1.08 |
| `neverwinter / commoners / farm`: worker-days | 1 | 30 | 3.6 |
| Same labour pool: closing daily wage gp | 1 | 0.288225 | 0.288027 |
| `neverwinter / entity:blacklake-aquaculture / fish`: closing tons | 1 | 85.636 | 14.313 |
| `neverwinter / grain`: closing price gp/ton | 1 | 9.344 | 11.704 |
| `demand:2:neverwinter:commoners:grain`: shortage equivalent tons | 2 | 0 | 45.440 |
| `route:wd-to-nw-road / grain`: dispatched tons | 2 | 20.206 | 135.093 |
| Same route/commodity: carrier fee gp | 2 | 4.04 | 27.02 |
| `entity:ncf-neverwinter`: reserves gp | 2 | 146,647.56 | 144,456.70 |
| Same bank: surplus above scenario reserve ratio gp | 2 | 110,354.848 | 108,602.16 |

The farm production loss reduces wages and forces allocation/substitution of
existing stock; Blacklake's grain-dependent recipe still operates using opening
stock but its available fish inventory falls sharply. Grain then rises in price
and household shortages emerge the following month, pulling more freight.
Existing scheduled loans' principal, payment status and actions **do not differ**
in this fixture; the deposit and reserve positions do. A calculated reserve
surplus is not a lender's actual approved credit line.

## Supplemental matched collateral exposure

A separate test adds an **identical invented** M2 credit request to both
scenario arms: `loan:synthetic-blacklake-shock-working-capital`, 300 gp against
30 tons of Blacklake fish, 25% haircut, 1.25× coverage requirement. This is not a
new campaign loan. Its sole between-arm difference remains the M1 harvest
multiplier. At M2, baseline has enough fish collateral and the haircut value is
436.234 gp, so the 300 gp loan originates. The mild-harvest run is distinguished
from the severe-harvest arm, where the stock is insufficient, the same request
is explicitly denied for inadequate collateral, no loan principal exists and
no loan-origination debit to `Assets:entity:ncf-neverwinter:Loans:loan:synthetic-blacklake-shock-working-capital`
occurs. This demonstrates the collateral-linked credit boundary, beyond
reserve headroom alone.

## Independent ledger and physical checks

For the existing fixture, the sum of each posting's debit and credit is
independently reconciled, both by transaction and in aggregate:

| Month | Baseline total debit = credit (gp) | Disrupted total debit = credit (gp) |
|---:|---:|---:|
| 1 | 93,771.44 | 93,239.46 |
| 2 | 73,394.34 | 71,150.07 |
| 3 | 69,619.63 | 74,971.32 |

The report aggregates ledger differences by stable account/transaction kind,
not sequence numbers that can change when the number of transactions differs.
All six month-results in each experiment reconcile physical conservation,
ledger balance and bank balance sheets. Repeating the same experiment reproduces
identical report receipts. These are existing whole-economy scenario mechanisms,
not proof of complete materials-to-regional-engine integration or live canonical
production, finance, campaign advancement or Notion write authority.
