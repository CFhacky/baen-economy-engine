"""Independent host authorization for a source-bound GM preview.

A receipt hash authenticates a source read, not a caller's transcription.
The host supplies the exact independently prepared records, never derives
them from the request under review. The low-level materials/biology
calculators are untrusted nonposting simulators; this is the authority
boundary before any GM callback, stochastic operation or engine execution.
"""
from collections import Counter

from .materials import integer, label, money, need, num, process_yield
from .operator_codec import canonical_hash

SCHEMA = "tnp.gm.material-authority/1"


def _rows(rows, name):
    need(type(rows) is list and len(rows)<=10000 and all(type(r) is dict for r in rows),
         f"invalid {name} list")
    return rows


def is_purchase_receipt(e):
    """Incomplete purchase identity is still a purchase, never free intake."""
    return bool({"purchase_id","supplier","agreement","unit_price","payment_receipt",
                 "delivery_receipt","quality_receipt"} & set(e) or
                money(e.get("cost","0"),"receipt cost")>0)


def _bounded_process(e):
    """A qualified GM recipe always declares output-unit bounds.

    The host's exact independently admitted event binds the actual input
    and output rates, units, labor and capacity—including conversions for
    which a physical same-unit mass balance cannot be inferred.
    """
    need(e.get("op")=="process","GM production candidate must be a process")
    need("yield_limits" in e,"GM process requires explicit yield limits")
    need(e["inputs"] and e["outputs"],"recipe requires inputs and outputs")
    process_yield(e)


def _scan(packet):
    m=packet["materials"]
    opening=integer(m["opening_period"],"commercial opening period")
    periods=_rows(m["periods"],"material periods")
    need(1<=len(periods)<=120,"invalid material periods")
    found=[]; purchases=[]
    # Class, living status, and identity are tracked over the exact supplied
    # chronological stream. Unseen identities fail closed, including implicit
    # stochastic biology outputs, which cannot be assumed freely released.
    lots={}
    pop={c["id"]:(c["adults"],c["reserve"]) for c in _rows(m["cohorts"],"cohort")}
    def controlled(lid):
        release,living=lots.get(lid,("Q",True))
        return living is not False or release not in {"C0","C1"}
    def learn(lid, state):
        # The engine retains consumed IDs as well as active stock. An ID
        # cannot describe a second lot or weaken the original classification.
        need(lid not in lots,"duplicate lot ID in host authority stream")
        lots[lid]=state
    def remember(lot):
        learn(lot["id"],(lot["release"],lot["living"]))
    for l in _rows(m["opening_lots"],"opening lot"):
        remember(l)
    recurring=_rows(m.get("recurring",[]),"recurring material rules")

    # Biology rows are caller-submitted inputs, not the engine's internally
    # generated harvest/feeding receipts. A paid biological arrival cannot
    # sidestep procurement proof by being moved into another input list.
    b=packet.get("biology",{})
    for e in _rows(b.get("opening_feed_expiries",[]),"opening feed expiries"):
        found.append((opening,"biology_expiry",e))
    biology={}
    for row in _rows(b.get("periods",[]),"biology periods"):
        period=integer(row["period"],"biology period")
        need(period not in biology,"duplicate biology period")
        biology[period]=row
        for op,kind in (("arrivals","biology_arrival"),("hold_releases","biology_hold_release"),("feed_expiries","biology_expiry")):
            for e in _rows(row.get(op,[]),op):
                found.append((period,kind,e))
                if op=="arrivals" and is_purchase_receipt(e): purchases.append((period,e))
    for rule in recurring:
        start=integer(rule["start_period"],"rule start")
        end=integer(rule["end_period"],"rule end",start)
        if max(start,opening+1)<=min(end,opening+len(periods)):
            found.append((max(start,opening+1),"recurring_harvest_rule",rule))
    for offset,row in enumerate(periods,1):
        period=integer(row["period"],"material period",opening+offset,opening+offset)
        for e in _rows(biology.get(period,{}).get("arrivals",[]),"biology arrivals"):
            remember(e["lot"])
        for e in _rows(row.get("events",[]),"material events"):
            op=e["op"]; hit=False
            if op=="receipt":
                if is_purchase_receipt(e): purchases.append((period,e))
                else: hit=True
            elif op in {"recover","harvest_observed","harvest_rule","reclassify","hold_release","discard"}:
                hit=True
            elif op in {"transfer","consume","internal_issue","sale","contract_delivery"}:
                hit=controlled(e["lot_id"])
            elif op=="cohort_hold":
                hit=e.get("held") is not True
            elif op=="cohort_update":
                new=integer(e["reserve"],"cohort reserve")
                loss=integer(e["loss"],"adult loss")
                mature=integer(e["matured"],"matured")
                if e["cohort"] not in pop: hit=True
                else:
                    adults,reserve=pop[e["cohort"]]
                    # Aggregate records cannot establish which individual
                    # died. Any adult loss when reserves exist is controlled,
                    # including replacing a reserved victim with maturation.
                    hit=new<reserve or bool(loss and reserve)
                    pop[e["cohort"]]=(adults+mature-loss,new)
            elif op=="process":
                # Even freely released inputs cannot authorize a caller to
                # invent a new production yield or cross-unit conversion.
                _bounded_process(e)
                hit=True
            if hit: found.append((period,"material_event",e))
            if op=="transfer":
                learn(e["new_lot_id"],lots.get(e["lot_id"],("Q",True)))
            if op=="contract_delivery" and num(e["rejected"])>0:
                learn(e["rejected_lot_id"],("Q",False))
            if op=="process":
                for out in e["outputs"]: remember(out["lot"])
            # Only these engine operations actually create the named lot.
            # A decoy 'lot' on e.g. expense has no bearing on the ledger.
            if op in {"receipt","recover","harvest_observed","harvest_rule","reclassify"}:
                remember(e["lot"])
        # Generated recurring harvest executes after the explicit events in
        # this same period. Never register a future lot before its creation.
        for rule in recurring:
            start=integer(rule["start_period"],"rule start")
            end=integer(rule["end_period"],"rule end",start)
            need(rule["event"]["op"]=="harvest_rule","recurrence must be harvest rule")
            if start<=period<=end:
                lot=rule["event"]["lot"]
                remember(dict(lot,id=f'{label(rule["id"])}:{period}:lot'))
    # Every alternative must be independently authorized before a solver can
    # select a quantity. Its exact event template (including batch cap,
    # parent lots, yield bounds and release/assay) is the permitted recipe,
    # even if it uses only ordinary C0/C1 stock.
    for key,name in (("production","candidates"),("joint","production_candidates")):
        for row in _rows(packet.get(key,{}).get(name,[]),"production candidates"):
            e=row["event"]
            _bounded_process(e)
            found.append((opening+1,"production_candidate",e))
    return found,purchases


def controlled_records(packet):
    """Pure classification helper for review; never prepare proof from it."""
    return _scan(packet)[0]


def check_material_authority(packet, allowed_sources, trusted_material_authority=None, *, trusted_purchase_events=None):
    """Compare all independently prepared authority records, fail on extra/missing.

    Host proof is a separate keyword, not an accepted packet field. A trusted
    purchase close must have independently recomputed its emitted receipts;
    direct callers cannot substitute a signed label or merely a cost.
    """
    from .gm_preview import _source
    opening=integer(packet["materials"]["opening_period"],"commercial opening period")
    found,purchases=_scan(packet)
    actual=trusted_material_authority
    if actual is None:
        need(not found,"stock intake or lock release requires independently prepared host authority")
        entries=[]
    else:
        need(type(actual) is dict and set(actual)=={"schema","entries"} and actual["schema"]==SCHEMA,
             "invalid host material authority")
        entries=[]
        for entry in _rows(actual["entries"],"host material authority"):
            need(set(entry)=={"period","kind","record","source"} and type(entry["record"]) is dict,
                 "invalid host material authority entry")
            period=integer(entry["period"],"authority period",opening)
            src=entry["source"]
            need(type(src) is dict and type(src.get("period")) is int and opening<=src["period"]<=period,
                 "host material authority source outside covered period")
            _source(src,allowed_sources,src["period"],require_actual=True)
            entries.append((period,entry["kind"],entry["record"]))
    def keys(rows):
        return Counter(canonical_hash(list(row)) for row in rows)
    need(keys(found)==keys(entries),"stock intake or lock release differs from host-prepared authority")
    supplied=_rows([] if trusted_purchase_events is None else trusted_purchase_events,"trusted purchase events")
    need(keys(purchases)==keys([(e["source"]["period"],e) for e in supplied]),
         "signed or paid receipt differs from independently reconciled procurement close")
    for period,kind,e in found:
        if kind=="biology_arrival" or e.get("op") in {"receipt","recover","harvest_observed"}:
            for src in (e["source"],e["lot"]["source"]):
                _source(src,allowed_sources,period,require_actual=True)
    for period,e in purchases:
        for src in (e["source"],e["lot"]["source"]):
            _source(src,allowed_sources,period,require_actual=True)
