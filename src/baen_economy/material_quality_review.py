"""Source-bound shelf-life intake diagnostic, not an expiration simulator.

Review dates are not evidence of spoilage or disposal. This tool inventories
explicit perishable families and makes unresolved/expired rows conspicuous
before a human prepares qualified inputs for the material calculator.
Never use this report as an actual inventory or posting record.
"""
from __future__ import annotations

from copy import deepcopy
from decimal import Context, localcontext
import re

from .gm_preview import _source, _source_tree
from .materials import Lot, SCHEMA as MATERIALS_SCHEMA, integer, label, need, run_materials
from .operator_codec import canonical_hash, json_safe

SCHEMA="tnp.economy.material-quality-review/1"


def _evaluate(materials_request, review, allowed_sources):
    need(type(allowed_sources) is dict and bool(allowed_sources)
         and all(type(k) is str and type(v) is str and re.fullmatch("[0-9a-f]{64}",v)
                 for k,v in allowed_sources.items()),"prepared quality-review source receipts required")
    need(type(materials_request) is dict and materials_request.get("schema")==MATERIALS_SCHEMA
         and materials_request.get("mode")=="preview", "quality review requires actual opening preview")
    r=deepcopy(materials_request)
    opening=integer(r["opening_period"],"opening period")
    need(len(r["periods"])==1 and r["periods"][0]["period"]==opening+1 and not r["periods"][0]["events"]
         and not r.get("recurring"),"review requires one empty opening-check period")
    for key in ("opening_source","policy_source"):
        _source(r[key],allowed_sources,opening,require_actual=True)
    for key in ("opening_lots","cohorts","registry","opening_contracts"):
        _source_tree(r.get(key,[]),allowed_sources,opening,require_actual=True)
    _source_tree(r,allowed_sources,opening)
    need("registry" in r,"qualified material registry required")
    # Opening validation only; no forecast from this empty nominal period
    # becomes an inventory input for the quality review.
    run_materials(r)
    need(type(review) is dict and set(review)=={"schema","source","families","records"}
         and review["schema"]==SCHEMA,"invalid quality-review packet")
    _source(review["source"],allowed_sources,opening,require_actual=True)
    registry={f["family"] for f in r["registry"] if f["status"]=="qualified"}
    families={}
    need(type(review["families"]) is list and 0<len(review["families"])<=10000,
         "explicit perishable family scope required")
    for row in review["families"]:
        need(type(row) is dict and set(row)=={"family","qualification","source"},"invalid perishable family")
        family=label(row["family"])
        need(family in registry and family not in families,"unknown or duplicate perishable family")
        label(row["qualification"]); _source(row["source"],allowed_sources,opening,require_actual=True)
        families[family]=row
    lots={row["id"]:Lot.parse(row,opening,"preview") for row in r["opening_lots"]}
    records={}
    need(type(review["records"]) is list and len(review["records"])<=100000,"invalid quality review records")
    for raw in review["records"]:
        need(type(raw) is dict and set(raw)=={"lot_id","produced_period","last_review_period",
                                               "review_due_period","expiry_period","source","storage_reference"},
             "invalid explicit lot dating record")
        key=label(raw["lot_id"])
        need(key in lots and key not in records and lots[key].family in families,"unmapped or duplicate lot date record")
        _source(raw["source"],allowed_sources,opening,require_actual=True);label(raw["storage_reference"])
        prod=integer(raw["produced_period"],"production period",0,opening)
        last=integer(raw["last_review_period"],"last review period",prod,opening)
        due=integer(raw["review_due_period"],"review due period",last)
        expiry=raw["expiry_period"]
        # An explicit null means unknown. It cannot mean unlimited shelf life.
        if expiry is not None: integer(expiry,"expiry period",prod)
        records[key]=raw
    rows=[]
    for key,lot in lots.items():
        if lot.family not in families or lot.quantity==0:continue
        raw=records.get(key)
        if raw is None or raw["expiry_period"] is None:
            status="missing_lot_dates" if raw is None else "expiry_unknown"
        elif raw["expiry_period"]<=opening:
            status="expiry_deadline_reached"
        elif raw["review_due_period"]<=opening:
            status="quality_review_due"
        elif raw["expiry_period"]==opening+1 or raw["review_due_period"]==opening+1:
            status="deadline_next_period"
        else:
            status="no_dated_deadline_due"
        # Protected, reserved and living stock is explicitly reported; do not
        # infer a release, downgrade, expired quantity, financial loss, or
        # a new usable inventory. Even free stock requires fresh disposition.
        protected=lot.living or lot.release in {"C3","C4","Q"}
        exception=status!="no_dated_deadline_due"
        records_required=raw is None or raw["expiry_period"] is None
        rows.append(dict(lot_id=key,family=lot.family,site=lot.site,owner=lot.owner,unit=lot.unit,
                         grade=lot.grade,release=lot.release,quantity=lot.quantity,reserved=lot.reserved,
                         physically_unreserved=lot.available,protected=protected,status=status,
                         dated_record=raw,needs_source_completion=records_required,
                         requires_adjudication=exception,automatic_disposal_authorized=False))
    rows.sort(key=lambda row: (row["site"],row["family"],row["lot_id"]))
    body=json_safe(dict(schema="tnp.economy.material-quality-review-result/1",scope=r["scope"],opening_period=opening,
                        opening_hash=canonical_hash({k:v for k,v in r.items() if k!="periods"}),
                        request_hash=canonical_hash(review),canonical=False,postable=False,writes=0,
                        campaign_time_advanced=False,report_only=True,
                        expiry_enforced_by_materials_engine=False,rows=rows,
                        adjudication_count=sum(row["requires_adjudication"] for row in rows),
                        qualified_scope_families=sorted(families)))
    body["result_hash"]=canonical_hash(body)
    return body


def review_material_quality(materials_request, review, *, allowed_sources):
    """Return a non-posting preflight; current observations remain controlling."""
    with localcontext(Context(prec=64)):
        return _evaluate(materials_request,review,allowed_sources)
