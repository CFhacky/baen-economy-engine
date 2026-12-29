"""Offline assembly/preflight for transcribed campaign records.

No connector, clock, writer, or automatic promotion of a projection. The
prepared role hashes bind a transcription to an admitted source read, but do
not prove transcription accuracy. Missing values remain explicit blockers.
"""
from __future__ import annotations

from copy import deepcopy
from pathlib import Path
import argparse
import json
import re

from .gm_preview import ACCOUNT_KEYS, SCHEMA, _source, evaluate_gm_preview
from .materials import need
from .operator_codec import canonical_hash

SCHEMA_INTAKE = "tnp.economy.campaign-intake/1"
MATERIAL_FIELDS = {"schema", "mode", "scope", "opening_period", "seed", "eligible_owners",
                   "opening_source", "policy_source", "cash", "policy", "opening_lots", "cohorts",
                   "registry", "periods"}
MATERIAL_OPTIONAL = {"opening_contracts", "recurring"}
PACKET_REQUIRED = {"schema", "materials", "source_receipts", "approval", "account_map",
                   "inventory_map", "period_ends", "audit"}
PACKET_OPTIONAL = {"biology", "procurement", "production", "joint", "research_timeline"}
OPENING_BASE = {"clock", "accounts", "restricted_accounts", "inventory", "cohorts", "contracts", "authorizations"}
OPENING_OPTIONAL = {"projects", "facilities", "suppliers", "knowledge", "security", "cohort_maturity"}
CASH_FIELDS = {"free", "restricted", "research", "committed"}
POLICY_FIELDS = {"sweep_rate", "sweep_cap", "named_rate", "research_target", "operating_target", "long_target"}
LOT_FIELDS = {"id", "family", "site", "owner", "flow", "unit", "grade", "release", "renewable", "living", "quantity", "reserved", "source"}
CLOSE_FIELDS = {"hold", "research_spend", "new_commitment", "named_profit", "controller_pass"}


def _manifest(manifest):
    need(type(manifest) is dict and bool(manifest) and all(
        type(k) is str and k and type(v) is str and re.fullmatch(r"[0-9a-f]{64}",v)
        for k,v in manifest.items()), "prepared source receipt map required")


def assemble_intake(fragments, *, allowed_sources):
    """Merge disjoint named sections from prepared reads, never overwrite.

    Exact keys are whitelisted; no arbitrary path traversal or nested-list
    splicing. A source role must be independently present in the prepared
    manifest. The result is a draft, not a validated opening or a forecast.
    """
    _manifest(allowed_sources)
    need(type(fragments) is list and 1<=len(fragments)<=500, "invalid intake fragments")
    result={"packet":{"materials":{},"source_receipts":dict(allowed_sources)},"gm_opening":{}}
    seen=set(); provenance=[]
    allowed={"packet."+x for x in (PACKET_REQUIRED|PACKET_OPTIONAL)-{"materials","source_receipts"}}
    allowed|={"packet.materials."+x for x in MATERIAL_FIELDS|MATERIAL_OPTIONAL}
    allowed|={"gm_opening."+x for x in OPENING_BASE|OPENING_OPTIONAL}
    for fragment in fragments:
        need(type(fragment) is dict and set(fragment)=={"field","value","source_role","source_sha256"},"invalid intake fragment")
        field=fragment["field"];role=fragment["source_role"]
        need(type(field) is str and field in allowed and field not in seen,"unknown or conflicting intake section")
        need(type(role) is str and allowed_sources.get(role)==fragment["source_sha256"] and role in allowed_sources,"unprepared fragment source")
        seen.add(field);parent=result;parts=field.split(".")
        for part in parts[:-1]: parent=parent[part]
        parent[parts[-1]]=deepcopy(fragment["value"])
        provenance.append({"field":field,"source_role":role,"source_sha256":fragment["source_sha256"]})
    result["schema"]=SCHEMA_INTAKE
    result["fragment_provenance"]=sorted(provenance,key=lambda r:r["field"])
    return result


def preflight(candidate, *, allowed_sources):
    """Collect independent intake defects and exercise the existing opening gate.

    No future events or dice execute. A successful opening gate is not a claim
    that every future scenario (or an actual campaign close) is valid.
    """
    _manifest(allowed_sources)
    issues=[]
    def issue(path,code,message):
        issues.append({"path":path,"code":code,"message":message})
    def require_fields(obj,path,fields):
        if type(obj) is not dict:
            issue(path,"TYPE","Expected an object");return {}
        for key in sorted(fields-set(obj)):
            issue(path+"."+key,"MISSING","Required field is missing")
        return obj
    def rows(obj,path,fields):
        if type(obj) is not list:
            issue(path,"TYPE","Expected a list (explicit empty list if none)");return []
        for i,row in enumerate(obj):require_fields(row,f"{path}[{i}]",fields)
        return obj
    def scan(node,path):
        if node is None:
            if path not in {"packet.materials.seed","packet.biology.seed"}:
                issue(path,"UNKNOWN","Unknown value requires source or adjudication; never inferred as zero")
        elif type(node) is float:issue(path,"FLOAT","Use exact decimal text, not binary floating point")
        elif type(node) is dict:
            if "source_id" in node:
                try:_source(node,allowed_sources,node.get("period"))
                except (ValueError,KeyError,TypeError,ArithmeticError):issue(path,"SOURCE","Typed source is missing, invalid or not prepared")
            else:
                for key,val in node.items():scan(val,path+"."+str(key))
        elif type(node) is list:
            for i,val in enumerate(node):scan(val,f"{path}[{i}]")
    candidate=require_fields(candidate,"intake",{"schema","packet","gm_opening"})
    if candidate.get("schema")!=SCHEMA_INTAKE:issue("intake.schema","SCHEMA","Unknown intake schema")
    p=require_fields(candidate.get("packet"),"packet",PACKET_REQUIRED)
    o=require_fields(candidate.get("gm_opening"),"gm_opening",OPENING_BASE)
    m=require_fields(p.get("materials"),"packet.materials",MATERIAL_FIELDS)
    if p.get("schema")!=SCHEMA:issue("packet.schema","SCHEMA","Unknown GM packet schema")
    if p.get("source_receipts")!=allowed_sources:issue("packet.source_receipts","SOURCE","Prepared source receipt map mismatch")
    if m.get("seed") is not None:issue("packet.materials.seed","AUTHORITY","Only the GM host supplies the simulation seed")
    require_fields(m.get("cash"),"packet.materials.cash",CASH_FIELDS)
    require_fields(m.get("policy"),"packet.materials.policy",POLICY_FIELDS)
    require_fields(p.get("account_map"),"packet.account_map",ACCOUNT_KEYS)
    require_fields(o.get("accounts"),"gm_opening.accounts",set())
    require_fields(o.get("inventory"),"gm_opening.inventory",set())
    require_fields(p.get("audit"),"packet.audit",{"date","currency"})
    rows(m.get("opening_lots"),"packet.materials.opening_lots",LOT_FIELDS)
    rows(m.get("registry"),"packet.materials.registry",{"family","status","source"})
    rows(m.get("cohorts"),"packet.materials.cohorts",{"id","source"})
    rows(p.get("inventory_map"),"packet.inventory_map",{"owner","site","family","unit","grade","release","item","units_per_quantity","source"})
    ends=rows(p.get("period_ends"),"packet.period_ends",{"period","day","source"})
    periods=rows(m.get("periods"),"packet.materials.periods",{"period","source","events","close"})
    for i,row in enumerate(periods):
        if type(row) is not dict:continue
        require_fields(row.get("close"),f"packet.materials.periods[{i}].close",CLOSE_FIELDS)
        rows(row.get("events"),f"packet.materials.periods[{i}].events",{"id","op","source"})
        if type(m.get("opening_period")) is int and row.get("period")!=m["opening_period"]+i+1:
            issue(f"packet.materials.periods[{i}].period","DATE","Nonconsecutive commercial period")
    if not periods or len(periods)!=len(ends):issue("packet.period_ends","DATE","A mapped day is required for every commercial period")
    scan(p,"packet");scan(o,"gm_opening")
    # Check actual opening/date anchors even when unrelated missing rows are
    # present, so a single bad field does not mask all other import problems.
    if type(m.get("opening_period")) is int:
        at=m["opening_period"]
        actual=[(f"packet.materials.{k}",m.get(k)) for k in ("opening_source","policy_source")]
        for section in ("opening_lots","registry","cohorts","opening_contracts"):
            for i,row in enumerate(m.get(section,[]) if type(m.get(section,[])) is list else []):
                if type(row) is dict:actual.append((f"packet.materials.{section}[{i}].source",row.get("source")))
        for section in ("inventory_map","period_ends"):
            for i,row in enumerate(p.get(section,[]) if type(p.get(section,[])) is list else []):
                if type(row) is dict:actual.append((f"packet.{section}[{i}].source",row.get("source")))
        for path,s in actual:
            try:_source(s,allowed_sources,at,require_actual=True)
            except (ValueError,KeyError,TypeError,ArithmeticError):issue(path,"ACTUAL_SOURCE","Current actual source at the opening boundary required")
    ready=False
    if not issues:
        try:
            empty=deepcopy(p)
            for key in PACKET_OPTIONAL:empty.pop(key,None)
            empty["materials"].pop("recurring",None)
            empty["materials"]["periods"]=list(empty["materials"]["periods"])
            for row in empty["materials"]["periods"]:
                row["events"]=[]
                row["close"]={"hold":"0","research_spend":"0","new_commitment":"0","named_profit":"0","controller_pass":True}
            evaluate_gm_preview(empty,allowed_sources=allowed_sources,seed="0"*64,gm_opening=o)
            ready=True
        except (ValueError,KeyError,TypeError,ArithmeticError) as exc:
            # Domain errors describe the invariant; avoid echoing arbitrary raw
            # transcribed keys or values from KeyError into the diagnostic log.
            detail=str(exc) if isinstance(exc,ValueError) else "Malformed or incomplete opening fields"
            issue("packet.opening","RECONCILIATION",detail)
    return {"schema":"tnp.economy.campaign-intake-report/1","status":"OPENING_PREFLIGHT_PASS" if ready else "BLOCKED",
            "opening_ready":ready,"future_simulation_validated":False,"issues":issues,
            "source_manifest_hash":canonical_hash(allowed_sources),"canonical":False,
            "writes":0,"campaign_time_advanced":False,"dice_rolled":0}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("candidate",type=Path)
    parser.add_argument("--manifest",type=Path,required=True,help="prepared source roles and hashes; not a source fetch")
    parser.add_argument("--assemble",action="store_true",help="candidate is a list of source fragments")
    a=parser.parse_args()
    manifest=json.loads(a.manifest.read_text(encoding="utf-8"));candidate=json.loads(a.candidate.read_text(encoding="utf-8"))
    if a.assemble:
        candidate=assemble_intake(candidate,allowed_sources=manifest)
        result={"draft":candidate,"preflight":preflight(candidate,allowed_sources=manifest)}
    else:result=preflight(candidate,allowed_sources=manifest)
    print(json.dumps(result,indent=2,ensure_ascii=False,allow_nan=False))
    return 0 if (result.get("preflight",result))["opening_ready"] else 2

if __name__=="__main__":raise SystemExit(main())
