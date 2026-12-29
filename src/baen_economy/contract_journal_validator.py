"""Validate an industrial preview's contract journal using external Beancount.

Invokes the independently installed GPLv2-only checker as a subprocess. The
journal uses an explicit audit date and currency, not the campaign clock or
ledger. No account is posted, no canonical data is written or carried forward.
"""
from datetime import date
from decimal import Decimal, Context, localcontext
from importlib.metadata import version, PackageNotFoundError
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory

from .materials import CENT, ZERO, MaterialsError, label, need
from .source_values import exact_decimal
from .operator_codec import canonical_hash, json_safe

BEANCOUNT_VERSION="3.2.3"
# Sign patterns from the contract book; no arbitrary accounts or implicit posting.
CHART={
    "receive_payment":{"Assets:EscrowCash":1,"Liabilities:CustomerAdvances":-1},
    "accepted_delivery":{"Assets:Receivable":1,"Income:AcceptedSales":-1},
    "clear_accepted_receivable":{"Assets:OperatingCash":1,"Assets:EscrowCash":-1,
                                 "Liabilities:CustomerAdvances":1,"Assets:Receivable":-1},
    "refund_advance":{"Liabilities:CustomerAdvances":1,"Assets:EscrowCash":-1},
}


def _checker(journal_text):
    try:
        v=version("beancount")
    except PackageNotFoundError as exc:
        raise MaterialsError("external validator requires optional Beancount 3.2.3 installation") from exc
    need(v==BEANCOUNT_VERSION,f"unverified Beancount version: {v}; expected {BEANCOUNT_VERSION}")
    # One ephemeral ledger with fixed accounts and no include/options injection;
    # --no-cache avoids leaving validation state outside the temporary directory.
    with TemporaryDirectory(prefix="baen-contract-audit-") as directory:
        file=Path(directory)/"audit.bean"
        file.write_text(journal_text, encoding="utf-8")
        try:
            proc=subprocess.run([sys.executable,"-m","beancount.scripts.check","--no-cache",str(file)],
                cwd=directory,capture_output=True,text=True,encoding="utf-8",timeout=60,check=False)
        except (OSError,subprocess.TimeoutExpired) as exc:
            raise MaterialsError("external Beancount checker could not execute") from exc
        # Never echo the temporary ledger's potentially private source detail.
        need(proc.returncode==0,"external Beancount checker rejected journal; no ledger posted")
    return v


def validate_audit_identity(audit_date, currency):
    try:
        day=date.fromisoformat(audit_date)
    except (TypeError,ValueError) as exc:
        raise MaterialsError("explicit ISO audit date required") from exc
    need(audit_date==day.isoformat(),"audit date requires YYYY-MM-DD")
    need(isinstance(currency,str) and re.fullmatch(r"[A-Z][A-Z0-9]{1,11}",currency),"invalid explicit audit currency")
    return day


def validate_contract_journal(period: dict, *, audit_date: str, currency: str) -> dict:
    """Independently check contract journal double-entry syntax and arithmetic.

    Accepts a single unmodified result period, not full financial balances. The
    audit date is caller-selected bookkeeping syntax only; the original period
    index and original journal hash are returned. Exact amounts never undergo
    float conversion, sign coercion, or omitted-posting inference. This is not
    proof of commercial/GM authorization, completeness or account opening values.
    """
    day=validate_audit_identity(audit_date,currency)
    need(type(period.get("period")) is int and isinstance(period.get("state"),dict),"invalid materials result period")
    journal=period["state"].get("contract_journal")
    need(type(journal) is list and len(journal)<=10000,"explicit period contract_journal list required")
    sellers=sorted({label(row["seller"]) for row in journal})
    aliases={s:f"Seller{i+1:05d}" for i,s in enumerate(sellers)}
    def external_account(s, account):
        root,name=account.split(":",1)
        return f"{root}:{aliases[s]}:{name}"
    lines=['option "title" "Baen ephemeral contract validation"']
    seen=set();accounts=set(); totals={}; entries=[]; exact_balanced=True
    with localcontext(Context(prec=64)):
        for i,row in enumerate(journal):
            seller=label(row["seller"]);event=label(row["event_id"]);contract=label(row["contract_id"]);kind=label(row["kind"])
            key=(seller,event,contract,kind);need(key not in seen,"duplicate contract journal row");seen.add(key)
            need(kind in CHART,"undeclared contract accounting event")
            postings=row["postings"];need(type(postings) is list and len(postings)==len(CHART[kind]),"wrong posting count for chart event")
            row_accounts=set(); signed=[]
            # Synthetic transaction narrations omit private identifiers; receipts
            # retain the exact original journal hash and independent row count.
            entry=[f'{audit_date} * "Contract audit row {i+1}"']
            for p in postings:
                account=label(p["account"])
                need(account not in row_accounts and account in CHART[kind],"duplicate or unapproved posting account")
                row_accounts.add(account)
                a=exact_decimal(p["amount"],label="contract posting amount")
                need(a!=ZERO and abs(a)<=Decimal("1e18") and a==a.quantize(CENT),"posting must be nonzero exact cents")
                need((1 if a>ZERO else -1)==CHART[kind][account],"posting sign violates contract chart")
                signed.append(a)
                ext=external_account(seller,account);accounts.add(ext); totals[ext]=totals.get(ext,ZERO)+a
                entry.append(f"  {ext}  {a:.2f} {currency}")
            need(row_accounts==set(CHART[kind]),"incomplete event account chart")
            exact_balanced &= sum(signed,ZERO)==ZERO
            entries.extend(entry+[""])
        for account in sorted(accounts): lines.append(f"{audit_date} open {account} {currency}")
        text="\n".join(lines+[""]+entries)+"\n"
        v=_checker(text)
        # Beancount checks accounting balance; exact Decimal independently
        # rejects any tolerated roundoff. The known contract event moves equal
        # amounts across all listed accounts, not only net-zero totals.
        need(exact_balanced,"contract journal rejected by exact Decimal balance audit")
        for row in journal:
            values=[abs(exact_decimal(p["amount"])) for p in row["postings"]]
            need(all(x==values[0] for x in values),"contract transfer magnitudes do not match chart event")
        out=json_safe({"schema":"tnp.economy.contract-journal-audit/1","period":period["period"],
                       "audit_date":audit_date,"currency":currency,"checker":{"implementation":"Beancount CLI bean-check","version":v,"passed":True},
                       "exact_balance":True,"chart_validated":True,"transaction_count":len(journal),
                       "posting_count":sum(len(row["postings"]) for row in journal),
                       "account_balance_changes":totals,"seller_aliases":aliases,"journal_hash":canonical_hash(journal),
                       "posted":False,"postable":False,"canonical":False,"campaign_time_advanced":False})
        out["result_hash"]=canonical_hash(out);return out
