"""Input-only checks independent of prospective stock, money, or dice."""
from .materials import (Lot, Policy, Cash, boolean, evidence, integer, label,
                        money, need, num, invoice_terms, invoice_value, process_yield, unique_harvest_rules)

# Validate identifiers and scalar types for every explicitly supplied event,
# even one following a harvest or negotiation. Balance, available stock,
# and generated lot identities remain the execution ledger's responsibility.
IDS = {
    "receipt": (), "recover": ("recovery_record",), "harvest_observed": (),
    "harvest_rule": ("cohort",), "cohort_update": ("cohort",),
    "cohort_hold": ("cohort","authorization"),
    "transfer": ("lot_id","unit","destination_site","transport_receipt","new_lot_id"),
    "reserve": ("lot_id","unit"), "consume": ("lot_id","unit"),
    "discard": ("lot_id","unit"), "internal_issue": ("lot_id","unit"),
    "sale": ("lot_id","unit","buyer","contract_id"), "process": ("recipe","qualification","site"),
    "reclassify": ("lot_id","authorization","independent_assay"),
    "contract_open": ("contract_id","seller","buyer","family","unit","agreement","price_authority"),
    "contract_pay": ("contract_id","payment_receipt"), "contract_delivery": ("contract_id","lot_id","unit","delivery_receipt","quality_receipt"),
    "contract_refund": ("contract_id","refund_receipt"), "contract_close": ("contract_id",),
    "hold_release": ("release_authority","release_receipt"),
    "expense": (), "settled_service": ("contract_id","buyer","seller"),
}


def _event(e, period, owners, registry, *, recurring=False):
    need(type(e) is dict,"material event must be an object")
    op=e.get("op")
    need(isinstance(op,str) and op in IDS,"unknown material operation")
    if not recurring:
        label(e["id"])
    evidence(e["source"],period,"preview")
    for k in IDS[op]: label(e[k])
    paid=money(e.get("cost","0"),"paid cost")
    need(not paid or e.get("payer") in owners,"paid cost outside consolidation perimeter")
    if op in {"receipt","recover","harvest_observed","harvest_rule","reclassify"}:
        raw=dict(e["lot"])
        if op=="harvest_rule":
            need(raw["renewable"] is True and raw["living"] is False,"harvest rule needs renewable detached output")
            # The ledger derives these two quantities from the reserved dice.
            raw.update(quantity="0",reserved="0")
        lot=Lot.parse(raw,period,"preview")
        registry.validate(lot)
        if op!="harvest_rule":
            need(lot.quantity>0,"empty receipt")
        flows={"receipt":{"IN","BR"},"recover":{"FR","BY"},"harvest_observed":{"RN","BY"},"harvest_rule":{"RN","BY"}}
        if op in flows: need(lot.flow in flows[op],"wrong material flow for intake")
        if op=="recover": need(not lot.living and not lot.renewable,"finite recovery must be nonliving and finite")
        if op.startswith("harvest"): need(lot.renewable and not lot.living,"harvest must be renewable detached output")
        if "cohort" in e: label(e["cohort"])
        if op=="receipt" and "purchase_id" in e:
            for k in ("purchase_id","agreement","supplier","delivery_receipt","quality_receipt"): label(e[k])
            if paid or e.get("payment_receipt") is not None: label(e["payment_receipt"])
            if lot.release=="C2": label(e["authorization"])
            need(lot.quantity*money(e["unit_price"],"signed unit price")==paid,"purchase paid amount mismatch")
    if op=="harvest_rule":
        integer(e["target"],"target",3,30); integer(e["collections"],"collections",1,60)
        num(e["per_adult"],positive=True); num(e["factor_base"]);num(e["factor_step"])
        need(num(e["failure_factor"])<=1,"failure multiplier exceeds one")
    if op=="cohort_update":
        for k in ("laid","hatched","matured","egg_loss","juvenile_loss","loss","reserve"):integer(e[k],k)
    if op=="cohort_hold":
        if not boolean(e["held"],"held"): label(e["independent_assay"])
    if op in {"transfer","reserve","consume","discard","sale","internal_issue","contract_open"}:
        q=num(e["quantity"],positive=True)
    if op=="sale":
        need(boolean(e["external"],"external") and boolean(e["accepted"],"accepted"),"only accepted external sale is earned")
        need(money(e["collected"],"collected")==invoice_value(q,money(e["unit_price"],"unit price"),invoice_terms(e)),"accepted shipment not fully settled")
    if op=="settled_service":
        need(label(e["seller"]) in owners and e["buyer"] not in owners,"service outside perimeter or internal")
        need(boolean(e["external"],"external") and boolean(e["accepted"],"accepted"),"service not accepted external")
        money(e["collected"])
    if op=="process":
        batches=num(e["batches"],positive=True)
        need(batches<=num(e["batch_cap"]) and num(e["labor_per_batch"])*batches<=num(e["labor_available"]),"recipe capacity or labour exceeded")
        need(e["inputs"] and e["outputs"],"recipe requires inputs and outputs")
        process_yield(e)
        for row in e["inputs"]:
            label(row["id"]);label(row["unit"]);num(row["per_batch"],positive=True)
        for row in e["outputs"]:
            raw=dict(row["lot"]);q=num(row["per_batch"],positive=True)*batches
            raw.update(quantity=str(q),reserved=str(q if raw["release"] in {"C3","C4","Q"} else 0))
            lot=Lot.parse(raw,period,"preview");registry.validate(lot)
            need(not lot.living and lot.flow in {"PR","FG","BY","W"},"invalid processed output")
    if op=="hold_release": need(money(e["amount"],"hold release")>0,"empty hold release")
    if op=="contract_open":
        integer(e["due_period"],"due period",period)
        from .industrial_contracts import contract_terms
        invoice_value(q,money(e["unit_price"],"unit price"),contract_terms(e))
    if op in {"contract_pay","contract_refund"}: need(money(e["amount"])>0,"empty payment or refund")
    if op=="contract_delivery":
        accepted=num(e["accepted"]); rejected=num(e["rejected"])
        need(accepted+rejected>0,"empty delivery")
        if rejected:
            need(e.get("rejected_disposition")=="returned_to_seller","rejected goods require explicit return; loss is separate")
            label(e["rejected_lot_id"])


def validate_materials_inputs(r):
    from .industrial_registry import MaterialRegistry
    from .materials import SCHEMA
    need(type(r) is dict and r.get("schema")==SCHEMA,"wrong materials schema")
    need(type(r.get("cash")) is dict,"materials cash must be an object")
    Cash.parse(r["cash"]);Policy.parse(r["policy"])
    opening=integer(r["opening_period"],"opening period")
    need(type(r["eligible_owners"]) is list,"consolidation perimeter must be a list")
    owners=set(map(label,r["eligible_owners"]))
    need(owners and len(owners)==len(r["eligible_owners"]),"invalid consolidation perimeter")
    registry=MaterialRegistry(r["registry"],opening,"preview")
    lots=set()
    for raw in r["opening_lots"]:
        lot=Lot.parse(raw,opening,"preview")
        need(lot.id not in lots,"duplicate lot id"); lots.add(lot.id);registry.validate(lot)
    cohorts=set()
    for c in r["cohorts"]:
        key=label(c["id"]);need(key not in cohorts,"duplicate cohort");cohorts.add(key)
        evidence(c["source"],opening,"preview");label(c["site"]);label(c["owner"])
        adults=integer(c["adults"],"adults");integer(c["reserve"],"reserve",0,adults)
        integer(c["eggs"],"eggs");integer(c["juveniles"],"juveniles");boolean(c["held"],"held")
    periods=r["periods"]
    need(type(periods) is list and 1<=len(periods)<=120,"invalid periods")
    seen=set()
    for i,p in enumerate(periods,1):
        period=integer(p["period"],"period",opening+i,opening+i)
        evidence(p["source"],period,"preview")
        c=p["close"];need(type(c) is dict,"commercial close must be an object")
        for k in ("hold","research_spend","new_commitment","named_profit"):money(c[k],k)
        if "protected_operating" in c: money(c["protected_operating"],"protected operating")
        boolean(c["controller_pass"],"controller")
        need(type(p["events"]) is list and len(p["events"])<=10000,"invalid period events")
        for e in p["events"]:
            _event(e,period,owners,registry)
            key=label(e["id"]);need(key not in seen,"duplicate receipt/event ID");seen.add(key)
    scheduled = {p["period"]: list(p["events"]) for p in periods}
    for rule in r.get("recurring",[]):
        label(rule["id"])
        start=integer(rule["start_period"],"rule start");end=integer(rule["end_period"],"rule end")
        need(start<=end,"invalid recurring interval")
        e=rule["event"];need(e["op"]=="harvest_rule","recurrence must be harvest rule")
        # These IDs are generated by the engine, not supplied by the template.
        e=dict(e,lot=dict(e["lot"],id=rule["id"]+":validation"))
        if max(start,opening+1)<=min(end,opening+len(periods)):
            _event(e,max(start,opening+1),owners,registry,recurring=True)
            for period in range(max(start,opening+1),min(end,opening+len(periods))+1):
                scheduled[period].append(e)
    for events in scheduled.values(): unique_harvest_rules(events)
