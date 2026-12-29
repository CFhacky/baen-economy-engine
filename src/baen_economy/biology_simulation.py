"""Evidence-bound autonomous biological preview; never a campaign-state writer.

The existing biology.run_biology handles *observed* census/event replay. This
module generates a prospective, source-parameterized population and material
stream. No general-purpose species, diet, or yield defaults are provided.
"""
from __future__ import annotations

from copy import deepcopy
from collections import defaultdict, deque
from dataclasses import replace
from decimal import Context, Decimal, ROUND_FLOOR, localcontext

from .biology import SEXES, STAGES
from .industrial_registry import MaterialRegistry
from .materials import Lot, ONE, ZERO, boolean, evidence, integer, label, money, need, num
from .operator_codec import canonical_hash, json_safe

LEGACY_SCHEMA = "tnp.economy.biology-simulation-request/1"
LEGACY_RESULT_SCHEMA = "tnp.economy.biology-simulation-result/1"
SCHEMA = "tnp.economy.biology-simulation-request/2"
RESULT_SCHEMA = "tnp.economy.biology-simulation-result/2"
ALGORITHM = "biology-v2"


def _rate(value, name):
    v = num(value, name)
    need(v <= ONE, f"{name} exceeds one")
    return v


def _list(value, name):
    need(isinstance(value, list), f"{name} must be a list")
    return value


def _identity(*parts):
    return "bio:" + canonical_hash(list(parts))


def _location(group):
    return group["owner"], group["site"], group["species"]


def _actual_source(source, opening, *, snapshot):
    evidence(source,opening,"preview")
    need(source["authority"] in {"ratified_campaign_state","observed_operating_state"}
         and source["layer"] in ({"current_actual","historical_observation"} if snapshot
                                   else {"current_actual","historical_observation","technical_design"}),
         "actual biological opening requires authority-backed source evidence")
    need(not snapshot or source["period"]==opening, "actual biological census/stock needs current opening evidence")


def _parse_diets(row, opening):
    """All supplied components are required; adding another unit never substitutes one."""
    need(("diet" in row) != ("diets" in row), "choose legacy diet or explicit multiple diets")
    multiple = "diets" in row
    rows = _list(row["diets"], "diet components") if multiple else [row["diet"]]
    need(1 <= len(rows) <= 32, "invalid number of required diet components")
    seen = set()
    diets = []
    for raw in rows:
        source = raw["source"] if multiple else row["source"]
        evidence(source, opening, "preview")
        family, unit = label(raw["family"]), label(raw["unit"])
        need((family, unit) not in seen, "duplicate required diet component")
        seen.add((family, unit))
        grades = _list(raw["eligible_grades"], "feed grades")
        need(grades and len(set(grades)) == len(grades)
             and set(grades) <= {"G1", "G2", "G3", "G4"}, "invalid qualified feed grades")
        diets.append(dict(family=family, unit=unit, grades=set(grades), source=source,
                          rates={stage:num(raw["per_head"][stage], f"{stage} ration") for stage in STAGES}))
    return diets


def _stage_rates(raw, name):
    need(isinstance(raw,dict) and set(raw)==set(STAGES), f"missing or unknown {name} stage")
    return {stage:_rate(raw[stage],name) for stage in STAGES}


def _parse_chronic(row, opening, offspring_tracking, acute):
    # Preserve one unambiguous diagnosis per identified individual. Cohort
    # prevalence is not sufficient evidence to attach illness to a pregnancy,
    # reserve or particular animal.
    result = {}
    rows = _list(row.get("chronic_diseases",[]), "chronic disease rules")
    need(len(rows)<=32, "chronic disease rule limit exceeded")
    need(not rows or offspring_tracking=="individual", "chronic diseases require individual offspring tracking")
    for raw in rows:
        did = label(raw["id"])
        need(did not in result and did not in acute, "duplicate disease rule")
        evidence(raw["source"],opening,"preview")
        need(raw["course"]=="persistent_individual", "unknown chronic disease course")
        contact = None
        if "contact_exposure" in raw:
            c = raw["contact_exposure"]
            evidence(c["source"],opening,"preview")
            contact = dict(source=c["source"],infection=_stage_rates(c["infection_rates"],"contact exposure rate"))
        treatment = None
        if "treatment" in raw:
            t = raw["treatment"]
            evidence(t["source"],opening,"preview")
            grades = _list(t["eligible_grades"],"treatment stock grades")
            need(grades and len(grades)==len(set(grades)) and set(grades)<={"G1","G2","G3","G4"},
                 "invalid treatment stock grades")
            treatment = dict(family=label(t["family"]),unit=label(t["unit"]),grades=set(grades),
                             per_head=num(t["per_head"],"treatment stock per head",positive=True),
                             fatality=_stage_rates(t["treated_fatality_rates"],"treated fatality rate"),
                             recovery=_stage_rates(t["treated_recovery_rates"],"treated recovery rate"),
                             source=t["source"])
        result[did] = dict(source=raw["source"], quarantine=boolean(raw["quarantine_required"],"chronic quarantine"),
                           infection=_stage_rates(raw["infection_rates"],"chronic exposure rate"),
                           fatality=_stage_rates(raw["untreated_fatality_rates"],"untreated fatality rate"),
                           recovery=_stage_rates(raw["untreated_recovery_rates"],"untreated recovery rate"),
                           treatment=treatment,contact=contact)
    return result


def _parse_inheritance(row, opening, offspring_tracking):
    if "inheritance" not in row:
        return None
    inheritance = row["inheritance"]
    evidence(inheritance["source"],opening,"preview")
    need(offspring_tracking=="individual", "marker inheritance requires individual offspring tracking")
    loci = {}
    raw_loci = _list(inheritance["loci"],"inheritance loci")
    need(1<=len(raw_loci)<=8,"inheritance locus limit")
    for raw in raw_loci:
        lid = label(raw["id"])
        alleles = [label(a) for a in _list(raw["alleles"],"allowed marker labels")]
        need(lid not in loci and len(alleles)==2 and len(set(alleles))==2,
             "duplicate marker locus or not two explicit alternatives")
        loci[lid] = set(alleles)
    return dict(loci=loci,source=inheritance["source"])


def _genotype(raw, inheritance):
    need(isinstance(raw,dict) and set(raw)==set(inheritance["loci"]),
         "missing or unknown marker locus")
    result = {}
    for lid,alleles in inheritance["loci"].items():
        pair = [label(a) for a in _list(raw[lid],"individual marker pair")]
        need(len(pair)==2 and set(pair)<=alleles,"invalid individual marker pair")
        result[lid] = sorted(pair)
    return result


def _validate_rules(rows, opening):
    rules = {}
    for row in _list(rows, "species rules"):
        name = label(row["species"])
        need(name not in rules, "duplicate species rule")
        evidence(row["source"], opening, "preview")
        reproduction = row["reproduction"]
        kind = reproduction["kind"]
        need(kind in {"oviparous", "viviparous"}, "unsupported reproductive mode")
        gestation = integer(reproduction["gestation_periods"], "gestation", 1, 1200)
        egg_periods = integer(row["egg_periods"], "incubation", 1 if kind == "oviparous" else 0, 1200)
        need(kind != "viviparous" or egg_periods == 0, "live-bearing species cannot have egg stage")
        adult_periods = row["adult_periods"]
        if adult_periods is not None:
            adult_periods = integer(adult_periods, "adult lifespan", 1)
        pairings = {}
        for pair in _list(reproduction["pairings"], "pedigree permissions"):
            key = label(pair["female_lineage"]), label(pair["male_lineage"])
            need(key not in pairings, "duplicate lineage pairing")
            evidence(pair["source"], opening, "preview")
            pairings[key] = dict(lineage=label(pair["offspring_lineage"]), source=pair["source"])
        diets = _parse_diets(row, opening)
        offspring_tracking = reproduction.get("offspring_tracking", "cohort")
        need(offspring_tracking in {"cohort", "individual"}, "unknown offspring tracking mode")
        pedigree_guard = boolean(reproduction.get("require_known_unrelated_individuals",False),
                                  "known unrelated individual requirement")
        traits = {}
        for profile in _list(row.get("lineage_traits",[]), "lineage trait profiles"):
            lineage = label(profile["lineage"])
            need(lineage not in traits, "duplicate lineage trait profile")
            evidence(profile["source"],opening,"preview")
            markers = profile["traits"]
            need(isinstance(markers,dict) and 1<=len(markers)<=64, "invalid lineage trait markers")
            traits[lineage] = dict(traits={label(k):label(v) for k,v in markers.items()},
                                   source=profile["source"])
        season = None
        if "season" in reproduction:
            raw = reproduction["season"]
            evidence(raw["source"], opening, "preview")
            cycle = integer(raw["cycle_periods"], "season cycle", 1, 1200)
            origin = integer(raw["origin_period"], "season origin", 0, opening)
            offsets = _list(raw["mating_offsets"], "season mating offsets")
            offsets = [integer(x, "mating offset", 0, cycle-1) for x in offsets]
            need(offsets and len(offsets) == len(set(offsets)), "invalid mating season offsets")
            season = dict(origin=origin, cycle=cycle, offsets=set(offsets), source=raw["source"])
        diseases = {}
        for raw in _list(row.get("acute_diseases", []), "acute disease rules"):
            disease_id = label(raw["id"])
            need(disease_id not in diseases, "duplicate disease rule")
            evidence(raw["source"], opening, "preview")
            need(raw["course"] == "acute_in_period", "only resolved-in-period disease courses are modeled")
            diseases[disease_id] = dict(
                source=raw["source"], quarantine=boolean(raw["quarantine_required"], "quarantine requirement"),
                infection={stage:_rate(raw["infection_rates"][stage], "infection rate") for stage in STAGES},
                fatality={stage:_rate(raw["case_fatality_rates"][stage], "case fatality rate") for stage in STAGES})
        chronic = _parse_chronic(row,opening,offspring_tracking,diseases)
        inheritance = _parse_inheritance(row,opening,offspring_tracking)
        mortalities = {
            stage: {
                "fed": _rate(row["mortality"][stage]["fed"], "fed mortality"),
                "underfed": _rate(row["mortality"][stage]["underfed"], "underfed mortality"),
            }
            for stage in STAGES
        }
        need(all(m["fed"] <= m["underfed"] for m in mortalities.values()),
             "underfed mortality must not be below fed mortality")
        harvests = {}
        for action in _list(row["harvest_actions"], "harvest actions"):
            key = label(action["id"])
            need(key not in harvests, "duplicate harvest action")
            evidence(action["source"], opening, "preview")
            kind_of_harvest = action["kind"]
            need(kind_of_harvest in {"renewable", "terminal"}, "unsupported harvest type")
            sex = _list(action["eligible_sexes"], "harvest sexes")
            need(sex and len(set(sex)) == len(sex) and set(sex) <= SEXES, "invalid harvest sexes")
            outputs = _list(action["outputs"], "harvest outputs")
            need(outputs, "harvest requires detached outputs")
            families = set()
            cleaned = []
            for output in outputs:
                family = label(output["family"])
                need(family not in families, "duplicate harvest output family")
                families.add(family)
                need(output["flow"] in ({"RN", "BY"} if kind_of_harvest == "renewable" else {"FR", "BY"}),
                     "wrong output flow for harvest")
                need(output["release"] in {"C0", "C1", "C2", "C3", "C4", "Q"}, "invalid harvest release")
                need(output["grade"] in {"G0", "G1", "G2", "G3", "G4"}
                     and (output["grade"] != "G0" or output["release"] == "Q"), "invalid harvest grade")
                age_yields = {}
                for band in _list(output.get("adult_age_yields",[]), "adult age yield bands"):
                    age = integer(band["min_adult_periods"], "adult age threshold")
                    need(age not in age_yields, "duplicate adult age threshold")
                    evidence(band["source"], opening, "preview")
                    age_yields[age] = (num(band["per_head"], "age-dependent harvest quantity", positive=True), band["source"])
                cleaned.append(dict(family=family, unit=label(output["unit"]), flow=output["flow"],
                                    release=output["release"], grade=output["grade"],
                                    per_head=num(output["per_head"], "harvest output", positive=True),
                                    age_yields=age_yields))
            cooldown = integer(action.get("cooldown_periods", 0), "harvest recovery intervals", 0, 1200)
            need(kind_of_harvest == "renewable" or cooldown == 0, "terminal collection cannot have a cooldown")
            harvests[key] = dict(id=key, kind=kind_of_harvest, eligible_sexes=set(sex),
                                 max_heads=integer(action["max_heads_per_site_period"], "harvest capacity"),
                                 outputs=cleaned, source=action["source"], cooldown=cooldown)
        rules[name] = dict(source=row["source"], kind=kind, gestation=gestation,
                           egg_periods=egg_periods, juvenile_periods=integer(row["juvenile_periods"], "maturation", 1),
                           adult_periods=adult_periods, offspring=integer(reproduction["offspring_per_mother"], "fecundity", 1),
                           conception_rate=_rate(reproduction["conception_rate"], "conception rate"),
                           female_fraction=_rate(reproduction["female_fraction"], "female fraction"),
                           offspring_reserve_fraction=_rate(reproduction["offspring_reserve_fraction"], "offspring reserve fraction"),
                           male_capacity=integer(reproduction["male_capacity"], "male capacity", 1),
                           allow_underfed_birth=boolean(reproduction["allow_underfed_birth"], "underfed birth permission"),
                           pairs=pairings, diets=diets, multiple_diets="diets" in row,
                           offspring_tracking=offspring_tracking, season=season, diseases=diseases, chronic=chronic,
                           inheritance=inheritance,
                           pedigree_guard=pedigree_guard, traits=traits,
                           mortality=mortalities, harvests=harvests)
    need(rules, "no qualified species rules")
    return rules


def _compact_cohorts(groups, pregnancies, rules, scope, period, phase, events):
    """Aggregate equivalent unnamed cohorts, preserving counts and ancestry.

    No individual identity or chronic/genotype/pedigree state may be collapsed.
    Source equality is required; compaction therefore cannot blur differently
    sourced populations. Parent references are unioned on the closing group;
    the merge receipt retains each input count, reserve and original parents.
    Active maternity references follow the living group, while sire and dam
    identities at conception remain frozen for offspring provenance.
    """
    need(phase in {"opening","closing"}, "invalid compaction phase")
    eligible_at = period if phase == "opening" else period+1
    buckets = defaultdict(list)
    output = {}
    heads_before = sum(g["count"] for g in groups.values())
    reserved_before = sum(g["reserved"] for g in groups.values())
    for gid,g in sorted(groups.items()):
        rule = rules[g["species"]]
        if ("individual_id" in g or rule["offspring_tracking"] != "cohort"
                or "chronic_condition" in g or "genotype" in g
                or "parent_individual_ids" in g):
            output[gid] = g
            continue
        if "last_collections" in g:
            completed = {aid:last for aid,last in g["last_collections"].items()
                         if eligible_at-last >= rule["harvests"][aid]["cooldown"]}
            if completed:
                g["last_collections"] = {aid:last for aid,last in g["last_collections"].items()
                                         if aid not in completed}
                events.append(dict(op="collection_recovery_completed",group=gid,
                                   completed=completed,eligible_period=eligible_at,phase=phase))
        # Reserve category is a count, not a different phenotype: care still
        # partitions reserved and free independently, as it did before.
        state = {k:v for k,v in g.items() if k not in {"id","count","reserved","parent_groups"}}
        buckets[canonical_hash(state)].append(g)
    mapped = {}
    for state_hash, members in sorted(buckets.items()):
        if len(members) == 1:
            row = members[0]
            output[row["id"]] = row
            continue
        ids = [g["id"] for g in members]
        gid = _identity(ALGORITHM,scope,period,"cohort-merge",phase,state_hash,ids)
        need(gid not in output and gid not in groups,"duplicate merged cohort identity")
        row = deepcopy(members[0])
        row.update(id=gid,count=sum(g["count"] for g in members),
                   reserved=sum(g["reserved"] for g in members),
                   parent_groups=sorted({parent for g in members for parent in g["parent_groups"]}))
        need(row["count"]<=10**9,"merged cohort count limit exceeded")
        output[gid] = row
        mapped.update({old:gid for old in ids})
        events.append(dict(op="cohort_merge",group=gid,phase=phase,
                           state_key_hash=state_hash,
                           inputs=[dict(id=g["id"],count=g["count"],reserved=g["reserved"],
                                        parent_groups=list(g["parent_groups"])) for g in members],
                           count=row["count"],reserved=row["reserved"],
                           parent_groups=row["parent_groups"],source=row["source"]))
    for p in pregnancies.values():
        if p["female_group"] in mapped:
            old = p["female_group"]
            p["female_group"] = mapped[old]
            events.append(dict(op="pregnancy_relinked",pregnancy=p["id"],from_group=old,
                               to_group=p["female_group"],phase=phase))
    # Duplicate cohort pregnancy records with identical current mother, sire,
    # due/conception time, lineage, source and frozen pedigree are compatible.
    # Reserve and original dam groups remain in separate receipt fields. More
    # complex individually tracked histories retain their original records.
    gestation_buckets = defaultdict(list)
    gestations = {}
    gestation_heads = sum(p["females"] for p in pregnancies.values())
    gestation_reserved = sum(p["reserved_females"] for p in pregnancies.values())
    for pid,p in sorted(pregnancies.items()):
        g = output[p["female_group"]]
        if ("individual_id" in g or rules[g["species"]]["offspring_tracking"]!="cohort"
                or "parent_individual_ids" in p or "parent_genotypes" in p):
            gestations[pid] = p
            continue
        state = {k:v for k,v in p.items()
                 if k not in {"id","females","reserved_females","conceived_female_groups"}}
        # Preserve the explicit reserved/free gestation segment boundaries.
        reserve_kind = ("reserved" if p["reserved_females"]==p["females"]
                        else "free" if not p["reserved_females"] else "mixed")
        gestation_buckets[canonical_hash([state,reserve_kind])].append(p)
    for state_hash,members in sorted(gestation_buckets.items()):
        if len(members)==1:
            gestations[members[0]["id"]] = members[0]
            continue
        ids = [p["id"] for p in members]
        pid = _identity(ALGORITHM,scope,period,"pregnancy-merge",phase,state_hash,ids)
        need(pid not in gestations and pid not in pregnancies,"duplicate merged pregnancy identity")
        row = deepcopy(members[0])
        row.update(id=pid,females=sum(p["females"] for p in members),
                   reserved_females=sum(p["reserved_females"] for p in members),
                   conceived_female_groups=sorted({gid for p in members for gid in p["conceived_female_groups"]}))
        gestations[pid]=row
        events.append(dict(op="pregnancy_merge",pregnancy=pid,phase=phase,
                           inputs=[dict(id=p["id"],females=p["females"],
                                        reserved_females=p["reserved_females"],
                                        conceived_female_groups=list(p["conceived_female_groups"]))
                                   for p in members],
                           female_group=row["female_group"],male_group=row["male_group"],
                           females=row["females"],reserved_females=row["reserved_females"],
                           conceived_female_groups=row["conceived_female_groups"],
                           source=row["source"]))
    need(sum(g["count"] for g in output.values())==heads_before
         and sum(g["reserved"] for g in output.values())==reserved_before,
         "cohort compaction conservation failed")
    need(sum(p["females"] for p in gestations.values())==gestation_heads
         and sum(p["reserved_females"] for p in gestations.values())==gestation_reserved,
         "pregnancy compaction conservation failed")
    return output,gestations


def _run(r):
    need(isinstance(r, dict) and r.get("schema") in {SCHEMA, LEGACY_SCHEMA}, "wrong biological simulation schema")
    current = r["schema"] == SCHEMA
    def identity(*parts):
        return _identity(ALGORITHM, *parts) if current else _identity(*parts)
    need(r["mode"] == "preview", "autonomous biology is preview only; replay observed events using run_biology")
    opening = integer(r["opening_period"], "opening period")
    scope, seed = label(r["scope"]), label(r["seed"])
    evidence(r["source"], opening, "preview")
    basis = r["opening_basis"]
    need(basis in {"scenario","actual"}, "explicit actual or scenario opening basis required")
    if basis=="actual":
        _actual_source(r["source"],opening,snapshot=True)
        for row in [*r["groups"],*r["pregnancies"],*r["opening_lots"]]:
            _actual_source(row["source"],opening,snapshot=True)
        for row in [*r["species_rules"],*r["stock_policies"],
                    *(row for row in r["registry"] if row["status"]=="qualified")]:
            _actual_source(row["source"],opening,snapshot=False)
        for row in r["species_rules"]:
            for permission in [*row["reproduction"]["pairings"], *row["harvest_actions"],
                               *row.get("diets",[]), *row.get("acute_diseases",[]),
                               *row.get("lineage_traits",[]), *row.get("chronic_diseases",[])]:
                _actual_source(permission["source"],opening,snapshot=False)
            for disease in row.get("chronic_diseases",[]):
                if "treatment" in disease:
                    _actual_source(disease["treatment"]["source"],opening,snapshot=False)
                if "contact_exposure" in disease:
                    _actual_source(disease["contact_exposure"]["source"],opening,snapshot=False)
            if "inheritance" in row:
                _actual_source(row["inheritance"]["source"],opening,snapshot=False)
            if "season" in row["reproduction"]:
                _actual_source(row["reproduction"]["season"]["source"],opening,snapshot=False)
            for action in row["harvest_actions"]:
                for output in action["outputs"]:
                    for band in output.get("adult_age_yields",[]):
                        _actual_source(band["source"],opening,snapshot=False)
        for expiry in r.get("opening_feed_expiries",[]):
            _actual_source(expiry["source"],opening,snapshot=False)
        for group in r["groups"]:
            if group.get("chronic_condition") is not None:
                _actual_source(group["chronic_condition"]["source"],opening,snapshot=True)
    rules = _validate_rules(r["species_rules"], opening)
    registry = MaterialRegistry(r["registry"], opening, "preview")
    policies = {}
    for p in _list(r["stock_policies"], "stock policies"):
        key = tuple(label(p[f]) for f in ("owner", "site", "species"))
        need(key not in policies and key[2] in rules, "duplicate or unmapped stock policy")
        evidence(p["source"], opening, "preview")
        minimum = {f: integer(p[f], f) for f in
                   ("min_adults", "min_adult_females", "min_adult_males", "min_reserved_adults")}
        need(minimum["min_adults"] >= max(minimum["min_adult_females"], minimum["min_adult_males"],
                                          minimum["min_reserved_adults"]), "inconsistent stock floors")
        max_heads = integer(p["max_heads"], "site species capacity", minimum["min_adults"], 10**9)
        max_mating = integer(p["max_mating_females"], "site mating attempts", 0, max_heads)
        breeding_enabled = boolean(p["breeding_enabled"], "breeding permission")
        actions = _list(p["harvest_actions"], "authorized harvest actions")
        rule = rules[key[2]]
        need(len(set(actions)) == len(actions) and set(actions) <= rule["harvests"].keys(),
             "invalid harvest authorization")
        preference = [label(x) for x in _list(p.get("preferred_offspring_lineages",[]),
                                                "preferred offspring lineages")]
        need(len(preference)==len(set(preference)) and set(preference)<={pair["lineage"] for pair in rule["pairs"].values()},
             "selective breeding preference must have an authorized cross")
        marker_preference = {}
        for pref in _list(p.get("preferred_sire_markers",[]),"preferred sire markers"):
            locus,allele = label(pref["locus"]),label(pref["allele"])
            need(rule["inheritance"] and locus in rule["inheritance"]["loci"]
                 and allele in rule["inheritance"]["loci"][locus] and locus not in marker_preference,
                 "invalid or duplicate marker preference")
            marker_preference[locus] = allele
        policies[key] = dict(**minimum, actions=actions, source=p["source"],max_heads=max_heads,
                             max_mating_females=max_mating,breeding_enabled=breeding_enabled,preference=preference,
                             marker_preference=marker_preference)
        # Even empty sites must have actual qualified families, not inferred taxonomy.
        supplies = [*rule["diets"],*(d["treatment"] for d in rule["chronic"].values() if d["treatment"])]
        for diet in supplies:
            feed_rule = registry.rows.get(diet["family"])
            need(feed_rule is not None and feed_rule["status"] == "qualified"
                 and key[0] in feed_rule["owners"] and key[1] in feed_rule["sites"]
                 and diet["unit"] in feed_rule["units"]
                 and bool(set(feed_rule["grades"]) & diet["grades"])
                 and bool(set(feed_rule["releases"]) & {"C0", "C1"}), "biological supply family unavailable or not eligible")
        for action_id in actions:
            action = rule["harvests"][action_id]
            for output in action["outputs"]:
                _output_lot("validation", key, action, output, 1, p["source"], opening, registry)
    known_sites = {key[1] for key in policies}
    opening_holds = _list(r["opening_held_sites"],"opening held sites")
    previous_holds = set(map(label,opening_holds))
    need(len(previous_holds)==len(opening_holds) and previous_holds<=known_sites,"invalid opening holds")
    groups = {}
    individual_ids = set()
    for g in _list(r["groups"], "opening groups"):
        gid = label(g["id"])
        need(gid not in groups, "duplicate opening cohort")
        evidence(g["source"], opening, "preview")
        key = tuple(label(g[f]) for f in ("owner", "site", "species"))
        need(key in policies and g["stage"] in STAGES and g["sex"] in SEXES, "unqualified cohort")
        need(g["stage"] != "egg" or (rules[key[2]]["kind"] == "oviparous" and g["sex"] == "unsexed"),
             "invalid egg cohort")
        count = integer(g["count"], "headcount", 1)
        groups[gid] = dict(id=gid, owner=key[0], site=key[1], species=key[2], stage=g["stage"],
                           sex=g["sex"], lineage=label(g["lineage"]), count=count,
                           reserved=integer(g["reserved"], "reserved heads", 0, count),
                           stage_since=integer(g["stage_since"], "stage entry period", 0, opening),
                           source=g["source"], parent_groups=[label(x) for x in _list(g.get("parent_groups", []), "parents")])
        profile = rules[key[2]]["traits"].get(g["lineage"])
        if profile:
            groups[gid]["lineage_traits"] = profile
        if "individual_id" in g:
            iid = label(g["individual_id"])
            need(count == 1 and iid not in individual_ids, "individual identity requires one unique head")
            individual_ids.add(iid)
            groups[gid]["individual_id"] = iid
        chronic_rules = rules[key[2]]["chronic"]
        need(not chronic_rules or "individual_id" in groups[gid],
             "persistent disease census requires individually identified heads")
        need(not chronic_rules or "chronic_condition" in g,
             "persistent disease census requires explicit opening health status")
        need(chronic_rules or "chronic_condition" not in g,"condition without chronic disease rule")
        if g.get("chronic_condition") is not None:
            raw = g["chronic_condition"]
            need(isinstance(raw,dict),"invalid opening chronic condition")
            did = label(raw["disease"])
            need(did in chronic_rules, "unknown opening chronic condition")
            evidence(raw["source"],opening,"preview")
            onset = integer(raw["onset_period"],"condition onset",0,raw["source"]["period"])
            need(not chronic_rules[did]["quarantine"] or key[1] in previous_holds,
                 "opening chronic condition requires a site hold")
            groups[gid]["chronic_condition"] = dict(disease=did,onset_period=onset,source=raw["source"])
        inheritance = rules[key[2]]["inheritance"]
        if inheritance:
            need("individual_id" in groups[gid] and "genotype" in g,
                 "marker inheritance requires explicit individual genotype")
            groups[gid]["genotype"] = _genotype(g["genotype"],inheritance)
        else:
            need("genotype" not in g,"genotype without a qualified inheritance rule")
        if "parent_individual_ids" in g:
            need("individual_id" in g, "individual pedigree without individual identity")
            parents = [label(x) for x in _list(g["parent_individual_ids"], "individual parents")]
            need(len(parents) <= 2 and len(parents) == len(set(parents)) and iid not in parents,
                 "invalid known individual parents")
            groups[gid]["parent_individual_ids"] = parents
        cooldowns = {aid for aid,action in rules[key[2]]["harvests"].items() if action["cooldown"]}
        if cooldowns and g["stage"] == "adult":
            need("last_collections" in g, "adult recovery history required by collection rules")
        if "last_collections" in g:
            history = g["last_collections"]
            need(isinstance(history,dict) and set(history)<=cooldowns, "unknown collection recovery history")
            need(g["stage"]=="adult" or not history, "nonadult recovery history")
            groups[gid]["last_collections"] = {aid:integer(last,"last collection",g["stage_since"],opening)
                                                for aid,last in history.items()}
    pregnancies = {}
    pregnant = {}
    for p in _list(r["pregnancies"], "opening pregnancies"):
        pid = label(p["id"])
        need(pid not in pregnancies, "duplicate pregnancy identity")
        evidence(p["source"], opening, "preview")
        female = groups[p["female_group"]]
        rule = rules[female["species"]]
        need(female["stage"] == "adult" and female["sex"] == "female", "pregnancy mother is not an adult female")
        male_lineage = label(p["male_lineage"])
        pair = rule["pairs"].get((female["lineage"], male_lineage))
        need(pair is not None and p["offspring_lineage"] == pair["lineage"], "unqualified lineage pregnancy")
        conceived = integer(p["conceived_period"], "conception period", female["stage_since"], opening)
        due = integer(p["due_period"], "gestation end", conceived+rule["gestation"], conceived+rule["gestation"])
        n = integer(p["females"], "pregnant females", 1, female["count"])
        reserve = integer(p["reserved_females"], "reserved pregnant females", 0, n)
        used_free, used_reserved = pregnant.get(female["id"], (0, 0))
        pregnant[female["id"]] = used_free+n-reserve, used_reserved+reserve
        need(pregnant[female["id"]][0] <= female["count"]-female["reserved"]
             and pregnant[female["id"]][1] <= female["reserved"], "pregnancy exceeds female census")
        father_id = label(p["male_group"])
        if father_id in groups:
            father = groups[father_id]
            need(father["species"]==female["species"] and father["lineage"]==male_lineage
                 and father["stage"]=="adult" and father["sex"]=="male", "opening pregnancy father mismatch")
        pregnancies[pid] = dict(id=pid, female_group=female["id"], male_group=father_id,
                               male_lineage=male_lineage, offspring_lineage=pair["lineage"], females=n,
                               reserved_females=reserve, conceived_period=conceived, due_period=due, source=p["source"])
        if current:
            mothers = [label(x) for x in _list(p.get("conceived_female_groups", [female["id"]]),
                                               "conception-time female groups")]
            need(mothers and len(mothers) == len(set(mothers)), "invalid conception-time female group records")
            pregnancies[pid]["conceived_female_groups"] = mothers
        known_parents = [g["individual_id"] for g in (female, groups.get(father_id,{})) if "individual_id" in g]
        if "parent_individual_ids" in p:
            recorded = [label(x) for x in _list(p["parent_individual_ids"],"pregnancy individual parents")]
            need(len(recorded)<=2 and len(recorded)==len(set(recorded)) and set(known_parents)<=set(recorded),
                 "opening pregnancy individual parents mismatch")
            need(n==1 or len(recorded)<=1, "multiple mothers cannot share one claimed individual parent pair")
            known_parents = recorded
        if known_parents:
            pregnancies[pid]["parent_individual_ids"] = known_parents
        inheritance = rule["inheritance"]
        if inheritance:
            # Both marker pairs are frozen at conception; a deceased or
            # absent sire does not justify inferring his marker values.
            need(len(known_parents)==2 and n==1, "inherited pregnancy requires two named parents")
            raw = p.get("parent_genotypes")
            need(isinstance(raw,dict) and set(raw)=={"mother","father"},"missing inherited pregnancy marker snapshot")
            saved = {parent:_genotype(raw[parent],inheritance) for parent in ("mother","father")}
            need(saved["mother"]==female["genotype"],"pregnancy mother marker snapshot mismatch")
            if father_id in groups:
                need(saved["father"]==groups[father_id]["genotype"],"pregnancy father marker snapshot mismatch")
            pregnancies[pid]["parent_genotypes"] = saved
        else:
            need("parent_genotypes" not in p,"pregnancy marker snapshot without inheritance rule")
    lots = {}
    seen = set()
    for raw in _list(r["opening_lots"], "opening lots"):
        lot = Lot.parse(raw, opening, "preview")
        need(lot.id not in lots, "duplicate opening lot")
        registry.validate(lot)
        lots[lot.id] = lot
    need(len(groups)<=10000 and len(pregnancies)<=10000 and len(lots)<=20000,"opening biological workload exceeds bounds")
    feed_expiries = {}
    feed_qualified = {(key[0],key[1],diet["family"],diet["unit"],grade)
                      for key in policies for diet in rules[key[2]]["diets"] for grade in diet["grades"]}
    treatment_qualified = {(key[0],key[1],t["family"],t["unit"],grade)
                           for key in policies for d in rules[key[2]]["chronic"].values()
                           if (t:=d["treatment"]) for grade in t["grades"]}
    def qualify_feed(lot):
        return (not lot.living and lot.release in {"C0","C1"} and
                (lot.owner,lot.site,lot.family,lot.unit,lot.grade) in feed_qualified)
    def qualify_supply(lot):
        return qualify_feed(lot) or (not lot.living and lot.release in {"C0","C1"} and
                (lot.owner,lot.site,lot.family,lot.unit,lot.grade) in treatment_qualified)
    def add_expiry(raw, at, eligible):
        lid = label(raw["lot_id"])
        need(lid in eligible and lid not in feed_expiries and qualify_feed(lots[lid]),
             "unknown, duplicate, or ineligible feed expiry record")
        evidence(raw["source"], at, "preview")
        expiry = integer(raw["expiry_period"], "feed expiry period")
        feed_expiries[lid] = dict(expiry=expiry, source=raw["source"])
    for expiry in _list(r.get("opening_feed_expiries",[]),"opening expiry records"):
        add_expiry(expiry,opening,lots)
    periods = _list(r["periods"], "periods")
    need(1 <= len(periods) <= 120, "invalid simulation horizon")
    result_periods = []
    opening_state = dict(scope=scope, opening=opening, groups=groups,
                         pregnancies=pregnancies, lots=lots, source=r["source"],
                         species_rules=r["species_rules"],stock_policies=r["stock_policies"],
                         registry=r["registry"],held_sites=sorted(previous_holds),seed_hash=canonical_hash(seed))
    if current:
        opening_state["simulation_algorithm"] = ALGORITHM
    if "opening_feed_expiries" in r:
        opening_state["feed_expiries"] = feed_expiries
    parent_hash = canonical_hash(opening_state)
    def period_inputs(offset,row,previous_holds):
        period = integer(row["period"], "period", opening+offset, opening+offset)
        period_evidence = evidence(row["source"], period, "preview")
        # Generated results can never masquerade as historical actuals, even
        # when the caller supplied an authoritative operating snapshot.
        period_source = dict(period_evidence, period=period, authority="projection", layer="forward_scenario")
        held_rows = _list(row["held_sites"], "held sites")
        holds = set(map(label, held_rows))
        need(len(held_rows)==len(holds) and holds<=known_sites,"invalid period holds")
        exposures = {}
        for exposure in _list(row.get("disease_exposures",[]),"acute disease exposures"):
            key = tuple(label(exposure[k]) for k in ("owner","site","species"))
            disease_id = label(exposure["disease"])
            need(key in policies and disease_id in rules[key[2]]["diseases"],
                 "unqualified site disease exposure")
            need((key,disease_id) not in exposures, "duplicate disease exposure")
            evidence(exposure["source"],period,"preview")
            exposures[(key,disease_id)] = exposure["source"]
            if rules[key[2]]["diseases"][disease_id]["quarantine"]:
                need(key[1] in holds,"disease exposure requires a site hold")
        exposures_by_site = defaultdict(list)
        for (key,disease_id),exposure_source in sorted(exposures.items()):
            exposures_by_site[key].append((disease_id,exposure_source))
        chronic_exposures = defaultdict(dict)
        for exposure in _list(row.get("chronic_disease_exposures",[]),"chronic disease exposures"):
            key = tuple(label(exposure[k]) for k in ("owner","site","species"))
            did = label(exposure["disease"])
            need(key in policies and did in rules[key[2]]["chronic"], "unqualified chronic exposure")
            need(did not in chronic_exposures[key], "duplicate chronic exposure")
            evidence(exposure["source"],period,"preview")
            chronic_exposures[key][did] = exposure["source"]
            need(not rules[key[2]]["chronic"][did]["quarantine"] or key[1] in holds,
                 "chronic exposure requires a site hold")
        treatment_limits = {}
        for plan in _list(row.get("treatment_plans",[]),"treatment plans"):
            key = tuple(label(plan[k]) for k in ("owner","site","species"))
            did = label(plan["disease"])
            need(key in policies and did in rules[key[2]]["chronic"]
                 and rules[key[2]]["chronic"][did]["treatment"], "unqualified treatment plan")
            need((key,did) not in treatment_limits, "duplicate treatment plan")
            evidence(plan["source"],period,"preview")
            cap = integer(plan["max_heads"],"treatment capacity",0,policies[key]["max_heads"])
            treatment_limits[(key,did)] = dict(remaining=cap,source=plan["source"])
        released = set()
        for release in _list(row.get("hold_releases",[]),"hold releases"):
            site = label(release["site"])
            need(site not in released and site in previous_holds-holds,"invalid or duplicate hold release")
            evidence(release["source"],period,"preview")
            label(release["authorization"]); label(release["independent_assay"])
            released.add(site)
        need(released==previous_holds-holds,"site hold must not disappear without authorization and independent assay")
        return period,period_source,holds,exposures_by_site,chronic_exposures,treatment_limits

    from .validation_boundary import VALIDATING
    if VALIDATING.get():
        # Holds, exposure/treatment declarations and explicit arrivals are
        # input facts for every period, independent of stochastic census.
        prior=previous_holds
        arrival_ids=set(lots)
        for offset,row in enumerate(periods,1):
            period,_,prior,_,_,_=period_inputs(offset,row,prior)
            arrived={}
            for arrival in _list(row.get("arrivals",[]),"authorized arrivals"):
                need(arrival["op"]=="receipt","biological supply arrival must be an explicit receipt")
                evidence(arrival["source"],period,"preview")
                lot=Lot.parse(arrival["lot"],period,"preview")
                need(lot.flow=="IN" and not lot.living and lot.quantity>ZERO,"invalid feed arrival")
                need(qualify_supply(lot),"unqualified biological supply arrival")
                registry.validate(lot)
                need(lot.id not in arrival_ids,"duplicate biological lot")
                arrival_ids.add(lot.id);arrived[lot.id]=lot
                if money(arrival["cost"],"arrival cost")>ZERO:
                    need(arrival["payer"]==lot.owner,"feed payer and owner must match")
            expiry_ids=set()
            for expiry in _list(row.get("feed_expiries",[]),"arrival expiry records"):
                lid=label(expiry["lot_id"])
                need(lid in arrived and lid not in expiry_ids and qualify_feed(arrived[lid]),
                     "unknown, duplicate, or ineligible feed expiry record")
                evidence(expiry["source"],period,"preview")
                integer(expiry["expiry_period"],"feed expiry period");expiry_ids.add(lid)
    for offset,row in enumerate(periods,1):
        period,period_source,holds,exposures_by_site,chronic_exposures,treatment_limits=period_inputs(offset,row,previous_holds)
        opening_active = defaultdict(int)
        for g in groups.values():
            if "chronic_condition" in g:
                did = g["chronic_condition"]["disease"]
                need(not rules[g["species"]]["chronic"][did]["quarantine"] or g["site"] in holds,
                     "active chronic condition requires continued hold")
                opening_active[(*_location(g),did)] += 1
        previous_holds = holds
        opening_heads = sum(g["count"] for g in groups.values())
        opening_quantity = {lid: lot.quantity for lid, lot in lots.items()}
        births = losses = culled = 0
        materials_events, biological_events, rolls, feed_report = [], [], [], []
        if current and offset == 1:
            groups, pregnancies = _compact_cohorts(groups, pregnancies, rules, scope, period,
                                                   "opening", biological_events)
        deltas = {}
        expiry_exceptions = []
        treatment_report = []
        def add_material_event(event):
            eid = label(event["id"])
            need(eid not in seen, "duplicate biological material receipt")
            seen.add(eid)
            materials_events.append(event)
            need(len(materials_events)<=10000, "biological material event limit exceeded")
        def add_delta(lid, delta):
            deltas[lid] = deltas.get(lid, ZERO) + delta
        def add_lot(lot):
            need(lot.id not in lots, "duplicate biological lot")
            registry.validate(lot)
            need(len(lots)<20000,"generated lot limit exceeded")
            lots[lot.id] = lot
            add_delta(lot.id, lot.quantity)
        arrived = set()
        for arrival in _list(row.get("arrivals", []), "authorized arrivals"):
            need(arrival["op"] == "receipt", "biological supply arrival must be an explicit receipt")
            evidence(arrival["source"], period, "preview")
            lot = Lot.parse(arrival["lot"], period, "preview")
            need(lot.flow == "IN" and not lot.living and lot.quantity > ZERO, "invalid feed arrival")
            need(qualify_supply(lot), "unqualified biological supply arrival")
            if money(arrival["cost"], "arrival cost") > ZERO:
                need(arrival["payer"] == lot.owner, "feed payer and owner must match")
            add_lot(lot)
            arrived.add(lot.id)
            add_material_event(deepcopy(arrival))
        for expiry in _list(row.get("feed_expiries",[]),"arrival expiry records"):
            add_expiry(expiry,period,arrived)
        # The supplied expiry period is the first unusable period, not the
        # record's date or an inferred date of manufacture.
        for lid, expiry in sorted(feed_expiries.items()):
            if period < expiry["expiry"]:
                continue
            lot = lots[lid]
            discard = lot.available
            if discard:
                lots[lid] = replace(lot,quantity=lot.quantity-discard)
                add_delta(lid,-discard)
                add_material_event(dict(id=identity(scope,period,"expired-feed",lid),
                                        op="discard",lot_id=lid,unit=lot.unit,quantity=discard,
                                        source=period_source,expiry_source=expiry["source"]))
                biological_events.append(dict(op="feed_expired",lot_id=lid,family=lot.family,
                                               unit=lot.unit,quantity=discard,expiry_period=expiry["expiry"],
                                               expiry_source=expiry["source"]))
            # Other owners' reservations are not disposable authority. Surface
            # protected expired stock instead of pretending it remains usable.
            if lot.reserved:
                exception = dict(op="expired_reserved_feed",lot_id=lid,unit=lot.unit,
                                 quantity=lot.reserved,expiry_period=expiry["expiry"],expiry_source=expiry["source"])
                expiry_exceptions.append(exception)
                biological_events.append(exception)
        def draw(count, rate, *coord):
            # Explicit stochastic rounding of a sourced rate, not a claimed
            # independent-binomial model. Uniform hash coordinate is horizon-stable.
            expected = Decimal(count)*rate
            lower = int(expected.to_integral_value(rounding=ROUND_FLOOR))
            remainder = expected-lower
            coords = [ALGORITHM if current else "biology-v1",scope,period,*coord]
            from .validation_boundary import require_execution
            require_execution()
            digest = canonical_hash([seed,*coords])
            # Compare integers exactly (no division/float rounding of entropy).
            numerator, denominator = remainder.as_integer_ratio()
            rounded = lower+int(int(digest,16)*denominator < numerator*(1<<256))
            rolls.append(dict(coordinate=coords, population=count, rate=rate,
                              expected=expected, draw=digest, count=rounded))
            return rounded
        def create_group(template, token, stage, sex, n, reserved, lineage=None, parents=None,
                         parent_individuals=None,parent_genotypes=None):
            if not n:
                return
            rule = rules[template["species"]]
            stage_transition = parents is None
            split = not stage_transition and rule["offspring_tracking"] == "individual"
            count_groups = n if split else 1
            need(len(groups)+count_groups<=10000, "generated cohort limit exceeded")
            for index in range(count_groups):
                gid = identity(scope, period, "cohort", *token, sex, "individual", index) if split else \
                      identity(scope, period, "cohort", *token, sex)
                need(gid not in groups, "duplicate generated cohort")
                row = dict(**{f:template[f] for f in ("owner","site","species")}, id=gid,
                           stage=stage, sex=sex, lineage=lineage or template["lineage"],
                           count=1 if split else n, reserved=int(index<reserved) if split else reserved,
                           stage_since=period,
                           parent_groups=list(parents if parents is not None else [template["id"]]),
                           source=period_source)
                if stage_transition and "individual_id" in template:
                    need(n==1, "individual stage transition must conserve one head")
                    row["individual_id"] = template["individual_id"]
                    if "parent_individual_ids" in template:
                        row["parent_individual_ids"] = template["parent_individual_ids"]
                elif split:
                    iid = identity(gid, "individual")
                    need(iid not in individual_ids, "duplicate generated individual")
                    individual_ids.add(iid)
                    row["individual_id"] = iid
                    if parent_individuals:
                        row["parent_individual_ids"] = list(parent_individuals)
                inheritance = rule["inheritance"]
                if inheritance:
                    if stage_transition:
                        row["genotype"] = template["genotype"]
                    else:
                        need(split and parent_genotypes,"missing frozen inherited parent markers")
                        markers = {}
                        for locus in sorted(inheritance["loci"]):
                            alleles = []
                            for parent in ("mother","father"):
                                allele_index = draw(1,Decimal(".5"),"inheritance",gid,locus,parent)
                                alleles.append(parent_genotypes[parent][locus][allele_index])
                            markers[locus] = sorted(alleles)
                        row["genotype"] = markers
                        biological_events.append(dict(op="inherited_markers",group=gid,
                                                       individual=row["individual_id"],genotype=markers,
                                                       parent_individual_ids=row.get("parent_individual_ids",[]),
                                                       rule_source=inheritance["source"]))
                profile = rule["traits"].get(row["lineage"])
                if profile:
                    row["lineage_traits"] = profile
                if stage=="adult" and any(a["cooldown"] for a in rule["harvests"].values()):
                    row["last_collections"] = {}
                groups[gid] = row
        # Segment pregnant and nonpregnant mothers by reserve category, so
        # fed/unfed mortality can affect real pregnancies and cannot free dead mothers.
        segments = []
        preg_by_group = defaultdict(list)
        for p in sorted(pregnancies.values(),key=lambda p:p["id"]):
            preg_by_group[p["female_group"]].append(p)
        for gid, g in sorted(groups.items()):
            preg_rows = preg_by_group[gid]
            for reserved in (True, False):
                population = g["reserved"] if reserved else g["count"]-g["reserved"]
                for p in preg_rows:
                    size = p["reserved_females"] if reserved else p["females"]-p["reserved_females"]
                    if size:
                        segments.append(dict(gid=gid, reserved=reserved, pid=p["id"], count=size))
                        population -= size
                need(population >= 0, "pregnancy count exceeds cohort")
                if population:
                    segments.append(dict(gid=gid, reserved=reserved, pid=None, count=population))
        # Care order is an explicit documented algorithm: reserved first,
        # pregnant second, stable cohort ids last. A partial ration is consumed.
        segments.sort(key=lambda s:(not s["reserved"], s["pid"] is None, s["gid"], s["pid"] or ""))
        # Build dated FIFO queues, rather than rescanning all warehouses every
        # time a biological cohort consumes a ration. Grade filters stay explicit.
        feed_index = defaultdict(deque)
        supply_available = defaultdict(lambda:ZERO)
        for lid,lot in sorted(lots.items(),key=lambda it:(it[1].source["period"],it[0])):
            if not lot.living and lot.release in {"C0","C1"} and lot.available:
                index_key = (lot.owner,lot.site,lot.family,lot.unit,lot.grade)
                feed_index[index_key].append(lid)
                supply_available[index_key] += lot.available
        def administer(g, disease_id, treatment):
            plan = treatment_limits.get((_location(g),disease_id))
            report = dict(group=g["id"],disease=disease_id,owner=g["owner"],site=g["site"],
                          species=g["species"],family=treatment["family"],unit=treatment["unit"],
                          required=treatment["per_head"],consumed=ZERO,stock_gap_at_attempt=ZERO,
                          source=treatment["source"])
            if plan is None:
                treatment_report.append(dict(report,status="no authorized plan"))
                return False,"no authorized plan"
            if not plan["remaining"]:
                treatment_report.append(dict(report,status="treatment capacity",plan_source=plan["source"]))
                return False,"treatment capacity"
            key = g["owner"],g["site"],treatment["family"],treatment["unit"]
            keys = [(*key,grade) for grade in sorted(treatment["grades"])]
            required = treatment["per_head"]
            # A course requires its full specified input; this precheck makes
            # insufficient stock an untreated outcome, not a partial debit.
            available = sum(supply_available[k] for k in keys)
            if available<required:
                treatment_report.append(dict(report,status="treatment stock",stock_gap_at_attempt=required-available,
                                             plan_source=plan["source"]))
                return False,"treatment stock"
            queues = [feed_index[k] for k in keys]
            remaining = required
            while remaining:
                lid = min((q[0] for q in queues if q),key=lambda lid:(lots[lid].source["period"],lid))
                lot = lots[lid]
                quantity = min(remaining,lot.available)
                lots[lid] = replace(lot,quantity=lot.quantity-quantity)
                supply_available[(*key,lot.grade)] -= quantity
                if not lots[lid].available:
                    feed_index[(*key,lot.grade)].popleft()
                add_delta(lid,-quantity)
                add_material_event(dict(id=identity(scope,period,"treatment",g["id"],disease_id,lid),
                                        op="consume",lot_id=lid,unit=lot.unit,quantity=quantity,
                                        source=period_source,biological_group=g["id"],
                                        biological_rule=treatment["source"],treatment_plan=plan["source"]))
                remaining -= quantity
            plan["remaining"] -= 1
            treatment_report.append(dict(report,status="administered",consumed=required,plan_source=plan["source"]))
            biological_events.append(dict(op="chronic_treatment",group=g["id"],disease=disease_id,
                                          family=treatment["family"],unit=treatment["unit"],quantity=required,
                                          rule_source=treatment["source"],plan_source=plan["source"]))
            return True,None
        for s in segments:
            g = groups[s["gid"]]
            rule = rules[g["species"]]
            components = []
            fed = s["count"]
            for diet in rule["diets"]:
                rate = diet["rates"][g["stage"]]
                required = rate*s["count"]
                remaining = required
                key = g["owner"],g["site"],diet["family"],diet["unit"]
                queues = [feed_index[(*key,grade)] for grade in sorted(diet["grades"])]
                while remaining:
                    candidates = [q[0] for q in queues if q]
                    if not candidates:
                        break
                    lid = min(candidates,key=lambda lid:(lots[lid].source["period"],lid))
                    lot = lots[lid]
                    qty = min(remaining, lot.available)
                    lots[lid] = replace(lot, quantity=lot.quantity-qty)
                    supply_available[(*key,lot.grade)] -= qty
                    if not lots[lid].available:
                        feed_index[(*key,lot.grade)].popleft()
                    add_delta(lid, -qty)
                    add_material_event(dict(id=identity(scope,period,"feed",g["id"],s["pid"],s["reserved"],lid),
                                             op="consume", lot_id=lid, unit=lot.unit, quantity=qty,
                                             source=period_source, biological_group=g["id"], biological_rule=diet["source"]))
                    remaining -= qty
                consumed = required-remaining
                component_fed = s["count"] if rate == ZERO else int(consumed//rate)
                fed = min(fed, component_fed)
                component = dict(required=required, consumed=consumed, shortage=remaining,
                                 feed_family=diet["family"], unit=diet["unit"])
                if rule["multiple_diets"]:
                    component["component_fully_fed"] = component_fed
                    component["diet_source"] = diet["source"]
                components.append(component)
            # A sourced maximum adult-period age, if supplied, supersedes rate mortality.
            dies_of_age = (g["stage"] == "adult" and rule["adult_periods"] is not None
                           and period-g["stage_since"] >= rule["adult_periods"])
            mortality = rule["mortality"][g["stage"]]
            fed_loss = draw(fed, ONE if dies_of_age else mortality["fed"],
                            "mortality", g["id"], s["pid"], s["reserved"], "fed")
            unfed_loss = draw(s["count"]-fed, ONE if dies_of_age else mortality["underfed"],
                              "mortality", g["id"], s["pid"], s["reserved"], "underfed")
            base_loss = fed_loss+unfed_loss
            for disease_id,exposure_source in exposures_by_site[_location(g)]:
                disease = rule["diseases"][disease_id]
                # Acute disease resolves before close; survivors are modeled as
                # recovered, never inferred to be chronic carriers.
                for feeding, survivors in (("fed",fed-fed_loss),("underfed",s["count"]-fed-unfed_loss)):
                    if not survivors:
                        continue
                    infected = draw(survivors,disease["infection"][g["stage"]],"infection",
                                    disease_id,g["id"],s["pid"],s["reserved"],feeding)
                    dead = draw(infected,disease["fatality"][g["stage"]],"disease-mortality",
                                disease_id,g["id"],s["pid"],s["reserved"],feeding)
                    if feeding=="fed":
                        fed_loss += dead
                    else:
                        unfed_loss += dead
                    biological_events.append(dict(op="acute_disease",disease=disease_id,group=g["id"],
                                                   pregnancy=s["pid"],reserved=s["reserved"],feeding=feeding,
                                                   at_risk=survivors,infected=infected,deaths=dead,recovered=infected-dead,
                                                   rule_source=disease["source"],exposure_source=exposure_source))
            chronic = rule["chronic"]
            if chronic and s["count"]-fed_loss-unfed_loss:
                # Chronic-enabled populations are individual-tracked, so the
                # pregnant/reserved/feeding segment and condition have exactly
                # one unambiguous biological identity.
                need(s["count"]==1 and "individual_id" in g,"chronic condition individual conservation")
                feeding = "fed" if fed-fed_loss else "underfed"
                active = g.get("chronic_condition")
                if active:
                    did = active["disease"]
                    disease = chronic[did]
                    treatment = disease["treatment"]
                    treated = False
                    reason = "no modeled treatment"
                    if treatment:
                        treated,reason = administer(g,did,treatment)
                    # Existing cases advance once per period. Fatal outcome
                    # is resolved before recovery, both from supplied rates.
                    course = treatment if treated else disease
                    dead = draw(1,course["fatality"][g["stage"]],"chronic-fatality",did,g["individual_id"])
                    recovered = draw(1-dead,course["recovery"][g["stage"]],"chronic-recovery",did,g["individual_id"])
                    if dead:
                        if feeding=="fed":
                            fed_loss += 1
                        else:
                            unfed_loss += 1
                    if dead or recovered:
                        del g["chronic_condition"]
                    biological_events.append(dict(op="chronic_progress",group=g["id"],individual=g["individual_id"],
                                                   disease=did,onset_period=active["onset_period"],treated=treated,
                                                   untreated_reason=reason,deaths=dead,recovered=recovered,
                                                   persistent=1-dead-recovered,rule_source=disease["source"]))
                else:
                    # An onset remains active at least until next period.
                    # Explicit exposure takes precedence over optional sourced
                    # within-site exposure; no rate stacking or contact assumed.
                    exposures_for_head = {did:(chronic[did]["infection"][g["stage"]],exp_source,"explicit")
                                          for did,exp_source in chronic_exposures[_location(g)].items()}
                    for did,disease in chronic.items():
                        contact = disease["contact"]
                        if contact and did not in exposures_for_head and opening_active[(*_location(g),did)]:
                            exposures_for_head[did] = (contact["infection"][g["stage"]],contact["source"],"within_site")
                    for did,(rate,exp_source,mode) in sorted(exposures_for_head.items()):
                        if draw(1,rate,"chronic-onset" if mode=="explicit" else "chronic-contact-onset",
                                did,g["individual_id"]):
                            g["chronic_condition"] = dict(disease=did,onset_period=period,source=period_source)
                            event=dict(op="chronic_onset",group=g["id"],individual=g["individual_id"],
                                       disease=did,onset_period=period,rule_source=chronic[did]["source"],
                                       exposure_source=exp_source,exposure_mode=mode)
                            if mode=="within_site":
                                event["opening_active_cases"] = opening_active[(*_location(g),did)]
                            biological_events.append(event)
                            break
            lost = fed_loss+unfed_loss
            losses += lost
            g["count"] -= lost
            if s["reserved"]:
                g["reserved"] -= lost
            if s["pid"] is not None:
                p = pregnancies[s["pid"]]
                p["females"] -= lost
                if s["reserved"]:
                    p["reserved_females"] -= lost
            s["fed"] = fed-fed_loss
            s["underfed"] = s["count"]-fed-unfed_loss
            entry = dict(group=g["id"], pregnancy=s["pid"], reserved=s["reserved"],
                         owner=g["owner"],site=g["site"],species=g["species"])
            if rule["multiple_diets"]:
                entry["components"] = components
            else:
                entry.update(components[0])
            entry.update(fully_fed=fed,fed_losses=fed_loss,underfed_losses=unfed_loss)
            feed_report.append(entry)
            if base_loss:
                biological_events.append(dict(op="mortality", group=g["id"], pregnancy=s["pid"],
                                               count=base_loss, reserved=base_loss if s["reserved"] else 0,
                                               rule_source=rule["source"], age_limit=dies_of_age))
        # Stage transitions only for fully-fed surviving cohorts outside holds.
        for s in segments:
            g = groups[s["gid"]]
            rule = rules[g["species"]]
            n = s["fed"]
            if not n or g["site"] in holds or g["stage"] == "adult" or "chronic_condition" in g:
                continue
            duration = rule["egg_periods"] if g["stage"] == "egg" else rule["juvenile_periods"]
            if period-g["stage_since"] < duration:
                continue
            stage = "juvenile" if g["stage"] == "egg" else "adult"
            g["count"] -= n
            if s["reserved"]:
                g["reserved"] -= n
            if g["stage"] == "egg":
                females = draw(n,rule["female_fraction"],"hatch-sex",g["id"],s["reserved"])
                sexes = [("female",females),("male",n-females)]
            else:
                sexes = [(g["sex"],n)]
            for sex, count in sexes:
                create_group(g, ("stage",g["id"],s["reserved"]), stage, sex, count,
                             count if s["reserved"] else 0)
            biological_events.append(dict(op="hatch" if stage=="juvenile" else "mature", group=g["id"],
                                           count=n, reserved=n if s["reserved"] else 0,rule_source=rule["source"]))
            # Cannot breed or be harvested again in the transition month.
            s["fed"] = 0
        head_counts = {key:0 for key in policies}
        for g in groups.values():
            head_counts[_location(g)] += g["count"]
        def site_heads(key):
            return head_counts[key]
        for s in segments:
            if s["pid"] is None:
                continue
            p = pregnancies[s["pid"]]
            g = groups[s["gid"]]
            rule = rules[g["species"]]
            if period < p["due_period"]:
                continue
            if g["site"] in holds:
                if s["fed"]+s["underfed"]:
                    biological_events.append(dict(op="delivery_blocked",pregnancy=p["id"],reason="site hold"))
                continue
            if "chronic_condition" in g:
                if s["fed"]+s["underfed"]:
                    biological_events.append(dict(op="delivery_blocked",pregnancy=p["id"],reason="active chronic condition"))
                continue
            eligible = s["fed"] + (s["underfed"] if rule["allow_underfed_birth"] else 0)
            key = _location(g)
            capacity = max(0,policies[key]["max_heads"]-site_heads(key))//rule["offspring"]
            delivered = min(eligible,capacity)
            if delivered < eligible:
                biological_events.append(dict(op="delivery_blocked",pregnancy=p["id"],reason="site capacity",
                                               mothers=eligible-delivered))
            if not delivered:
                if s["underfed"] and not rule["allow_underfed_birth"]:
                    biological_events.append(dict(op="delivery_blocked",pregnancy=p["id"],reason="underfed"))
                continue
            if s["underfed"] and not rule["allow_underfed_birth"]:
                biological_events.append(dict(op="delivery_blocked",pregnancy=p["id"],reason="underfed"))
            p["females"] -= delivered
            if s["reserved"]:
                p["reserved_females"] -= delivered
            n = delivered*rule["offspring"]
            need(n <= 10**9, "offspring cohort exceeds count bound")
            births += n
            head_counts[key] += n
            reserve = draw(n,rule["offspring_reserve_fraction"],"offspring-reserve",p["id"],s["reserved"])
            cohort_parents = ([*p["conceived_female_groups"],p["male_group"]]
                              if current else [g["id"],p["male_group"]])
            if rule["kind"] == "oviparous":
                create_group(g,("delivery",p["id"],s["reserved"]),"egg","unsexed",n,reserve,
                             p["offspring_lineage"],cohort_parents,p.get("parent_individual_ids"),
                             p.get("parent_genotypes"))
            else:
                for is_reserved, count in ((True,reserve),(False,n-reserve)):
                    females = draw(count,rule["female_fraction"],"birth-sex",p["id"],s["reserved"],is_reserved)
                    for sex,size in (("female",females),("male",count-females)):
                        create_group(g,("delivery",p["id"],s["reserved"],is_reserved),"juvenile",sex,size,
                                     size if is_reserved else 0,p["offspring_lineage"],cohort_parents,
                                     p.get("parent_individual_ids"),p.get("parent_genotypes"))
            biological_events.append(dict(op="lay" if rule["kind"]=="oviparous" else "birth",
                                           pregnancy=p["id"], mothers=delivered,count=n,reserved=reserve,
                                           rule_source=rule["source"]))
        pregnancies = {pid:p for pid,p in pregnancies.items() if p["females"]}
        # Only unpregnant, fully-fed opening-adult survivors may mate.
        females = [s for s in segments if s["pid"] is None and s["fed"] and groups[s["gid"]]["stage"]=="adult"
                   and groups[s["gid"]]["sex"]=="female" and groups[s["gid"]]["site"] not in holds
                   and "chronic_condition" not in groups[s["gid"]]]
        males = [dict(segment=s, capacity=s["fed"]*rules[groups[s["gid"]]["species"]]["male_capacity"])
                 for s in segments if s["pid"] is None and s["fed"] and groups[s["gid"]]["stage"]=="adult"
                 and groups[s["gid"]]["sex"]=="male" and groups[s["gid"]]["site"] not in holds
                 and "chronic_condition" not in groups[s["gid"]]]
        site_attempts = {}
        future_heads = {key:site_heads(key) for key in policies}
        for p in pregnancies.values():
            key = _location(groups[p["female_group"]])
            future_heads[key] += p["females"]*rules[key[2]]["offspring"]
        males_by_site = defaultdict(list)
        for m in males:
            males_by_site[_location(groups[m["segment"]["gid"]])].append(m)
        for fseg in females:
            female = groups[fseg["gid"]]
            rule = rules[female["species"]]
            key = _location(female)
            policy = policies[key]
            if not policy["breeding_enabled"]:
                continue
            season = rule["season"]
            if season and (period-season["origin"])%season["cycle"] not in season["offsets"]:
                biological_events.append(dict(op="mating_blocked",group=female["id"],reason="breeding season",
                                               season_source=season["source"]))
                continue
            available = fseg["fed"]
            if future_heads[key]+rule["offspring"]>policy["max_heads"]:
                biological_events.append(dict(op="mating_blocked",group=female["id"],reason="site capacity"))
            candidates = males_by_site[key]
            # The role can rank authorized offspring lineages. It cannot create
            # an otherwise forbidden pairing or infer genetic measurements.
            if policy["preference"] or policy["marker_preference"]:
                rank = {lineage:i for i,lineage in enumerate(policy["preference"])}
                def preferred(m):
                    male = groups[m["segment"]["gid"]]
                    matching = rule["pairs"].get((female["lineage"],male["lineage"]))
                    lineage_rank = rank.get(matching["lineage"],len(rank)) if matching else len(rank)+1
                    score = sum(male["genotype"][locus].count(allele)
                                for locus,allele in policy["marker_preference"].items())
                    return lineage_rank,-score
                candidates = sorted(candidates,key=preferred)
            for m in candidates:
                if not available:
                    break
                mseg = m["segment"]
                male = groups[mseg["gid"]]
                matching = rule["pairs"].get((female["lineage"],male["lineage"]))
                if not matching or _location(female) != _location(male) or not m["capacity"]:
                    continue
                if rule["pedigree_guard"]:
                    female_parents = set(female.get("parent_individual_ids",[]))
                    male_parents = set(male.get("parent_individual_ids",[]))
                    if ("individual_id" not in female or "individual_id" not in male or
                        len(female_parents)!=2 or len(male_parents)!=2):
                        reason = "insufficient individual pedigree"
                    elif (female_parents & male_parents or female["individual_id"] in male_parents or
                          male["individual_id"] in female_parents):
                        reason = "known parent-child or sibling pairing"
                    else:
                        reason = None
                    if reason:
                        biological_events.append(dict(op="mating_blocked",group=female["id"],male_group=male["id"],
                                                       reason=reason,rule_source=rule["source"]))
                        continue
                capacity_left = max(0,policy["max_heads"]-future_heads[key])//rule["offspring"]
                attempted = min(available,m["capacity"],capacity_left,
                                max(0,policy["max_mating_females"]-site_attempts.get(key,0)))
                if not attempted:
                    break
                site_attempts[key] = site_attempts.get(key,0)+attempted
                available -= attempted
                m["capacity"] -= attempted
                conceived = draw(attempted,rule["conception_rate"],"conception",female["id"],fseg["reserved"],
                                 male["id"],mseg["reserved"])
                biological_events.append(dict(op="mate",female_group=female["id"],male_group=male["id"],
                                               attempted=attempted,conceived=conceived,
                                               pedigree_source=matching["source"],rule_source=rule["source"]))
                if conceived:
                    pid = identity(scope,period,"gestation",female["id"],fseg["reserved"],male["id"],mseg["reserved"])
                    need(pid not in pregnancies, "duplicate generated pregnancy")
                    need(len(pregnancies)<10000, "generated pregnancy limit exceeded")
                    pregnancies[pid] = dict(id=pid,female_group=female["id"],male_group=male["id"],
                                           male_lineage=male["lineage"],offspring_lineage=matching["lineage"],
                                           females=conceived,reserved_females=conceived if fseg["reserved"] else 0,
                                           conceived_period=period,due_period=period+rule["gestation"],source=period_source)
                    if current:
                        pregnancies[pid]["conceived_female_groups"] = [female["id"]]
                    known_parents = [g["individual_id"] for g in (female,male) if "individual_id" in g]
                    if known_parents:
                        pregnancies[pid]["parent_individual_ids"] = known_parents
                    if rule["inheritance"]:
                        pregnancies[pid]["parent_genotypes"] = dict(mother=female["genotype"],father=male["genotype"])
                    future_heads[key] += conceived*rule["offspring"]
                    # Newly pregnant heads must not be harvested/cull candidates.
                    fseg["fed"] -= conceived
        # Site stocks and harvest policy apply across *all* groups in each
        # species/owner/site (not merely one cohort). Never take reserved heads.
        adult_counts = {key:dict(adults=0,reserved=0,female=0,male=0) for key in policies}
        for g in groups.values():
            if g["stage"]=="adult":
                c = adult_counts[_location(g)]
                c["adults"] += g["count"]
                c["reserved"] += g["reserved"]
                if g["sex"] in {"female","male"}:
                    c[g["sex"]] += g["count"]
        def census(key):
            return adult_counts[key]
        def protected(c, policy):
            return (c["adults"] >= policy["min_adults"] and c["reserved"] >= policy["min_reserved_adults"]
                    and c["female"] >= policy["min_adult_females"] and c["male"] >= policy["min_adult_males"])
        for key, policy in sorted(policies.items()):
            rule = rules[key[2]]
            # Renewable collection before terminal actions; each action is bounded
            # per site and cannot implicitly repeat for every cohort.
            for aid in sorted(policy["actions"], key=lambda aid:(rule["harvests"][aid]["kind"]=="terminal",aid)):
                action = rule["harvests"][aid]
                if key[1] in holds or not protected(census(key),policy):
                    biological_events.append(dict(op="harvest_blocked",site=key[1],owner=key[0],species=key[2],
                                                   action=aid,reason="site hold" if key[1] in holds else "reserve floor"))
                    continue
                cap = action["max_heads"]
                for s in list(segments) if current else segments:
                    g = groups[s["gid"]]
                    if (not cap or s["reserved"] or s["pid"] is not None or not s["fed"] or _location(g)!=key
                        or g["stage"]!="adult" or g["sex"] not in action["eligible_sexes"]
                        or "chronic_condition" in g):
                        continue
                    if action["cooldown"]:
                        last = g.get("last_collections",{}).get(aid)
                        if last is not None and period-last < action["cooldown"]:
                            biological_events.append(dict(op="collection_recovering",group=g["id"],action=aid,
                                                           available_period=last+action["cooldown"],
                                                           rule_source=action["source"]))
                            continue
                    n = min(cap,s["fed"],g["count"]-g["reserved"])
                    if action["kind"]=="terminal":
                        c = census(key)
                        n = min(n,max(0,c["adults"]-policy["min_adults"]))
                        if g["sex"] in {"female","male"}:
                            n = min(n,max(0,c[g["sex"]]-policy["min_adult_"+g["sex"]+"s"]))
                    if not n:
                        continue
                    cap -= n
                    record = identity(scope,period,"harvest",*key,aid,g["id"])
                    for output in action["outputs"]:
                        age = period-g["stage_since"]
                        bands = [threshold for threshold in output["age_yields"] if threshold <= age]
                        yield_source = None
                        if bands:
                            per_head,yield_source = output["age_yields"][max(bands)]
                            output = dict(output,per_head=per_head)
                        lot = _output_lot(identity(record,output["family"]),key,action,output,n,
                                          period_source,period,registry)
                        add_lot(lot)
                        # Existing material preview API calls renewable intake
                        # harvest_observed; projected evidence prevents replay.
                        mat = dict(id=identity(record,lot.family,"receipt"),source=period_source,
                                   op="recover" if action["kind"]=="terminal" else "harvest_observed",
                                   lot=json_safe(lot),biological_group=g["id"],biological_rule=action["source"])
                        if yield_source is not None:
                            mat["biological_yield_source"] = yield_source
                        if action["kind"]=="terminal":
                            mat["recovery_record"]=record
                        add_material_event(mat)
                    collected_group = g["id"]
                    if action["cooldown"]:
                        if current and n < g["count"]:
                            # Renewable collection rests exactly the fully fed,
                            # free, nonpregnant heads selected from this segment.
                            # Pregnant, reserved, unfed and uncollected heads
                            # remain on their previous recovery state.
                            need("individual_id" not in g and len(groups)<10000,
                                 "collection split exceeds cohort bound or splits an individual")
                            new_id = identity(scope, period, "collection-split", aid, g["id"])
                            need(new_id not in groups, "duplicate collection split")
                            split_group = deepcopy(g)
                            split_group.update(id=new_id, count=n, reserved=0)
                            g["count"] -= n
                            s["fed"] -= n
                            split_group.setdefault("last_collections", {})[aid] = period
                            groups[new_id] = split_group
                            segments.append(dict(gid=new_id,reserved=False,pid=None,count=n,
                                                  fed=n,underfed=0))
                            collected_group = new_id
                            biological_events.append(dict(op="collection_split",group=g["id"],
                                                           collected_group=new_id,count=n,action=aid,
                                                           record=record,rule_source=action["source"]))
                        else:
                            g.setdefault("last_collections",{})[aid] = period
                    if action["kind"]=="terminal":
                        g["count"] -= n
                        s["fed"] -= n
                        culled += n
                        head_counts[key] -= n
                        c = census(key)
                        c["adults"] -= n
                        if g["sex"] in {"female","male"}:
                            c[g["sex"]] -= n
                    biological_events.append(dict(op="terminal_harvest" if action["kind"]=="terminal" else "collection",
                                                   action=aid,group=g["id"],count=n,record=record,
                                                   rule_source=action["source"],policy_source=policy["source"]))
                    if current and collected_group != g["id"]:
                        biological_events[-1]["collection_group"] = collected_group
        groups = {gid:g for gid,g in groups.items() if g["count"]}
        if current:
            groups, pregnancies = _compact_cohorts(groups, pregnancies, rules, scope, period,
                                                   "closing", biological_events)
        active_individuals = set()
        for g in groups.values():
            need(0 <= g["reserved"] <= g["count"] <= 10**9, "cohort reserve or count conservation")
            if "individual_id" in g:
                iid = g["individual_id"]
                need(g["count"]==1 and iid not in active_individuals,"individual identity conservation")
                active_individuals.add(iid)
        for gid in {p["female_group"] for p in pregnancies.values()}:
            g = groups[gid]
            entries = [p for p in pregnancies.values() if p["female_group"]==gid]
            need(all(0 <= p["reserved_females"] <= p["females"] for p in entries)
                 and sum(p["reserved_females"] for p in entries)<=g["reserved"]
                 and sum(p["females"]-p["reserved_females"] for p in entries)<=g["count"]-g["reserved"],
                 "pregnancy conservation")
        closing_heads = sum(g["count"] for g in groups.values())
        need(opening_heads+births-losses-culled==closing_heads, "population conservation failed")
        # Independent group census validates the incremental site counters.
        actual_counts = {key:0 for key in policies}
        actual_adults = {key:dict(adults=0,reserved=0,female=0,male=0) for key in policies}
        for g in groups.values():
            key = _location(g)
            actual_counts[key] += g["count"]
            if g["stage"]=="adult":
                c = actual_adults[key]
                c["adults"] += g["count"]
                c["reserved"] += g["reserved"]
                if g["sex"] in {"female","male"}:
                    c[g["sex"]] += g["count"]
        need(actual_counts==head_counts and actual_adults==adult_counts,"site census conservation failed")
        for lid,lot in lots.items():
            need(opening_quantity.get(lid,ZERO)+deltas.get(lid,ZERO)==lot.quantity,"material lot conservation failed")
        reserve_status = []
        for key, policy in sorted(policies.items()):
            c = census(key)
            reserve_status.append(dict(owner=key[0],site=key[1],species=key[2],**c,
                                       satisfied=protected(c,policy),heads=site_heads(key),max_heads=policy["max_heads"],
                                       within_capacity=site_heads(key)<=policy["max_heads"]))
        aggregated_feed = {}
        for item in feed_report:
            for component in item.get("components",[item]):
                key=(item["owner"],item["site"],component["feed_family"],component["unit"])
                totals=aggregated_feed.setdefault(key,dict(required=ZERO,consumed=ZERO,shortage=ZERO))
                for name in totals:
                    totals[name]+=component[name]
        feed_totals = [dict(owner=k[0],site=k[1],family=k[2],unit=k[3],**v)
                       for k,v in sorted(aggregated_feed.items())]
        blocked_deliveries = [e for e in biological_events if e["op"]=="delivery_blocked"]
        requires_adjudication = bool(blocked_deliveries or expiry_exceptions or
                                     any(not x["within_capacity"] for x in reserve_status))
        body = json_safe(dict(period=period,parent_hash=parent_hash,source=period_source,input_source=row["source"],
                              opening_heads=opening_heads,births=births,
                              losses=losses,terminal_harvest_heads=culled,closing_heads=closing_heads,
                              groups=[groups[k] for k in sorted(groups)],pregnancies=[pregnancies[k] for k in sorted(pregnancies)],
                              lots=[lots[k] for k in sorted(lots)],lot_deltas=deltas,feed=feed_report,feed_totals=feed_totals,
                              biological_events=biological_events,materials_events=materials_events,rolls=rolls,
                              held_sites=sorted(holds),hold_releases=row.get("hold_releases",[]),reserve_status=reserve_status,
                              blocked_deliveries=blocked_deliveries,requires_adjudication=requires_adjudication))
        if feed_expiries:
            body["feed_expiries"] = json_safe(feed_expiries)
            body["expiry_exceptions"] = json_safe(expiry_exceptions)
        if row.get("disease_exposures"):
            body["disease_exposures"] = json_safe(row["disease_exposures"])
        if any(rule["chronic"] for rule in rules.values()):
            active = defaultdict(int)
            for g in groups.values():
                if "chronic_condition" in g:
                    active[(*_location(g),g["chronic_condition"]["disease"])] += 1
            body["chronic_status"] = [dict(owner=k[0],site=k[1],species=k[2],disease=k[3],active=n)
                                      for k,n in sorted(active.items())]
            body["chronic_disease_exposures"] = json_safe(row.get("chronic_disease_exposures",[]))
            body["treatment_plans"] = json_safe(row.get("treatment_plans",[]))
            body["treatment_report"] = json_safe(treatment_report)
            body["requires_adjudication"] = bool(body["requires_adjudication"] or active)
        if current:
            body["simulation_algorithm"] = ALGORITHM
        body["state_hash"] = canonical_hash(body)
        parent_hash = body["state_hash"]
        result_periods.append(body)
    result = json_safe(dict(schema=RESULT_SCHEMA if current else LEGACY_RESULT_SCHEMA,mode="preview",scope=scope,opening_basis=basis,request_hash=canonical_hash(r),
                            periods=result_periods,canonical=False,campaign_time_advanced=False,
                            ledger={"postable":False,"posting_count":0},notion={"write_attempted":False}))
    if current:
        result["simulation_algorithm"] = ALGORITHM
    result["result_hash"] = canonical_hash(result)
    return result


def _output_lot(lid, key, action, output, count, source, period, registry):
    quantity = num(str(output["per_head"]*count), "harvest quantity", positive=True)
    release = output["release"]
    raw = dict(id=lid, family=output["family"], site=key[1], owner=key[0], flow=output["flow"],
               unit=output["unit"], grade=output["grade"], release=release,
               renewable=action["kind"]=="renewable", living=False, quantity=str(quantity),
               reserved=str(quantity if release in {"C3","C4","Q"} else ZERO), source=source)
    lot = Lot.parse(raw, period, "preview")
    registry.validate(lot)
    return lot


def run_biology_simulation(request: dict) -> dict:
    """Run /2 current preview, or explicit /1 historical receipt reproduction."""
    with localcontext(Context(prec=64)):
        return _run(request)


def main():
    import argparse
    import json
    from pathlib import Path

    parser = argparse.ArgumentParser(description="Preview sourced biological populations and material flows")
    parser.add_argument("request", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--legacy-reproduce", action="store_true",
                        help="explicit audit reproduction of historical /1 previews, not a new forecast")
    args = parser.parse_args()
    request = json.loads(args.request.read_text(encoding="utf-8"))
    if isinstance(request,dict) and request.get("schema")==LEGACY_SCHEMA and not args.legacy_reproduce:
        parser.error("historical /1 preview requires --legacy-reproduce; use /2 for a new forecast")
    result = run_biology_simulation(request)
    content = json.dumps(result,indent=2,ensure_ascii=False,allow_nan=False)+"\n"
    if args.output:
        with args.output.open("x",encoding="utf-8") as handle:
            handle.write(content)
    else:
        print(content,end="")


if __name__=="__main__":
    main()
