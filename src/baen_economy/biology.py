"""Dated, sex- and stage-specific biological census replay/preview.

Species rules must be supplied by the caller with source evidence; no defaults
for fantastical animals. Explicit receipts model reproductive/maturation/loss
events. Feeding is a resource constraint, not an invented mortality formula.
A held site permits care and historical observed loss, not forecast breeding
or collection. Results are a non-postable census and feed-requirements brief.
"""
from copy import deepcopy
from decimal import Decimal, Context, localcontext
from .materials import ZERO, label, need, evidence, num, integer, boolean
from .operator_codec import canonical_hash, json_safe

STAGES = {"egg","juvenile","adult"}
SEXES = {"female","male","unsexed"}


def _run(r):
    mode = r["mode"]
    need(mode in {"preview","replay"}, "biology only preview/replay")
    opening = integer(r["opening_period"],"opening period")
    evidence(r["source"],opening,mode)
    species = {}
    for rule in r["species_rules"]:
        name=label(rule["species"]);need(name not in species,"duplicate species rule")
        evidence(rule["source"],opening,mode)
        maturity=integer(rule["juvenile_periods"],"juvenile periods",1)
        incubation=integer(rule["egg_periods"],"egg periods",1)
        fecundity=integer(rule["max_offspring_per_female"],"fecundity",1)
        rates={k:num(rule["feed_per_head"][k],f"{k} feed requirement") for k in STAGES}
        species[name]=(incubation,maturity,fecundity,rates,label(rule["feed_unit"]))
    groups={}
    for g in deepcopy(r["groups"]):
        key=label(g["id"]);need(key not in groups,"duplicate cohort identity")
        evidence(g["source"],opening,mode)
        need(g["species"] in species and g["stage"] in STAGES and g["sex"] in SEXES,
             "unknown species, life stage or sex")
        for f in ("owner","site","lineage"):label(g[f])
        g["count"]=integer(g["count"],"headcount")
        g["reserved"]=integer(g["reserved"],"reserve",0,g["count"])
        g["stage_since"]=integer(g["stage_since"],"stage entry",0,opening)
        # Unsexed adults cannot provide evidence of breeder capacity.
        groups[key]=g
    used=set(); results=[]
    for expected,p in enumerate(r["periods"],opening+1):
        period=integer(p["period"],"period");need(period==expected,"nonconsecutive biology period")
        evidence(p["source"],period,mode)
        holds=set(map(label,p["held_sites"])); feeds={}; feed_required={}
        for f in p["feed"]:
            key=(label(f["owner"]),label(f["site"]),label(f["unit"]))
            need(key not in feeds,"duplicate feed resource")
            evidence(f["source"],period,mode)
            feeds[key]=num(f["available"])
        for g in groups.values():
            rates=species[g["species"]][3]; unit=species[g["species"]][4]
            k=(g["owner"],g["site"],unit)
            feed_required[k]=feed_required.get(k,ZERO)+Decimal(g["count"])*rates[g["stage"]]
        need(all(k in feeds for k in feed_required),"missing feed resource evidence")
        deficient={k for k in feed_required if feed_required[k]>feeds[k]}
        before=sum(g["count"] for g in groups.values()); births=losses=0
        breeders_used={}
        def check_available(g):
            unit=species[g["species"]][4]
            if mode=="preview":
                need(g["site"] not in holds and (g["owner"],g["site"],unit) not in deficient,
                     "held or underfed cohort: forecast reproduction/transition blocked")
        def create(g,key,stage,sex,count,reserved):
            label(key);need(key not in groups,"duplicate resulting group")
            need(sex in SEXES,"unknown sex")
            groups[key]={**g,"id":key,"stage":stage,"sex":sex,"count":count,"reserved":reserved,
                         "stage_since":period,"source":p["source"]}
        def remove(g,count,reserved):
            need(reserved<=g["reserved"] and count-reserved<=g["count"]-g["reserved"],
                 "transition exceeds reserve or unreserved cohort")
            g["count"]-=count;g["reserved"]-=reserved
        for e in p["events"]:
            eid=label(e["id"]);need(eid not in used,"duplicate biological receipt");used.add(eid)
            evidence(e["source"],period,mode); g=groups[e["group"]]
            n=integer(e["count"],"event headcount",1); op=e["op"]
            if op=="lay":
                check_available(g); male=groups[e["male_group"]]; check_available(male)
                need(g["stage"]=="adult" and g["sex"]=="female" and male["stage"]=="adult"
                     and male["sex"]=="male" and male["count"]>0
                     and all(g[k]==male[k] for k in ("species","owner","site")),
                     "breeding cohorts incompatible")
                label(e["pedigree_authority"])
                used_count=breeders_used.get(g["id"],0)+integer(e["females"],"breeding females",1)
                need(used_count<=g["count"],"breeding females double allocated")
                breeders_used[g["id"]]=used_count
                need(n<=e["females"]*species[g["species"]][2],"offspring exceed sourced fecundity")
                lineage=g["lineage"]
                if g["lineage"]!=male["lineage"]:
                    lineage=label(e["new_lineage"])
                create(dict(g,lineage=lineage,parent_groups=[g["id"],male["id"]]),
                       e["new_group"],"egg","unsexed",n,integer(e["reserved"],"new reserve",0,n))
                births+=n
            elif op in {"hatch","mature"}:
                check_available(g)
                target="juvenile" if op=="hatch" else "adult"
                old="egg" if op=="hatch" else "juvenile"
                duration=species[g["species"]][0 if op=="hatch" else 1]
                need(g["stage"]==old and period-g["stage_since"]>=duration,
                     "premature or wrong-stage transition")
                reserve=integer(e["reserved"],"transition reserve",0,n)
                remove(g,n,reserve)
                sex=e["sex"];need(g["sex"]=="unsexed" or sex==g["sex"],"sex changed across stages")
                create(g,e["new_group"],target,sex,n,reserve)
            elif op=="loss":
                if mode=="preview":
                    # Preview cannot invent mortality as an automatic consequence of
                    # hunger/wards; a sourced explicit loss scenario is required.
                    label(e["loss_authority"])
                remove(g,n,integer(e["reserved"],"lost reserve",0,n));losses+=n
            else:
                raise ValueError("unsupported biological event")
        after=sum(g["count"] for g in groups.values())
        need(before+births-losses==after,"biological census failed conservation")
        summary={"period":period,"opening_heads":before,"births":births,"losses":losses,
                 "closing_heads":after,"groups":deepcopy(list(groups.values())),
                 "feed":[{"owner":k[0],"site":k[1],"unit":k[2],"required":v,
                          "available":feeds[k],"shortage":max(ZERO,v-feeds[k])}
                         for k,v in sorted(feed_required.items())],
                 "held_sites":sorted(holds),"event_ids":sorted(used)}
        results.append(summary)
    out=json_safe({"schema":"tnp.economy.biology-result/1","mode":mode,"periods":results,
                   "canonical":False,"campaign_time_advanced":False})
    out["result_hash"]=canonical_hash(out)
    return out


def run_biology(request):
    with localcontext(Context(prec=64)):
        return _run(request)
