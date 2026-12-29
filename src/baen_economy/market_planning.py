"""Source-bound bridge from private market discovery to joint planning.

Visibility is not a quotation, customer order, reservation or payment. The
trusted host re-runs discovery; selected follow-ups must have separate actual
records and a host-granted authorization bound to the exact follow-up and
opening. No catalogue contents (other than visible leads) enter the result or
optimizer. The plan is a non-postable preview, never a campaign operation.
"""
from __future__ import annotations

from copy import deepcopy
from decimal import Context, localcontext
import re

from .economy_optimizer import plan_joint_period
from .gm_preview import _source, _source_tree
from .market_discovery import survey_market
from .materials import SCHEMA as MATERIALS_SCHEMA, integer, label, need, num
from .operator_codec import canonical_hash, json_safe

SCHEMA = "tnp.economy.market-plan/1"
MAX_SURVEYS = 100
MAX_FOLLOWUPS = 1000
MAX_CATALOGUE_ROWS = 100000
SUPPLY_FIELDS = frozenset({"id", "owner", "site", "family", "unit", "grade", "release",
    "supplier", "supply_id", "net_of_existing_orders", "payment_terms", "approved_supplier",
    "supplier_authorization", "quote_reference", "valid_until", "lead_periods", "increment",
    "minimum_quantity", "available_quantity", "unit_price", "floor_unit_price", "source"})
DEMAND_FIELDS = frozenset({"id", "owner", "site", "family", "unit", "grade", "release",
    "buyer", "confirmed", "net_unfilled", "order_reference", "source"})
FOLLOWUP_ERROR = "market lead unavailable or follow-up not authorized"


def _hash64(v):
    return isinstance(v, str) and bool(re.fullmatch(r"[0-9a-f]{64}", v))


def followup_grant_hash(followup, *, scope, period, opening_request_hash):
    """Trusted grant binds exact proposed follow-up and survey to one opening.

    A digest is an identity, not a signature. Only trusted host grants supplied
    separately to the planning entry point have authority; the caller may not
    approve itself merely by recomputing this digest.
    """
    need(_hash64(opening_request_hash), "frozen opening request hash required")
    return canonical_hash(dict(scope=label(scope), period=integer(period, "opening period"),
                               opening_request_hash=opening_request_hash, followup=followup))


def _key(row):
    need(type(row) is dict and {"site", "family", "side"} <= set(row), "market survey selector required")
    side = row["side"]
    need(side in ("supply", "demand"), "invalid market side")
    return label(row["site"]), label(row["family"]), side


def _source_ref(row):
    return row["source_id"], row["source_path"]


def _authorize_record(row, lead, sources, opening, authorizations):
    record = row["record"]
    side = lead["side"]
    need(type(record) is dict, "follow-up requires an actual record")
    required = SUPPLY_FIELDS if side == "supply" else DEMAND_FIELDS
    optional = {"concession_prices", "authorization"} if side == "supply" else {"buyer_authorization"}
    need(required <= set(record) <= required | optional, "invalid market follow-up record fields")
    need(all(record[k] == lead[k] for k in ("site", "family", "unit")),
         "market follow-up product differs from visible lead")
    for field in ("id", "owner", "site", "family", "unit", "grade", "release"):
        label(record[field])
    _source(record["source"], sources, opening, require_actual=True)
    need(row["record_source_sha256"] == sources[record["source"]["source_id"]] and
         row["lead_source_sha256"] == sources[lead["source"]["source_id"]],
         "prepared market follow-up source receipt changed; refresh authorization")
    # A generic lead's dated market observation cannot by itself establish a
    # binding supplier offer or an actual customer order. References must point
    # to independently prepared record entries; one source file may contain
    # both entries but the cited entry path must differ.
    need(_source_ref(record["source"]) != _source_ref(lead["source"]),
         "separate current quote/order evidence required; lead alone is insufficient")
    if side == "supply":
        need(record["supplier"] == lead["counterparty"], "supplier differs from visible lead")
        need(record["approved_supplier"] is True and label(record["supplier_authorization"]) in authorizations,
             "supplier approval not granted by trusted host")
        need(num(record["available_quantity"], positive=True) <= num(lead["quantity"], positive=True),
             "quote exceeds visible lead quantity; refresh market evidence")
        if record["release"] == "C2":
            need(label(record.get("authorization")) in authorizations, "protected-material authorization not granted")
        ref = label(record["quote_reference"])
    else:
        need(record["buyer"] == lead["counterparty"] and record["confirmed"] is True,
             "market demand requires separately confirmed matching external customer order")
        need(num(record["net_unfilled"]) <= num(lead["quantity"], positive=True),
             "order exceeds visible lead quantity; refresh market evidence")
        if record["release"] == "C2":
            need(label(record.get("buyer_authorization")) in authorizations, "protected-material authorization not granted")
        ref = label(record["order_reference"])
    return deepcopy(record), ref


def _plan(materials_request, surveys, followups, *, allowed_sources, authorizations,
          approved_followups, seed, controls, procurement_demands, procurement_weights,
          production_candidates, existing_orders, make_or_buy):
    need(type(allowed_sources) is dict and bool(allowed_sources) and all(
        _hash64(v) and label(k) for k, v in allowed_sources.items()), "prepared market source receipts required")
    need(type(authorizations) in (list, tuple, set, frozenset), "trusted authority register required")
    auth = set(label(v) for v in authorizations)
    need(type(approved_followups) is dict and len(approved_followups) <= MAX_FOLLOWUPS and all(
        _hash64(v) and label(k) for k, v in approved_followups.items()), "trusted follow-up grants required")
    need(_hash64(seed), "private market-planning seed required")
    need(type(materials_request) is dict and materials_request.get("schema") == MATERIALS_SCHEMA
         and materials_request.get("mode") == "preview" and materials_request.get("seed") in (None, seed),
         "market planning requires actual opening materials preview and trusted seed")
    r = deepcopy(materials_request)
    scope = label(r["scope"])
    opening = integer(r["opening_period"], "opening period")
    # Bind grants before the private seed is inserted. The caller never needs
    # to know it. Validate every typed evidence reference, with all opening
    # state and relevant authorizations held to actual dated evidence.
    opening_hash = canonical_hash(r)
    r["seed"] = seed
    _source_tree(r, allowed_sources, opening)
    for field in ("opening_source", "policy_source"):
        _source(r[field], allowed_sources, opening, require_actual=True)
    for field in ("opening_lots", "cohorts", "registry", "opening_contracts"):
        _source_tree(r.get(field, []), allowed_sources, opening, require_actual=True)
    _source_tree(controls, allowed_sources, opening, require_actual=True)
    need(type(controls) is dict and label(controls.get("delegation_authority")) in auth,
         "procurement delegation not granted by trusted host")
    need(type(procurement_demands) in (list, tuple) and len(procurement_demands) <= 2000
         and all(type(d) is dict and "release" in d for d in procurement_demands),
         "invalid procurement demands")
    need(type(existing_orders) in (list, tuple) and len(existing_orders) <= 2000
         and all(type(d) is dict and "release" in d for d in existing_orders),
         "invalid existing purchase orders")
    _source_tree(procurement_demands, allowed_sources, opening, require_actual=True)
    _source_tree(existing_orders, allowed_sources, opening, require_actual=True)
    _source_tree(production_candidates, allowed_sources, opening)
    for d in procurement_demands:
        if d["release"] == "C2":
            need(label(d.get("authorization")) in auth, "protected-material authorization not granted")
    for d in existing_orders:
        if d["release"] == "C2":
            need(label(d.get("authorization")) in auth, "protected-material authorization not granted")
    for candidate in production_candidates:
        e = candidate["event"]
        if "authorization" in e:
            need(label(e["authorization"]) in auth, "process authorization not granted")
    need(type(surveys) is list and len(surveys) <= MAX_SURVEYS, "invalid market surveys")
    # Caller supplies trusted host catalogues, never a fabricated survey
    # result or a caller-computed result hash. Only visible lead dictionaries
    # are retained, so unrelated private additions cannot affect the output.
    views = {}
    visible = {}
    catalogue_rows = 0
    for submitted in surveys:
        need(type(submitted) is dict and set(submitted) == {"request", "catalogue"},
             "trusted host survey request and catalogue required")
        need(type(submitted["catalogue"]) is list, "trusted private market catalogue required")
        catalogue_rows += len(submitted["catalogue"])
        need(catalogue_rows <= MAX_CATALOGUE_ROWS,"market catalogue exceeds trusted planning bound")
        req = submitted["request"]
        key = _key(req)
        need(key not in views and req.get("scope") == scope and req.get("period") == opening,
             "duplicate or mismatched survey at actual opening")
        need(type(req.get("channels")) is list and all(type(c) is dict for c in req["channels"]),
             "explicit authorized search channels required")
        for channel in req["channels"]:
            _source(channel["source"], allowed_sources, opening, require_actual=True)
            need(label(channel["authority"]) in auth, "search channel not granted by trusted host")
        view = survey_market(req, submitted["catalogue"], allowed_sources=allowed_sources, seed=seed)
        views[key] = view
        for lead in view["visible_leads"]:
            visible[key + (lead["id"],)] = lead
    need(type(followups) is list and len(followups) <= MAX_FOLLOWUPS, "invalid market follow-ups")
    used_leads, used_grants, used_docs, used_sources, record_ids = set(), set(), set(), set(), set()
    selected, quotes, customer_orders = [], [], []
    for row in followups:
        need(type(row) is dict and set(row) == {"survey", "survey_result_hash", "lead_id", "approval", "record",
                                                        "record_source_sha256", "lead_source_sha256"},
             "invalid market follow-up envelope")
        need(type(row["survey"]) is dict and set(row["survey"]) == {"site", "family", "side"},
             "invalid market follow-up selector")
        key = _key(row["survey"])
        lead_id = label(row["lead_id"])
        grant = label(row["approval"])
        lead_key = key + (lead_id,)
        # Use the same response for hidden/nonexistent/stale leads and absent
        # or invalid grants. Do not inspect or report hidden catalogue rows.
        need(lead_key in visible and grant in approved_followups
             and row["survey_result_hash"] == views[key]["result_hash"]
             and approved_followups[grant] == followup_grant_hash(row, scope=scope,
                        period=opening, opening_request_hash=opening_hash), FOLLOWUP_ERROR)
        need(lead_key not in used_leads and grant not in used_grants,
             "duplicate selected lead or approval")
        used_leads.add(lead_key); used_grants.add(grant)
        lead = visible[lead_key]
        record, document = _authorize_record(row, lead, allowed_sources, opening, auth)
        side = key[2]
        doc_key = (side, lead["counterparty"], document)
        record_key = (side, record["id"])
        source_key = _source_ref(record["source"])
        need(doc_key not in used_docs and record_key not in record_ids and source_key not in used_sources,
             "duplicate independently confirmed quote/order document, source entry or identity")
        used_docs.add(doc_key); used_sources.add(source_key); record_ids.add(record_key)
        selected.append(dict(survey=dict(site=key[0], family=key[1], side=side),
            lead_id=lead_id, record_id=record["id"], document_reference=document,
            record_hash=canonical_hash(record), visibility=lead["visibility"],
            survey_result_hash=views[key]["result_hash"], status="eligible_for_planning_only"))
        (quotes if side == "supply" else customer_orders).append(record)
    # Standalone input demands are independently confirmed internal requisitions;
    # discovered demand may only enter the production side via a confirmed order.
    # The existing joint planner revalidates product, actual source records,
    # capacity, stock, budget, utility, delegation, timing and all cash/material
    # events. No market-specific path may bypass its normal gates.
    plan = plan_joint_period(r, deepcopy(production_candidates),
         sorted(customer_orders, key=lambda x: x["id"]), deepcopy(procurement_demands),
         sorted(quotes, key=lambda x: x["id"]), controls=deepcopy(controls),
         procurement_weights=deepcopy(procurement_weights), existing_orders=deepcopy(existing_orders),
         make_or_buy=deepcopy(make_or_buy))
    body = json_safe(dict(schema=SCHEMA, mode="preview", scope=scope, opening_period=opening,
        opening_request_hash=opening_hash, period=plan["period"], canonical=False, postable=False,
        writes=0, campaign_time_advanced=False, confirmed_orders_created=0, placed_orders=0,
        payment_authorized=False, survey_results=[views[key] for key in sorted(views)],
        selected_followups=sorted(selected, key=lambda x: (tuple(x["survey"][k] for k in ("site", "family", "side")), x["lead_id"])),
        plan=plan))
    body["result_hash"] = canonical_hash(body)
    return body


def plan_from_market(materials_request, surveys, followups, *, allowed_sources, authorizations,
                     approved_followups, seed, controls, procurement_demands, procurement_weights,
                     production_candidates=(), existing_orders=(), make_or_buy=None):
    """Read-only trusted-host orchestration; never expose private inputs to clients.

    See docs/MARKET_PLANNING.md for the input contract and authorization boundary.
    No new commitment, order, sale, receipt, or campaign time advancement occurs.
    """
    with localcontext(Context(prec=64)):
        need(type(production_candidates) in (list, tuple) and len(production_candidates) <= 200
             and all(type(c) is dict and type(c.get("event")) is dict for c in production_candidates),
             "invalid production candidates")
        return _plan(materials_request, surveys, followups, allowed_sources=allowed_sources,
             authorizations=authorizations, approved_followups=approved_followups, seed=seed,
             controls=controls, procurement_demands=procurement_demands,
             procurement_weights=procurement_weights, production_candidates=list(production_candidates),
             existing_orders=existing_orders, make_or_buy=make_or_buy)
