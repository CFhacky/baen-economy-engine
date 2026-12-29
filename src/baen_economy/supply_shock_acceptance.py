"""Matched, noncanonical whole-economy counterfactual acceptance report.

Uses the existing scenario fixture and actual whole-economy engine. One
harvest shock's severity is changed; the seed, all opening facts and all
other shocks/transactions remain governed by identical assumptions.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
from copy import deepcopy
from decimal import Context, Decimal, localcontext
import json
from pathlib import Path

from . import whole_economy as core

SEED = "matched-supply-2026-12-28"
SHOCK = "shock:harvest:poor-nw-yield"
DEFAULT_SCENARIO = Path(__file__).resolve().parents[2] / "fixtures/regional-scenarios/baen-north-whole-economy-v1.json"


def _D(value):
    return Decimal(str(value))


def _num_text(value):
    return format(value.normalize(), "f") if value else "0"


def _index(rows, keys, fields):
    values = {}
    for row in rows:
        key = tuple(row[k] for k in keys)
        if key in values:
            raise ValueError(f"duplicate stable ID in comparison: {key}")
        values[key] = {field:row[field] for field in fields}
    return values


def _changes(a,b,*,all_rows=False):
    result=[]
    for stable in sorted(a.keys()|b.keys()):
        left,right=a.get(stable),b.get(stable)
        if not all_rows and left==right:
            continue
        delta={}
        if left is not None and right is not None:
            for field in left.keys()&right.keys():
                try:
                    delta[field]=_num_text(_D(right[field])-_D(left[field]))
                except (ValueError, ArithmeticError):
                    pass
        result.append(dict(stable_id=list(stable),baseline=left,disrupted=right,delta=delta))
    return result


def _flows(result):
    """Aggregate only by route and commodity, avoiding mixed quantity units."""
    agg=defaultdict(lambda: [Decimal(0)]*5)
    for row in result["trade"]:
        if not row.get("route_id") or row["departure_month"] != result["month"]:
            continue
        key=(row["route_id"],row["commodity_id"])
        for i,field in enumerate(("dispatched_quantity","delivered_quantity","route_loss","carrier_fee","toll")):
            agg[key][i]+=_D(row[field])
    names=("dispatched_quantity","delivered_quantity","route_loss","carrier_fee","toll")
    return {k:{field:_num_text(v) for field,v in zip(names,values)} for k,values in agg.items()}


def _journal(result):
    """Compare net posting movement by stable account and transaction kind.

    Per-run sequence numbers cannot be matched across divergent transaction
    paths. Independently reconcile each transaction's debit/credit totals,
    then aggregate account/kind instead of comparing sequence IDs.
    """
    agg=defaultdict(lambda:[Decimal(0),Decimal(0)])
    debit=credit=Decimal(0)
    ids=set()
    for tx in result["ledger"]:
        if tx["transaction_id"] in ids:
            raise ValueError("duplicate ledger transaction ID")
        ids.add(tx["transaction_id"])
        d=c=Decimal(0)
        for p in tx["postings"]:
            db,cr=_D(p["debit"]),_D(p["credit"])
            d+=db; c+=cr
            accum=agg[(p["account"],tx["kind"])]
            accum[0]+=db; accum[1]+=cr
        if d!=c or d!=_D(tx["debits"]) or c!=_D(tx["credits"]):
            raise ValueError("journal row does not independently balance")
        debit+=d;credit+=c
    checks=result["checks"]
    if debit!=credit or debit!=_D(checks["total_debits"]) or credit!=_D(checks["total_credits"]):
        raise ValueError("journal total does not independently balance")
    return ({k:dict(debit=_num_text(d),credit=_num_text(c),net_debit=_num_text(d-c))
             for k,(d,c) in agg.items()},dict(debits=_num_text(debit),credits=_num_text(credit),transactions=len(ids)))


def _bank_positions(state):
    names=("reserves","deposit_liability","equity","interest_receivable","reserve_ratio")
    positions=_index(state["banks"],("bank_id",),names)
    for row in positions.values():
        headroom=_D(row["reserves"])-_D(row["deposit_liability"])*_D(row["reserve_ratio"])
        # This is reserve surplus at the scenario ratio, not a new loan offer.
        row["reserve_surplus"]=_num_text(headroom)
    return positions


def _safe(result):
    checks=result["checks"]
    for field in ("physical_conservation","ledger_balanced","bank_balance_sheets_balance",
                  "inventory_pledges_valid","deposit_liabilities_reconcile","banks_solvent"):
        if checks[field] is not True:
            raise ValueError(f"failed acceptance check: {field}")
    if (result["canonical"] or checks["campaign_advanced"]
            or checks["canonical_ledger_postings"] != 0 or checks["notion_writes"] != 0):
        raise ValueError("counterfactual crossed campaign write boundary")


def compare(path: Path = DEFAULT_SCENARIO, *, months: int=3, credit_exposure: bool=False) -> dict:
    """Generate exact receipts and changes, by stable IDs, across matched runs.

    Optional extra experiment supplies the same synthetic exposed borrower in
    BOTH arms, to test actual collateral denial rather than merely bank
    reserve headroom. It is not a campaign credit application.
    """
    if type(months) is not int or not 1<=months<=12:
        raise ValueError("comparison horizon must be 1–12 months")
    baseline=core.load_scenario(path)
    exposure=None
    if credit_exposure:
        exposure=dict(loan_id="loan:synthetic-blacklake-shock-working-capital",
            month="2",bank_id="entity:ncf-neverwinter",borrower_id="entity:blacklake-aquaculture",
            amount="300",annual_rate="0.12",term_months="6",default_after_missed="1",
            collateral_owner_id="entity:blacklake-aquaculture",collateral_settlement_id="neverwinter",
            collateral_commodity_id="fish",collateral_quantity="30",collateral_haircut="0.25",
            minimum_collateral_ratio="1.25",authority="scenario_assumption",canonical=False)
        baseline["credit_requests"].append(exposure)
    disrupted=deepcopy(baseline)
    target,=[s for s in disrupted["shocks"] if s["id"]==SHOCK]
    if target["effects"]["production_multiplier"]!="0.85":
        raise ValueError("reference fixture severity changed; review acceptance oracle")
    target["effects"]["production_multiplier"]="0.10"
    # Prove the entire input matches after restoring just the one changed field.
    restored=deepcopy(disrupted)
    next(s for s in restored["shocks"] if s["id"]==SHOCK)["effects"]["production_multiplier"]="0.85"
    if restored!=baseline:
        raise ValueError("counterfactual inputs differ beyond one stated shock")
    states=[core.initial_state(s) for s in (baseline,disrupted)]
    opening=[{k:v for k,v in state.items() if k not in ("scenario_hash","state_hash")} for state in states]
    if opening[0]!=opening[1]:
        raise ValueError("counterfactual opening states differ")
    report=dict(schema="baen.whole-economy-counterfactual/1",canonical=False,
                campaign_time_advanced=False,notion_writes=0,canonical_ledger_postings=0,
                shock_id=SHOCK,baseline_production_multiplier="0.85",disrupted_production_multiplier="0.10",
                matched_opening_state=True,seed=SEED,scenario_id=baseline["scenario_id"],
                shared_synthetic_credit_request=exposure,months=[])
    with localcontext(Context(prec=60)):
        for month in range(1,months+1):
            envelopes=[core.run_month(s,state,SEED) for s,state in zip((baseline,disrupted),states)]
            a,b=(x["result"] for x in envelopes)
            states=[x["next_state"] for x in envelopes]
            x,y=states
            for result in (a,b): _safe(result)
            if a["seed_fingerprint"]!=b["seed_fingerprint"]:
                raise ValueError("counterfactual seed differs")
            if [(r["shock_id"],r["draw"]) for r in a["shocks"]] != [(r["shock_id"],r["draw"]) for r in b["shocks"]]:
                raise ValueError("counterfactual shock random draws differ")
            rows=dict(month=month,baseline_close=a["next_state_hash"],disrupted_close=b["next_state_hash"],
                      same_seed_and_shock_draws=True,both_physical_conservation_pass=True,
                      both_ledger_balance_pass=True,both_bank_balance_pass=True,
                      credit_actions_unchanged=a["banking"]==b["banking"])
            for key,left,right,stable,fields in [
                ("production",a["production"],b["production"],("recipe_id",),("batches","payroll","outputs")),
                ("household_and_business_demand",a["market"],b["market"],("demand_id",),
                    ("buyer_id","commodity_id","requested_primary_equivalent","consumed_primary_equivalent","shortage_primary_equivalent","future_delivery")),
                ("wages",a["labor"],b["labor"],("settlement_id","class_id","occupation"),
                    ("worker_days","wage_after","employed_workers")),
                ("stock",x["inventories"],y["inventories"],("settlement_id","owner_id","commodity_id"),("quantity","pledged_quantity")),
                ("prices",x["prices"],y["prices"],("settlement_id","commodity_id"),("price",)),
                ("accounts",x["accounts"],y["accounts"],("entity_id",),("cash","deposit")),
                ("loans",x["loans"],y["loans"],("loan_id",),("principal","status","accrued_interest","missed_payments")),
            ]:
                rows[key]=_changes(_index(left,stable,fields),_index(right,stable,fields),all_rows=key=="loans")
            rows["supply_chain"]=_changes(
                _index([r for r in a["production"] if r["recipe_id"] in {"recipe:nw-grain","recipe:blacklake-fish"}],
                       ("recipe_id",),("batches","payroll","inputs","outputs")),
                _index([r for r in b["production"] if r["recipe_id"] in {"recipe:nw-grain","recipe:blacklake-fish"}],
                       ("recipe_id",),("batches","payroll","inputs","outputs")),
                all_rows=True)
            rows["credit_actions"]={"baseline":a["banking"],"disrupted":b["banking"]}
            rows["credit_decisions"]={
                "baseline":[d for d in a["available_decisions"] if d["decision_id"].startswith("credit:")],
                "disrupted":[d for d in b["available_decisions"] if d["decision_id"].startswith("credit:")]}
            rows["freight"]=_changes(_flows(a),_flows(b))
            rows["bank_reserves_and_credit_headroom"]=_changes(_bank_positions(x),_bank_positions(y),all_rows=True)
            aj,at=_journal(a);bj,bt=_journal(b)
            rows["journal_by_account_kind"]=_changes(aj,bj)
            rows["journal_totals"]=dict(baseline=at,disrupted=bt)
            report["months"].append(rows)
    return report


def main():
    p=argparse.ArgumentParser(description="Matched whole-economy preview supply shock")
    p.add_argument("--scenario",type=Path,default=DEFAULT_SCENARIO)
    p.add_argument("--months",type=int,default=3)
    p.add_argument("--credit-exposure",action="store_true",help="add identical synthetic collateral-backed loan request to both arms")
    p.add_argument("--output",type=Path)
    args=p.parse_args()
    rendered=json.dumps(compare(args.scenario,months=args.months,credit_exposure=args.credit_exposure),indent=2,sort_keys=True)+"\n"
    if args.output:
        with args.output.open("x",encoding="utf-8") as f: f.write(rendered)
    else: print(rendered,end="")


if __name__=="__main__":
    main()
