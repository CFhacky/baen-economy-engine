# Optional independent contract journal validation

Install Beancount separately with `pip install beancount==3.2.3`; source
[beancount/beancount release 3.2.3](https://github.com/beancount/beancount/tree/eeda2aa2a3204ffb980dab11220b2abde5e80b38), GPLv2-only. The Baen adapter uses the upstream checker exclusively as a separate
process through `python -m beancount.scripts.check --no-cache`, which is the
`bean-check` command implementation. Do not copy GPL code into Baen.

```python
from baen_economy.contract_journal_validator import validate_contract_journal
report = validate_contract_journal(preview_result["periods"][0], audit_date="2026-01-01", currency="GP")
```

Supply an explicit Gregorian *audit-only* date and currency (no conversion;
amounts stay in the journal's already-authorized unit). The date is not a
campaign calendar advance. The input is one materials preview period with an
explicit `state.contract_journal`. Account chart is fixed to contract events:
`Assets:EscrowCash`, `Assets:OperatingCash`, `Assets:Receivable`,
`Liabilities:CustomerAdvances`, `Income:AcceptedSales`. Separate synthetic
seller aliases isolate legal entities in the checker. Original journal
identities are hash-bound but omitted from temporary transaction narration.
The checker receives explicit exact-cent postings and refuses imbalances; a
separate Decimal balance, event signs and magnitude check also reject tolerated
numerical residuals. Missing or mismatched versions fail closed; no fake checker.
The temporary file is removed, cache disabled and no actual posting occurs.
This verifies journal syntax and arithmetic, not source completeness, a
canonical account balance or valid GM decisions. Period journals are deltas.

Run the tests with the independent Beancount package installed:
`PYTHONPATH=src python -m unittest discover -s tests -p 'test_contract_journal_validator.py' -v`.
