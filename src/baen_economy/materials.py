"""Evidence-bound materials sidecar. Replay or preview; no campaign writes.

Uses the existing exact source, stock availability, canonical hash and dice
primitives. No built-in species yield, prices, population, or campaign dates.
"""
from __future__ import annotations
from dataclasses import dataclass, replace
from copy import deepcopy
from decimal import Decimal, Context, ROUND_DOWN, ROUND_HALF_EVEN, localcontext
import hashlib
from typing import Any
from .source_values import exact_decimal, AuthorityClass, EvidenceLayer, EvidenceReference, ACTUAL_AUTHORITIES
from .stockflow import InventoryPosition, available_quantity
from .operator_codec import canonical_dumps, canonical_hash, json_safe
from .operator_dice import _die, classify_3d6

SCHEMA = "tnp.economy.materials-request/1"
RESULT_SCHEMA = "tnp.economy.materials-result/1"
ZERO = Decimal(0)
ONE = Decimal(1)
CENT = Decimal(".01")
RANK = {"C0": 0, "C1": 1, "C2": 2, "C3": 3, "C4": 4, "Q": 5}
FLOWS = {"IN", "BR", "RN", "FR", "BY", "PR", "FG", "SV", "W"}

class MaterialsError(ValueError):
    """Invalid or unfunded materials operation."""


def need(ok, message):
    if not ok:
        raise MaterialsError(message)


def label(x):
    need(isinstance(x, str) and x.strip() == x and 0 < len(x) <= 256
         and not any(ord(c) < 32 for c in x), "invalid identifier")
    return x


def num(x, name="quantity", *, positive=False):
    v = exact_decimal(x, label=name)
    need(v >= ZERO and (not positive or v > ZERO), f"invalid {name}")
    need(v <= Decimal("1e18") and v.as_tuple().exponent >= -24, f"{name} out of bounds")
    return v


def money(x, name="money"):
    v = num(x, name)
    need(v == v.quantize(CENT), f"{name} must be exact cents")
    return v


def invoice_terms(row):
    """No invoice rounding is assumed; the source must specify its policy."""
    rule = row.get("invoice_rounding")
    if rule is None:
        need("rounding_authority" not in row, "rounding authority without invoice policy")
        return {}
    need(rule == "half_even", "unsupported invoice rounding rule")
    return {"invoice_rounding": rule, "rounding_authority": label(row.get("rounding_authority"))}


def invoice_value(quantity, price, terms):
    total = quantity * price
    if terms.get("invoice_rounding") == "half_even":
        total = total.quantize(CENT, rounding=ROUND_HALF_EVEN)
    return money(str(total), "invoice value")


def unique_harvest_rules(events):
    """One planned collection schedule per cohort and period, before dice."""
    seen = set()
    for e in events:
        if e["op"] == "harvest_rule":
            cohort = label(e["cohort"])
            need(cohort not in seen, "duplicate harvest rule for cohort in period")
            seen.add(cohort)


def process_yield(e):
    """Return explicit bounds and declared losses, or flag unverified expansion.

    No cross-unit equivalence can be inferred. Bounds are per-batch, and
    qualification/limits remain source evidence supplied by the caller.
    """
    inputs = {}
    outputs = {}
    for row in e["inputs"]:
        unit = label(row["unit"])
        inputs[unit] = inputs.get(unit, ZERO) + num(row["per_batch"], positive=True)
    for row in e["outputs"]:
        unit = label(row["lot"]["unit"])
        outputs[unit] = outputs.get(unit, ZERO) + num(row["per_batch"], positive=True)
    shared = set(inputs) & set(outputs)
    if "yield_limits" not in e:
        need("yield_authority" not in e, "yield authority without limits")
        need("losses" not in e, "loss declarations require explicit yield limits")
        return {"warnings": ["unverified_same_unit_yield"]} if any(outputs[u] > inputs[u] for u in shared) else {}
    label(e.get("yield_authority"))
    limits = e["yield_limits"]
    losses = e.get("losses", {})
    need(type(limits) is dict and set(limits) == set(outputs), "yield limits must cover every output unit")
    need(type(losses) is dict and set(losses) <= shared, "losses require comparable input/output units")
    for u in outputs:
        need(outputs[u] <= num(limits[u], "maximum per-batch yield"), "recipe yield exceeds explicit limit")
    # For a consistently same-unit recipe, account for all input in outputs
    # (including byproducts/waste) or an explicit loss. Mixed-unit conversions
    # cannot imply a mass balance; their declared limits are still enforced.
    if len(inputs) == len(outputs) == 1 and shared:
        u = next(iter(shared))
        need(u in losses and outputs[u] + num(losses[u], "per-batch loss") == inputs[u],
             "same-unit recipe outputs and declared loss do not balance")
    for u in losses:
        need(outputs[u] + num(losses[u], "per-batch loss") <= inputs[u],
             "declared loss plus output exceeds comparable input")
    return {"yield_limits": limits, "losses": losses, "yield_authority": e["yield_authority"]}


def boolean(x, name):
    need(type(x) is bool, f"{name} must be boolean")
    return x


def integer(x, name, lower=0, upper=10**9):
    need(type(x) is int and lower <= x <= upper, f"invalid {name}")
    return x


def evidence(e, period, mode):
    need(isinstance(e, dict), "explicit evidence required")
    ref = EvidenceReference(label(e["source_id"]), label(e["source_path"]),
                            AuthorityClass(e["authority"]), EvidenceLayer(e["layer"]))
    at = integer(e["period"], "evidence period")
    need(at <= period, "future evidence")
    if mode == "replay":
        need(ref.authority_class in {AuthorityClass.RATIFIED_CAMPAIGN_STATE,
                                    AuthorityClass.OBSERVED_OPERATING_STATE}
             and ref.layer in {EvidenceLayer.CURRENT_ACTUAL, EvidenceLayer.HISTORICAL_OBSERVATION},
             "replay requires actual or historical observed evidence")
        need(at == period, "replay evidence must match the event/opening period")
    else:
        need(ref.authority_class != AuthorityClass.UNCONFIRMED and
             ref.layer not in {EvidenceLayer.FUTURE_REFERENCE, EvidenceLayer.UNCONFIRMED},
             "future or unconfirmed evidence cannot supply a preview quantity")
    return e


def maturity_schedule(rows, juveniles, opening, mode, *, require_actual=False):
    """Parse independently dated opening juveniles; an absent row means unknown.

    One tranche per earliest eligible period, with source receipt. The count
    may be smaller than current census: the remainder is undated, not zero.
    """
    need(type(rows) is list and len(rows)<=10000, "invalid cohort maturity schedule")
    schedule=[]; seen=set()
    for row in rows:
        need(type(row) is dict and set(row)=={"period","count","source"},
             "invalid cohort maturity tranche")
        due=integer(row["period"],"earliest maturity period")
        n=integer(row["count"],"dated juvenile count",1)
        need(due not in seen,"duplicate cohort maturity period")
        seen.add(due)
        src=evidence(row["source"],opening,mode)
        if require_actual:
            need(src["period"]==opening and
                 AuthorityClass(src["authority"]) in ACTUAL_AUTHORITIES and
                 EvidenceLayer(src["layer"])==EvidenceLayer.CURRENT_ACTUAL,
                 "cohort maturity schedule requires current actual opening evidence")
        schedule.append({"period":due,"count":n,"source":deepcopy(src)})
    need(sum(row["count"] for row in schedule)<=juveniles,
         "dated juveniles exceed opening census")
    return sorted(schedule,key=lambda row:row["period"])


def parse_cohorts(rows, opening, mode):
    cohorts={}
    need(type(rows) is list,"cohort register must be a list")
    for c in rows:
        key=label(c["id"]); need(key not in cohorts,"duplicate cohort")
        src=evidence(c["source"],opening,mode)
        # Reject accidental misspellings instead of treating an intended
        # maturity restriction as a legacy, undated cohort.
        fields={"id","source","adults","reserve","eggs","juveniles","site","owner","held"}
        need(fields<=set(c)<=fields|{"maturity_schedule"},"invalid cohort fields")
        data={"adults":integer(c["adults"],"adults"),"reserve":integer(c["reserve"],"reserve"),
              "eggs":integer(c["eggs"],"eggs"),"juveniles":integer(c["juveniles"],"juveniles"),
              "site":label(c["site"]),"owner":label(c["owner"]),"held":boolean(c["held"],"held")}
        need(data["reserve"]<=data["adults"],"cohort reserve exceeds census")
        if "maturity_schedule" in c:
            actual=(mode=="preview" and AuthorityClass(src["authority"]) in ACTUAL_AUTHORITIES and
                    EvidenceLayer(src["layer"])==EvidenceLayer.CURRENT_ACTUAL)
            data["maturity_schedule"]=maturity_schedule(c["maturity_schedule"],data["juveniles"],opening,mode,
                                                       require_actual=actual)
        cohorts[key]=data
    return cohorts


def apply_cohort_event(cohorts, e, period, mode, updated):
    """Deterministic shared stage validation; used at preflight and execution."""
    need("maturity_schedule" not in e and "cohort_maturity" not in e,
         "cohort event cannot introduce or amend a maturity schedule")
    key=label(e["cohort"])
    need(key in cohorts,"unknown cohort")
    c=cohorts[key]
    if e["op"]=="cohort_hold":
        label(e["authorization"])
        held=boolean(e["held"],"held")
        if not held: label(e["independent_assay"])
        c["held"]=held
        return
    need(e["op"]=="cohort_update","unexpected cohort event")
    need(key not in updated,"cohort already updated this period")
    updated.add(key)
    need(not c["held"] or mode=="replay",
         "held cohort cannot be advanced in a forecast; observed census may be recorded")
    laid=integer(e["laid"],"laid")
    hatched=integer(e["hatched"],"hatched")
    matured=integer(e["matured"],"matured")
    egg_loss=integer(e["egg_loss"],"egg loss")
    juvenile_loss=integer(e["juvenile_loss"],"juvenile loss")
    loss=integer(e["loss"],"adult loss")
    need(hatched+egg_loss<=c["eggs"] and matured+juvenile_loss<=c["juveniles"]
         and loss<=c["adults"],"cohort stage exceeds opening census")
    # Legacy historical observations retain their old results/hashes. All
    # future/coarse maturity requires dated opening evidence; current event
    # projections cannot create or amend the maturity schedule.
    if "maturity_schedule" in c or mode=="preview":
        schedule=c.get("maturity_schedule",[])
        remaining=[]; unallocated_loss=juvenile_loss
        for row in schedule:
            # Without an independently identified lost tranche, debit earliest
            # dated stock first: never overstate remaining eligible capacity.
            debit=min(row["count"],unallocated_loss)
            n=row["count"]-debit; unallocated_loss-=debit
            if n: remaining.append({**row,"count":n})
        eligible=sum(row["count"] for row in remaining if row["period"]<=period)
        need(matured<=eligible,"cohort maturation exceeds source-dated eligible juveniles")
        remainder=matured; after=[]
        for row in remaining:
            debit=min(row["count"],remainder) if row["period"]<=period else 0
            n=row["count"]-debit; remainder-=debit
            if n: after.append({**row,"count":n})
        if "maturity_schedule" in c: c["maturity_schedule"]=after
    c["eggs"]+=laid-hatched-egg_loss
    c["juveniles"]+=hatched-matured-juvenile_loss
    c["adults"]+=matured-loss
    c["reserve"]=integer(e["reserve"],"reserve")
    need(c["reserve"]<=c["adults"],"reserve exceeds census")


def validate_cohort_horizon(cohorts, periods, mode):
    """Before any roll/callback, validate all explicit cohort changes on a copy."""
    shadow=deepcopy(cohorts)
    for p in periods:
        updated=set()
        for e in p["events"]:
            if e.get("op") in {"cohort_update","cohort_hold"}:
                period=integer(p["period"],"period")
                evidence(e["source"],period,mode)
                apply_cohort_event(shadow,e,period,mode,updated)


@dataclass(frozen=True)
class Lot:
    id: str
    family: str
    site: str
    owner: str
    flow: str
    unit: str
    grade: str
    release: str
    renewable: bool
    living: bool
    quantity: Decimal
    reserved: Decimal
    source: dict
    parents: tuple[str, ...] = ()

    @property
    def available(self):
        return available_quantity(InventoryPosition(self.site, self.id, self.quantity, self.reserved))

    def __post_init__(self):
        for x in (self.id, self.family, self.site, self.owner, self.unit): label(x)
        need(self.flow in FLOWS and self.grade in {"G0","G1","G2","G3","G4"}
             and self.release in RANK, "invalid material classification")
        need(self.grade != "G0" or self.release == "Q", "rejects must remain quarantined")
        need(not self.living or self.release in {"C3","C4","Q"}, "living stock must remain protected")
        need(self.flow != "BR" or self.living, "breeding stock must be living")
        boolean(self.renewable, "renewable")
        boolean(self.living, "living")
        _ = self.available
        if self.living or self.release in {"C3","C4","Q"}:
            need(self.quantity == self.reserved, "protected material must be fully reserved")

    @classmethod
    def parse(cls, raw, period, mode, parents=()):
        return cls(label(raw["id"]), label(raw["family"]), label(raw["site"]),
                   label(raw["owner"]), raw["flow"], label(raw["unit"]), raw["grade"],
                   raw["release"], boolean(raw["renewable"],"renewable"),
                   boolean(raw["living"],"living"), num(raw["quantity"]),
                   num(raw["reserved"]), evidence(raw["source"],period,mode), parents)


@dataclass(frozen=True)
class Cash:
    free: Decimal
    restricted: Decimal
    research: Decimal
    committed: Decimal
    audit_hold: Decimal = ZERO

    def __post_init__(self):
        for key in ("free","restricted","research","committed","audit_hold"):
            money(str(getattr(self,key)),key)
        need(self.committed <= self.research and self.audit_hold <= self.restricted,
             "cash commitments exceed balance")

    @classmethod
    def parse(cls, o):
        return cls(*(money(o[k],k) for k in ("free","restricted","research","committed")),
                   money(o.get("audit_hold","0")))


@dataclass(frozen=True)
class Policy:
    sweep_rate: Decimal
    sweep_cap: Decimal
    named_rate: Decimal
    research_target: Decimal
    operating_target: Decimal
    long_target: Decimal

    @classmethod
    def parse(cls, o):
        p = cls(num(o["sweep_rate"]), money(o["sweep_cap"]), num(o["named_rate"]),
                money(o["research_target"]),money(o["operating_target"]),money(o["long_target"]))
        need(p.sweep_rate <= ONE and p.named_rate <= ONE and p.long_target >= p.research_target,
             "invalid reserve policy")
        return p


def floor_cent(v):
    return v.quantize(CENT,rounding=ROUND_DOWN)


def close_cash(opening: Cash, policy: Policy, *, gross: Decimal, paid: Decimal,
               hold: Decimal, research_spend: Decimal, new_commitment: Decimal,
               named_profit: Decimal, controller_pass: bool,
               protected_operating: Decimal | None = None) -> tuple[Cash, dict]:
    """Carry one period; eligible external actuals only, no automatic ledger writes.

    All supplied costs and gross must already be reconciled to accepted receipts.
    Named attribution is inside the aggregate transfer, not additional income.
    """
    with localcontext(Context(prec=64)):
        for k,v in dict(gross=gross,paid=paid,hold=hold,research_spend=research_spend,
                        new_commitment=new_commitment,named_profit=named_profit).items():
            need(type(v) is Decimal, f"{k} must be Decimal")
            money(str(v),k)
        boolean(controller_pass,"controller")
        if protected_operating is not None:
            need(type(protected_operating) is Decimal,"protected operating must be Decimal")
            money(str(protected_operating),"protected operating")
        protection = protected_operating if protected_operating is not None else ZERO
        need(named_profit <= max(ZERO,gross-paid-hold), "named profit exceeds eligible surplus")
        commit = opening.committed + new_commitment
        need(commit <= opening.research and research_spend <= commit,
             "research must be funded and committed before spend")
        research_after = opening.research-research_spend
        profit = gross-paid
        posthold = opening.free+profit-hold
        need(posthold >= ZERO, "insufficient operating cash")
        need(posthold >= protection, "insufficient protected operating cash")
        eligible = max(ZERO,profit-hold)
        base = min(policy.sweep_cap,floor_cent(eligible*policy.sweep_rate))
        candidate = ZERO
        if research_after < policy.research_target:
            candidate = min(base,policy.research_target-research_after)
            if candidate == policy.research_target-research_after:
                candidate = min(base, candidate + max(ZERO,posthold-candidate-policy.operating_target),
                                policy.long_target-research_after)
        elif research_after < policy.long_target:
            candidate = min(base,max(ZERO,posthold-policy.operating_target),
                            policy.long_target-research_after)
        candidate = min(candidate, posthold-protection)
        sweep = candidate if controller_pass else ZERO
        frozen = candidate if not controller_pass else ZERO
        named = min(sweep,floor_cent(named_profit*policy.named_rate))
        ending = Cash(posthold-sweep-frozen,opening.restricted+hold+frozen,
                      research_after+sweep,commit-research_spend,opening.audit_hold+frozen)
        need(ending.free+ending.restricted+ending.research ==
             opening.free+opening.restricted+opening.research+profit-research_spend,
             "cash conservation failed")
        result = dict(gross=gross,paid=paid,profit=profit,hold=hold,eligible=eligible,
                      sweep_candidate=candidate,sweep=sweep,audit_frozen=frozen,
                      named_within_sweep=named,research_spend=research_spend,
                      research_uncommitted=ending.research-ending.committed)
        if protected_operating is not None: result["protected_operating"]=protection
        return ending, result


def run_materials(request: dict) -> dict:
    """Run a sequence of periods atomically in memory; return hash-bound receipts.

    Replay imports already resolved quantities, never rolls. Preview rolls only
    explicit recurring harvest rules; no hidden species parameters.
    """
    with localcontext(Context(prec=64)):
        return _run(request)


def _audit_close_hash(period, parent_hash, entries, fin, state, lot_cache):
    """Exact legacy canonical SHA-256 without re-encoding unchanged lots.

    The cache is private to one independently replayed segment; entries are
    (immutable Lot object, canonical JSON bytes). Lot changes use replace(),
    hence a changed object is always re-encoded, including its provenance.
    No stored receipt, checkpoint hash or caller-supplied digest is trusted.
    """
    def encoded(value):
        return canonical_dumps(value).encode("utf-8")

    def object_bytes(items):
        return b"{" + b",".join(encoded(key)+b":"+value for key,value in sorted(items.items())) + b"}"

    rows=[]
    for lot in state["lots"]:
        cached=lot_cache.get(lot.id)
        if cached is None or cached[0] is not lot:
            cached=(lot,encoded(lot))
            lot_cache[lot.id]=cached
        rows.append(cached[1])
    state_bytes=object_bytes({key: (b"["+b",".join(rows)+b"]" if key=="lots" else encoded(value))
                              for key,value in state.items()})
    body_bytes=object_bytes(dict(period=encoded(period),parent_hash=encoded(parent_hash),
                                 entries=encoded(entries),financial=encoded(fin),state=state_bytes))
    return hashlib.sha256(body_bytes).hexdigest()


def _run(r, *, after_close=None, _opening_research_cash=None, _resume=None, _capture=None,
         _audit_commitments_only=False):
    # Only the internal, non-posting GM timeline supplies a trusted host
    # callback, never a request field. Ordinary material/store replay remains
    # entirely declarative and keeps its original hashes.
    need((after_close is None and _opening_research_cash is None) or r.get("mode")=="preview",
         "research hook requires preview mode")
    # Resume/capture are trusted internal arguments of the compact journal,
    # never request fields. GM callbacks have separate private engine state;
    # no portable materials checkpoint can authorize resuming those callbacks.
    need((after_close is None and _opening_research_cash is None) or (_resume is None and _capture is None),
         "research hook cannot use a materials-only checkpoint")
    # No public request can select this path. It produces only independently
    # recomputed period commitments (not a public material result/receipt).
    need(not _audit_commitments_only or (_capture is not None and after_close is None
         and _opening_research_cash is None), "commitment replay requires internal material capture")
    lot_cache={} if _audit_commitments_only else None
    need(isinstance(r,dict) and r.get("schema")==SCHEMA,"wrong materials schema")
    mode = r["mode"]; need(mode in {"preview","replay"},"only preview or replay")
    scope = label(r["scope"]); opening_period=integer(r["opening_period"],"opening period")
    seed = r.get("seed")
    need((mode=="replay" and seed is None) or (mode=="preview" and isinstance(seed,str)
         and 0<len(seed)<=256),"preview requires seed; replay never rolls")
    # Hash includes full caller-defined provenance and input plan, not just results.
    request_hash=canonical_hash(r)
    cash=Cash.parse(r["cash"]); policy=Policy.parse(r["policy"])
    evidence(r["opening_source"],opening_period,mode)
    evidence(r["policy_source"],opening_period,mode)
    need(isinstance(r["eligible_owners"],list),"consolidation perimeter must be a list")
    eligible_owners=set(map(label,r["eligible_owners"]))
    need(eligible_owners and len(eligible_owners)==len(r["eligible_owners"]), "invalid consolidation perimeter")
    lots={}; seen=set(); recovery_seen=set(); purchase_documents=set(); history=[]; rolls=[]
    from .industrial_contracts import ContractBook
    contract_book=ContractBook()
    if "opening_contracts" in r:
        contract_book.load_opening(r["opening_contracts"],opening_period,mode,eligible_owners)
        seen.update("contract:"+cid for cid in contract_book.contracts)
    registry=None
    if "registry" in r:
        from .industrial_registry import MaterialRegistry
        registry=MaterialRegistry(r["registry"],opening_period,mode)
    cohorts=parse_cohorts(r["cohorts"],opening_period,mode)
    def add(lot):
        need(lot.id not in lots,"duplicate lot id")
        if registry is not None: registry.validate(lot)
        lots[lot.id]=lot
    for row in r["opening_lots"]:
        add(Lot.parse(row,opening_period,mode))
    def cut(lid,qty,*,protected=False):
        lot=lots[lid]
        need(qty>ZERO and qty<=(lot.quantity if protected else lot.available),"insufficient eligible inventory")
        need(protected or not lot.living,"living stock cannot be consumed")
        reserved=max(ZERO,lot.reserved-qty) if protected else lot.reserved
        lots[lid]=replace(lot,quantity=lot.quantity-qty,reserved=reserved)
        return lot
    periods=r["periods"]; need(isinstance(periods,list) and 1<=len(periods)<=120,"invalid periods")
    recurring=r.get("recurring",[])
    need(mode=="preview" or not recurring,"replay cannot generate recurring harvests")
    opening_body={"scope":scope,"opening_period":opening_period,"lots":lots,
                  "cash":cash,"cohorts":cohorts,"source":r["opening_source"]}
    if "opening_contracts" in r:
        opening_body["contracts"]=r["opening_contracts"]
    opening_research=None
    if _opening_research_cash is not None:
        # Bind the adjustment as its own projection, not a replacement for
        # the actual source or the caller's opening cash. The trusted GM has
        # already performed the authorized research in an independent ledger.
        next_cash=Cash.parse(_opening_research_cash)
        need((next_cash.free,next_cash.restricted,next_cash.audit_hold)==
             (cash.free,cash.restricted,cash.audit_hold),"opening research changed protected commercial cash")
        need(next_cash.research<=cash.research and
             next_cash.research-next_cash.committed<=cash.research-cash.committed,
             "opening research created or released funds")
        opening_research={"opening_cash":cash,"post_research_cash":next_cash,
                          "research_spent":cash.research-next_cash.research}
        opening_body["opening_research"]=opening_research
        cash=next_cash
    parent_hash=canonical_hash(opening_body)
    previous_period=opening_period
    if _resume is not None:
        from .materials_checkpoint_state import restore_state
        previous_period,parent_hash,lots,cash,cohorts,seen,recovery_seen,purchase_documents,contract_book = restore_state(
            _resume, r, registry)
    validate_cohort_horizon(cohorts,periods,mode)
    for i,p in enumerate(periods,1):
        period=integer(p["period"],"period"); need(period==previous_period+i,"nonconsecutive period")
        evidence(p["source"],period,mode)
        gross=paid=hold_released=ZERO
        ctrl=p["close"]
        protected_operating = (money(ctrl["protected_operating"],"protected operating")
                               if "protected_operating" in ctrl else None)
        labor={}; recipe_usage={}; updated_cohorts=set()
        entries=[]
        journal_start=len(contract_book.journal)
        start_quantities={k:v.quantity for k,v in lots.items()}
        changes={}
        def record(lid,delta):
            changes[lid]=changes.get(lid,ZERO)+delta
        def cost(e):
            nonlocal paid
            value=money(e.get("cost","0"),"paid cost")
            need(value==ZERO or e.get("payer") in eligible_owners,"paid cost outside consolidation perimeter")
            need(paid+value<=cash.free+gross,"unfunded paid cost")
            if value and protected_operating is not None:
                need(paid+value+money(ctrl["hold"])+protected_operating<=cash.free+gross,
                     "paid cost invades protected operating cash")
            paid+=value
            return value
        generated=[]
        for rule in recurring:
            start=integer(rule["start_period"],"rule start")
            end=integer(rule["end_period"],"rule end")
            need(start<=end,"invalid recurring interval")
            if start<=period<=end:
                e=dict(rule["event"])
                need(e["op"]=="harvest_rule","recurrence must be harvest rule")
                e["id"]=f'{label(rule["id"])}:{period}'
                e["lot"]=dict(e["lot"],id=e["id"]+":lot")
                generated.append(e)
        need(len(p["events"])+len(generated)<=10000,"period event limit exceeded")
        unique_harvest_rules([*p["events"], *generated])
        for e,scheduled in [(e,False) for e in p["events"]]+[(e,True) for e in generated]:
            key=label(e["id"]);need(key not in seen,"duplicate receipt/event ID")
            seen.add(key); evidence(e["source"],period,mode); op=e["op"]
            receipt={"id":key,"op":op,"source":e["source"],"event_hash":canonical_hash(e)}
            if op in {"receipt","recover","harvest_observed","harvest_rule"}:
                raw=dict(e["lot"])
                need(raw["flow"] in ({"IN","BR"} if op=="receipt" else
                     {"FR","BY"} if op=="recover" else {"RN","BY"}),"wrong material flow for intake")
                evidence(raw["source"],period,mode)
                if op=="harvest_rule":
                    need(mode=="preview","replay may not generate yield")
                    c=cohorts[e["cohort"]]
                    need(raw["site"]==c["site"] and raw["owner"]==c["owner"],
                         "wrong cohort site/owner")
                    # A safety hold stops the affected scheduled collection, not the
                    # rest of the economy. Explicit attempts remain invalid.
                    if scheduled and c["held"]:
                        receipt.update(status="held",quantity=ZERO,paid=ZERO)
                        entries.append(receipt)
                        continue
                    need(not c["held"],"cohort held")
                    need(raw["renewable"] and not raw["living"],"harvest rule needs renewable detached output")
                    target=integer(e["target"],"target",3,30)
                    times=integer(e["collections"],"collections",1,60)
                    rate=num(e["per_adult"],positive=True); base=num(e["factor_base"])
                    step=num(e["factor_step"]); fail=num(e["failure_factor"])
                    need(fail<=ONE,"failure multiplier exceeds one")
                    q=ZERO
                    for n in range(times):
                        # Stable under an append-only planning horizon. The request
                        # hash still binds inputs/results, but must not reroll a prior month.
                        coord=("materials-v2",scope,str(period),key,str(n))
                        dice=[_die(sides=6,seed=seed,coordinate=(*coord,str(j))) for j in range(3)]
                        outcome=classify_3d6(total=sum(dice),effective_target=target)
                        face=_die(sides=6,seed=seed,coordinate=(*coord,"yield"))
                        amount=Decimal(c["adults"]-c["reserve"])*rate*(base+step*(face-1))
                        if outcome in {"failure","critical_failure","failure_by_5_plus"}: amount*=fail
                        q+=amount
                        rolls.append(dict(period=period,event=key,collection=n,dice=dice,target=target,
                                          outcome=outcome,yield_die=face,quantity=amount))
                    raw["quantity"]=str(q)
                    if raw["release"] in {"C3","C4","Q"}: raw["reserved"]=str(q)
                    else: raw["reserved"]="0"
                lot=Lot.parse(raw,period,mode)
                need(lot.quantity>ZERO or op=="harvest_rule","empty receipt")
                if op=="receipt" and "purchase_id" in e:
                    # Optional purchase-specific receipt envelope. Legacy
                    # imports and historical results without it remain unchanged.
                    label(e["purchase_id"]); label(e["agreement"])
                    supplier=label(e["supplier"])
                    need(supplier not in eligible_owners and lot.owner in eligible_owners
                         and not lot.living and lot.release in {"C0","C1","C2"}
                         and lot.grade!="G0" and e["payer"]==lot.owner and lot.flow=="IN",
                         "purchase receipt not external qualified stock")
                    if lot.release=="C2": label(e["authorization"])
                    unit_price=money(e["unit_price"],"signed unit price")
                    paid_amount=money(e["cost"],"purchase payment")
                    need(lot.quantity*unit_price==paid_amount,"purchase paid amount mismatch")
                    src=e["source"]
                    need(AuthorityClass(src["authority"]) in {AuthorityClass.RATIFIED_CAMPAIGN_STATE,
                          AuthorityClass.OBSERVED_OPERATING_STATE} and src["period"]==period and
                         EvidenceLayer(src["layer"]) in ({EvidenceLayer.CURRENT_ACTUAL}
                            if mode=="preview" else {EvidenceLayer.CURRENT_ACTUAL,EvidenceLayer.HISTORICAL_OBSERVATION}),
                         "purchase receipt must be actual period evidence")
                    for kind in ("delivery_receipt","quality_receipt","payment_receipt"):
                        if kind=="payment_receipt" and paid_amount==ZERO and e.get(kind) is None:
                            continue
                        ref=label(e[kind])
                        doc=(kind,ref)
                        need(doc not in purchase_documents,"duplicate purchase source document")
                        purchase_documents.add(doc)
                    receipt.update(purchase_id=e["purchase_id"],supplier=supplier,
                                   agreement=e["agreement"],delivery_receipt=e["delivery_receipt"],
                                   quality_receipt=e["quality_receipt"],payment_receipt=e.get("payment_receipt"))
                if op=="recover":
                    need(not lot.living and not lot.renewable,"finite recovery must be nonliving and finite")
                    rec=(label(e["recovery_record"]),lot.family)
                    need(rec not in recovery_seen,"duplicate finite recovery record")
                    recovery_seen.add(rec)
                if op.startswith("harvest"):
                    need(lot.renewable and not lot.living,"harvest must be renewable detached output")
                    if "cohort" in e:
                        c=cohorts[e["cohort"]]
                        need(not c["held"] and lot.site==c["site"] and lot.owner==c["owner"],
                             "cohort held or wrong site/owner")
                add(lot); record(lot.id,lot.quantity); receipt["quantity"]=lot.quantity
                receipt["paid"]=cost(e)
            elif op=="cohort_update":
                apply_cohort_event(cohorts,e,period,mode,updated_cohorts)
                receipt["paid"]=cost(e)
            elif op=="cohort_hold":
                apply_cohort_event(cohorts,e,period,mode,updated_cohorts)
                receipt["paid"]=cost(e)
            elif op=="transfer":
                lid=label(e["lot_id"]); prior=lots[lid]
                q=num(e["quantity"],positive=True); destination=label(e["destination_site"])
                label(e["transport_receipt"])
                need(e["unit"]==prior.unit and destination!=prior.site and not prior.living,
                     "invalid transfer unit, destination or living stock")
                if prior.release in {"C2","C3","C4","Q"}: label(e["authorization"])
                protected=prior.release in {"C3","C4","Q"}
                cut(lid,q,protected=protected);record(lid,-q)
                # Title and classification follow the material. Transit is an
                # evidenced receipt, not a sale or an assumed source of supply.
                moved=replace(prior,id=label(e["new_lot_id"]),site=destination,
                              quantity=q,reserved=q if protected else ZERO,
                              source=e["source"],parents=(lid,))
                add(moved);record(moved.id,q)
                receipt.update(quantity=q,paid=cost(e))
            elif op in {"reserve","consume","discard","sale","internal_issue"}:
                lid=label(e["lot_id"]);lot=lots[lid];q=num(e["quantity"],positive=True)
                need(e["unit"]==lot.unit,"unit mismatch")
                if op=="reserve":
                    need(q<=lot.available,"reserve exceeds available")
                    lots[lid]=replace(lot,reserved=lot.reserved+q)
                elif op=="sale":
                    need(lot.release in {"C0","C1","C2"} and not lot.living and lot.grade!="G0",
                         "material not released for sale")
                    if lot.release=="C2":label(e["buyer_authorization"])
                    need(boolean(e["external"],"external") and boolean(e["accepted"],"accepted"),
                         "only accepted external sale is earned")
                    label(e["buyer"]);label(e["contract_id"])
                    need(lot.owner in eligible_owners and e["buyer"] not in eligible_owners,
                         "internal or outside-perimeter transfer is not revenue")
                    contract="contract:"+e["contract_id"]
                    need(contract not in seen,"duplicate settled contract")
                    seen.add(contract)
                    price=money(e["unit_price"],"unit price")
                    cleared=money(e["collected"],"collected")
                    need(cleared==invoice_value(q,price,invoice_terms(e)),"accepted shipment not fully settled")
                    cut(lid,q);record(lid,-q);gross+=cleared;receipt["earned"]=cleared
                else:
                    need(not lot.living,"living stock cannot be consumed or discarded as material")
                    protected=lot.release in {"C3","C4","Q"}
                    if lot.release=="C2": label(e["authorization"])
                    if protected:
                        need(op!="consume" or lot.release=="C3","sealed/quarantine material not consumable")
                        label(e["authorization"])
                        need(op=="discard" or lot.release=="C3","sealed stock cannot be internally issued")
                    cut(lid,q,protected=protected);record(lid,-q)
                receipt["quantity"]=q
                receipt["paid"]=cost(e)
            elif op=="process":
                label(e["recipe"]);label(e["qualification"])
                batches=num(e["batches"],positive=True)
                site=label(e["site"])
                recipe_key=(site,e["recipe"])
                batch_cap=num(e["batch_cap"])
                cap,used=recipe_usage.get(recipe_key,(batch_cap,ZERO))
                need(cap==batch_cap and used+batches<=cap,"recipe capacity exceeded or inconsistent")
                recipe_usage[recipe_key]=(cap,used+batches)
                labor_cap=num(e["labor_available"])
                cap,used=labor.get(site,(labor_cap,ZERO))
                hours=num(e["labor_per_batch"])*batches
                need(cap==labor_cap and used+hours<=cap,"labour exceeded or inconsistent")
                labor[site]=(cap,used+hours)
                parents=[]; parent_lots=[]
                need(e["inputs"] and e["outputs"],"recipe requires inputs and outputs")
                receipt.update(process_yield(e))
                for inp in e["inputs"]:
                    lid=label(inp["id"]); lot=lots[lid];q=num(inp["per_batch"],positive=True)*batches
                    need(inp["unit"]==lot.unit and lot.site==site and not lot.living and lot.release not in {"C4","Q"},
                         "recipe input disallowed or wrong unit")
                    if lot.release in {"C2","C3"}:label(e["authorization"])
                    cut(lid,q,protected=lot.release=="C3");record(lid,-q)
                    parents.append(lid);parent_lots.append(lot)
                for out in e["outputs"]:
                    raw=dict(out["lot"]);q=num(out["per_batch"],positive=True)*batches
                    raw["quantity"]=str(q);raw["reserved"]=str(q if raw["release"] in {"C3","C4","Q"} else ZERO)
                    need(not raw["living"] and raw["flow"] in {"PR","FG","BY","W"},"invalid processed output")
                    need(not raw["renewable"] or any(l.renewable for l in parent_lots),
                         "finite recipe inputs cannot produce renewable-labelled output")
                    need(all(raw["owner"]==l.owner and raw["site"]==l.site for l in parent_lots),
                         "process cannot change ownership or site")
                    if RANK[raw["release"]]<max(RANK[l.release] for l in parent_lots):
                        label(e["release_authorization"]);label(e["independent_assay"])
                    lot=Lot.parse(raw,period,mode,tuple(parents)); add(lot);record(lot.id,q)
                receipt["paid"]=cost(e)
            elif op=="reclassify":
                lid=label(e["lot_id"]); prior=lots[lid]
                need(not prior.living and prior.release!="C4","living/sealed stock cannot be released")
                label(e["authorization"]);label(e["independent_assay"])
                raw=dict(e["lot"]);q=num(raw["quantity"],positive=True)
                need(raw["family"]==prior.family and raw["unit"]==prior.unit and raw["owner"]==prior.owner
                     and raw["site"]==prior.site and raw["flow"]==prior.flow
                     and raw["renewable"]==prior.renewable and not raw["living"],"reclassification changed material identity")
                # A grade or release-class assay is not authority to empty
                # ordinary operational or contractual reservations.
                cut(lid,q,protected=prior.release in {"C3","Q"});record(lid,-q)
                lot=Lot.parse(raw,period,mode,(lid,));add(lot);record(lot.id,q)
                receipt["paid"]=cost(e)
            elif op=="hold_release":
                # Only ordinary restricted cash may be released. Audit freezes
                # require a different, independently authorized remediation.
                label(e["release_authority"])
                doc="hold-release:"+canonical_hash(label(e["release_receipt"]))
                need(doc not in seen,"duplicate hold release receipt")
                seen.add(doc)
                amount=money(e["amount"],"hold release")
                need(ZERO<amount<=cash.restricted-cash.audit_hold,
                     "hold release exceeds non-audit restricted cash")
                cash=replace(cash,free=cash.free+amount,restricted=cash.restricted-amount)
                hold_released+=amount
                receipt.update(released=amount,paid=cost(e))
            elif op=="contract_open":
                cid=label(e["contract_id"])
                need("contract:"+cid not in seen,"duplicate contract identifier")
                seen.add("contract:"+cid)
                contract_book.add(e,period,eligible_owners)
                receipt["paid"]=cost(e)
            elif op=="contract_pay":
                cleared=contract_book.pay(e)
                gross+=cleared
                receipt.update(cleared=cleared,paid=cost(e))
            elif op=="contract_delivery":
                lid=label(e["lot_id"])
                def deliver(accepted,rejected):
                    prior=cut(lid,accepted+rejected);record(lid,-accepted-rejected)
                    if rejected:
                        held=replace(prior,id=label(e["rejected_lot_id"]),release="Q",
                                     grade="G0",quantity=rejected,reserved=rejected,
                                     source=e["source"],parents=(lid,))
                        add(held);record(held.id,rejected)
                accepted,rejected,cleared=contract_book.delivery(e,lots[lid],deliver)
                gross+=cleared
                receipt.update(quantity=accepted,rejected=rejected,cleared=cleared,paid=cost(e))
            elif op=="contract_refund":
                contract_book.refund(e)
                receipt["paid"]=cost(e)
            elif op=="contract_close":
                contract_book.close(e)
                receipt["paid"]=cost(e)
            elif op=="expense":
                receipt["paid"]=cost(e)
            elif op=="settled_service":
                label(e["contract_id"]);label(e["buyer"])
                need(label(e["seller"]) in eligible_owners and e["buyer"] not in eligible_owners,
                     "service outside perimeter or internal")
                contract="contract:"+e["contract_id"];need(contract not in seen,"duplicate settled contract")
                seen.add(contract)
                need(boolean(e["external"],"external") and boolean(e["accepted"],"accepted"),"service not accepted external")
                amount=money(e["collected"]);gross+=amount;receipt["earned"]=amount;receipt["paid"]=cost(e)
            else: raise MaterialsError("unknown material operation")
            entries.append(receipt)
        for lid,l in lots.items():
            need(start_quantities.get(lid,ZERO)+changes.get(lid,ZERO)==l.quantity,
                 "lot conservation failed")
        ctrl=p["close"]
        cash,fin=close_cash(cash,policy,gross=gross,paid=paid,hold=money(ctrl["hold"]),
              research_spend=money(ctrl["research_spend"]),new_commitment=money(ctrl["new_commitment"]),
              named_profit=money(ctrl["named_profit"]),controller_pass=boolean(ctrl["controller_pass"],"controller"),
              protected_operating=protected_operating)
        if hold_released: fin["hold_released"]=hold_released
        state={"lots":list(lots.values()),"cohorts":cohorts.copy(),"cash":cash}
        if contract_book.contracts:
            state["contracts"]=contract_book.snapshot(period)
            state["customer_advance_escrow"]=sum((c.advance for c in contract_book.contracts.values()),ZERO)
            state["contract_receivables"]=sum((c.receivable for c in contract_book.contracts.values()),ZERO)
            state["contract_journal"]=contract_book.journal[journal_start:]
        if after_close is not None:
            # The callback cannot mutate stock, contracts, operating cash or
            # the source request; it receives an independent JSON-safe view.
            commercial_cash=cash
            next_cash=Cash.parse(after_close(period,json_safe(state),json_safe(fin)))
            need((next_cash.free,next_cash.restricted,next_cash.audit_hold)==
                 (cash.free,cash.restricted,cash.audit_hold),"research changed protected commercial cash")
            need(next_cash.research<=cash.research and
                 next_cash.research-next_cash.committed<=cash.research-cash.committed,
                 "research checkpoint created or released funds")
            cash=next_cash
            state["cash"]=cash
            fin["after_close_research"]={"commercial_cash":commercial_cash,
                 "research_spent":commercial_cash.research-cash.research,
                 "committed_after":cash.committed,"uncommitted_after":cash.research-cash.committed}
        if _audit_commitments_only:
            close=_audit_close_hash(period,parent_hash,entries,fin,state,lot_cache)
            history.append(dict(period=period,parent_hash=parent_hash,state_hash=close))
            parent_hash=close
        else:
            body=json_safe(dict(period=period,parent_hash=parent_hash,entries=entries,financial=fin,state=state))
            body["state_hash"]=canonical_hash(body);parent_hash=body["state_hash"];history.append(body)
    if _capture is not None:
        from .materials_checkpoint_state import capture_state
        _capture(capture_state(r,period,parent_hash,lots,cash,cohorts,seen,
                               recovery_seen,purchase_documents,contract_book))
    if _audit_commitments_only:
        # The audit uses the exact per-period and dice commitments and captured
        # continuation state, not a duplicate cumulative public result hash.
        return json_safe(dict(schema="tnp.internal.materials-audit-commitments/1",
                              periods=history,rolls=rolls,canonical=False,
                              campaign_time_advanced=False,ledger={"postable":False},
                              notion={"write_attempted":False}))
    result=json_safe(dict(schema=RESULT_SCHEMA,mode=mode,scope=scope,request_hash=request_hash,
                          periods=history,rolls=rolls,canonical=False,campaign_time_advanced=False,
                          ledger={"transaction_count":0,"posting_count":0,"postable":False},
                          notion={"write_attempted":False,"applied_count":0}))
    if opening_research is not None:
        result["opening_research"]=json_safe(opening_research)
    if registry is not None: result["registry_coverage"]=registry.coverage()
    result["result_hash"]=canonical_hash(result)
    return result


def main():
    import argparse, json
    from pathlib import Path
    p=argparse.ArgumentParser(description="Evidence-bound material preview or historical replay")
    p.add_argument("request",type=Path);p.add_argument("--output",type=Path)
    args=p.parse_args()
    result=run_materials(json.loads(args.request.read_text(encoding="utf-8")))
    rendered=json.dumps(result,indent=2,ensure_ascii=False,allow_nan=False)+"\n"
    if args.output:
        with args.output.open("x",encoding="utf-8") as f:f.write(rendered)
    else: print(rendered,end="")

if __name__=="__main__": main()
