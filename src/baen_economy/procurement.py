"""Source-bound autonomous procurement proposals and purchase reconciliation.

A requisition is not a sale; a quoted supplier response is not a signed
agreement; an agreement is not a receipt. Only separately observed accepted
and paid quantities can become materials receipt events. No postings or writes.
"""
from __future__ import annotations

from copy import deepcopy
from decimal import Context, Decimal, localcontext
from .industrial_registry import MaterialRegistry
from .materials import (SCHEMA, Cash, Lot, ZERO, boolean, evidence, integer,
                        label, money, need, num, run_materials)
from .operator_codec import canonical_hash, json_safe
from .operator_dice import _die, classify_3d6
from .source_values import ACTUAL_AUTHORITIES, AuthorityClass, EvidenceLayer

PLAN_SCHEMA = "tnp.economy.procurement-plan/1"
MAX_ROWS = 2000
PRODUCT_FIELDS = ("owner", "site", "family", "unit", "grade", "release")
OUTCOMES = frozenset({"critical_success", "success_by_5_plus", "success",
                      "exact_target", "failure", "failure_by_5_plus", "critical_failure"})


def _actual(raw, period):
    src = evidence(raw, period, "preview")
    need(AuthorityClass(src["authority"]) in ACTUAL_AUTHORITIES
         and EvidenceLayer(src["layer"]) == EvidenceLayer.CURRENT_ACTUAL
         and src["period"] == period, "requires current actual source evidence")
    return src


def _product(row):
    p = tuple(label(row[k]) for k in PRODUCT_FIELDS)
    need(row["grade"] in {"G1", "G2", "G3", "G4"} and row["release"] in {"C0", "C1", "C2"},
         "procurement requires ordinary qualified detached material")
    if row["release"] == "C2":
        label(row.get("authorization"))
    return p


def _registry_product(row, registry, period):
    """Check the *incoming* flow, without inventing a lot or supplying quantity."""
    p = _product(row)
    registry.validate(Lot.parse(dict(zip(PRODUCT_FIELDS, p), id="candidate",
         flow="IN", renewable=False, living=False, quantity="0", reserved="0",
         source=row["source"]), period, "preview"))
    _actual(registry.rows[row["family"]]["source"], period)
    return p


def _rows(rows, kind):
    need(isinstance(rows, (list, tuple)) and len(rows) <= MAX_ROWS, f"invalid {kind} collection")
    need(all(isinstance(r, dict) for r in rows), f"invalid {kind} row")
    ids = [label(r["id"]) for r in rows]
    need(len(ids) == len(set(ids)), f"duplicate {kind} identity")
    return sorted(deepcopy(rows), key=lambda r: r["id"])


def _hash_body(body):
    result = json_safe(body)
    result["result_hash"] = canonical_hash(result)
    return result


def _check_plan(plan):
    need(isinstance(plan, dict) and plan.get("schema") == PLAN_SCHEMA and
         plan.get("canonical") is False and plan.get("mode") == "preview"
         and plan.get("result_hash") == canonical_hash({k: v for k,v in plan.items()
                                                       if k != "result_hash"}),
         "invalid or drifted procurement plan")


def _plan(request, demands, supplier_offers, controls, existing_orders, *, _model_only=False, _allocation=None, _validate_only=False):
    need(request.get("schema") == SCHEMA and request.get("mode") == "preview",
         "procurement requires a materials preview request")
    opening = integer(request["opening_period"], "opening period")
    period = opening+1
    need(len(request["periods"]) == 1 and request["periods"][0]["period"] == period
         and not request["periods"][0]["events"] and not request.get("recurring"),
         "procurement requires one empty future period and reconciled opening")
    # Existing materials engine independently checks opening, policy, registry,
    # and protected stock. New procurement never infers unavailable families.
    run_materials(request)
    registry = MaterialRegistry(request["registry"], opening, "preview")
    owners = set(request["eligible_owners"])
    _actual(request["opening_source"], opening)
    _actual(request["policy_source"], opening)
    control_source = _actual(controls["source"], opening)
    cash = Cash.parse(request["cash"])
    hold = money(request["periods"][0]["close"]["hold"], "required operating hold")
    floor = money(controls["operating_floor"], "protected operating floor")
    budget = money(controls["budget"], "new procurement budget")
    order_limit = money(controls["order_ceiling"], "delegated order ceiling")
    skill = integer(controls["merchant_target"], "merchant effective target", 3, 30)
    label(controls["delegation_authority"])
    # Budget is only spendable operating cash; restricted, research, and
    # receivables have no place in procurement headroom.
    reqs = _rows(demands, "demand")
    offers = _rows(supplier_offers, "supplier quote")
    old = _rows(existing_orders, "existing purchase")
    lots = sorted([Lot.parse(r, opening, "preview") for r in request["opening_lots"]],
                  key=lambda lot: lot.id)
    available = {lot.id: lot.available for lot in lots}
    allocation_strategy = controls.get("allocation_strategy", "greedy_priority")
    need(isinstance(allocation_strategy,str) and allocation_strategy in {"greedy_priority","exact_integer_optimizer"},
         "unsupported procurement allocation strategy")
    weights = controls.get("procurement_weights")
    if allocation_strategy == "exact_integer_optimizer":
        need(isinstance(weights,dict) and set(weights)=={d["id"] for d in reqs},
             "one explicit comparable utility weight required per requisition")
        for weight in weights.values():
            num(weight,"procurement utility per unit",positive=True)
    else:
        need("procurement_weights" not in controls,"procurement utility weights require exact integer optimizer")
    demands_by_id = {}
    for d in reqs:
        _actual(d["source"], opening)
        need(d.get("confirmed") is True and d["owner"] in owners,
             "requisition must be confirmed by eligible owner")
        d["_product"] = _registry_product(d, registry, opening)
        d["_quantity"] = num(d["quantity"], "requisition quantity", positive=True)
        d["_max_price"] = money(d["maximum_unit_price"], "requisition price ceiling")
        integer(d["need_by"], "need-by period", period)
        integer(d["priority"], "requisition priority", 1, 100)
        demands_by_id[d["id"]] = d
    # Outstanding orders consume cash even when their requisition no longer
    # appears in this cycle. They are committed but not delivered inventory.
    ignore_overdue = boolean(controls.get("assume_overdue_not_arriving", False), "overdue planning assumption")
    existing_total = ZERO
    old_by_demand = {}
    existing_report = []
    existing_agreements = set()
    closure_receipts = set()
    for o in old:
        _actual(o["source"], opening)
        op = _registry_product(o, registry, opening)
        need(o["owner"] in owners and label(o["supplier"]) not in owners,
             "purchase must be external and within perimeter")
        need(o.get("status") in {"signed","cancelled","defaulted"} and o.get("payment_terms") == "on_acceptance",
             "commitment requires signed or evidenced closed pay-on-acceptance terms")
        agreement = label(o["agreement"])
        need(agreement not in existing_agreements, "duplicate outstanding purchase agreement")
        existing_agreements.add(agreement)
        did = label(o["demand_id"])
        remaining = num(o["remaining_quantity"], "unreceived order quantity", positive=True)
        price = money(o["unit_price"], "signed price")
        value = money(str(remaining*price), "unpaid commitment")
        arrival = integer(o["due_period"], "signed due period")
        closed = o["status"] != "signed"
        if closed:
            label(o.get("closure_authority"))
            ref = label(o.get("closure_receipt"))
            need(ref not in closure_receipts, "duplicate procurement closure receipt")
            closure_receipts.add(ref)
            outstanding = money(o["remaining_commitment"], "documented remaining liability")
            need(outstanding <= value, "remaining liability exceeds original unpaid commitment")
        else:
            need(not any(k in o for k in ("closure_authority","closure_receipt","remaining_commitment")),
                 "signed order cannot declare a closure")
            outstanding = value
        existing_total += outstanding
        if did in demands_by_id:
            need(op == demands_by_id[did]["_product"], "existing purchase mismatches demand")
            if not closed and not (ignore_overdue and arrival < period):
                old_by_demand.setdefault(did, []).append((arrival, o["id"], remaining))
        existing_report.append({"order_id": o["id"],"demand_id":did,"quantity":remaining,
                                "due_period":arrival,"outstanding_commitment":outstanding,
                                "overdue":not closed and arrival < period,
                                **({"excluded_from_incoming":True} if (closed or ignore_overdue and arrival < period) else {}),
                                **({"status":o["status"],"closure_authority":o["closure_authority"],
                                    "closure_receipt":ref,"prior_commitment":value,
                                    "released_commitment":value-outstanding,"source":o["source"]} if closed else {})})
    headroom = max(ZERO, cash.free-hold-floor-existing_total)
    available_budget = min(budget, headroom)
    budget_left = available_budget
    # Negotiate each current source quote once per planning period. A concession
    # is proposed from an explicit documented schedule, not fabricated terms.
    # The quote's capacity is NET of prior signed orders.
    quote_states = []
    supply_ids = set()
    for o in offers:
        _actual(o["source"], opening)
        product = _registry_product(o, registry, opening)
        supplier = label(o["supplier"])
        need(supplier not in owners and o["owner"] in owners,
             "supplier quote must be external")
        supply_id = label(o["supply_id"])
        need((supplier, supply_id) not in supply_ids, "duplicate supplier capacity")
        supply_ids.add((supplier, supply_id))
        need(o.get("net_of_existing_orders") is True, "quote must be net of signed commitments")
        need(o.get("payment_terms") == "on_acceptance", "prepaid or other unmodeled terms unavailable")
        approved = boolean(o["approved_supplier"], "supplier authority")
        label(o["quote_reference"])
        if approved:
            label(o["supplier_authorization"])
        expiry = integer(o["valid_until"], "quote expiration")
        arrival = period + integer(o["lead_periods"], "supplier lead time", 0, 120)
        unit = num(o["increment"], "minimum order increment", positive=True)
        minimum = num(o["minimum_quantity"], "minimum quantity", positive=True)
        capacity = num(o["available_quantity"], "supplier net capacity")
        need(minimum % unit == ZERO and capacity % unit == ZERO, "supplier quantities not exact increments")
        base = money(o["unit_price"], "quoted unit price")
        limit = money(o["floor_unit_price"], "supplier negotiation floor")
        need(base >= limit, "invalid supplier price bounds")
        concessions = o.get("concession_prices", {})
        need(isinstance(concessions, dict) and set(concessions) <= OUTCOMES,
             "invalid supplier negotiation schedule")
        prices = {k:money(v, "negotiated price") for k,v in concessions.items()}
        need(all(limit <= v <= base for v in prices.values()), "concession outside supplier bounds")
        # Only actual offers can supply values; a roll may pick a supplied
        # concession but never produces a signed agreement.
        usable = approved and expiry >= period and capacity >= minimum
        roll = None
        price = base
        money(str(base*unit), "quoted price per increment")
        for p in prices.values(): money(str(p*unit), "negotiated price per increment")
        quote_states.append({"raw":o,"product":product,"supplier":supplier,"available":capacity,
                             "minimum":minimum,"increment":unit,"price":price,"usable":usable,
                             "arrival":arrival,"roll":roll,"reason":
                             ("approval_required" if not approved else "expired" if expiry < period
                              else "below_minimum_supply" if capacity < minimum else None)})
    # All quote inputs (including later quotes) are validated before the
    # first negotiation die. In validation-only mode price is intentionally
    # not selected; this model is never used for allocation or reporting.
    if _validate_only:
        return dict(reqs=reqs, old_by_demand=old_by_demand, existing_total=existing_total)
    for row in quote_states:
        o=row["raw"]; prices={k:money(v,"negotiated price") for k,v in o.get("concession_prices",{}).items()}
        if row["usable"] and prices:
            coord=("procurement-v1",request["scope"],str(period),row["supplier"],o["supply_id"])
            faces=[_die(sides=6,seed=request["seed"],coordinate=(*coord,str(i))) for i in range(3)]
            outcome=classify_3d6(total=sum(faces),effective_target=skill)
            row["price"]=prices.get(outcome,row["price"])
            row["roll"]={"dice":faces,"total":sum(faces),"effective_target":skill,
                         "outcome":outcome,"target_source":control_source}
    # Reuse the same vetted source rows and negotiation outcomes for the joint
    # optimizer. Internal-only handoff; the final plan is still reconciled via
    # this allocator, and independently against materials.
    if _model_only:
        return dict(reqs=reqs, quote_states=quote_states, lots=lots,
                    available=available, old_by_demand=old_by_demand,
                    available_budget=available_budget, existing_total=existing_total,
                    hold=hold, floor=floor, order_limit=order_limit,
                    period=period)
    chosen_stock, chosen_quotes = ({}, {}) if _allocation is None else (
        dict(_allocation[0]), dict(_allocation[1]))
    # Indexing keeps the same priority/tie order and old hashes, while avoiding
    # scans across unrelated lots, quotes and previously proposed suppliers.
    lots_by_product = {}
    for lot in lots:
        if not lot.living and lot.release in {"C0","C1","C2"}:
            identity = tuple(getattr(lot,k) for k in PRODUCT_FIELDS)
            lots_by_product.setdefault(identity, []).append(lot)
    quotes_by_product = {}
    for q in quote_states:
        quotes_by_product.setdefault(q["product"], []).append(q)
    for matches in quotes_by_product.values():
        matches.sort(key=lambda q:(q["price"],q["arrival"],q["raw"]["id"]))
    vendor_totals = {}
    allocations = []
    proposals = []
    balance = []
    # Greedy priority/earliest-deadline policy, lowest landed price then arrival.
    # Deliberately no claim of global procurement optimum. The chosen policy
    # cannot re-order scarce inventory to satisfy lower-priority requisitions.
    for d in sorted(reqs,key=lambda d:(d["priority"],d["need_by"],d["id"])):
        did = d["id"]
        product = d["_product"]
        remaining = d["_quantity"]
        stock = ZERO
        for lot in lots_by_product.get(product, ()):
            if available[lot.id] == ZERO or remaining == ZERO:
                continue
            take = (min(available[lot.id], remaining) if _allocation is None
                    else chosen_stock.pop((did, lot.id), ZERO))
            if not take:
                continue
            need(ZERO < take <= min(available[lot.id],remaining),
                 "joint allocation exceeds exact stock or demand")
            _actual(lot.source, opening)
            available[lot.id] -= take
            stock += take
            remaining -= take
            allocations.append({"demand_id":did,"lot_id":lot.id,"quantity":take,"unit":lot.unit})
        timely = late = excess = ZERO
        for arrival, oid, qty in sorted(old_by_demand.get(did, [])):
            matched = min(remaining, qty)
            remaining -= matched
            excess += qty-matched
            if period <= arrival <= d["need_by"]: timely += matched
            else: late += matched
        proposed = ZERO
        reasons = set()
        matches = quotes_by_product.get(product, ())
        if remaining and not matches: reasons.add("no_qualified_quote")
        for q in matches:
            if remaining == ZERO: break
            offer = q["raw"]
            if not q["usable"]:
                reasons.add(q["reason"]); continue
            if q["arrival"] > d["need_by"]:
                reasons.add("late_quote"); continue
            price = q["price"]
            if price > d["_max_price"]:
                reasons.add("demand_price_ceiling"); continue
            inc = q["increment"]
            bound = min(remaining, q["available"])
            if price:
                bound = min(bound, budget_left//(price*inc)*inc, order_limit//(price*inc)*inc)
            qty = (bound//inc)*inc
            if qty < q["minimum"]:
                reasons.add("minimum_or_budget_or_supply"); continue
            value = money(str(qty*price), "proposed committed cost")
            need(value <= budget_left and value <= order_limit, "purchase exceeds delegated funding")
            # A supplier/period's full spend must also comply with per-contract
            # ceiling; otherwise splitting across demand IDs circumvents it.
            vendor_total = vendor_totals.get(q["supplier"], ZERO)
            if value+vendor_total > order_limit:
                if price: qty = min(qty,(order_limit-vendor_total)//(price*inc)*inc)
                if qty < q["minimum"]:
                    reasons.add("supplier_delegation_ceiling"); continue
                value = money(str(qty*price), "supplier aggregate commitment")
            if _allocation is not None:
                selected = chosen_quotes.pop((did, offer["id"]), ZERO)
                if not selected:
                    continue
                need(q["minimum"] <= selected <= qty and selected % inc == ZERO,
                     "joint allocation exceeds exact quote bounds")
                qty = selected
                value = money(str(qty*price), "joint proposed committed cost")
            vendor_totals[q["supplier"]] = vendor_total+value
            q["available"] -= qty
            budget_left -= value
            remaining -= qty
            proposed += qty
            po_id = "purchase-"+canonical_hash({"scope":request["scope"],"period":period,
                                                 "demand_id":did,"quote_id":offer["id"]})
            proposals.append(dict(zip(PRODUCT_FIELDS, product), id=po_id, status="proposed",
                              demand_id=did, supplier=q["supplier"], quote_id=offer["id"],
                              supply_id=offer["supply_id"], quantity=qty, unit_price=price, value=value,
                              order_period=period, due_period=q["arrival"], payment_terms="on_acceptance",
                              source=offer["source"], quote_reference=offer["quote_reference"],
                              authorization=d.get("authorization"), delegation_authority=controls["delegation_authority"]))
        need(stock+timely+late+proposed+remaining == d["_quantity"], "requisition conservation failed")
        if _allocation is not None and remaining:
            reasons.add("joint_resource_allocation")
        balance.append({"demand_id":did,"unit":d["unit"],"requested":d["_quantity"],
                        "stock_allocated":stock,"timely_inbound":timely,"late_or_overdue_inbound":late,
                        "excess_existing_order":excess,"proposed_inbound":proposed,
                        "uncovered":remaining,"on_time_shortage":remaining+late,
                        "unfilled_reasons":sorted(reasons) if remaining else []})
    need(not chosen_stock and not chosen_quotes,
         "joint allocation contains infeasible or unused selection")
    new_commit = available_budget-budget_left
    need(new_commit == sum((p["value"] for p in proposals),ZERO), "procurement cash conservation failed")
    reservations = [{"lot_id":lot.id,"opening_reserved":lot.reserved,
                      "additional_proposed_reservation":lot.available-available[lot.id],
                      "remaining_free":available[lot.id]} for lot in lots if available[lot.id]!=lot.available]
    return _hash_body({"schema":PLAN_SCHEMA,"mode":"preview","canonical":False,
                       "scope":request["scope"],"opening_period":opening,"period":period,
                       "input_hash":canonical_hash({"request":request,"demands":demands,
                                                    "supplier_offers":supplier_offers,
                                                    "controls":controls,"existing_orders":existing_orders}),
                       "opening_request_hash":canonical_hash(request),"negotiation":[{
                           "quote_id":q["raw"]["id"],"supplier":q["supplier"],"roll":q["roll"],
                           "proposed_unit_price":q["price"],"eligible":q["usable"],
                           "remaining_capacity":q["available"],"reason":q["reason"]} for q in quote_states],
                       "stock_allocations":allocations,"stock_reservations":reservations,
                       "existing_orders":existing_report,"proposed_orders":proposals,"demands":balance,
                       "funding":{"opening_free":cash.free,"operating_hold":hold,"operating_floor":floor,
                                  "existing_commitments":existing_total,"headroom":headroom,
                                  "existing_funding_gap":max(ZERO,hold+floor+existing_total-cash.free),
                                  "authorized_new_budget":budget,"available_new_budget":available_budget,
                                  "proposed_commitments":new_commit,"uncommitted_new_budget":budget_left,
                                  "restricted_and_research_used":ZERO},
                       "canonical_writes":0,"placed_orders":0,"ledger_postable":False,
                       **({} if _allocation is None else {"allocation_strategy":"joint_integer_optimizer"})})


def plan_procurement(materials_request, demands, supplier_offers, *, controls, existing_orders=()):
    """Prepare procurement proposals, never place orders.

    The explicit exact strategy uses the same joint allocation solver with
    no manufacturing demands. It requires caller-comparable positive utility
    weights and the pinned optimizer. The established priority/deadline
    greedy policy remains available (and is the dependency-free default).
    """
    with localcontext(Context(prec=64)):
        if controls.get("allocation_strategy") == "exact_integer_optimizer":
            from .economy_optimizer import plan_joint_period
            selected = plan_joint_period(materials_request,[],[],demands,supplier_offers,
                        controls=controls,procurement_weights=controls.get("procurement_weights"),
                        existing_orders=existing_orders)
            plan = dict(selected["procurement"])
            del plan["result_hash"]
            plan.update(allocation_strategy="exact_integer_optimizer",
                        allocation_objective=selected["objective"],
                        allocation_solver=selected["solver"])
            return _hash_body(plan)
        return _plan(materials_request, demands, supplier_offers, controls, existing_orders)


def _proposal(plan, order_id):
    _check_plan(plan)
    order = next((o for o in plan["proposed_orders"] if o["id"] == order_id), None)
    need(order is not None, "unknown purchase proposal")
    return order


def _confirm(plan, order_id, signed_agreement, period):
    order = _proposal(plan, order_id)
    need(period == order["order_period"] and type(period) is int,
         "agreement must match the proposed ordering period; replan otherwise")
    src = _actual(signed_agreement["source"], period)
    need(signed_agreement["purchase_id"] == order_id and
         signed_agreement["supplier"] == order["supplier"] and
         _product(signed_agreement) == _product(order) and
         signed_agreement.get("signed") is True,
         "purchase agreement identity or signature mismatch")
    need(num(signed_agreement["quantity"], positive=True) == num(order["quantity"], positive=True)
         and money(signed_agreement["unit_price"]) == money(order["unit_price"])
         and integer(signed_agreement["due_period"], "signed due period", period)==order["due_period"]
         and signed_agreement["payment_terms"] == order["payment_terms"],
         "purchase agreement terms differ from affordable proposal")
    return _hash_body(dict(zip(PRODUCT_FIELDS, _product(order)),
                      schema="tnp.economy.purchase-confirmation/1",canonical=False,
                      mode="preview",plan_hash=plan["result_hash"],id=order_id,
                      status="signed",agreement=label(signed_agreement["agreement"]),
                      supplier=order["supplier"],demand_id=order["demand_id"],
                      quantity=order["quantity"],remaining_quantity=order["quantity"],
                      unit_price=order["unit_price"],due_period=order["due_period"],
                      payment_terms=order["payment_terms"],authorization=order.get("authorization"),
                      source=src,order_period=period,
                      agreement_hash=canonical_hash(signed_agreement),
                      outstanding_commitment=order["value"],ledger_postable=False))


def confirm_procurement_order(plan, order_id, signed_agreement, *, period):
    """Record a separately evidenced exact signed purchase, retaining its price
    in cash commitments. No stock, payment, or canonical state is changed.
    """
    with localcontext(Context(prec=64)):
        return _confirm(plan, order_id, signed_agreement, period)


def _receipt_event(plan, order_id, signed_order, receipts, period):
    # Hashes protect against drift, not source spoofing. The GM authenticates
    # referenced agreement, assay and payment through the upstream source gate.
    order = _proposal(plan, order_id)
    need(signed_order["schema"] == "tnp.economy.purchase-confirmation/1"
         and signed_order["plan_hash"] == plan["result_hash"] and signed_order["id"] == order_id
         and signed_order["result_hash"] == canonical_hash({k:v for k,v in signed_order.items() if k!="result_hash"})
         and signed_order["canonical"] is False and signed_order["status"] == "signed"
         and signed_order["supplier"] == order["supplier"] and _product(signed_order) == _product(order)
         and signed_order["quantity"] == order["quantity"] and signed_order["unit_price"] == order["unit_price"]
         and signed_order["due_period"] == order["due_period"] and
         signed_order["order_period"] == order["order_period"],
         "invalid or drifted signed purchase")
    _actual(signed_order["source"],order["order_period"])
    period = integer(period, "receipt period", order["order_period"])
    quantity = num(order["quantity"], positive=True)
    price = money(order["unit_price"])
    checked = _rows(receipts, "purchase receipt")
    # Whole supplied receipt history of this proposal; derive cumulative
    # accepted quantity, costs, and balance without emitting historical events.
    docs = set()
    accepted_total = ZERO
    paid_total = ZERO
    events = []
    agreement = label(signed_order["agreement"])
    carry_source = signed_order["source"]
    for r in sorted(checked,key=lambda r:(r["period"],r["id"])):
        at = integer(r["period"], "receipt period", order["order_period"], period)
        _actual(r["source"], at)
        need(r["purchase_id"] == order_id and r["supplier"] == order["supplier"]
             and _product(r) == _product(order), "purchase delivery identity mismatch")
        need(r["agreement"] == agreement, "purchase agreement changed")
        carry_source = r["source"]
        need(money(r["unit_price"]) == price, "delivery price differs from signed price")
        for k in ("delivery_receipt", "quality_receipt"):
            doc = (k,label(r[k]));need(doc not in docs, "duplicate purchase documentation");docs.add(doc)
        accepted = num(r["accepted"], "accepted delivery quantity")
        rejected = num(r["rejected"], "rejected delivery quantity")
        need(accepted+rejected > ZERO and accepted_total+accepted+rejected <= quantity,
             "purchase delivery exceeds remaining order")
        if rejected:
            need(r.get("rejected_disposition") == "returned_to_supplier",
                 "rejects require documented return to supplier")
            doc=("return_receipt",label(r["return_receipt"]));need(doc not in docs,"duplicate return receipt");docs.add(doc)
        paid = money(r["paid"], "cleared purchase payment")
        need(paid == accepted*price, "accepted purchase not settled at signed unit price")
        if paid:
            doc=("payment_receipt",label(r["payment_receipt"]));need(doc not in docs,"duplicate purchase payment");docs.add(doc)
        accepted_total += accepted
        paid_total += paid
        if at == period and accepted > ZERO:
            lid = "purchased-"+canonical_hash({"supplier":order["supplier"],"delivery_receipt":r["delivery_receipt"]})
            lot = dict(zip(PRODUCT_FIELDS,_product(order)),id=lid,flow="IN",
                       renewable=False,living=False,reserved="0",quantity=str(accepted),
                       source=r["source"])
            events.append(dict(id=lid,op="receipt",source=r["source"],lot=lot,
                               payer=order["owner"],cost=str(paid),purchase_id=order_id,
                               supplier=order["supplier"],unit_price=order["unit_price"],
                               authorization=order.get("authorization"),
                               agreement=agreement,delivery_receipt=r["delivery_receipt"],
                               quality_receipt=r["quality_receipt"],
                               payment_receipt=r.get("payment_receipt")))
    remain = quantity-accepted_total
    need(paid_total+remain*price == quantity*price, "purchase commitment conservation failed")
    # The last observed receipt or the signature is the source of the
    # outstanding state. A later checkpoint with no receipt requires an
    # explicitly refreshed source before plan_procurement accepts the carry.
    carry = dict(signed_order,remaining_quantity=remain,source=carry_source,
                 outstanding_commitment=remain*price) if remain else None
    if carry: carry.pop("result_hash")
    return _hash_body({"schema":"tnp.economy.purchase-reconciliation/1","mode":"preview",
                       "canonical":False,"plan_hash":plan["result_hash"],"order_id":order_id,
                       "confirmation_hash":signed_order["result_hash"],
                       "receipt_history_hash":canonical_hash(checked),"period":period,
                       "agreement":agreement,"accepted_total":accepted_total,"paid_total":paid_total,
                       "remaining_quantity":remain,"outstanding_commitment":remain*price,
                       "carried_order":carry,"events":events,"ledger_postable":False})


def preview_procurement_receipt(plan, order_id, receipts, *, signed_order, period):
    """Reconcile the complete order-specific observed receipt history.

    Emit this period's accepted-and-paid materials receipt events only. The
    materials store's event-ID guard rejects a second application. For actual
    procurement across orders, reconcile using the complete source histories;
    this pure function does not authenticate receipts or post purchases.
    """
    with localcontext(Context(prec=64)):
        return _receipt_event(plan, order_id, signed_order, receipts, period)


def reconcile_procurement_period(plan, signed_orders, receipt_histories, materials_request, *, period):
    """Preview all of this plan's signed orders against one materials checkpoint.

    Supply *every* signed order's complete receipt history (empty if no receipt).
    Cross-order duplicates and aggregate payment/stock errors fail the whole run.
    Caller must obtain the current checkpoint and authenticate document history;
    repeat applications of these deterministic event IDs are rejected by the
    existing append-only materials store.
    """
    with localcontext(Context(prec=64)):
        _check_plan(plan)
        orders = _rows(signed_orders, "signed orders")
        need(isinstance(receipt_histories, dict) and set(receipt_histories)=={o["id"] for o in orders},
             "one complete receipt history required for every signed order")
        need(len({o["agreement"] for o in orders}) == len(orders), "duplicate supplier agreement")
        need(materials_request["scope"] == plan["scope"]
             and materials_request["schema"] == SCHEMA and materials_request["mode"] == "preview"
             and materials_request["opening_period"]+1 == period
             and len(materials_request["periods"]) == 1
             and materials_request["periods"][0]["period"] == period
             and not materials_request["periods"][0]["events"]
             and not materials_request.get("recurring"), "reconciliation requires one empty checkpoint")
        _actual(materials_request["opening_source"], period-1)
        docs=set()
        for history in receipt_histories.values():
            for r in _rows(history, "receipt history"):
                for key in ("id","delivery_receipt","quality_receipt","payment_receipt","return_receipt"):
                    if r.get(key) is not None:
                        doc=(key,label(r[key]));need(doc not in docs,"duplicate cross-order purchase receipt");docs.add(doc)
        reconciled = [_receipt_event(plan,o["id"],o,receipt_histories[o["id"]],period) for o in orders]
        events = [e for r in reconciled for e in r["events"]]
        remaining_commitment = sum((money(r["outstanding_commitment"]) for r in reconciled),ZERO)
        spending = sum((money(e["cost"]) for e in events),ZERO)
        cash = Cash.parse(materials_request["cash"])
        floor = money(plan["funding"]["operating_floor"])
        hold = money(materials_request["periods"][0]["close"]["hold"])
        other_commitments = money(plan["funding"]["existing_commitments"])
        need(spending+remaining_commitment+other_commitments <= max(ZERO,cash.free-floor-hold),
             "reconciled purchase payment and remaining commitments exceed operating headroom")
        execution=deepcopy(materials_request)
        execution["periods"][0]["events"]=events
        execution["periods"][0]["close"]["protected_operating"]=str(floor+remaining_commitment+other_commitments)
        verified=run_materials(execution)
        return _hash_body({"schema":"tnp.economy.procurement-period/1","canonical":False,"mode":"preview",
                           "plan_hash":plan["result_hash"],"period":period,
                           "purchase_reconciliations":reconciled,"paid":spending,
                           "outstanding_commitments":remaining_commitment,"other_commitments_protected":other_commitments,"events":events,
                           "request":execution,"materials_result":verified,"ledger_postable":False})


def derive_procurement_demands(materials_request, rules, *, existing_orders=()):
    """Generate requisitions from authorized reorder points or approved batches.

    A reorder target is a stock-holding requirement (not a consumption
    forecast); existing available stock and timely inbound count toward it.
    A production input is confirmed integer batches times a qualified
    exact per-batch requirement. No arbitrary default thresholds or coefficients.
    Overlapping reorder/production rules for the same product would require a
    time-phased inventory policy and are rejected rather than double-counted.
    """
    with localcontext(Context(prec=64)):
        opening = integer(materials_request["opening_period"], "opening period")
        period = opening+1
        _actual(materials_request["opening_source"],opening)
        registry=MaterialRegistry(materials_request["registry"],opening,"preview")
        run_materials(materials_request)
        existing = _rows(existing_orders,"existing purchase")
        rules = _rows(rules,"requisition rule")
        kinds = {}
        lots=[Lot.parse(l,opening,"preview") for l in materials_request["opening_lots"]]
        output=[]
        for r in rules:
            _actual(r["source"],opening)
            prod=_registry_product(r,registry,opening)
            need(r["owner"] in materials_request["eligible_owners"] and r.get("confirmed") is True,
                 "requisition rule requires confirmed eligible owner")
            label(r["rule_authority"])
            kind=r["kind"]
            need(kind in {"reorder_point","production_input"},"unsupported procurement demand rule")
            if prod in kinds:
                need(kinds[prod] == kind == "production_input","overlapping stock-holding and production rules")
            kinds[prod]=kind
            deadline=integer(r["need_by"],"need-by period",period)
            priority=integer(r["priority"],"requisition priority",1,100)
            price=money(r["maximum_unit_price"],"requisition ceiling")
            if kind=="reorder_point":
                trigger=num(r["reorder_point"],"reorder point")
                quantity=num(r["target_quantity"],"stock target",positive=True)
                need(trigger<quantity,"reorder point must be strictly below target")
                free=ZERO
                for lot in lots:
                    if tuple(getattr(lot,k) for k in PRODUCT_FIELDS)==prod and not lot.living and lot.available:
                        _actual(lot.source,opening)
                        free+=lot.available
                inbound=ZERO
                for o in existing:
                    if o["demand_id"]==r["id"]:
                        need(_registry_product(o,registry,opening)==prod and o["status"] in {"signed","cancelled","defaulted"},
                             "reorder inbound mismatches qualified product")
                        _actual(o["source"],opening)
                        arrival=integer(o["due_period"],"inbound due period")
                        if o["status"]=="signed" and period<=arrival<=deadline:
                            inbound+=num(o["remaining_quantity"],"inbound remainder",positive=True)
                if free+inbound>trigger:
                    continue
            else:
                label(r["production_order"]);label(r["recipe"]);label(r["qualification"])
                quantity=num(r["per_batch"],"qualified per-batch requirement",positive=True)*integer(
                    r["confirmed_batches"],"confirmed batches",1)
                num(str(quantity),"production input requirement",positive=True)
            output.append(dict(zip(PRODUCT_FIELDS,prod),id=r["id"],confirmed=True,quantity=quantity,
                               maximum_unit_price=price,need_by=deadline,priority=priority,
                               source=r["source"],authorization=r.get("authorization"),
                               derived_rule_kind=kind,rule_hash=canonical_hash(r)))
        return json_safe(output)


def plan_procurement_from_rules(materials_request, rules, supplier_offers, *, controls, existing_orders=()):
    """Source rule -> autonomous requisitions -> purchase proposal."""
    demands=derive_procurement_demands(materials_request,rules,existing_orders=existing_orders)
    return plan_procurement(materials_request,demands,supplier_offers,controls=controls,
                            existing_orders=existing_orders)
