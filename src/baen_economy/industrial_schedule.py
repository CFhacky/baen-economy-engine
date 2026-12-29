"""Prospective industrial/WIP schedule, not a materials request or posting API.

The existing materials engine validates the one actual opening. Everything
after that boundary is a conditional product-bucket forecast. No purchases,
receipts, invoices, ledger events, revenue or campaign clock advances are
emitted. All quantities/costs after solver selection are checked as Decimals.
"""
from __future__ import annotations

from collections import defaultdict
from copy import deepcopy
from decimal import Context, Decimal, localcontext
from math import isfinite

from . import production_planner
from .industrial_registry import MaterialRegistry
from .materials import (Cash, Lot, MaterialsError, SCHEMA as MATERIALS_SCHEMA,
                        ZERO, evidence, integer, label, money, need, num,
                        run_materials)
from .operator_codec import canonical_hash, json_safe
from .source_values import ACTUAL_AUTHORITIES, AuthorityClass, EvidenceLayer

SCHEMA = "tnp.economy.industrial-schedule/1"
RESULT_SCHEMA = "tnp.economy.industrial-schedule-result/1"
ONE = Decimal(1)
PRODUCT_FIELDS = ("owner", "site", "family", "unit", "grade", "release")
MAX_PERIODS = 36
MAX_COLUMNS = 3000
MAX_ROWS = 12000
MAX_ITEMS = 1000


def _fields(row, required, optional=()):
    need(type(row) is dict, "industrial row must be an object")
    need(set(required) <= row.keys() <= set(required) | set(optional),
         "missing or unknown industrial field")


def _list(rows, name):
    need(type(rows) is list and len(rows) <= MAX_ITEMS, f"invalid {name} list")
    return rows


def _unique(rows, name, key="id"):
    rows = _list(rows, name)
    out = {}
    for row in rows:
        k = label(row[key])
        need(k not in out, f"duplicate {name} identity")
        out[k] = row
    return dict(sorted(out.items()))


def _actual(src, opening):
    evidence(src, opening, "preview")
    need(AuthorityClass(src["authority"]) in ACTUAL_AUTHORITIES
         and src["layer"] == EvidenceLayer.CURRENT_ACTUAL
         and src["period"] == opening, "industrial opening requires current actual evidence")


def _scenario(src, opening):
    evidence(src, opening, "preview")
    need(src["period"] == opening
         and src["authority"] in {AuthorityClass.PROJECTION, AuthorityClass.TECHNICAL_DESIGN}
         and src["layer"] in {EvidenceLayer.FORWARD_SCENARIO, EvidenceLayer.PROJECTION, EvidenceLayer.TECHNICAL_DESIGN},
         "industrial forecast requires explicit opening-dated scenario evidence")


def _basis(src, opening):
    evidence(src, opening, "preview")
    if src["layer"] == EvidenceLayer.CURRENT_ACTUAL:
        _actual(src, opening)
    else:
        _scenario(src, opening)


def _product(row, registry, owners, src, opening):
    """Validate exact identity/registry/flow. Only released, nonliving material."""
    _fields(row, (*PRODUCT_FIELDS, "flow"), ("authorization",))
    k = tuple(label(row[x]) for x in PRODUCT_FIELDS)
    need(k[0] in owners, "industrial product outside eligible-owner perimeter")
    need(k[4] in {"G1", "G2", "G3", "G4"} and k[5] in {"C0", "C1", "C2"},
         "industrial product must be qualified released nonliving material")
    if k[5] == "C2":
        label(row["authorization"])
    elif "authorization" in row:
        label(row["authorization"])
    # The product bucket does not invent lot IDs or physical stock; a zero
    # quantity shape check is only used to apply the existing registry rules.
    shape = Lot.parse(dict({x: row[x] for x in (*PRODUCT_FIELDS, "flow")},
                          id="industrial-validation-only", renewable=False,
                          living=False, quantity="0", reserved="0", source=src),
                      opening, "preview")
    registry.validate(shape)
    return k


def _resource(row):
    return tuple(label(row[x]) for x in ("site", "resource", "unit"))


def _multiple(q, step, message):
    count = int(q // step)
    need(Decimal(count) * step == q and 0 <= count <= production_planner.MAX_COEFFICIENT,
         message)
    return count


def _stock(rows, registry, owners, opening):
    stock, lots = defaultdict(Decimal), []
    for row in rows:
        lot = Lot.parse(row, opening, "preview")
        _actual(lot.source, opening)
        registry.validate(lot)
        need(lot.owner in owners, "opening lot outside industrial perimeter")
        if lot.living or lot.release not in {"C0", "C1", "C2"} or not lot.available:
            continue
        k = tuple(getattr(lot, x) for x in PRODUCT_FIELDS)
        stock[k] += lot.available
        lots.append({"lot_id": lot.id, "product": dict(zip(PRODUCT_FIELDS, k)),
                     "quantity": lot.quantity, "reserved": lot.reserved,
                     "available": lot.available, "source": lot.source})
    return stock, lots


def _materials(r):
    need(type(r) is dict and r.get("schema") == MATERIALS_SCHEMA and r.get("mode") == "preview",
         "industrial schedule requires a materials preview opening")
    opening = integer(r["opening_period"], "opening period")
    periods = r["periods"]
    need(type(periods) is list and len(periods) == 1
         and periods[0]["period"] == opening + 1 and not periods[0]["events"]
         and not r.get("recurring"), "industrial schedule requires one empty future materials period")
    _actual(r["opening_source"], opening)
    _actual(r["policy_source"], opening)
    # Exercising the independent materials calculator validates lots, cash,
    # contract opening, policy, and the supplied opening-period registers.
    validated = run_materials(r)
    owners = set(r["eligible_owners"])
    registry = MaterialRegistry(r["registry"], opening, "preview")
    for row in registry.rows.values():
        if row["status"] == "qualified":
            _actual(row["source"], opening)
    stock, lots = _stock(r["opening_lots"], registry, owners, opening)
    close = periods[0]["close"]
    # Do not allow the nominally empty opening event envelope to smuggle
    # research spend, commitments, profit, etc. into the forecast's boundary.
    need(all(money(close.get(k, "0")) == ZERO
             for k in ("research_spend", "new_commitment", "named_profit")),
         "industrial opening must not schedule independent future cash actions")
    return opening, owners, registry, stock, lots, Cash.parse(r["cash"]), validated["periods"][0]["parent_hash"]


def _validate(r, s):
    _fields(s, ("schema", "source", "periods", "recipes", "offers", "demands",
                "opening_wip", "opening_orders", "other_opening_claims",
                "purchase_controls"))
    need(s["schema"] == SCHEMA, "invalid industrial schedule schema")
    opening, owners, registry, stock, lots, cash, opening_hash = _materials(r)
    _scenario(s["source"], opening)
    raw_periods = _list(s["periods"], "industrial period")
    need(1 <= len(raw_periods) <= MAX_PERIODS, "invalid industrial horizon")
    periods = tuple(range(opening + 1, opening + len(raw_periods) + 1))
    caps, holds, floors, period_sources = {}, {}, {}, {}
    for t, row in zip(periods, raw_periods):
        _fields(row, ("period", "source", "operating_hold", "operating_floor", "resources"))
        need(integer(row["period"], "schedule period") == t, "nonconsecutive industrial schedule")
        _scenario(row["source"], opening)
        period_sources[t] = row["source"]
        h, f = money(row["operating_hold"]), money(row["operating_floor"])
        holds[t], floors[t] = h, f
        for cap in _list(row["resources"], "period resource"):
            _fields(cap, ("site", "resource", "unit", "capacity"))
            k = _resource(cap)
            need((t, k) not in caps, "duplicate shared resource capacity")
            caps[(t, k)] = num(cap["capacity"])
    close = r["periods"][0]["close"]
    base_floor = money(close.get("protected_operating", "0"))
    need(holds[periods[0]] >= money(close["hold"])
         and all(f >= base_floor for f in floors.values()),
         "forecast cannot reduce sourced opening cash protection")
    last = periods[-1]
    recipes = {}
    for rid, row in _unique(s["recipes"], "recipe").items():
        _fields(row, ("id", "site", "owner", "source", "qualification", "duration",
                      "cost_per_batch", "inputs", "outputs", "phases", "starts"))
        _basis(row["source"], opening)
        label(row["qualification"])
        owner, site = label(row["owner"]), label(row["site"])
        need(owner in owners, "recipe owner outside industrial perimeter")
        duration = integer(row["duration"], "production duration", 1, MAX_PERIODS)
        cost = money(row["cost_per_batch"])
        sides = {}
        for side in ("inputs", "outputs"):
            amounts = defaultdict(Decimal)
            raw_lines = _list(row[side], "recipe " + side)
            need(bool(raw_lines), "recipe requires input and output material")
            for line in raw_lines:
                _fields(line, ("product", "per_batch"))
                k = _product(line["product"], registry, owners, row["source"], opening)
                if side == "outputs":
                    need(line["product"]["flow"] in {"FG", "PR", "BY", "W"},
                         "recipe output requires finished/intermediate/byproduct/waste classification")
                need(k[:2] == (owner, site), "recipe cannot mix owners/sites or invent transport")
                amounts[k] += num(line["per_batch"], side + " coefficient", positive=True)
            sides[side] = dict(amounts)
        phases = {}
        raw_phases = _list(row["phases"], "recipe phase")
        need(len(raw_phases) == duration, "one explicit resource phase per production interval required")
        for offset, phase in enumerate(raw_phases):
            _fields(phase, ("offset", "resources"))
            need(integer(phase["offset"], "phase offset") == offset, "invalid recipe phase order")
            amounts = {}
            for req in _list(phase["resources"], "phase resource"):
                _fields(req, ("site", "resource", "unit", "per_batch"))
                k = _resource(req)
                need(k[0] == site and k not in amounts, "duplicate/foreign recipe phase resource")
                amounts[k] = num(req["per_batch"], "phase coefficient", positive=True)
            phases[offset] = amounts
        starts = {}
        for w in _list(row["starts"], "recipe starts"):
            _fields(w, ("period", "max_batches"))
            t = integer(w["period"], "start period")
            need(t in periods and t not in starts, "duplicate/outside-horizon recipe start")
            starts[t] = integer(w["max_batches"], "start cap", 0, production_planner.MAX_COEFFICIENT)
            # Starts which would finish after the horizon remain explicit but
            # disabled: no speculative terminal value or unbudgeted future use.
            if t + duration <= last:
                for offset, requirements in phases.items():
                    need(all((t + offset, k) in caps for k in requirements),
                         "missing declared industrial resource capacity")
        recipes[rid] = dict(raw=row, duration=duration, cost=cost, phases=phases,
                            starts=starts, **sides)

    fixed_use, fixed_inflow = defaultdict(Decimal), defaultdict(Decimal)
    obligation_ids, obligations = set(), []
    opening_wip = {}
    def obligation(oid, amount, kind, source):
        need(oid not in obligation_ids, "duplicate opening obligation identity")
        obligation_ids.add(oid)
        obligations.append({"id": oid, "kind": kind, "protected_value": amount, "source": source})

    for wid, row in _unique(s["opening_wip"], "opening WIP").items():
        _fields(row, ("id", "recipe_id", "batches", "started_period", "source",
                      "inputs_already_issued", "remaining_cost_per_batch", "completion_assumption"))
        _actual(row["source"], opening)
        _scenario(row["completion_assumption"], opening)
        need(row["inputs_already_issued"] is True, "opening WIP inputs must already be accounted")
        rid = label(row["recipe_id"])
        need(rid in recipes, "opening WIP requires qualified explicit recipe")
        recipe = recipes[rid]
        _actual(recipe["raw"]["source"], opening)
        batches = integer(row["batches"], "opening WIP batch count", 1, production_planner.MAX_COEFFICIENT)
        started = integer(row["started_period"], "WIP start", 0, opening)
        complete = started + recipe["duration"]
        need(complete > opening, "completed WIP is not opening work-in-progress")
        obligation(wid, money(str(money(row["remaining_cost_per_batch"]) * batches)),
                   "unfinished_production", row["source"])
        for offset, req in recipe["phases"].items():
            t = started + offset
            if t in periods:
                for k, amount in req.items():
                    need((t, k) in caps, "opening WIP lacks declared remaining resource capacity")
                    fixed_use[(t, k)] += amount * batches
        if complete in periods:
            for k, amount in recipe["outputs"].items():
                fixed_inflow[(complete, k)] += batches * amount
        opening_wip[wid] = (rid, started, complete, batches, row)
    for key, used in fixed_use.items():
        need(used <= caps[key], "opening WIP exceeds shared resource capacity")

    opening_orders = {}
    agreements = set()
    for oid, row in _unique(s["opening_orders"], "opening purchase").items():
        _fields(row, ("id", "agreement", "status", "supplier", "source", "product",
                      "remaining_quantity", "unit_price", "expected_arrival_period", "general_stock"),
                ("delivery_assumption",))
        _actual(row["source"], opening)
        need(row["status"] == "signed", "opening purchase requires signed actual obligation")
        need(row["general_stock"] is True,
             "dedicated signed purchase requires separate target-specific reconciliation")
        agreement = label(row["agreement"])
        need(agreement not in agreements, "duplicate signed purchase agreement")
        agreements.add(agreement)
        label(row["supplier"])
        k = _product(row["product"], registry, owners, row["source"], opening)
        qty = num(row["remaining_quantity"], "remaining signed quantity", positive=True)
        cost = money(str(money(row["unit_price"]) * qty), "signed commitment")
        obligation(oid, cost, "signed_purchase", row["source"])
        arrival = row["expected_arrival_period"]
        if arrival is not None:
            integer(arrival, "assumed arrival", opening + 1)
            _scenario(row["delivery_assumption"], opening)
            if arrival in periods:
                fixed_inflow[(arrival, k)] += qty
        else:
            need("delivery_assumption" not in row, "undated receipt cannot have a delivery assumption")
        opening_orders[oid] = (k, qty, arrival, row)
    for oid, row in _unique(s["other_opening_claims"], "other opening claim").items():
        _fields(row, ("id", "source", "value"))
        _actual(row["source"], opening)
        obligation(oid, money(row["value"]), "other_opening_claim", row["source"])
    protected = sum((x["protected_value"] for x in obligations), ZERO)
    available = {}
    hold_total = ZERO
    for t in periods:
        hold_total += holds[t]
        available[t] = cash.free - protected - hold_total - floors[t]
        need(available[t] >= ZERO, "opening claims and operating holds/floor create funding gap")

    controls = s["purchase_controls"]
    _fields(controls, ("source", "budget", "max_order_value", "supplier_caps"))
    _basis(controls["source"], opening)
    purchase_budget, order_cap = money(controls["budget"]), money(controls["max_order_value"])
    supplier_caps = {}
    for row in _list(controls["supplier_caps"], "supplier cap"):
        _fields(row, ("supplier", "max_commitment"))
        name = label(row["supplier"])
        need(name not in supplier_caps, "duplicate supplier commitment cap")
        supplier_caps[name] = money(row["max_commitment"])

    offers = {}
    supply_ids = set()
    for qid, row in _unique(s["offers"], "offer").items():
        _fields(row, ("id", "supplier", "supply_id", "source", "product", "unit_price", "available_quantity",
                      "increment", "minimum_quantity", "windows", "net_of_existing_orders",
                      "supplier_eligibility_basis"))
        _basis(row["source"], opening)
        need(row["net_of_existing_orders"] is True, "offer capacity must be net of existing signed orders")
        label(row["supplier_eligibility_basis"])
        supplier = label(row["supplier"])
        supply = (supplier, label(row["supply_id"]))
        need(supply not in supply_ids, "duplicate offer supply identity")
        supply_ids.add(supply)
        need(supplier in supplier_caps, "offer requires explicit supplier commitment cap")
        k = _product(row["product"], registry, owners, row["source"], opening)
        step = num(row["increment"], "purchase increment", positive=True)
        maximum = num(row["available_quantity"], "offer cap")
        minimum = num(row["minimum_quantity"], "minimum order quantity", positive=True)
        cost = money(str(num(row["unit_price"], "quoted unit price") * step), "quoted cost per increment")
        upper, low = _multiple(maximum, step, "unrepresentable offer quantity"), _multiple(minimum, step, "unrepresentable minimum purchase")
        need(low <= upper, "minimum order exceeds whole offer")
        windows = {}
        for win in _list(row["windows"], "offer windows"):
            _fields(win, ("period", "arrival_period", "max_quantity", "delivery_assumption"))
            t = integer(win["period"], "purchase period")
            need(t in periods and t not in windows, "duplicate/outside-horizon offer window")
            arrival = integer(win["arrival_period"], "conditional arrival", t + 1)
            _scenario(win["delivery_assumption"], opening)
            limit = _multiple(num(win["max_quantity"]), step, "unrepresentable offer window cap")
            need(limit <= upper, "offer window exceeds whole offer")
            if cost:
                limit = min(limit, int(order_cap // cost))
            windows[t] = (arrival, limit, win["delivery_assumption"])
        offers[qid] = dict(raw=row, supplier=supplier, product=k, step=step, cost=cost,
                           max=upper, minimum=low, windows=windows)

    demands = {}
    for did, row in _unique(s["demands"], "target").items():
        _fields(row, ("id", "kind", "source", "product", "quantity", "increment", "earliest_period",
                      "need_by", "utility_per_unit", "minimum_fulfillment", "net_of_existing_allocations"))
        if row["kind"] == "confirmed_net":
            _actual(row["source"], opening)
        else:
            need(row["kind"] == "forecast_target", "invalid target authority")
            _scenario(row["source"], opening)
        need(row["net_of_existing_allocations"] is True, "target must be net of existing allocations")
        k = _product(row["product"], registry, owners, row["source"], opening)
        step = num(row["increment"], "dispatch increment", positive=True)
        q = _multiple(num(row["quantity"]), step, "unrepresentable target")
        low = _multiple(num(row["minimum_fulfillment"]), step, "unrepresentable minimum target")
        need(low <= q, "minimum target exceeds target quantity")
        early = integer(row["earliest_period"], "earliest allocation", periods[0], last)
        due = integer(row["need_by"], "target deadline", early, last)
        utility = num(row["utility_per_unit"], "comparable target utility", positive=True) * step
        demands[did] = dict(raw=row, product=k, step=step, max=q, min=low,
                            early=early, due=due, utility=utility)

    return dict(opening=opening, opening_hash=opening_hash, periods=periods,
                stock=stock, lots=lots, cash=cash, caps=caps, holds=holds,
                floors=floors, period_sources=period_sources, recipes=recipes, opening_wip=opening_wip,
                opening_orders=opening_orders, obligations=obligations,
                protected=protected, available=available, fixed_use=fixed_use,
                fixed_inflow=fixed_inflow, offers=offers, demands=demands,
                purchase_budget=purchase_budget, supplier_caps=supplier_caps)


def _model(data):
    """Sparse, exact cumulative stock, resource, budget and demand rows."""
    periods = data["periods"]
    cols, rows = [], {}
    def row(k, rhs):
        need(k not in rows, "duplicate industrial constraint")
        need(len(rows) < MAX_ROWS, "industrial model exceeds row limit")
        rows[k] = [rhs, {}]
    def col(key, upper, use, *, utility=ZERO, cost=ZERO, activity=ZERO):
        if not upper:
            return
        need(len(cols) < MAX_COLUMNS, "industrial model exceeds variable limit")
        idx = len(cols)
        cols.append(dict(key=key, upper=upper, utility=utility, cost=cost, activity=activity))
        for k, v in use.items():
            if v:
                rows[k][1][idx] = v

    products = set(data["stock"])
    for recipe in data["recipes"].values():
        products.update(recipe["inputs"]); products.update(recipe["outputs"])
    products.update(offer["product"] for offer in data["offers"].values())
    products.update(demand["product"] for demand in data["demands"].values())
    products.update(k for _, k in data["fixed_inflow"])
    for k in sorted(products):
        opening = data["stock"].get(k, ZERO)
        for t in periods:
            opening += data["fixed_inflow"].get((t, k), ZERO)
            row(("stock", t, k), opening)
    for t in periods:
        row(("cash", t), data["available"][t])
    for tk, cap in sorted(data["caps"].items()):
        row(("capacity", *tk), cap - data["fixed_use"].get(tk, ZERO))
    row(("purchase_budget",), data["purchase_budget"])
    for sid, limit in sorted(data["supplier_caps"].items()):
        row(("supplier", sid), limit)
    for qid, offer in data["offers"].items():
        row(("offer", qid), Decimal(offer["max"]))
    for did, demand in data["demands"].items():
        row(("target", did), Decimal(demand["max"]))
        if demand["min"]:
            row(("target_min", did), -Decimal(demand["min"]))

    last = periods[-1]
    for rid, recipe in data["recipes"].items():
        for t, limit in sorted(recipe["starts"].items()):
            completion = t + recipe["duration"]
            if not limit or completion > last:
                continue
            use = defaultdict(Decimal)
            for p in periods:
                if p >= t:
                    use[("cash", p)] += recipe["cost"]
                    for k, amount in recipe["inputs"].items():
                        use[("stock", p, k)] += amount
                if p >= completion:
                    for k, amount in recipe["outputs"].items():
                        use[("stock", p, k)] -= amount
            for offset, req in recipe["phases"].items():
                for k, amount in req.items():
                    use[("capacity", t + offset, k)] += amount
            col(("start", rid, t), limit, use, cost=recipe["cost"], activity=ONE)
    for qid, offer in data["offers"].items():
        for t, (arrival, limit, _) in sorted(offer["windows"].items()):
            if limit < offer["minimum"] or arrival > last:
                continue
            use = defaultdict(Decimal)
            for p in periods:
                if p >= t:
                    use[("cash", p)] += offer["cost"]
                if p >= arrival:
                    use[("stock", p, offer["product"])] -= offer["step"]
            use[("purchase_budget",)] = offer["cost"]
            use[("supplier", offer["supplier"])] = offer["cost"]
            use[("offer", qid)] = ONE
            # Each activated window meets its own minimum order quantity.
            if offer["minimum"] > 1:
                hi, lo = ("order_max", qid, t), ("order_min", qid, t)
                row(hi, ZERO); row(lo, ZERO)
                col(("order_activation", qid, t), 1,
                    {hi: -Decimal(limit), lo: Decimal(offer["minimum"])})
                use[hi] = ONE; use[lo] = -ONE
            col(("purchase", qid, t), limit, use, cost=offer["cost"], activity=ONE)
    for did, demand in data["demands"].items():
        for t in periods:
            if not demand["early"] <= t <= demand["due"]:
                continue
            use = {("stock", p, demand["product"]): demand["step"] for p in periods if p >= t}
            use[("target", did)] = ONE
            if demand["min"]:
                use[("target_min", did)] = -ONE
            col(("allocate", did, t), demand["max"], use, utility=demand["utility"], activity=ONE)
    return cols, rows


def _solve(cols, rows):
    scipy, milp, Bounds, LinearConstraint, np = production_planner._solver()
    from scipy.sparse import coo_array

    def exact_check(counts, model_rows):
        for key, (rhs, coeff) in model_rows.items():
            need(sum((coeff[i] * counts[i] for i in coeff), ZERO) <= rhs,
                 f"industrial solver violated exact constraint {key[0]}")

    if not cols:
        need(all(rhs >= ZERO for rhs, coeff in rows.values()), "industrial schedule infeasible with no eligible decisions")
        exact_check([], rows)
        return [], ZERO, ZERO, scipy.__version__
    n = len(cols)
    bounds = Bounds(np.zeros(n), np.asarray([c["upper"] for c in cols], dtype=float))
    utility = [c["utility"] for c in cols]
    cost = [c["cost"] for c in cols]
    activity = [c["activity"] for c in cols]

    def encode(objective, model_rows):
        rr, cc, values, upper = [], [], [], []
        for key, (rhs, coeff) in model_rows.items():
            idx = sorted(i for i,v in coeff.items() if v)
            if key[0] in {"utility", "cost"} and idx:
                # Exact objective locks are not capacity bounds.
                encoded = production_planner._integer_row([coeff[i] for i in idx] + [rhs])
            else:
                encoded = production_planner._upper_row([coeff[i] for i in idx],rhs,[cols[i]["upper"] for i in idx])
            if encoded is None:
                continue
            index = len(upper)
            for i, val in zip(idx, encoded[:-1]):
                if val:
                    rr.append(index); cc.append(i); values.append(val)
            upper.append(encoded[-1])
        mat = coo_array((np.asarray(values, dtype=float),
                         (np.asarray(rr, dtype=np.int32), np.asarray(cc, dtype=np.int32))),
                        shape=(len(upper), n)).tocsc()
        result = milp(c=np.asarray(production_planner._integer_row(objective), dtype=float),
                      integrality=np.ones(n, dtype=int), bounds=bounds,
                      constraints=LinearConstraint(mat, -np.inf, np.asarray(upper, dtype=float)) if upper else None,
                      options=dict(production_planner.SOLVER_OPTIONS))
        need(result.success and result.status == 0 and result.x is not None,
             "industrial schedule infeasible or upstream optimizer did not establish optimum")
        need(len(result.x) == n, "invalid industrial optimizer solution size")
        counts = []
        for value, c in zip(result.x, cols):
            need(isfinite(value) and abs(value - round(value)) <= 1e-7
                 and 0 <= round(value) <= c["upper"], "invalid integer industrial allocation")
            counts.append(round(value))
        exact_check(counts, model_rows)
        return counts

    def objective_value(counts, coeff):
        return sum((n * c for n, c in zip(counts, coeff)), ZERO)

    def lock(model_rows, key, coeff, value):
        # Add the exact equality as an opposite pair of bounded rows, each
        # integerized from the original decimals + its achieved value.
        use = {i: v for i, v in enumerate(coeff) if v}
        model_rows[(key, "+")] = [value, use]
        model_rows[(key, "-")] = [-value, {i: -v for i, v in use.items()}]

    counts = encode([-v for v in utility], rows)
    optimum = objective_value(counts, utility)
    second_rows = dict(rows)
    lock(second_rows, "utility", utility, optimum)
    cheapest = encode(cost, second_rows)
    price = objective_value(cheapest, cost)
    need(price <= objective_value(counts, cost), "cost objective degraded")
    lock(second_rows, "cost", cost, price)
    # Third objective removes purposeless zero-cost activity without changing
    # optimal utility or cost. It is a tie-break, not a claimed utility unit.
    selected = encode(activity, second_rows)
    need(objective_value(selected, utility) == optimum and objective_value(selected, cost) == price,
         "industrial tie-break changed prior objectives")
    return selected, optimum, price, scipy.__version__


def _product_amounts(values):
    return [{"product": dict(zip(PRODUCT_FIELDS, k)), "quantity": q}
            for k, q in sorted(values.items()) if q]


def _reconcile(data, cols, counts, optimum, price):
    """Second implementation: chronological projected balance verification.

    Do not execute actual materials commands. Arrival before start/dispatch;
    no positive-duration recipe/supplier can complete in its starting period.
    """
    periods, recipes, offers, demands = (data[k] for k in ("periods", "recipes", "offers", "demands"))
    starts, purchases, allocations = {}, {}, {}
    for c, count in zip(cols, counts):
        if not count:
            continue
        kind, ident, period = c["key"]
        if kind == "order_activation":
            need(count == 1, "invalid order activation")
        elif kind == "start":
            starts[(ident, period)] = count
        elif kind == "purchase":
            purchases[(ident, period)] = count
        else:
            need(kind == "allocate", "invalid industrial column type")
            allocations[(ident, period)] = count
    stock = defaultdict(Decimal, data["stock"])
    wip = {("opening", wid, started): (rid, complete, batches)
           for wid, (rid, started, complete, batches, _) in data["opening_wip"].items()}
    inbound = {("opening_signed", oid, data["opening"]): (k, qty, arrival)
               for oid, (k, qty, arrival, _) in data["opening_orders"].items()}
    hold_total = spent = new_commitments = ZERO
    supplier_spend, offer_use, fulfilled = (defaultdict(Decimal) for _ in range(3))
    report = []

    def wip_snapshot():
        return [{"origin": k[0], "reference": k[1], "started_period": k[2],
                 "recipe_id": rid, "conditional_completion_period": at,
                 "batches": n} for k, (rid, at, n) in sorted(wip.items())]

    def inbound_snapshot():
        return [{"origin": x[0], "reference": x[1],
                 ("opening_snapshot_period" if x[0] == "opening_signed" else "order_period"): x[2],
                 "product": dict(zip(PRODUCT_FIELDS, k)), "quantity": q,
                 "conditional_arrival_period": at}
                for x, (k, q, at) in sorted(inbound.items())]

    for t in periods:
        opening_stock = dict(stock)
        before_wip = wip_snapshot()
        completions, receipts, issues, dispatches = [], [], [], []
        period_starts, period_orders = [], []
        completed = defaultdict(Decimal)
        procured = defaultdict(Decimal)
        consumed = defaultdict(Decimal)
        allocated = defaultdict(Decimal)
        for key, (rid, at, n) in sorted(list(wip.items())):
            if at == t:
                del wip[key]
                out = {k: q * n for k, q in recipes[rid]["outputs"].items()}
                for k, q in out.items():
                    completed[k] += q
                    stock[k] += q
                completion_basis = (data["opening_wip"][key[1]][4]["completion_assumption"]
                                    if key[0] == "opening" else data["period_sources"][key[2]])
                completions.append({"origin": key[0], "reference": key[1], "started_period": key[2],
                                    "completion_assumption": completion_basis,
                                    "recipe_id": rid, "batches": n,
                                    "conditional_output": _product_amounts(out)})
        for key, (k, qty, at) in sorted(list(inbound.items())):
            if at == t:
                del inbound[key]
                procured[k] += qty
                stock[k] += qty
                receipt_basis = (data["opening_orders"][key[1]][3]["delivery_assumption"]
                                 if key[0] == "opening_signed" else offers[key[1]]["windows"][key[2]][2])
                receipts.append({"origin": key[0], "reference": key[1],
                                 ("opening_snapshot_period" if key[0] == "opening_signed" else "order_period"): key[2],
                                 "delivery_assumption": receipt_basis,
                                 "product": dict(zip(PRODUCT_FIELDS, k)), "conditional_quantity": qty})

        hold_total += data["holds"][t]
        period_spend = period_commitment = ZERO
        for (rid, at), n in sorted(starts.items()):
            if at != t:
                continue
            recipe = recipes[rid]
            need(0 < n <= recipe["starts"][t] and t + recipe["duration"] <= periods[-1],
                 "invalid planned industrial start")
            for k, per in recipe["inputs"].items():
                q = n * per
                need(stock[k] >= q, "chronological replay lacks released inputs at start")
                stock[k] -= q; consumed[k] += q
                issues.append({"recipe_id": rid, "product": dict(zip(PRODUCT_FIELDS, k)), "projected_quantity": q})
            wip[("planned", rid, t)] = (rid, t + recipe["duration"], n)
            cost = n * recipe["cost"]
            period_spend += cost
            period_starts.append({"recipe_id": rid, "batches": n,
                                  "recipe_source": recipe["raw"]["source"],
                                  "qualification": recipe["raw"]["qualification"],
                                  "conditional_completion_period": t + recipe["duration"],
                                  "projected_cost_reserved": cost})

        for (qid, at), n in sorted(purchases.items()):
            if t != at:
                continue
            offer = offers[qid]
            arrival, limit, assumption = offer["windows"][t]
            need(offer["minimum"] <= n <= limit and t < arrival <= periods[-1],
                 "chronological replay violates purchase bounds")
            offer_use[qid] += n
            need(offer_use[qid] <= offer["max"], "chronological replay reused offer stock")
            qty, cost = n * offer["step"], n * offer["cost"]
            supplier_spend[offer["supplier"]] += cost
            need(supplier_spend[offer["supplier"]] <= data["supplier_caps"][offer["supplier"]],
                 "chronological replay exceeded supplier commitment cap")
            period_commitment += cost
            inbound[("proposed", qid, t)] = (offer["product"], qty, arrival)
            period_orders.append({"offer_id": qid, "supplier": offer["supplier"],
                                  "supply_id": offer["raw"]["supply_id"],
                                  "quote_source": offer["raw"]["source"],
                                  "supplier_eligibility_basis": offer["raw"]["supplier_eligibility_basis"],
                                  "delivery_assumption": assumption,
                                  "product": dict(zip(PRODUCT_FIELDS, offer["product"])),
                                  "proposed_quantity": qty, "conditional_arrival_period": arrival,
                                  "proposed_commitment": cost})
        for (did, at), n in sorted(allocations.items()):
            if at != t:
                continue
            demand = demands[did]
            need(demand["early"] <= t <= demand["due"], "chronological replay violates target timing")
            k, q = demand["product"], n * demand["step"]
            need(stock[k] >= q, "chronological replay allocated absent stock")
            stock[k] -= q; allocated[k] += q
            fulfilled[did] += n
            need(fulfilled[did] <= demand["max"], "chronological replay overfulfilled target")
            dispatches.append({"target_id": did, "projected_allocation": q})

        # Occupancy is derived from each active work item, not from the sparse
        # resource matrix; unfinished prior tasks occupy the same capacity.
        used = defaultdict(Decimal)
        for key, (rid, at, n) in wip.items():
            offset = t - key[2]
            need(0 <= offset < recipes[rid]["duration"] and at > t,
                 "invalid chronological WIP phase")
            for k, per in recipes[rid]["phases"][offset].items():
                used[k] += n * per
        resource_rows = []
        for (p, k), cap in sorted(data["caps"].items()):
            if p == t:
                need(used[k] <= cap, "chronological replay exceeds shared manufacturing capacity")
                resource_rows.append({"site": k[0], "resource": k[1], "unit": k[2],
                                      "used": used[k], "capacity": cap})
        need(all((t, k) in data["caps"] for k in used), "chronological replay found undeclared capacity")

        spent += period_spend
        new_commitments += period_commitment
        free = data["cash"].free - data["protected"] - hold_total - spent - new_commitments
        need(free >= data["floors"][t] and spent + new_commitments <= data["available"][t],
             "chronological replay exceeds unprotected operating cash")
        need(new_commitments <= data["purchase_budget"], "chronological replay exceeds new purchase budget")
        for k in set(opening_stock) | set(stock) | set(completed) | set(procured) | set(consumed) | set(allocated):
            expected = (opening_stock.get(k, ZERO) + completed[k] + procured[k]
                        - consumed[k] - allocated[k])
            need(expected == stock[k] and expected >= ZERO, "industrial projected stock failed conservation")
        report.append({
            "period": t, "authority": "conditional_forward_scenario",
            "source": data["period_sources"][t],
            "opening_available_stock": _product_amounts(opening_stock),
            "opening_wip": before_wip, "conditional_completions": completions,
            "conditional_arrivals": receipts, "production_starts": period_starts,
            "projected_input_issues": issues, "purchase_proposals": period_orders,
            "target_allocations": dispatches, "resource_capacity": resource_rows,
            "closing_available_stock": _product_amounts(stock),
            "closing_wip": wip_snapshot(), "closing_pending_inbound": inbound_snapshot(),
            "funding": {"opening_actual_free_cash": data["cash"].free,
                        "opening_claims_protected": data["protected"], "cumulative_fixed_holds": hold_total,
                        "operating_floor": data["floors"][t],
                        "production_cost_reserved_this_period": period_spend,
                        "purchase_commitment_proposed_this_period": period_commitment,
                        "cumulative_cost_reserved": spent,
                        "cumulative_commitments_proposed": new_commitments,
                        "remaining_forecast_headroom_after_floor": free - data["floors"][t]},
        })
    utility = ZERO
    targets, decisions = [], []
    for did, demand in demands.items():
        count = fulfilled[did]
        need(demand["min"] <= count <= demand["max"], "chronological replay failed target minimum")
        utility += count * demand["utility"]
        missing = (demand["max"] - count) * demand["step"]
        targets.append({"target_id": did, "kind": demand["raw"]["kind"],
                        "quantity": demand["max"] * demand["step"],
                        "conditional_fulfillment": count * demand["step"], "on_time_shortage": missing,
                        "need_by": demand["due"], "source": demand["raw"]["source"]})
        if missing:
            decisions.append({"kind": "target_shortage", "target_id": did,
                              "quantity": missing, "need_by": demand["due"],
                              "action": "review capacity, timing, or approved funding"})
    need(utility == optimum and spent + new_commitments == price,
         "chronological objectives mismatch optimized schedule")
    return report, targets, decisions


def plan_industrial_schedule(materials_request, scenario):
    """Produce a conditional schedule with independent feasibility reconciliation.

    Inputs remain unchanged; the result is deliberately not a compatible
    materials-request or an order-signing/settlement object. The authoritative
    current procurement and materials APIs must replan against observations.
    """
    with localcontext(Context(prec=64)):
        try:
            r, s = deepcopy(materials_request), deepcopy(scenario)
            data = _validate(r, s)
            cols, rows = _model(data)
            counts, utility, cost, version = _solve(cols, rows)
            periods, targets, queue = _reconcile(data, cols, counts, utility, cost)
            body = json_safe({
                "schema": RESULT_SCHEMA, "mode": "conditional_forecast", "canonical": False,
                "postable": False, "writes": 0, "campaign_time_advanced": False,
                "actual_receipts": 0, "actual_purchases": 0, "recognized_revenue": "0",
                "scope": r["scope"], "opening_period": data["opening"],
                "opening_hash": data["opening_hash"], "scenario_source": s["source"],
                "input_hash": canonical_hash({"materials_request": r, "scenario": s}),
                "opening_available_lots": data["lots"],
                "opening_protected_claims": data["obligations"],
                "solver": {"implementation": "scipy.optimize.milp/HiGHS", "version": version,
                           "status": production_planner.SOLVER_REPORTED_OPTIMAL if cols else "trivial_no_variables",
                           "presolve": False, "time_limit_seconds": production_planner.SOLVER_TIME_LIMIT_SECONDS,
                           "optimization_invoked": bool(cols), "exact_feasibility": True,
                           "independent_chronological_reconciliation": True,
                           "exact_global_optimality_proof": False,
                           "columns": len(cols), "rows": len(rows)},
                "conditional_utility": utility, "total_projected_cost_and_commitments": cost,
                "periods": periods, "targets": targets, "decision_queue": queue,
                "limitations": [
                    "product bucket forecast only; no physical lot allocation or release change",
                    "all future completions and arrivals are conditional assumptions, not observations",
                    "no speculative revenue or cash release; opening obligations remain protected",
                    "dedicated signed purchases need target-specific reconciliation outside this product-bucket schedule",
                    "new starts and orders completing beyond the horizon are disabled",
                    "actual transactions require separate current evidence and authorized execution",
                ],
            })
            body["result_hash"] = canonical_hash(body)
            return body
        except MaterialsError:
            raise
        except (KeyError, TypeError, ValueError, ArithmeticError) as exc:
            raise MaterialsError(f"invalid industrial schedule input: {exc}") from exc


def main(argv=None):
    """Read two explicit JSON files; emit conditional result JSON, never post."""
    import argparse
    import json
    from pathlib import Path
    import sys

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("materials_opening", type=Path)
    parser.add_argument("industrial_scenario", type=Path)
    args = parser.parse_args(argv)
    try:
        result = plan_industrial_schedule(
            json.loads(args.materials_opening.read_text(encoding="utf-8")),
            json.loads(args.industrial_scenario.read_text(encoding="utf-8")))
    except (OSError, ValueError) as exc:
        print(f"industrial schedule blocked: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
