"""One shared, source-bound procurement/production preview.

Actual inventory and opening cash constrain a joint integer MILP. Supplier
quotes remain proposals, not inventory, revenue or authority for payment.
Unfulfilled work is a decision queue, never an implicit campaign change.
"""
from __future__ import annotations

from copy import deepcopy
from decimal import Context, Decimal, localcontext
from fractions import Fraction
from functools import reduce
from math import gcd, isfinite

from . import procurement, production_planner
from .industrial_registry import MaterialRegistry
from .materials import (Cash, Lot, SCHEMA as MATERIALS_SCHEMA, ZERO,
                        evidence, integer, label, money, need, num, run_materials)
from .operator_codec import canonical_hash, json_safe

PLAN_SCHEMA = "tnp.economy.joint-plan/1"
SCHEDULE_SCHEMA = "tnp.economy.joint-checkpoint-series/1"
MAX_COLUMNS = 1000
MAX_ROWS = 4000
ONE = Decimal(1)


def _scale(values):
    """Exact finite quantity lattice, including production use coefficients."""
    values = [v for v in values if v]
    if not values:
        return ONE
    place = Decimal(10) ** min(v.as_tuple().exponent for v in values)
    ints = [int(v/place) for v in values]
    need(all(Decimal(i)*place == v for i,v in zip(ints,values)),
         "quantity lattice could not be represented exactly")
    return Decimal(reduce(gcd, (abs(i) for i in ints))) * place


def _exact_count(value, scale):
    count = int(value // scale)
    need(0 <= count <= production_planner.MAX_COEFFICIENT,
         "joint variable upper bound outside exact supported range")
    return count


def _hash(body):
    body = json_safe(body)
    body["result_hash"] = canonical_hash(body)
    return body


def _solve(columns, caps, *, minimize_batches=False):
    """Pinned HiGHS lexicographic optimization; independently check exact rows."""
    n = len(columns)
    need(n <= MAX_COLUMNS and len(caps) <= MAX_ROWS,
         "joint model exceeds supported size; partition demonstrably independent enterprises")
    scipy,milp,Bounds,LinearConstraint,np = production_planner._solver()
    if not n:
        return [], ZERO, ZERO, scipy.__version__
    keys = sorted(caps)
    matrix, upper = [], []
    for key in keys:
        coeffs = [c["use"].get(key,ZERO) for c in columns]
        row = production_planner._upper_row(coeffs,caps[key],[c["upper"] for c in columns])
        if row is not None:
            matrix.append(row[:-1]); upper.append(row[-1])
    utility = [col["utility"] for col in columns]
    costs = [col["cost"] for col in columns]
    ui = production_planner._utility_vector(utility)
    ci = production_planner._integer_row(costs)
    bounds = Bounds(np.zeros(n),np.asarray([col["upper"] for col in columns],dtype=float))
    binaries = np.ones(n,dtype=int)

    def solve(objective, rows, lower, high):
        result = milp(c=np.asarray(objective,dtype=float), integrality=binaries,
                      bounds=bounds, constraints=LinearConstraint(
                          np.asarray(rows,dtype=float),np.asarray(lower,dtype=float),
                          np.asarray(high,dtype=float)) if rows else None,
                      options=dict(production_planner.SOLVER_OPTIONS))
        need(result.success and result.status==0 and result.x is not None,
             "joint upstream optimizer did not establish a solution")
        need(len(result.x)==n, "joint optimizer returned wrong number of variables")
        counts=[]
        for raw,col in zip(result.x,columns):
            need(isfinite(raw) and abs(raw-round(raw))<=1e-7 and
                 0<=round(raw)<=col["upper"], "joint optimizer returned noninteger or invalid allocation")
            counts.append(round(raw))
        for key in keys:
            used = sum((Decimal(count)*col["use"].get(key,ZERO)
                        for count,col in zip(counts,columns)),ZERO)
            need(used<=caps[key], "joint optimizer violates exact shared constraint")
        return counts

    first = solve([-x for x in ui],matrix,[-np.inf]*len(matrix),upper)
    best = sum((x*Fraction(v) for x,v in zip(first,utility)),Fraction(0))
    best_int = sum(x*v for x,v in zip(first,ui))
    # No floating rounding of the exact first-stage optimum. The second-stage
    # equality row is integerized from both the objective and its achieved value.
    row = production_planner._integer_row([Decimal(v) for v in ui]+[Decimal(best_int)])
    # Very fine units or huge utility may exceed the audited coefficient range;
    # reject instead of reporting a numerically unreliable cost optimum.
    if any(ci):
        # Avoid a redundant zero equality as well. Objective locks are exact
        # and not clipped with resource-row bounds.
        lock = bool(any(utility))
        second = solve(ci,matrix+([row[:-1]] if lock else []),
                       [-np.inf]*len(matrix)+([row[-1]] if lock else []),
                       upper+([row[-1]] if lock else []))
        need(sum((x*Fraction(v) for x,v in zip(second,utility)),Fraction(0))==best,
             "joint optimizer altered primary utility during cost minimization")
        need(sum((x*v for x,v in zip(second,costs)),ZERO)<=sum((x*v for x,v in zip(first,costs)),ZERO),
             "joint optimizer did not establish a non-increasing secondary cost")
    else:
        second=first
    final_cost = sum((x*v for x,v in zip(second,costs)),ZERO)
    if minimize_batches and any(c.get("batches",0) for c in columns):
        # Once utility and spend are locked exactly, minimize gross whole
        # batches so no free batch can be selected merely to fill surplus.
        locks = []
        if any(ui): locks.append(row)
        if any(ci): locks.append(production_planner._integer_row(costs+[final_cost]))
        third = solve([c.get("batches",0) for c in columns],
                      matrix+[r[:-1] for r in locks],
                      [-np.inf]*len(matrix)+[r[-1] for r in locks],
                      upper+[r[-1] for r in locks])
        need(sum((x*Fraction(v) for x,v in zip(third,utility)),Fraction(0))==best and
             sum((x*v for x,v in zip(third,costs)),ZERO)==final_cost,
             "joint optimizer altered locked utility or cost during surplus minimization")
        need(sum(n*c.get("batches",0) for n,c in zip(third,columns)) <=
             sum(n*c.get("batches",0) for n,c in zip(second,columns)),
             "joint optimizer did not establish a non-increasing batch count")
        second=third
    return second,best,final_cost,scipy.__version__


def _plan(r, candidates, production_demand, demands, offers, controls, weights, existing, alternatives):
    need(isinstance(r,dict) and r.get("schema")==MATERIALS_SCHEMA and r.get("mode")=="preview",
         "joint optimizer requires a materials preview")
    opening=integer(r["opening_period"],"opening period")
    period=opening+1
    # Procurement and production both validate the same empty material request.
    pm=procurement._plan(r,demands,offers,controls,existing,_model_only=True)
    mm=production_planner._plan(r,candidates,production_demand,_model_only=True)
    need(isinstance(weights,dict) and set(weights)=={d["id"] for d in pm["reqs"]},
         "one explicit comparable utility weight required per requisition")
    if controls.get("allocation_strategy")=="exact_integer_optimizer":
        # Don't accept two incompatible explicit utility authorities.
        approved_weights=controls["procurement_weights"]
        need(all(num(approved_weights[k],"approved utility",positive=True)==num(v,"procurement utility per unit",positive=True)
                 for k,v in weights.items()),"joint and procurement utility weights conflict")
    raw_weights=deepcopy(weights)
    weights={did:num(v,"procurement utility per unit",positive=True) for did,v in weights.items()}
    need(isinstance(alternatives,dict) and set(alternatives)<=set(weights)
         and all(isinstance(oid,str) for oid in alternatives.values())
         and set(alternatives.values())<=set(mm["orders"])
         and len(set(alternatives.values()))==len(alternatives),
         "make-or-buy mapping must pair unique confirmed procurement and production demands")
    for d in pm["reqs"]:
        did=d["id"]
        need(did not in mm["orders"] or alternatives.get(did)==did,
             "ambiguous shared demand identity requires explicit make-or-buy mapping")
        if did in alternatives:
            prod,qty=mm["orders"][alternatives[did]]
            need(prod==d["_product"] and qty==d["_quantity"],
                 "make-or-buy alternatives must share exact product and confirmed quantity")
    registry=MaterialRegistry(r["registry"],opening,"preview")
    # All available sources used by the planner must be actual and current. An
    # explicit process template qualifies as a documented recipe, not a receipt.
    for lot in pm["lots"]:
        procurement._actual(lot.source,opening)
        procurement._actual(registry.rows[lot.family]["source"],opening)
    for t in mm["templates"]:
        event=t["event"]
        procurement._actual(event["source"],opening)
        for out in event["outputs"]:
            lot=Lot.parse(dict(out["lot"],quantity="0",reserved="0"),period,"preview")
            registry.validate(lot)
            procurement._actual(registry.rows[lot.family]["source"],opening)
    cash=Cash.parse(r["cash"])
    protection=money(r["periods"][0]["close"].get("protected_operating","0"))
    shared_headroom=cash.free-pm["hold"]-pm["floor"]-pm["existing_total"]
    need(shared_headroom>=ZERO,"existing signed commitments and operating floor have a funding gap")
    caps=dict(mm["capacities"])
    columns=[]

    def cap(key,value):
        need(caps.get(key,value)==value,"joint resource identity has inconsistent capacity")
        caps[key]=value

    def column(key,use,utility,cost,upper):
        need(len(columns)<MAX_COLUMNS,"joint model exceeds supported variable count")
        columns.append(dict(key=key,use=use,utility=utility,cost=cost,upper=upper))

    cap(("joint_cash",),shared_headroom)
    cap(("procurement_budget",),pm["available_budget"])
    lots_by_product={}
    for lot in pm["lots"]:
        if not lot.living and lot.release in {"C0","C1","C2"} and lot.available:
            prod=tuple(getattr(lot,k) for k in procurement.PRODUCT_FIELDS)
            lots_by_product.setdefault(prod,[]).append(lot)
    quotes_by_product={}
    for q in pm["quote_states"]:
        quotes_by_product.setdefault(q["product"],[]).append(q)

    # Do not place a duplicate order merely because a signed existing delivery
    # is late. The decision queue exposes timing shortages separately.
    nets={}
    for d in pm["reqs"]:
        old=sum((qty for _,_,qty in pm["old_by_demand"].get(d["id"],[])),ZERO)
        net=max(ZERO,d["_quantity"]-old)
        nets[d["id"]]=net
        cap(("requisition",d["id"]),net)
        if d["id"] in alternatives:
            cap(("fulfillment",alternatives[d["id"]]),net)

    # Production costs use actual cash now; purchase obligations are held, not
    # paid or invented as a future-revenue offset. Explicit make-or-buy pairs
    # share one confirmed order cap, including stock and outstanding purchases.
    paired_orders=set(alternatives.values())
    paired_nets={oid:nets[did] for did,oid in alternatives.items()}
    lattice_extras={}
    for did,oid in alternatives.items():
        prod,_=mm["orders"][oid]
        lattice_extras[oid]=[paired_nets[oid],
            *[lot.available for lot in lots_by_product.get(prod,())],
            *[q["increment"] for q in quotes_by_product.get(prod,())]]
    manufacturing_columns,manufacturing_caps,surplus_caps=production_planner._batch_columns(
        mm,paired_nets=paired_nets,lattice_extras=lattice_extras)
    for key,value in manufacturing_caps.items():
        cap(key,value)
    for c in manufacturing_columns:
        c["use"][("joint_cash",)] = c["cost"]
        column(c["key"],c["use"],c["utility"],c["cost"],c["upper"])
        columns[-1]["batches"]=c["batches"]

    scales={}
    for prod,lots in lots_by_product.items():
        matching=[d for d in pm["reqs"] if d["_product"]==prod]
        if not matching:
            continue
        quantities=[lot.available for lot in lots]+[nets[d["id"]] for d in matching]
        for lot in lots:
            quantities += [u.get(("lot",lot.id),ZERO) for u in mm["measures"]]
        quantities += [q["increment"] for q in quotes_by_product.get(prod,())]
        scales[prod]=_scale(quantities)

    for d in sorted(pm["reqs"],key=lambda x:x["id"]):
        did,prod=d["id"],d["_product"]
        net=nets[did]
        if not net:
            continue
        weight=weights[did]
        for lot in lots_by_product.get(prod,()):
            scale=scales[prod]
            upper=_exact_count(min(net,lot.available),scale)
            if not upper:
                continue
            cap(("lot",lot.id),lot.available)
            use={("lot",lot.id):scale,("requisition",did):scale}
            if did in alternatives:
                use[("fulfillment",alternatives[did])]=scale
            column(("stock",did,lot.id,scale),use,weight*scale,ZERO,upper)
        for q in quotes_by_product.get(prod,()):
            if not q["usable"] or q["arrival"]>d["need_by"] or q["price"]>d["_max_price"]:
                continue
            price=q["price"];step=q["increment"];minimum=q["minimum"]
            cost=money(str(price*step),"quote cost per order increment")
            bound=min(net,q["available"])
            if cost:
                bound=min(bound,(pm["available_budget"]//cost)*step,
                          (pm["order_limit"]//cost)*step,(shared_headroom//cost)*step)
            upper=_exact_count(bound,step)
            low=_exact_count(minimum,step)
            if upper<low:
                continue
            qid=q["raw"]["id"];supplier=q["supplier"]
            cap(("quote",qid),q["available"])
            cap(("vendor",supplier),pm["order_limit"])
            # Exact on/off minimum contract size per demand/quote pair.
            lower_link=("minimum",did,qid);upper_link=("maximum",did,qid)
            cap(lower_link,ZERO);cap(upper_link,ZERO)
            use={
                ("quote",qid):step,("vendor",supplier):cost,
                ("procurement_budget",):cost,("joint_cash",):cost,
                ("requisition",did):step,lower_link:-ONE,upper_link:ONE,
            }
            if did in alternatives:
                use[("fulfillment",alternatives[did])]=step
            column(("purchase",did,qid,step),use,weight*step,cost,upper)
            column(("active",did,qid),{lower_link:Decimal(low),upper_link:-Decimal(upper)},
                   ZERO,ZERO,1)

    counts,utility,total_cost,version=_solve(columns,caps,minimize_batches=any(surplus_caps.values()))
    stock={};orders={};batches={t["event"]["id"]:0 for t in mm["templates"]}
    for col,count in zip(columns,counts):
        if not count:
            continue
        key=col["key"]
        if key[0]=="batch":
            batches[key[1]]=count
        elif key[0]=="stock":
            stock[(key[1],key[2])]=count*key[3]
        elif key[0]=="purchase":
            orders[(key[1],key[2])]=count*key[3]

    # Independently pass the selected sourcing allocation through the full
    # existing procurement validator. This generates the normal signed-order
    # compatible proposal shape and exact funding audit.
    sourcing=procurement._plan(r,demands,offers,controls,existing,_allocation=(stock,orders))
    funding=sourcing["funding"]
    protected=max(protection,pm["floor"]+pm["existing_total"]+money(funding["proposed_commitments"]))
    execution=deepcopy(r)
    mp=execution["periods"][0]
    mp["close"]["protected_operating"]=str(protected)
    reserve=[]
    for row in sourcing["stock_reservations"]:
        # One reserve per lot; consumption by production uses only what's left.
        lid=row["lot_id"]
        rid="joint-reserve:"+canonical_hash({"period":period,"scope":r["scope"],"lot_id":lid})
        reserve.append(dict(id=rid,op="reserve",lot_id=lid,quantity=row["additional_proposed_reservation"],
                            unit=next(l.unit for l in pm["lots"] if l.id==lid),
                            source=mp["source"]))
    process=[]
    for t,cost in zip(mm["templates"],mm["per_cost"]):
        batch=batches[t["event"]["id"]]
        if batch:
            process.append(dict(t["event"],batches=str(batch),cost=str(cost*batch)))
    mp["events"]=reserve+process
    verified=run_materials(execution)
    financial=verified["periods"][0]["financial"]
    need(money(financial["paid"])+money(funding["proposed_commitments"])==total_cost,
         "joint result funding does not reconcile")
    need(money(financial["gross"])==ZERO,"joint preview contains unexpected revenue")
    need(Cash.parse(verified["periods"][0]["state"]["cash"]).free>=protected,
         "joint material close violates reserve floor")

    resource_rows=[]
    for key in sorted(caps):
        used=sum((Decimal(count)*col["use"].get(key,ZERO)
                  for count,col in zip(counts,columns)),ZERO)
        resource_rows.append(dict(resource=list(key),used=used,capacity=caps[key]))
    # Decision queue retains unmet demands including late existing supplies.
    # A proposal, whether affordable or not, is not evidence of a signed order.
    queue=[]
    joint_fulfillment=[]
    def manufactured(oid):
        return sum((Decimal(count)*col["use"].get(("order",oid),ZERO)
                    for count,col in zip(counts,columns)),ZERO)
    for d in sourcing["demands"]:
        did=d["demand_id"]
        oid=alternatives.get(did)
        made=manufactured(oid) if oid is not None else ZERO
        gap=num(d["on_time_shortage"])-made
        need(gap>=ZERO,"joint order would overfill confirmed demand")
        if oid is not None:
            joint_fulfillment.append(dict(procurement_demand_id=did,production_order_id=oid,
                unit=d["unit"],requested=d["requested"],existing_stock=d["stock_allocated"],
                timely_signed_inbound=d["timely_inbound"],late_signed_inbound=d["late_or_overdue_inbound"],
                proposed_purchases=d["proposed_inbound"],manufacturing=made,on_time_shortage=gap))
        if gap:
            queue.append(dict(kind="make_or_buy_shortage" if oid is not None else "procurement_shortage",
                              id=did,unit=d["unit"],amount=gap,reasons=d["unfilled_reasons"],
                              route="operations_review",
                              next_action="obtain qualified quote, revise deadline or authorize a separately justified policy"))
    for proposal in sourcing["proposed_orders"]:
        queue.append(dict(kind="awaiting_supplier_agreement",id=proposal["id"],demand_id=proposal["demand_id"],
                          supplier=proposal["supplier"],value=proposal["value"],due_period=proposal["due_period"],
                          route="authorized_delegate",
                          next_action="obtain verified signed counterparty agreement; no stock or payment yet"))
    for oid,(product,qty) in sorted(mm["orders"].items()):
        if oid in paired_orders:
            continue
        used=manufactured(oid)
        if used<qty:
            queue.append(dict(kind="production_shortage",id=oid,unit=product[3],amount=qty-used,
                              route="operations_review",
                              next_action="resolve material, labour, capacity or capital bottleneck"))
    objective,objective_exact=production_planner._utility_report(utility)
    advanced = bool(any(surplus_caps.values()))
    fulfillment = production_planner._fulfillment(mm,columns,counts,surplus_caps)
    return _hash(dict(schema=PLAN_SCHEMA,mode="preview",canonical=False,campaign_time_advanced=False,
                      postable=False,writes=0,scope=r["scope"],period=period,
                      input_hash=canonical_hash(dict(materials=r,candidates=candidates,
                          production_demand=production_demand,procurement_demands=demands,supplier_offers=offers,
                          controls=controls,procurement_weights=raw_weights,existing_orders=existing,
                          make_or_buy=alternatives)),
                      solver=dict(implementation="scipy.optimize.milp/HiGHS",version=version,
                                  status=production_planner.SOLVER_REPORTED_OPTIMAL if columns else "trivial_no_variables",
                                  optimization_invoked=bool(columns),exact_feasibility=True,
                                  presolve=False,time_limit_seconds=production_planner.SOLVER_TIME_LIMIT_SECONDS,
                                  exact_global_optimality_proof=False,
                                  objective="maximize supplied utility, then minimize process cost plus purchase commitments"),
                      objective=objective,planned_batches=batches,procurement=sourcing,
                      **(dict(objective_exact=objective_exact,production_fulfillment=fulfillment) if advanced else {}),
                      planned_spend_and_commitments=total_cost,protected_operating=protected,
                      events=mp["events"],materials_result=verified,resource_audit=resource_rows,
                      decision_queue=queue,make_or_buy_fulfillment=joint_fulfillment))


def plan_joint_period(materials_request, production_candidates, production_demand,
                      procurement_demands, supplier_offers, *, controls,
                      procurement_weights, existing_orders=(), make_or_buy=None):
    """One period of coordinated allocation, with explicit comparable utility.

    No signed purchase is created, no receipt is manufactured, and no campaign
    state is advanced. Exact source records remain authoritative.
    """
    with localcontext(Context(prec=64)):
        return _plan(materials_request,production_candidates,production_demand,
                     procurement_demands,supplier_offers,controls,procurement_weights,existing_orders,
                     {} if make_or_buy is None else make_or_buy)


def _lot_snapshot(rows, period, mode):
    # Preserve quantity, exact commercial product, custody and protection across
    # a re-sourced actual snapshot. Source documents may change to the new
    # observed checkpoint, but no material identity/quantity may change without
    # an intervening observed event. Cumulative replay retains original ancestry.
    return {lot.id:{k:getattr(lot,k) for k in (
        "family","site","owner","flow","unit","grade","release","renewable","living",
        "quantity","reserved")}
        for lot in (Lot.parse(row,period,mode) for row in rows)}


def _cohort_snapshot(rows):
    return {row["id"]:{k:row[k] for k in ("adults","reserve","eggs","juveniles","site","owner","held","maturity_schedule") if k in row}
            for row in rows}


def _order_snapshot(rows):
    return {row["id"]:dict(product=procurement._product(row),
                demand_id=label(row["demand_id"]),supplier=label(row["supplier"]),
                agreement=label(row["agreement"]),due_period=integer(row["due_period"],"due period"),
                payment_terms=row["payment_terms"],unit_price=money(row["unit_price"]),
                remaining_quantity=num(row["remaining_quantity"],positive=True),status=row["status"])
            for row in rows}


def _actual_checkpoint(previous, opening, cumulative, period):
    from .industrial_contracts import ContractBook
    need(opening["scope"]==cumulative["scope"] and opening["opening_period"]==period,
         "nonconsecutive or cross-scope checkpoint series")
    # No implicit mid-series change of legal entities, policy or qualified
    # registry definitions. Open a separate explicitly authorized series if a
    # policy/registry needs changing; source refresh itself is normal.
    need(set(opening["eligible_owners"])==set(cumulative["eligible_owners"])
         and canonical_hash(opening["policy"])==canonical_hash(cumulative["policy"]),
         "checkpoint series changes policy or consolidation perimeter")
    def registry_shape(rows):
        return {r["family"]: {k:v for k,v in r.items() if k!="source"} for r in rows}
    need(canonical_hash(registry_shape(opening["registry"]))==
         canonical_hash(registry_shape(cumulative["registry"])),
         "checkpoint series changes qualified registry")
    state=previous["periods"][-1]["state"]
    need(Cash.parse(opening["cash"])==Cash.parse(state["cash"]),
         "next opening cash differs from observed close")
    need(_lot_snapshot(opening["opening_lots"],period,"preview")==
         _lot_snapshot(state["lots"],period,"preview"),
         "next opening inventory differs from observed close")
    def cohort_shape(rows):
        return {cid:{**c,**({"maturity_schedule":sorted(
                       [{k:v for k,v in tranche.items() if k!="source"} for tranche in c["maturity_schedule"]],
                       key=lambda tr:tr["period"])} if "maturity_schedule" in c else {})}
                for cid,c in rows.items()}
    need(cohort_shape(_cohort_snapshot(opening["cohorts"]))==cohort_shape(state["cohorts"]),
         "next opening cohorts differ from observed close")
    book=ContractBook()
    book.load_opening(opening.get("opening_contracts",[]),period,"preview",set(opening["eligible_owners"]))
    def contract_shape(rows):
        values={"quantity","unit_price","delivered","rejected","received","refunded","cleared",
                "earned","advance","receivable"}
        return {row["id"]:{k:(num(v) if k in values else v) for k,v in row.items()} for row in rows}
    old=contract_shape(state.get("contracts",[]))
    new=contract_shape(json_safe(book.snapshot(period)))
    need(old==new,
         "next opening commercial contracts differ from observed close")
    # Keep contract document history, including earlier accepted/refunded
    # balances, even when the next planning source is a fresh current snapshot.
    docs={(doc["kind"],doc["reference"]) for c in cumulative.get("opening_contracts",[])
          for doc in c["documents"]}
    for p in cumulative["periods"]:
        for e in p["events"]:
            for kind in {"contract_pay":("payment",),"contract_delivery":("delivery","quality"),
                         "contract_refund":("refund",)}.get(e["op"],()):
                docs.add((kind,e[kind+"_receipt"]))
    need(book.documents==docs,"next opening contract document history differs from observed close")


def _carry_purchases(packet, plan, transition, period):
    rows=procurement._rows(packet.get("existing_orders",()),"existing signed purchases")
    initial=_order_snapshot(rows)
    agreements=transition.get("signed_agreements",())
    need(isinstance(agreements,(list,tuple)) and len(agreements)<=procurement.MAX_ROWS
         and all(isinstance(row,dict) for row in agreements),"invalid signed agreements")
    ids=[label(row["purchase_id"]) for row in agreements]
    need(len(ids)==len(set(ids)),"duplicate signed purchase in checkpoint")
    for agreement in sorted(agreements,key=lambda row:row["purchase_id"]):
        oid=agreement["purchase_id"]
        signed=procurement.confirm_procurement_order(plan["procurement"],oid,agreement,period=period)
        need(oid not in initial,"duplicate signed purchase in checkpoint")
        initial.update(_order_snapshot([signed]))
    need(len({row["agreement"] for row in initial.values()})==len(initial),
         "duplicate purchase agreement in checkpoint series")
    for event in transition["observed_period"]["events"]:
        if event["op"]!="receipt":
            continue
        if "purchase_id" not in event:
            need(not money(event.get("cost","0")),
                 "paid supplier receipt requires explicit known purchase agreement")
            continue
        oid=event["purchase_id"]
        need(oid in initial,"observed supplier receipt has no known signed purchase")
        order=initial[oid]
        product=tuple(label(event["lot"][k]) for k in procurement.PRODUCT_FIELDS)
        need(product==order["product"] and event["supplier"]==order["supplier"]
             and event["agreement"]==order["agreement"] and money(event["unit_price"])==order["unit_price"],
             "observed supplier receipt differs from signed terms")
        quantity=num(event["lot"]["quantity"],positive=True)
        need(quantity<=order["remaining_quantity"],"observed supplier receipt exceeds signed remainder")
        order["remaining_quantity"]-=quantity
    return {oid:o for oid,o in initial.items() if o["remaining_quantity"]}


def schedule_joint_periods(checkpoints, observed_transitions):
    """Plan a series of consecutive independently observed economic checkpoints.

    Each checkpoint is the keyword packet accepted by :func:`plan_joint_period`.
    Between successive packets supply an independently observed actual period
    (materials period envelope) and optional newly signed proposal agreements.
    No forecast-generated inventory or revenue is treated as actual. The full
    observed chain is replayed for duplicate receipt/evidence checks; next
    opening cash, physical stock and outstanding purchase commitments have to
    reconcile exactly. The final checkpoint remains a proposal.
    """
    with localcontext(Context(prec=64)):
        need(isinstance(checkpoints,list) and 1<=len(checkpoints)<=120
             and isinstance(observed_transitions,list)
             and len(observed_transitions)==len(checkpoints)-1,
             "one independently observed transition required between checkpoints")
        cumulative=deepcopy(checkpoints[0]["materials_request"])
        cumulative.update(mode="replay",seed=None,periods=[])
        need(not cumulative.get("recurring"),"checkpoint series cannot manufacture historical recurring yields")
        chain=[]
        prior=None
        carry=None
        all_plans=[]
        for i,packet in enumerate(checkpoints):
            opening=packet["materials_request"]
            period=integer(opening["opening_period"],"opening period")
            if prior is not None:
                _actual_checkpoint(prior,opening,cumulative,period)
                need(_order_snapshot(packet.get("existing_orders",()))==carry,
                     "next opening signed purchase commitments differ from observed close")
            plan=plan_joint_period(**packet)
            all_plans.append(plan)
            if i==len(observed_transitions):
                break
            transition=observed_transitions[i]
            need(isinstance(transition,dict) and set(transition)<=
                 {"observed_period","signed_agreements"} and "observed_period" in transition,
                 "invalid checkpoint transition input")
            observed=transition["observed_period"]
            need(observed["period"]==period+1,"observed transition period must match planned period")
            # Requiring observed event evidence is the materials replay gate,
            # not trusting a preview's selected events or private dice.
            carry=_carry_purchases(packet,plan,transition,period+1)
            cumulative["periods"].append(deepcopy(observed))
            prior=run_materials(cumulative)
            chain.append(dict(period=period+1,plan_hash=plan["result_hash"],
                              observed_replay_result_hash=prior["result_hash"],
                              observed_close_hash=prior["periods"][-1]["state_hash"],
                              outstanding_purchase_value=sum((o["remaining_quantity"]*o["unit_price"]
                                  for o in carry.values()),ZERO)))
        return _hash(dict(schema=SCHEDULE_SCHEMA,scope=cumulative["scope"],canonical=False,
                          campaign_time_advanced=False,writes=0,postable=False,
                          plans=all_plans,observed_transitions=chain,
                          input_hash=canonical_hash({"checkpoints":checkpoints,"observed_transitions":observed_transitions}),
                          last_observed_close=None if prior is None else prior["periods"][-1]["state_hash"]))
