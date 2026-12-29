"""Source-bound, non-posting handoff from economy to an isolated GM preview.

The GM authenticates sources, chooses a checkpoint and supplies a private seed.
This module independently recalculates the selected economy request. It does
not accept a caller's alleged closing balances, result hashes, or ledger rows.
"""
from __future__ import annotations

from copy import deepcopy
from decimal import Decimal, Context, localcontext
import re

from .materials import Cash, evidence, label, integer, need, num, run_materials, parse_cohorts, validate_cohort_horizon
from .operator_codec import canonical_hash, json_safe
from .source_values import ACTUAL_AUTHORITIES, AuthorityClass, EvidenceLayer

SCHEMA = "tnp.economy.gm-preview/1"
ACCOUNT_KEYS = {"operating", "restricted", "audit_hold", "research", "commitment", "advance"}
IDENTITY = ("owner", "site", "family", "unit", "grade", "release")
MAX_GM = 10**15


def _fields(value, required, optional=()):
    need(type(value) is dict and set(required) <= set(value) <= set(required) | set(optional),
         "invalid GM economy packet fields")


def _count(value, scale):
    result = num(value) * scale
    need(result == result.to_integral_value() and result <= MAX_GM,
         "GM quantity/currency conversion is fractional or outside limits")
    return int(result)


def _cash_accounts(cash, account_map, advance="0"):
    c = Cash.parse(cash)
    parts = {"operating": c.free, "restricted": c.restricted-c.audit_hold,
             "audit_hold": c.audit_hold, "research": c.research-c.committed,
             "commitment": c.committed, "advance": num(advance)}
    return {account_map[key]: _count(str(amount), Decimal(100)) for key, amount in parts.items()}


def _identity(row):
    return tuple(label(row[k]) for k in IDENTITY)


def _inventory(lots, conversions):
    result = {item: 0 for item, _ in conversions.values()}
    for lot in lots:
        identity = _identity(lot)
        need(identity in conversions, "lot lacks exact GM inventory mapping")
        item, scale = conversions[identity]
        q = num(lot["quantity"]); reserved = num(lot["reserved"])
        need(reserved <= q, "lot reservation exceeds quantity")
        # Exact conversion of total and reserved, not just their difference.
        total = _count(str(q), scale); held = _count(str(reserved), scale)
        free = total-held if not lot["living"] and lot["release"] in {"C0","C1"} else 0
        result[item] += free
        need(result[item] <= MAX_GM, "aggregate GM quantity outside limits")
    return result


def _source(value, allowed, opening, *, require_actual=False):
    need(type(value) is dict and {"source_id","source_path","period","authority","layer"} <= set(value),
         "explicit typed GM economy evidence required")
    need(value["source_id"] in allowed, "unprepared GM economy source reference")
    evidence(value, opening if require_actual else value["period"], "preview")
    if require_actual:
        need(value["period"] == opening and AuthorityClass(value["authority"]) in ACTUAL_AUTHORITIES
             and EvidenceLayer(value["layer"]) == EvidenceLayer.CURRENT_ACTUAL,
             "GM economy opening requires current actual source evidence")


def _source_tree(node, allowed, opening, *, require_actual=False):
    """Bind every typed evidence node to a prepared source role.

    Source read receipts authenticate what was read, not the accuracy of all
    transcribed data. Every required direct reference is separately checked.
    """
    if isinstance(node, dict):
        if "source_id" in node:
            _source(node, allowed, opening, require_actual=require_actual)
        else:
            for value in node.values():
                _source_tree(value, allowed, opening, require_actual=require_actual)
    elif isinstance(node, (list, tuple)):
        for value in node:
            _source_tree(value, allowed, opening, require_actual=require_actual)


def _research_accounts(final, accounts, mapping):
    need(type(final) is dict and set(final)==set(accounts) and
         all(type(v) is int and 0<=v<=MAX_GM for v in final.values()), "invalid research checkpoint accounts")
    need(all(final[mapping[k]]==accounts[mapping[k]] for k in ("operating","restricted","audit_hold","advance")),
         "research checkpoint changed commercial accounts")


def _research_cash(cash,mapping,accounts):
    c=dict(cash)
    c["research"]=str(Decimal(accounts[mapping["research"]]+accounts[mapping["commitment"]])/100)
    c["committed"]=str(Decimal(accounts[mapping["commitment"]])/100)
    return c


def _evaluate(packet, allowed_sources, seed, gm_opening, after_close=None, before_open=None, *,
              trusted_material_authority=None, trusted_purchase_events=None, trusted_cohort_maturity=None):
    _fields(packet, {"schema","materials","account_map","inventory_map","period_ends",
                     "source_receipts","approval","audit"},
            {"biology","procurement","production","joint","research_timeline"})
    need(packet["schema"] == SCHEMA, "unknown GM economy packet schema")
    need(("research_timeline" not in packet and after_close is None) or
         (packet.get("research_timeline") is True and callable(after_close)),
         "research timeline requires the trusted GM checkpoint driver")
    need(before_open is None or callable(before_open),
         "opening research requires a trusted GM checkpoint driver")
    need("joint" not in packet or not ({"procurement","production"} & set(packet)),
         "joint allocation cannot run alongside separate planners")
    need(type(allowed_sources) is dict and allowed_sources and packet["source_receipts"] == allowed_sources
         and all(isinstance(v,str) and re.fullmatch("[a-f0-9]{64}",v) for v in allowed_sources.values()),
         "GM economy prepared-source receipts mismatch")
    need(label(packet["approval"]) in gm_opening["authorizations"],
         "separate economy preview authorization required")
    r = deepcopy(packet["materials"])
    need(type(r) is dict, "materials packet must be an object")
    need(type(r.get("cash")) is dict, "materials cash must be an object")
    need(r.get("mode") == "preview" and r.get("seed") is None,
         "GM supplies the private preview seed, not the request")
    need(isinstance(seed,str) and len(seed)==64 and re.fullmatch("[a-f0-9]{64}",seed),
         "private GM seed required")
    r["seed"] = seed
    opening = integer(r["opening_period"],"opening period")
    need("registry" in r, "GM integration requires qualified material registry")
    _source_tree(packet, allowed_sources, opening)
    for key in ("opening_source","policy_source"):
        _source(r[key], allowed_sources, opening, require_actual=True)
    for key in ("opening_lots","cohorts","registry"):
        _source_tree(r[key], allowed_sources, opening, require_actual=True)
    from .material_authority import check_material_authority
    check_material_authority(packet,allowed_sources,trusted_material_authority,
                             trusted_purchase_events=trusted_purchase_events)
    # The private GM opening, not an agent's packet, binds exact dated pending
    # cohort counts and dates. Source-receipt IDs alone do not attest values.
    cohort_opening=parse_cohorts(r["cohorts"],opening,"preview")
    scheduled={cid:c["maturity_schedule"] for cid,c in cohort_opening.items() if "maturity_schedule" in c}
    trusted=gm_opening.get("cohort_maturity",{})
    independent={} if trusted_cohort_maturity is None else trusted_cohort_maturity
    need(type(independent) is dict and type(trusted) is dict and
         canonical_hash(independent)==canonical_hash(trusted),
         "GM cohort maturity schedule differs from independently prepared host opening")
    need(type(trusted) is dict and canonical_hash(trusted)==canonical_hash(scheduled),
         "GM cohort maturity schedule differs from independently prepared opening")
    # Run this on both preflight and direct evaluation before a stochastic
    # operation or trusted research callback can be reached.
    validate_cohort_horizon(cohort_opening,r["periods"],"preview")
    m = packet["account_map"]
    _fields(m, ACCOUNT_KEYS)
    need(len(set(map(label, m.values()))) == len(ACCOUNT_KEYS), "GM accounts must be segregated")
    need(set(gm_opening["accounts"]) == set(m.values()), "unmapped GM cash account")
    need(set(gm_opening["restricted_accounts"]) ==
         {m[k] for k in ("restricted","audit_hold","commitment","advance")},
         "GM restricted accounts do not match economy policy")
    from .industrial_contracts import ContractBook
    book=ContractBook()
    book.load_opening(r.get("opening_contracts",[]),opening,"preview",set(r["eligible_owners"]))
    opening_advance=sum((c.advance for c in book.contracts.values()),Decimal(0))
    oa = _cash_accounts(r["cash"],m,str(opening_advance))
    need(oa == gm_opening["accounts"], "GM opening cash does not reconcile")
    # The GM's coarse cohorts and contracts must not independently simulate
    # these same holdings. Detailed ledgers stay authoritative in the preview.
    need(not gm_opening["cohorts"] and not gm_opening["contracts"],
         "GM cohort/contract overlap; use economy registers, not two authorities")
    conv = {}
    items = set()
    need(type(packet["inventory_map"]) is list, "explicit GM inventory map required")
    for row in packet["inventory_map"]:
        _fields(row, set(IDENTITY)|{"item","units_per_quantity","source"})
        k = _identity(row); item=label(row["item"])
        need(k not in conv and item not in items, "duplicate or conflated GM inventory identity")
        scale=num(row["units_per_quantity"],positive=True)
        _source(row["source"],allowed_sources,opening,require_actual=True)
        conv[k]=(item,scale); items.add(item)
    oi=_inventory(r["opening_lots"],conv)
    need(oi == gm_opening["inventory"], "GM opening usable stock does not reconcile")
    ends=packet["period_ends"]
    need(type(ends) is list and len(ends)==len(r["periods"]) and bool(ends),
         "explicit campaign day mapping required for every period")
    last=gm_opening["clock"]
    for p,end in zip(r["periods"],ends):
        _fields(end, {"period","day","source"})
        need(end["period"]==p["period"] and integer(end["day"],"GM day",0,MAX_GM)>last,
             "nonconsecutive or reversed GM period boundary")
        _source(end["source"],allowed_sources,opening,require_actual=True)
        last=end["day"]
        # Research belongs to the GM, including the opening segment. It cannot
        # also be deducted from the same reserve by the materials cash waterfall.
        need(num(p["close"]["research_spend"])==0 and num(p["close"]["new_commitment"])==0,
             "economy and GM research accounting overlap")
    from .validation_boundary import VALIDATING
    if VALIDATING.get():
        from .gm_packet_validation import validate_materials_inputs
        from .contract_journal_validator import validate_audit_identity
        validate_materials_inputs(r)
        _fields(packet["audit"],{"date","currency"})
        validate_audit_identity(packet["audit"]["date"],packet["audit"]["currency"])
        if "biology" in packet:
            b=packet["biology"]
            need(type(b) is dict and type(b.get("periods")) is list,
                 "invalid autonomous biology packet")
            need([p["period"] for p in b["periods"]]==[p["period"] for p in r["periods"]],
                 "biology/materials period mismatch")
        if "procurement" in packet:
            _fields(packet["procurement"], {"supplier_offers","controls"},{"existing_orders","demands","demand_rules"})
            need(("demands" in packet["procurement"]) != ("demand_rules" in packet["procurement"]),
                 "choose explicit demand or qualified demand rules")
            need(len(r["periods"])==1 and not r.get("recurring"),
                 "procurement requires one explicit period and no undisclosed recurring inputs")
        if "production" in packet:
            _fields(packet["production"],{"candidates","demand"})
            need(len(r["periods"])==1 and not r.get("recurring"),
                 "integrated production optimizer requires one explicit period")
        if "joint" in packet:
            _fields(packet["joint"],{"production_candidates","production_demand","procurement_demands",
                                    "supplier_offers","controls","procurement_weights"},{"existing_orders","make_or_buy"})
            need(len(r["periods"])==1 and not r.get("recurring") and not r["periods"][0]["events"],
                 "joint optimizer requires one empty period; no competing material operations")
        # Validate independent subplans before any earlier biology or
        # negotiation can reach the stochastic boundary. These models are
        # not allocated and cannot become a projection.
        if "procurement" in packet or "joint" in packet:
            from .procurement import _plan as validate_procurement, derive_procurement_demands
            pp=packet.get("procurement",packet.get("joint"))
            empty=deepcopy(r);empty["periods"][0]["events"]=[]
            old=pp.get("existing_orders",[])
            if "joint" in packet:
                demands=pp["procurement_demands"]
            elif "demands" in pp:
                demands=pp["demands"]
            else:
                demands=derive_procurement_demands(empty,pp["demand_rules"],existing_orders=old)
            pm=validate_procurement(empty,demands,pp["supplier_offers"],pp["controls"],old,_validate_only=True)
        if "production" in packet or "joint" in packet:
            from .production_planner import _plan as validate_production
            pp=packet.get("production",packet.get("joint"))
            empty=deepcopy(r);empty["periods"][0]["events"]=[]
            if "joint" in packet:
                mm=validate_production(empty,pp["production_candidates"],pp["production_demand"],_model_only=True)
                weights=pp["procurement_weights"]; alternatives=pp.get("make_or_buy",{})
                need(type(weights) is dict and set(weights)=={d["id"] for d in pm["reqs"]},
                     "one explicit comparable utility weight required per requisition")
                for v in weights.values(): num(v,"procurement utility per unit",positive=True)
                need(type(alternatives) is dict and set(alternatives)<=set(weights)
                     and all(type(v) is str for v in alternatives.values())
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
            else:
                need(not any(e["op"]=="process" for e in r["periods"][0]["events"]),
                     "use one manufacturing planner, not duplicate process authorities")
                # Real planner budgets are constrained by earlier transactions;
                # only inspect the opening candidate identities, quantities,
                # source and model shape, not a guessed post-dice budget.
                ctrl=empty["periods"][0]["close"];ctrl.pop("protected_operating",None)
                ctrl.update(hold="0",named_profit="0")
                need(bool(pp["candidates"]) and bool(pp["demand"]),"invalid qualified process candidate or demand list")
                validate_production(empty,pp["candidates"],pp["demand"],_model_only=True)
    opening_research=None
    opening_research_cash=None
    if before_open is not None:
        # Only a trusted host callback receives the independently reconciled
        # original opening. The caller's packet does not carry the callback.
        # This occurs before any commercial stochastic operation; static
        # preflight checks above run before the first opening-research die.
        view={"period":opening,"day":gm_opening["clock"],"first_commercial_day":ends[0]["day"],
              "accounts":dict(oa),"inventory":dict(oi)}
        final=before_open(deepcopy(view))
        _research_accounts(final,oa,m)
        need(final[m["research"]]<=oa[m["research"]] and
             final[m["research"]]+final[m["commitment"]]<=oa[m["research"]]+oa[m["commitment"]],
             "opening research created or released funds")
        opening_research={**view,"post_research_accounts":dict(final)}
        opening_research_cash=_research_cash(r["cash"],m,final)
    # Agent-produced subplans are recomputed below, never trusted as alleged
    # receipts. Procurement is advisory: supplier commitments are not stock.
    # Their available opening operating cash/stock cannot be changed by the
    # research segment. Its projected research balance reaches the actual
    # commercial material execution as one explicit adjustment below.
    biology = procurement = production = joint = None
    feed_keys=set()
    if "biology" in packet:
        from .biology_simulation import run_biology_simulation
        b=deepcopy(packet["biology"])
        need(b.get("seed") is None, "GM supplies biological dice")
        need(b.get("opening_basis")=="actual","GM biology requires a current actual opening")
        b["seed"]=seed
        for key in ("scope","opening_period","opening_lots","registry"):
            need(b[key]==r[key], f"biology/materials {key} mismatch")
        _source(b["source"],allowed_sources,opening,require_actual=True)
        for key in ("groups","pregnancies","stock_policies"):
            for row in b[key]:
                _source(row["source"],allowed_sources,opening,require_actual=True)
        need(not r.get("recurring") and not r["cohorts"],
             "explicit cohort engine cannot run in parallel with autonomous biology")
        biology=run_biology_simulation(b)
        rules={row["species"]:row for row in b["species_rules"]}
        feed_keys={(row["owner"],row["site"],diet["family"],diet["unit"])
                   for row in b["stock_policies"]
                   for rule in [rules[row["species"]]]
                   for diet in (rule["diets"] if "diets" in rule else [rule["diet"]])}
        # An optional persistent-health plan consumes treatment stock from
        # the same finite stream as food. Competing material operations
        # cannot bypass the biological planner's period-by-period ledger.
        feed_keys.update((row["owner"],row["site"],treatment["family"],treatment["unit"])
                         for row in b["stock_policies"]
                         for disease in rules[row["species"]].get("chronic_diseases",[])
                         if (treatment:=disease.get("treatment")) is not None)
        need(len(biology["periods"])==len(r["periods"]), "biology/materials horizon mismatch")
        for bp,mp in zip(biology["periods"],r["periods"]):
            need(bp["period"]==mp["period"],"biology/materials period mismatch")
            # Biological feeding/production takes place before other period
            # actions; the combined material replay checks every finite debit.
            mp["events"]=[*bp["materials_events"],*mp["events"]]
    if "procurement" in packet:
        from .procurement import plan_procurement, plan_procurement_from_rules
        p=packet["procurement"]
        _fields(p, {"supplier_offers","controls"},{"existing_orders","demands","demand_rules"})
        need(("demands" in p) != ("demand_rules" in p), "choose explicit demand or qualified demand rules")
        need(len(r["periods"])==1,"procurement requires a single explicit planning period")
        empty=deepcopy(r); empty["periods"][0]["events"]=[]
        need(not empty.get("recurring"),"procurement cannot reserve undisclosed recurring inputs")
        if "demands" in p:
            procurement=plan_procurement(empty,p["demands"],p["supplier_offers"],
                                         controls=p["controls"],existing_orders=p.get("existing_orders",[]))
        else:
            procurement=plan_procurement_from_rules(empty,p["demand_rules"],p["supplier_offers"],
                                         controls=p["controls"],existing_orders=p.get("existing_orders",[]))
        # Reserve only the explicitly allocated opening stock in this preview.
        # A combined biology/process event that attempts the same stock fails
        # in the shared material ledger. No proposal is a real supplier order.
        mp=r["periods"][0]
        reservations=[]
        for n,allocation in enumerate(procurement["stock_allocations"]):
            reservations.append({"id":f"gm-procurement-reserve:{n}","op":"reserve",
                                 "lot_id":allocation["lot_id"],"quantity":allocation["quantity"],
                                 "unit":allocation["unit"],"source":mp["source"]})
        mp["events"]=[*reservations,*mp["events"]]
        funding=procurement["funding"]
        # A payment promise is not an expense and is not restricted cash, but
        # its operating headroom must survive the research sweep.
        protected=sum((num(funding[k]) for k in ("operating_floor","existing_commitments","proposed_commitments")),Decimal(0))
        mp["close"]["protected_operating"]=str(max(protected,num(mp["close"].get("protected_operating","0"))))
    if "production" in packet:
        from .production_planner import plan_production
        p=packet["production"]
        _fields(p,{"candidates","demand"})
        need(len(r["periods"])==1 and not r.get("recurring"),
             "integrated production optimizer requires one explicit period")
        mp=r["periods"][0]
        need(not any(e["op"]=="process" for e in mp["events"]),
             "use one manufacturing planner, not duplicate process authorities")
        # First reconcile all already scheduled actions. Conservatively permit
        # the optimizer only remaining opening stock and unpromised opening
        # cash, not new, speculative same-month receipts or sales.
        baseline=run_materials(r)["periods"][0]
        constrained=deepcopy(r); cperiod=constrained["periods"][0]
        cperiod["events"]=[]
        remaining={lot["id"]:lot for lot in baseline["state"]["lots"]}
        for lot in constrained["opening_lots"]:
            old=num(lot["quantity"]); available=old-num(lot["reserved"])
            current=remaining[lot["id"]]
            free=min(available,num(current["quantity"])-num(current["reserved"]))
            lot["reserved"]=str(old-free)
        ctrl=cperiod["close"]
        protected=num(ctrl.pop("protected_operating","0"))
        cap=min(num(r["cash"]["free"]),num(ctrl["hold"])+num(baseline["financial"]["paid"])+protected)
        ctrl["hold"]=str(cap);ctrl["named_profit"]="0"
        proposed=plan_production(constrained,p["candidates"],p["demand"])
        # Don't expose the private seed contained in the optimizer request.
        production={k:proposed[k] for k in ("planned_batches","solver","objective","resource_audit","events")}
        production["plan_hash"]=proposed["result_hash"]
        production["constrained_materials_result_hash"]=proposed["materials_result"]["result_hash"]
        mp["events"] += proposed["events"]
    if "joint" in packet:
        from .economy_optimizer import plan_joint_period
        j=packet["joint"]
        _fields(j,{"production_candidates","production_demand","procurement_demands",
                   "supplier_offers","controls","procurement_weights"},{"existing_orders","make_or_buy"})
        need(len(r["periods"])==1 and not r.get("recurring") and not r["periods"][0]["events"],
             "joint optimizer requires one empty period; no competing material operations")
        proposed=plan_joint_period(r,j["production_candidates"],j["production_demand"],
                     j["procurement_demands"],j["supplier_offers"],controls=j["controls"],
                     procurement_weights=j["procurement_weights"],existing_orders=j.get("existing_orders",[]),
                     make_or_buy=j.get("make_or_buy"))
        procurement=proposed["procurement"]
        joint={k:proposed[k] for k in ("planned_batches","solver","resource_audit","decision_queue","result_hash")}
        if "make_or_buy_fulfillment" in proposed:joint["make_or_buy_fulfillment"]=proposed["make_or_buy_fulfillment"]
        mp=r["periods"][0]
        mp["events"]=proposed["events"]
        mp["close"]["protected_operating"]=proposed["protected_operating"]
    checkpoints=[]
    if after_close is None:
        if opening_research_cash is None:
            result=run_materials(r)
        else:
            from .materials import _run
            result=_run(r,_opening_research_cash=opening_research_cash)
    else:
        # A single in-memory materials run retains every lot/contract/receipt
        # and opening authority. Projected closes are not relabelled as actual.
        from .materials import _run
        day_by_period={row["period"]:row["day"] for row in ends}
        def checkpoint(period,state,financial):
            accounts=_cash_accounts(state["cash"],m,state.get("customer_advance_escrow","0"))
            view={"period":period,"day":day_by_period[period],"accounts":accounts,
                  "inventory":_inventory(state["lots"],conv),
                  "commercial_close_hash":canonical_hash({"period":period,"state":state,"financial":financial})}
            final=after_close(deepcopy(view))
            _research_accounts(final,accounts,m)
            checkpoints.append({**view,"post_research_accounts":dict(final)})
            return _research_cash(state["cash"],m,final)
        result=_run(r,after_close=checkpoint,_opening_research_cash=opening_research_cash)
    if biology is not None:
        # Autonomous population trajectories are computed from their own finite
        # feed and treatment stream. Other receipts/consumption/reservations
        # must not silently alter it between periods; route these arrivals
        # through biology instead.
        def feed_state(lots):
            return {lot["id"]:{k:lot[k] for k in (*IDENTITY,"quantity","reserved","living")}
                    for lot in lots if tuple(lot[k] for k in ("owner","site","family","unit")) in feed_keys}
        for bp,mp in zip(biology["periods"],result["periods"]):
            need(feed_state(bp["lots"])==feed_state(mp["state"]["lots"]),
                 "other material operations alter the authoritative biological feed stream or treatment stock")
    # Material execution is the only cash/physical authority. A procurement
    # proposal is disclosed but not booked or treated as an accepted delivery.
    audits=[]
    _fields(packet["audit"],{"date","currency"})
    from .contract_journal_validator import validate_contract_journal
    for p in result["periods"]:
        if p["state"].get("contract_journal"):
            audits.append(validate_contract_journal(p,audit_date=packet["audit"]["date"],
                                                    currency=packet["audit"]["currency"]))
    close=result["periods"][-1]["state"]
    ca=_cash_accounts(close["cash"],m,close.get("customer_advance_escrow","0"))
    ci=_inventory(close["lots"],conv)
    if procurement is not None:
        funding=procurement["funding"]
        need(num(close["cash"]["free"]) >= num(funding["operating_floor"])
             + num(funding["existing_commitments"]) + num(funding["proposed_commitments"]),
             "concurrent operations would spend procurement commitment headroom")
    report={"schema":"tnp.economy.gm-preview-result/1","packet_hash":canonical_hash(packet),
            "opening_accounts":oa,"projected_accounts":ca,"opening_inventory":oi,
            "projected_inventory":ci,"account_map":m,
            "economy_end_day":last,"materials":result,"biology":biology,"procurement":procurement,
            "production":production,"contract_audits":audits,
            "biology_adjudication_required":bool(biology and any(p.get("requires_adjudication") for p in biology["periods"])),
            "cash_delta_minor":sum(ca.values())-sum(oa.values()),
            "canonical":False,"campaign_time_advanced":False,"postable":False,"writes":0}
    if any(x is not None for x in (trusted_material_authority,trusted_purchase_events,trusted_cohort_maturity)):
        report["host_authority_hash"]=canonical_hash({
            "material_authority":trusted_material_authority,
            "purchase_events":trusted_purchase_events,
            "cohort_maturity":trusted_cohort_maturity})
    if opening_research is not None:
        report["opening_research"]=opening_research
    if joint is not None:
        report["joint"]=joint
    if after_close is not None:
        report["research_checkpoints"]=checkpoints
        report["timeline_nonpostable"]=True
    report=json_safe(report)
    report["result_hash"]=canonical_hash(report)
    return report


def validate_gm_preview(packet, *, allowed_sources, gm_opening, after_close=None, after_preview=None, before_open=None,
                        trusted_material_authority=None, trusted_purchase_events=None, trusted_cohort_maturity=None):
    """Validate the opening, input-only checks, and dice-free execution prefix.

    No private seed is generated or accepted. The constant placeholder is
    never sampled: every stochastic primitive stops at the context-local
    barrier before calculating a face or draw. No projection is returned.
    Trusted callbacks (opening research, chronological close or fully deterministic final
    projection) must also be dice-free; no projection is returned to a caller.
    Returns True if the entire projection was deterministic, False if an
    actual stochastic outcome is required. Input errors propagate unchanged.
    """
    from .validation_boundary import VALIDATING, DiceRequired
    token=VALIDATING.set(True)
    try:
        with localcontext(Context(prec=64)):
            try:
                result=_evaluate(packet,allowed_sources,"0"*64,gm_opening,after_close,before_open,
                                 trusted_material_authority=trusted_material_authority, trusted_purchase_events=trusted_purchase_events,
                                 trusted_cohort_maturity=trusted_cohort_maturity)
                if after_preview is not None:
                    need(callable(after_preview),"trusted deterministic preview callback required")
                    after_preview(result)
            except DiceRequired:
                return False
        return True
    finally:
        VALIDATING.reset(token)


def evaluate_gm_preview(packet, *, allowed_sources, seed, gm_opening, before_open=None,
                        trusted_material_authority=None, trusted_purchase_events=None, trusted_cohort_maturity=None):
    """Return a projection for an authorized GM research phase, never canon.

    An optional trusted host opening callback can consume opening research
    funds before the first commercial close, never prospective profits.
    """
    with localcontext(Context(prec=64)):
        return _evaluate(packet,allowed_sources,seed,gm_opening,before_open=before_open,
                         trusted_material_authority=trusted_material_authority, trusted_purchase_events=trusted_purchase_events,
                         trusted_cohort_maturity=trusted_cohort_maturity)


def evaluate_gm_timeline(packet, *, allowed_sources, seed, gm_opening, after_close, before_open=None,
                         trusted_material_authority=None, trusted_purchase_events=None, trusted_cohort_maturity=None):
    """Run explicitly opted-in chronological research using a trusted host hook.

    Only plain checkpoint views cross the seam. The hook returns minor-unit
    accounts; it cannot change commercial accounts or create funding. This
    non-posting output is not a stand-alone materials-store replay request.
    """
    with localcontext(Context(prec=64)):
        return _evaluate(packet,allowed_sources,seed,gm_opening,after_close,before_open,
                         trusted_material_authority=trusted_material_authority, trusted_purchase_events=trusted_purchase_events,
                         trusted_cohort_maturity=trusted_cohort_maturity)


def evaluate_gm_industrial_advisory(packet, scenario, *, allowed_sources, seed, gm_opening, forecast_approval,
                                    trusted_cohort_maturity=None):
    """Trusted-host forecast from a reconciled GM opening, independently of play.

    The output deliberately has no projected GM closing account/inventory
    registers or economy_end_day. It must never be routed into the ordinary
    economy-then-research checkpoint executor as realized business activity.
    The caller prepares both the input packet and scenario source receipts.
    """
    with localcontext(Context(prec=64)):
        _fields(packet,{"schema","materials","account_map","inventory_map","period_ends",
                        "source_receipts","approval","audit"})
        need(label(forecast_approval)!=packet["approval"] and forecast_approval in gm_opening["authorizations"],
             "separate GM industrial forecast authorization required")
        r=packet["materials"]
        need(len(r["periods"])==1 and not r["periods"][0]["events"] and not r.get("recurring"),
             "industrial advisory requires one empty opening-check period and no concurrent operations")
        opening=_evaluate(packet,allowed_sources,seed,gm_opening,trusted_cohort_maturity=trusted_cohort_maturity)
        _source_tree(scenario,allowed_sources,r["opening_period"])
        from .industrial_schedule import plan_industrial_schedule
        inputs=deepcopy(r);inputs["seed"]=seed
        forecast=plan_industrial_schedule(inputs,scenario)
        need(forecast["canonical"] is False and forecast["postable"] is False and forecast["writes"]==0
             and forecast["actual_receipts"]==0 and forecast["actual_purchases"]==0,
             "industrial advisory cannot create transactions")
        body=json_safe(dict(schema="tnp.economy.gm-industrial-advisory/1",canonical=False,postable=False,
                            campaign_time_advanced=False,writes=0,forecast_only=True,
                            opening_accounts=opening["opening_accounts"],opening_inventory=opening["opening_inventory"],
                            opening_day=gm_opening["clock"],packet_hash=opening["packet_hash"],
                            forecast_approval=forecast_approval,industrial_forecast=forecast))
        body["result_hash"]=canonical_hash(body)
        return body
