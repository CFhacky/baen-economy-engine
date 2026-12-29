"""Optional upstream SciPy/HiGHS integer production planning (preview only).

This module solves the caller's *confirmed net unfilled orders*, not a market
forecast. It neither infers demand nor allocates protected stock. The materials
engine independently executes the selected process events in memory and checks
exact Decimal inventory, labour, capacity and cash conservation. No posting.
"""
from __future__ import annotations

from copy import deepcopy
from decimal import Decimal, Context, localcontext
from fractions import Fraction
from functools import reduce
from math import gcd, isfinite, lcm

from .materials import (SCHEMA, Cash, Lot, MaterialsError, ZERO, evidence,
                        integer, label, money, need, num, run_materials)
from .operator_codec import canonical_hash, json_safe
from .source_values import ACTUAL_AUTHORITIES, AuthorityClass, EvidenceLayer

SCIPY_VERSION = "1.17.0"
# Keep integerized input values small enough for unambiguous float conversion
# and HiGHS numerical limits. Large/ultrafine inputs must be reformulated openly.
MAX_COEFFICIENT = 10**9
MAX_VARIABLES = 200
MAX_ORDERS = 1000
# SciPy 1.17.0's bundled HiGHS presolve has returned suboptimal integer
# plans and crashed on valid small models. Do not enable it until a new
# pinned solver is independently qualified. A timed-out solve fails closed.
SOLVER_TIME_LIMIT_SECONDS = 60
SOLVER_OPTIONS = {"mip_rel_gap": 0.0, "presolve": False,
                  "time_limit": SOLVER_TIME_LIMIT_SECONDS}
SOLVER_REPORTED_OPTIMAL = "solver_reported_optimal"


def _solver():
    try:
        import scipy
        from scipy.optimize import Bounds, LinearConstraint
        import numpy as np
    except ImportError as exc:
        raise MaterialsError("production planner requires optional dependency: pip install 'baen-economy-engine[optimizer]'") from exc
    need(scipy.__version__ == SCIPY_VERSION, f"unverified SciPy version: {scipy.__version__}; expected {SCIPY_VERSION}")
    from .solver_runtime import isolated_milp
    return scipy, isolated_milp, Bounds, LinearConstraint, np


def _integer_row(values: list[Decimal]) -> list[int]:
    """Exact common scaling then GCD reduction; no rounded coefficients."""
    exponent = min((v.as_tuple().exponent for v in values if v), default=0)
    factor = Decimal(10) ** max(0, -exponent)
    ints = [int(v * factor) for v in values]
    need(all(Decimal(i) == v * factor for i,v in zip(ints,values)), "nonintegral optimizer coefficient")
    divisor = reduce(gcd, (abs(i) for i in ints), 0) or 1
    ints = [i // divisor for i in ints]
    need(all(abs(i) <= MAX_COEFFICIENT for i in ints),
         "optimizer exact coefficient range too large; use a justified coarser unit")
    return ints


def _upper_row(coefficients, rhs, upper):
    """Encode an exact <= row with a safe RHS bound; omit trivial zero rows.

    Variables are nonnegative and bounded. A capacity above the largest
    possible activity is equivalent to that largest activity. Clip before
    common decimal scaling so a huge unused balance cannot blow up the row.
    Negative coefficients (inflow/minimum order links) contribute zero to the
    activity maximum. Never clip an objective equality or a variable bound.
    """
    if not any(coefficients):
        need(rhs >= ZERO, "optimizer infeasible all-zero constraint")
        return None
    maximum = sum((max(ZERO,c)*limit for c,limit in zip(coefficients,upper)),ZERO)
    return _integer_row([*coefficients,min(rhs,maximum)])


def _product(raw):
    # The contract applies to this exact quality, ownership, and delivery site.
    return tuple(label(raw[k]) for k in ("owner","site","family","unit","grade","release"))


def _quantity_scale(values):
    values = [v for v in values if v]
    if not values:
        return Decimal(1)
    place = Decimal(10) ** min(v.as_tuple().exponent for v in values)
    ints = [int(v / place) for v in values]
    need(all(Decimal(i)*place == v for i,v in zip(ints,values)),
         "production quantity lattice could not be represented exactly")
    return Decimal(reduce(gcd, (abs(i) for i in ints))) * place


def _utility_vector(utility):
    """An exact rational utility row; batch priority can be prorated."""
    fractions = [Fraction(v) for v in utility]
    denom = 1
    for value in fractions:
        denom = lcm(denom, value.denominator)
        need(denom.bit_length() <= 8192, "optimizer utility lattice exceeds supported range")
    ints = [v.numerator * (denom // v.denominator) for v in fractions]
    divisor = reduce(gcd, (abs(v) for v in ints), 0) or 1
    row = [v // divisor for v in ints]
    need(all(abs(v) <= MAX_COEFFICIENT for v in row),
         "optimizer exact utility coefficient range too large; use a justified coarser weight")
    return row


def _utility_report(value):
    """Preserve the old decimal field and expose an exact rational receipt."""
    value = Fraction(value)
    decimal = Decimal(value.numerator) / Decimal(value.denominator)
    return decimal, dict(numerator=str(value.numerator), denominator=str(value.denominator))


def _batch_columns(model, *, paired_nets=None, lattice_extras=None):
    """Generate integral batches plus, when needed, separately credited output.

    Gross output remains in inventory. Only credited output counts against
    confirmed demand or utility; surplus is a bounded, uncredited quantity.
    """
    paired_nets = paired_nets or {}
    lattice_extras = lattice_extras or {}
    caps = dict(model["capacities"])
    columns = []
    scales, surplus_caps = {}, {}
    outputs = {}
    for t,u in zip(model["templates"],model["measures"]):
        oid=t["demand_id"]
        outputs.setdefault(oid,[]).append(u[("order",oid)])
    for oid,(_,q) in model["orders"].items():
        requested = model["requested_surplus"].get(oid)
        quantities = [q,*outputs.get(oid,()),*lattice_extras.get(oid,())]
        if requested is not None:
            quantities.append(requested)
        scale = _quantity_scale(quantities)
        net = paired_nets.get(oid,q)
        limit = requested if requested is not None else max(ZERO,max(outputs.get(oid,[ZERO]))-scale)
        if not net:
            limit = ZERO
        scales[oid] = scale
        surplus_caps[oid] = limit
        if limit:
            caps[("surplus",oid)] = limit
    for t,raw,weight,cost,bound in zip(model["templates"],model["measures"],model["objectives"],
                                        model["per_cost"],model["upper"]):
        oid=t["demand_id"]; eid=t["event"]["id"]
        q=model["orders"][oid][1]; net=paired_nets.get(oid,q)
        use=dict(raw); out=use[("order",oid)]
        scale=scales[oid]; limit=surplus_caps[oid]
        upper=min(bound,int((net+limit)//out)) if net else 0
        if oid in paired_nets:
            caps[("fulfillment",oid)]=net
        if not limit:
            if oid in paired_nets:
                use[("fulfillment",oid)] = out
            columns.append(dict(key=("batch",eid),use=use,utility=weight,cost=cost,upper=upper,
                                batches=1))
        else:
            # A credit variable is limited by completed output of its own
            # candidate. Credit cannot be manufactured from another recipe.
            del use[("order",oid)]
            use[("surplus",oid)] = out
            link=("production_credit",eid)
            caps[link]=ZERO
            use[link]=-out
            columns.append(dict(key=("batch",eid),use=use,utility=ZERO,cost=cost,upper=upper,batches=1))
            credit={("order",oid):scale,("surplus",oid):-scale,link:scale}
            if oid in paired_nets:
                credit[("fulfillment",oid)] = scale
            credit_bound=int(min(net,Decimal(upper)*out)//scale)
            need(credit_bound<=MAX_COEFFICIENT, "production fulfillment bound outside supported range")
            columns.append(dict(key=("production_credit",eid),use=credit,
                                utility=Fraction(weight)*Fraction(scale)/Fraction(out),
                                cost=ZERO,upper=credit_bound,batches=0))
    return columns,caps,surplus_caps


def _fulfillment(model, columns, counts, surplus_caps):
    batches={c["key"][1]:n for c,n in zip(columns,counts) if c["key"][0]=="batch"}
    gross, credited = {}, {}
    for t,u in zip(model["templates"],model["measures"]):
        oid=t["demand_id"]; eid=t["event"]["id"]
        gross[oid] = gross.get(oid,ZERO) + u[("order",oid)] * batches[eid]
    for col,n in zip(columns,counts):
        if col["key"][0] not in {"batch","production_credit"}:
            continue
        for k,v in col["use"].items():
            if k[0]=="order":
                credited[k[1]]=credited.get(k[1],ZERO) + Decimal(n)*v
    rows=[]
    for oid,(product,q) in sorted(model["orders"].items()):
        made=gross.get(oid,ZERO); filled=credited.get(oid,ZERO)
        surplus=made-filled
        need(ZERO<=filled<=q and ZERO<=surplus<=surplus_caps[oid],
             "production output and confirmed fulfillment do not reconcile")
        rows.append(dict(order_id=oid,product=list(product),requested=q,
                         produced=made,credited=filled,surplus=surplus,
                         surplus_cap=surplus_caps[oid],unfilled=q-filled))
    return rows


def _plan(request: dict, candidates: list[dict], demand: list[dict], *, _model_only=False) -> dict:
    need(isinstance(request,dict) and request.get("schema")==SCHEMA and request.get("mode")=="preview",
         "production planning requires a materials preview request")
    opening = integer(request["opening_period"],"opening period")
    periods = request["periods"]
    need(isinstance(periods,list) and len(periods)==1 and periods[0]["period"]==opening+1
         and not periods[0]["events"] and not request.get("recurring"),
         "planner requires exactly one empty future period, no scheduled events; use a separately reconciled opening snapshot")
    period = opening+1
    # Validate full empty request, opening state and financial policy before optimization.
    run_materials(request)
    lots = {row["id"]: Lot.parse(row,opening,"preview") for row in request["opening_lots"]}
    owners = set(request["eligible_owners"])
    cash = Cash.parse(request["cash"])
    hold = money(periods[0]["close"]["hold"],"required operating hold")
    protected = money(periods[0]["close"].get("protected_operating","0"),"protected operating cash")
    need(cash.free >= hold+protected,"operating hold or protection exceeds available cash")
    need(type(demand) is list and (_model_only or bool(demand)) and len(demand)<=MAX_ORDERS,
         "invalid confirmed demand list")
    orders = {}
    requested_surplus = {}
    for order in demand:
        oid = label(order["id"]); need(oid not in orders,"duplicate confirmed order")
        label(order["buyer"]); need(order["buyer"] not in owners and order["owner"] in owners,
                                     "demand must be genuine external, eligible-owner order")
        need(order.get("confirmed") is True,"only confirmed demand eligible")
        src = evidence(order["source"],opening,"preview")
        need(AuthorityClass(src["authority"]) in ACTUAL_AUTHORITIES and
             EvidenceLayer(src["layer"])==EvidenceLayer.CURRENT_ACTUAL and src["period"]==opening,
             "demand requires current confirmed order evidence, not projection")
        p = _product(order)
        need(order["grade"] in {"G1","G2","G3","G4"} and order["release"] in {"C0","C1","C2"},
             "demand product unreleased or unqualified")
        if order["release"]=="C2": label(order["buyer_authorization"])
        # Explicit contract-confirmed outstanding demand NET of extant finished
        # stock committed to this order, not gross request or speculative sales.
        q = num(order["net_unfilled"],"confirmed net unfilled quantity")
        orders[oid]=(p,q)
        if "surplus_cap" in order:
            requested_surplus[oid] = num(order["surplus_cap"],"authorized unallocated finished stock surplus")
    need(type(candidates) is list and (_model_only or bool(candidates)) and len(candidates)<=MAX_VARIABLES,
         "invalid qualified process candidate list")
    templates = sorted(deepcopy(candidates), key=lambda c:label(c["event"]["id"]))
    seen_events=set(); seen_output=set(lots)
    capacities: dict[tuple,Decimal] = {}
    measures: list[dict[tuple,Decimal]]=[]
    objectives=[]; per_cost=[]; upper=[]
    # Constraints have a resource identity, and coefficients share its declared units.
    def cap(key,value):
        need(capacities.get(key,value)==value,"inconsistent shared capacity")
        capacities[key]=value
    cap(("cash",),cash.free-hold-protected)
    for order_id,(_,q) in orders.items(): cap(("order",order_id),q)
    for t in templates:
        e=t["event"]; demand_id=label(t["demand_id"])
        need(e.get("op")=="process" and "batches" not in e and "cost" not in e,
             "candidate must be a qualified process template with no prechosen batches/cost")
        key=label(e["id"]); need(key not in seen_events,"duplicate process identity"); seen_events.add(key)
        site=label(e["site"]);recipe=label(e["recipe"]);label(e["qualification"]);evidence(e["source"],period,"preview")
        recipe_cap=num(e["batch_cap"],"recipe capacity"); labor_cap=num(e["labor_available"],"site labour capacity")
        labour=num(e["labor_per_batch"],"labour per batch"); cost=money(t["cost_per_batch"],"per-batch cost")
        if cost: need(e.get("payer") in owners,"process expense outside perimeter")
        weight=num(t["priority_per_batch"],"objective weight",positive=True); objectives.append(weight); per_cost.append(cost)
        cap(("recipe",site,recipe),recipe_cap);cap(("labour",site),labor_cap)
        use={("recipe",site,recipe):Decimal(1),("labour",site):labour,("cash",):cost}
        need(isinstance(e["inputs"],list) and e["inputs"] and isinstance(e["outputs"],list) and e["outputs"],
             "recipe requires inputs and outputs")
        input_owner=None
        for inp in e["inputs"]:
            lid=label(inp["id"]); l=lots[lid]
            need(not l.living and l.release in {"C0","C1","C2"} and inp["unit"]==l.unit and l.site==site,
                 "automated planning disallows living or protected/ineligible inventory")
            if l.release=="C2": label(e["authorization"])
            need(input_owner is None or input_owner==l.owner,"process mixes legal owners")
            input_owner=l.owner; need(input_owner in owners,"process owner outside consolidation perimeter")
            cap(("lot",lid),l.available)
            use[("lot",lid)]=use.get(("lot",lid),ZERO)+num(inp["per_batch"],"input coefficient",positive=True)
        need(demand_id in orders,"candidate lacks confirmed demand")
        p,q=orders[demand_id]; primary=0
        for out in e["outputs"]:
            raw=out["lot"]; output_id=label(raw["id"])
            need(output_id not in seen_output,"duplicate candidate output lot id"); seen_output.add(output_id)
            per=num(out["per_batch"],"output coefficient",positive=True)
            need(raw["site"]==site and raw["owner"]==input_owner and not raw["living"],"invalid output owner/site/living flag")
            need(raw["flow"] in {"FG","PR","BY","W"},"invalid processed output")
            # Existing exact engine remains responsible for all assay/release gates;
            # prevalidate each output's shape regardless of solution allocation.
            Lot.parse(dict(raw,quantity="0",reserved="0"),period,"preview")
            if raw["flow"] in {"FG","PR"}:
                need(_product(raw)==p,"candidate product mismatches order identity, quality or release")
                primary+=1;use[("order",demand_id)]=per
        need(primary==1,"one primary output per order required; byproducts/waste allowed")
        measures.append(use)
        maximum = int(recipe_cap)
        # Per-column bound is exact and avoids huge solver search spaces.
        for k,v in use.items():
            if v and k[0] != "order": maximum=min(maximum,int(capacities[k]//v))
        need(0<=maximum<=MAX_COEFFICIENT,"batch bound outside supported range")
        upper.append(maximum)
    model=dict(templates=templates, capacities=capacities, measures=measures,
               objectives=objectives, per_cost=per_cost, upper=upper,
               orders=orders,requested_surplus=requested_surplus)
    if _model_only:
        # Internal model with exact rows shared by the standalone and joint
        # optimizer; no selected events or independent resource authority.
        return model
    columns,caps,surplus_caps=_batch_columns(model)
    if any(surplus_caps.values()):
        # Shared exact lexicographic optimizer; import only at runtime to
        # avoid circular model construction. Batch count is a tie-break
        # after credited utility and cost, so zero-cost surplus isn't inflated.
        from .economy_optimizer import _solve
        selection,value,_,version=_solve(columns,caps,minimize_batches=True)
        credited=_fulfillment(model,columns,selection,surplus_caps)
        chosen={c["key"][1]:n for c,n in zip(columns,selection) if c["key"][0]=="batch"}
        plan=[dict(t["event"],batches=str(chosen[t["event"]["id"]]),
                   cost=str(Decimal(chosen[t["event"]["id"]])*c))
              for t,c in zip(templates,per_cost) if chosen[t["event"]["id"]]]
        execution=deepcopy(request);execution["periods"][0]["events"]=plan
        verified=run_materials(execution)
        objective,exact=_utility_report(value)
        body={"schema":"tnp.economy.production-plan/1","mode":"preview","canonical":False,
              "solver":{"implementation":"scipy.optimize.milp/HiGHS","version":version,
                        "status":SOLVER_REPORTED_OPTIMAL,"exact_feasibility":True,"presolve":False,
                        "time_limit_seconds":SOLVER_TIME_LIMIT_SECONDS,"exact_global_optimality_proof":False},
              "planned_batches":chosen,"objective":objective,"objective_exact":exact,
              "production_fulfillment":credited,
              "resource_audit":[dict(resource=list(k),capacity=caps[k],
                   used=sum((Decimal(n)*col["use"].get(k,ZERO) for n,col in zip(selection,columns)),ZERO))
                   for k in sorted(caps)],
              "events":plan,"request":execution,"materials_result":verified,
              "input_hash":canonical_hash({"request":request,"candidates":templates,"demand":demand})}
        body=json_safe(body);body["result_hash"]=canonical_hash(body);return body
    # Preserve the original simple batch-only model, objective, and receipt
    # when all demand quantities admit a zero-surplus lattice.
    upper=[col["upper"] for col in columns]
    scipy,milp,Bounds,LinearConstraint,np=_solver()
    keys=sorted(capacities)
    lhs=[]; rhs=[]
    for k in keys:
        row=[use.get(k,ZERO) for use in measures]
        encoded=_upper_row(row, capacities[k], upper)
        if encoded is not None:
            lhs.append(encoded[:-1]);rhs.append(encoded[-1])
    objective_int=_integer_row(objectives)
    result=milp(c=-np.asarray(objective_int,dtype=float),
                integrality=np.ones(len(templates),dtype=int),
                bounds=Bounds(np.zeros(len(templates)),np.asarray(upper,dtype=float)),
                constraints=LinearConstraint(np.asarray(lhs,dtype=float), -np.inf, np.asarray(rhs,dtype=float)) if lhs else None,
                options=dict(SOLVER_OPTIONS))
    need(result.success and result.status==0 and result.x is not None,"upstream optimizer did not establish a solution")
    need(len(result.x)==len(templates), "optimizer returned wrong number of variables")
    counts=[]
    for raw,limit in zip(result.x,upper):
        need(isfinite(raw) and abs(raw-round(raw))<=1e-7,"upstream returned noninteger batch count")
        n=round(raw);need(0<=n<=limit,"upstream exceeded batch bounds");counts.append(n)
    # Exact Decimal revalidation, including against duplicate use of shared resources.
    use_totals={k:sum((Decimal(n)*u.get(k,ZERO) for n,u in zip(counts,measures)),ZERO) for k in keys}
    need(all(use_totals[k]<=capacities[k] for k in keys),"optimizer violates exact shared constraint")
    plan=[]
    for t,n,c in zip(templates,counts,per_cost):
        if n: plan.append(dict(t["event"],batches=str(n),cost=str(Decimal(n)*c)))
    # Verify the proposed plan against the original, independent materials operation
    # implementation; no contract settles, no new sales, no canonical state changes.
    execution=deepcopy(request);execution["periods"][0]["events"]=plan
    verified=run_materials(execution)
    body={"schema":"tnp.economy.production-plan/1", "mode":"preview", "canonical":False,
          "solver":{"implementation":"scipy.optimize.milp/HiGHS", "version":scipy.__version__,
                    "status":SOLVER_REPORTED_OPTIMAL, "exact_feasibility":True,
                    "presolve":False, "time_limit_seconds":SOLVER_TIME_LIMIT_SECONDS,
                    "exact_global_optimality_proof":False},
          "planned_batches":{t["event"]["id"]:n for t,n in zip(templates,counts)},
          "objective":sum((Decimal(n)*v for n,v in zip(counts,objectives)),ZERO),
          "resource_audit":[{"resource":list(k),"used":use_totals[k],"capacity":capacities[k]} for k in keys],
          "events":plan, "request":execution, "materials_result":verified,
          "input_hash":canonical_hash({"request":request,"candidates":templates,"demand":demand})}
    body=json_safe(body);body["result_hash"]=canonical_hash(body);return body


def plan_production(request: dict, candidates: list[dict], demand: list[dict]) -> dict:
    """Select qualified integer batches; proposals are not actual orders or sales."""
    with localcontext(Context(prec=64)):
        return _plan(request,candidates,demand)
