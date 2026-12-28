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

SCHEMA = "tnp.economy.biology-simulation-request/1"
RESULT_SCHEMA = "tnp.economy.biology-simulation-result/1"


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
        diet = row["diet"]
        grades = _list(diet["eligible_grades"], "feed grades")
        need(grades and len(set(grades)) == len(grades)
             and set(grades) <= {"G1", "G2", "G3", "G4"}, "invalid qualified feed grades")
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
                cleaned.append(dict(family=family, unit=label(output["unit"]), flow=output["flow"],
                                    release=output["release"], grade=output["grade"],
                                    per_head=num(output["per_head"], "harvest output", positive=True)))
            harvests[key] = dict(id=key, kind=kind_of_harvest, eligible_sexes=set(sex),
                                 max_heads=integer(action["max_heads_per_site_period"], "harvest capacity"),
                                 outputs=cleaned, source=action["source"])
        rules[name] = dict(source=row["source"], kind=kind, gestation=gestation,
                           egg_periods=egg_periods, juvenile_periods=integer(row["juvenile_periods"], "maturation", 1),
                           adult_periods=adult_periods, offspring=integer(reproduction["offspring_per_mother"], "fecundity", 1),
                           conception_rate=_rate(reproduction["conception_rate"], "conception rate"),
                           female_fraction=_rate(reproduction["female_fraction"], "female fraction"),
                           offspring_reserve_fraction=_rate(reproduction["offspring_reserve_fraction"], "offspring reserve fraction"),
                           male_capacity=integer(reproduction["male_capacity"], "male capacity", 1),
                           allow_underfed_birth=boolean(reproduction["allow_underfed_birth"], "underfed birth permission"),
                           pairs=pairings, diet_family=label(diet["family"]), diet_unit=label(diet["unit"]),
                           diet_grades=set(grades), feed_rates={s:num(diet["per_head"][s], f"{s} ration") for s in STAGES},
                           mortality=mortalities, harvests=harvests)
    need(rules, "no qualified species rules")
    return rules


def _run(r):
    need(isinstance(r, dict) and r.get("schema") == SCHEMA, "wrong biological simulation schema")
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
            for permission in [*row["reproduction"]["pairings"],*row["harvest_actions"]]:
                _actual_source(permission["source"],opening,snapshot=False)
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
        policies[key] = dict(**minimum, actions=actions, source=p["source"],max_heads=max_heads,
                             max_mating_females=max_mating,breeding_enabled=breeding_enabled)
        # Even empty sites must have actual qualified families, not inferred taxonomy.
        feed_rule = registry.rows.get(rule["diet_family"])
        need(feed_rule is not None and feed_rule["status"] == "qualified"
             and key[0] in feed_rule["owners"] and key[1] in feed_rule["sites"]
             and rule["diet_unit"] in feed_rule["units"]
             and bool(set(feed_rule["grades"]) & rule["diet_grades"])
             and bool(set(feed_rule["releases"]) & {"C0", "C1"}), "feed family unavailable or not eligible")
        for action_id in actions:
            action = rule["harvests"][action_id]
            for output in action["outputs"]:
                _output_lot("validation", key, action, output, 1, p["source"], opening, registry)
    known_sites = {key[1] for key in policies}
    opening_holds = _list(r["opening_held_sites"],"opening held sites")
    previous_holds = set(map(label,opening_holds))
    need(len(previous_holds)==len(opening_holds) and previous_holds<=known_sites,"invalid opening holds")
    groups = {}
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
    lots = {}
    seen = set()
    for raw in _list(r["opening_lots"], "opening lots"):
        lot = Lot.parse(raw, opening, "preview")
        need(lot.id not in lots, "duplicate opening lot")
        registry.validate(lot)
        lots[lot.id] = lot
    need(len(groups)<=10000 and len(pregnancies)<=10000 and len(lots)<=20000,"opening biological workload exceeds bounds")
    periods = _list(r["periods"], "periods")
    need(1 <= len(periods) <= 120, "invalid simulation horizon")
    result_periods = []
    parent_hash = canonical_hash(dict(scope=scope, opening=opening, groups=groups,
                                     pregnancies=pregnancies, lots=lots, source=r["source"],
                                     species_rules=r["species_rules"],stock_policies=r["stock_policies"],
                                     registry=r["registry"],held_sites=sorted(previous_holds),seed_hash=canonical_hash(seed)))
    for offset, row in enumerate(periods, 1):
        period = integer(row["period"], "period", opening+offset, opening+offset)
        period_evidence = evidence(row["source"], period, "preview")
        # Generated results can never masquerade as historical actuals, even
        # when the caller supplied an authoritative operating snapshot.
        period_source = dict(period_evidence, period=period, authority="projection", layer="forward_scenario")
        held_rows = _list(row["held_sites"], "held sites")
        holds = set(map(label, held_rows))
        need(len(held_rows)==len(holds) and holds<=known_sites,"invalid period holds")
        released = set()
        for release in _list(row.get("hold_releases",[]),"hold releases"):
            site = label(release["site"])
            need(site not in released and site in previous_holds-holds,"invalid or duplicate hold release")
            evidence(release["source"],period,"preview")
            label(release["authorization"]); label(release["independent_assay"])
            released.add(site)
        need(released==previous_holds-holds,"site hold must not disappear without authorization and independent assay")
        previous_holds = holds
        opening_heads = sum(g["count"] for g in groups.values())
        opening_quantity = {lid: lot.quantity for lid, lot in lots.items()}
        births = losses = culled = 0
        materials_events, biological_events, rolls, feed_report = [], [], [], []
        deltas = {}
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
        for arrival in _list(row.get("arrivals", []), "authorized arrivals"):
            need(arrival["op"] == "receipt", "biological feed arrival must be an explicit receipt")
            evidence(arrival["source"], period, "preview")
            lot = Lot.parse(arrival["lot"], period, "preview")
            need(lot.flow == "IN" and not lot.living and lot.quantity > ZERO, "invalid feed arrival")
            need(any(lot.owner == k[0] and lot.site == k[1] and lot.family == rules[k[2]]["diet_family"]
                     and lot.unit == rules[k[2]]["diet_unit"] and lot.grade in rules[k[2]]["diet_grades"]
                     and lot.release in {"C0", "C1"} for k in policies), "unqualified feed arrival")
            if money(arrival["cost"], "arrival cost") > ZERO:
                need(arrival["payer"] == lot.owner, "feed payer and owner must match")
            add_lot(lot)
            add_material_event(deepcopy(arrival))
        def draw(count, rate, *coord):
            # Explicit stochastic rounding of a sourced rate, not a claimed
            # independent-binomial model. Uniform hash coordinate is horizon-stable.
            expected = Decimal(count)*rate
            lower = int(expected.to_integral_value(rounding=ROUND_FLOOR))
            remainder = expected-lower
            coords = ["biology-v1",scope,period,*coord]
            digest = canonical_hash([seed,*coords])
            # Compare integers exactly (no division/float rounding of entropy).
            numerator, denominator = remainder.as_integer_ratio()
            rounded = lower+int(int(digest,16)*denominator < numerator*(1<<256))
            rolls.append(dict(coordinate=coords, population=count, rate=rate,
                              expected=expected, draw=digest, count=rounded))
            return rounded
        def create_group(template, token, stage, sex, n, reserved, lineage=None, parents=None):
            if not n:
                return
            gid = _identity(scope, period, "cohort", *token, sex)
            need(gid not in groups, "duplicate generated cohort")
            need(len(groups)<10000, "generated cohort limit exceeded")
            groups[gid] = dict(**{f:template[f] for f in ("owner","site","species")}, id=gid,
                               stage=stage, sex=sex, lineage=lineage or template["lineage"],
                               count=n, reserved=reserved, stage_since=period,
                               parent_groups=list(parents if parents is not None else [template["id"]]),
                               source=period_source)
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
        for lid,lot in sorted(lots.items(),key=lambda it:(it[1].source["period"],it[0])):
            if not lot.living and lot.release in {"C0","C1"} and lot.available:
                feed_index[(lot.owner,lot.site,lot.family,lot.unit,lot.grade)].append(lid)
        for s in segments:
            g = groups[s["gid"]]
            rule = rules[g["species"]]
            rate = rule["feed_rates"][g["stage"]]
            required = rate*s["count"]
            remaining = required
            key = g["owner"],g["site"],rule["diet_family"],rule["diet_unit"]
            queues = [feed_index[(*key,grade)] for grade in sorted(rule["diet_grades"])]
            while remaining:
                candidates = [q[0] for q in queues if q]
                if not candidates:
                    break
                lid = min(candidates,key=lambda lid:(lots[lid].source["period"],lid))
                lot = lots[lid]
                qty = min(remaining, lot.available)
                lots[lid] = replace(lot, quantity=lot.quantity-qty)
                if not lots[lid].available:
                    feed_index[(*key,lot.grade)].popleft()
                add_delta(lid, -qty)
                add_material_event(dict(id=_identity(scope,period,"feed",g["id"],s["pid"],s["reserved"],lid),
                                         op="consume", lot_id=lid, unit=lot.unit, quantity=qty,
                                         source=period_source, biological_group=g["id"], biological_rule=rule["source"]))
                remaining -= qty
            consumed = required-remaining
            fed = s["count"] if rate == ZERO else int(consumed//rate)
            # A sourced maximum adult-period age, if supplied, supersedes rate mortality.
            dies_of_age = (g["stage"] == "adult" and rule["adult_periods"] is not None
                           and period-g["stage_since"] >= rule["adult_periods"])
            mortality = rule["mortality"][g["stage"]]
            fed_loss = draw(fed, ONE if dies_of_age else mortality["fed"],
                            "mortality", g["id"], s["pid"], s["reserved"], "fed")
            unfed_loss = draw(s["count"]-fed, ONE if dies_of_age else mortality["underfed"],
                              "mortality", g["id"], s["pid"], s["reserved"], "underfed")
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
            feed_report.append(dict(group=g["id"], pregnancy=s["pid"], reserved=s["reserved"],
                                    owner=g["owner"],site=g["site"],species=g["species"],
                                    required=required, consumed=consumed, shortage=remaining,
                                    feed_family=rule["diet_family"], unit=rule["diet_unit"], fully_fed=fed,
                                    fed_losses=fed_loss, underfed_losses=unfed_loss))
            if lost:
                biological_events.append(dict(op="mortality", group=g["id"], pregnancy=s["pid"],
                                               count=lost, reserved=lost if s["reserved"] else 0,
                                               rule_source=rule["source"], age_limit=dies_of_age))
        # Stage transitions only for fully-fed surviving cohorts outside holds.
        for s in segments:
            g = groups[s["gid"]]
            rule = rules[g["species"]]
            n = s["fed"]
            if not n or g["site"] in holds or g["stage"] == "adult":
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
            if rule["kind"] == "oviparous":
                create_group(g,("delivery",p["id"],s["reserved"]),"egg","unsexed",n,reserve,
                             p["offspring_lineage"],[g["id"],p["male_group"]])
            else:
                for is_reserved, count in ((True,reserve),(False,n-reserve)):
                    females = draw(count,rule["female_fraction"],"birth-sex",p["id"],s["reserved"],is_reserved)
                    for sex,size in (("female",females),("male",count-females)):
                        create_group(g,("delivery",p["id"],s["reserved"],is_reserved),"juvenile",sex,size,
                                     size if is_reserved else 0,p["offspring_lineage"],[g["id"],p["male_group"]])
            biological_events.append(dict(op="lay" if rule["kind"]=="oviparous" else "birth",
                                           pregnancy=p["id"], mothers=delivered,count=n,reserved=reserve,
                                           rule_source=rule["source"]))
        pregnancies = {pid:p for pid,p in pregnancies.items() if p["females"]}
        # Only unpregnant, fully-fed opening-adult survivors may mate.
        females = [s for s in segments if s["pid"] is None and s["fed"] and groups[s["gid"]]["stage"]=="adult"
                   and groups[s["gid"]]["sex"]=="female" and groups[s["gid"]]["site"] not in holds]
        males = [dict(segment=s, capacity=s["fed"]*rules[groups[s["gid"]]["species"]]["male_capacity"])
                 for s in segments if s["pid"] is None and s["fed"] and groups[s["gid"]]["stage"]=="adult"
                 and groups[s["gid"]]["sex"]=="male" and groups[s["gid"]]["site"] not in holds]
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
            available = fseg["fed"]
            if future_heads[key]+rule["offspring"]>policy["max_heads"]:
                biological_events.append(dict(op="mating_blocked",group=female["id"],reason="site capacity"))
            for m in males_by_site[key]:
                if not available:
                    break
                mseg = m["segment"]
                male = groups[mseg["gid"]]
                matching = rule["pairs"].get((female["lineage"],male["lineage"]))
                if not matching or _location(female) != _location(male) or not m["capacity"]:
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
                    pid = _identity(scope,period,"gestation",female["id"],fseg["reserved"],male["id"],mseg["reserved"])
                    need(pid not in pregnancies, "duplicate generated pregnancy")
                    need(len(pregnancies)<10000, "generated pregnancy limit exceeded")
                    pregnancies[pid] = dict(id=pid,female_group=female["id"],male_group=male["id"],
                                           male_lineage=male["lineage"],offspring_lineage=matching["lineage"],
                                           females=conceived,reserved_females=conceived if fseg["reserved"] else 0,
                                           conceived_period=period,due_period=period+rule["gestation"],source=period_source)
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
                for s in segments:
                    g = groups[s["gid"]]
                    if (not cap or s["reserved"] or s["pid"] is not None or not s["fed"] or _location(g)!=key
                        or g["stage"]!="adult" or g["sex"] not in action["eligible_sexes"]):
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
                    record = _identity(scope,period,"harvest",*key,aid,g["id"])
                    for output in action["outputs"]:
                        lot = _output_lot(_identity(record,output["family"]),key,action,output,n,
                                          period_source,period,registry)
                        add_lot(lot)
                        # Existing material preview API calls renewable intake
                        # harvest_observed; projected evidence prevents replay.
                        mat = dict(id=_identity(record,lot.family,"receipt"),source=period_source,
                                   op="recover" if action["kind"]=="terminal" else "harvest_observed",
                                   lot=json_safe(lot),biological_group=g["id"],biological_rule=action["source"])
                        if action["kind"]=="terminal":
                            mat["recovery_record"]=record
                        add_material_event(mat)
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
        groups = {gid:g for gid,g in groups.items() if g["count"]}
        for g in groups.values():
            need(0 <= g["reserved"] <= g["count"] <= 10**9, "cohort reserve or count conservation")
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
            key=(item["owner"],item["site"],item["feed_family"],item["unit"])
            totals=aggregated_feed.setdefault(key,dict(required=ZERO,consumed=ZERO,shortage=ZERO))
            for name in totals:
                totals[name]+=item[name]
        feed_totals = [dict(owner=k[0],site=k[1],family=k[2],unit=k[3],**v)
                       for k,v in sorted(aggregated_feed.items())]
        blocked_deliveries = [e for e in biological_events if e["op"]=="delivery_blocked"]
        requires_adjudication = bool(blocked_deliveries or any(not x["within_capacity"] for x in reserve_status))
        body = json_safe(dict(period=period,parent_hash=parent_hash,source=period_source,input_source=row["source"],
                              opening_heads=opening_heads,births=births,
                              losses=losses,terminal_harvest_heads=culled,closing_heads=closing_heads,
                              groups=[groups[k] for k in sorted(groups)],pregnancies=[pregnancies[k] for k in sorted(pregnancies)],
                              lots=[lots[k] for k in sorted(lots)],lot_deltas=deltas,feed=feed_report,feed_totals=feed_totals,
                              biological_events=biological_events,materials_events=materials_events,rolls=rolls,
                              held_sites=sorted(holds),hold_releases=row.get("hold_releases",[]),reserve_status=reserve_status,
                              blocked_deliveries=blocked_deliveries,requires_adjudication=requires_adjudication))
        body["state_hash"] = canonical_hash(body)
        parent_hash = body["state_hash"]
        result_periods.append(body)
    result = json_safe(dict(schema=RESULT_SCHEMA,mode="preview",scope=scope,opening_basis=basis,request_hash=canonical_hash(r),
                            periods=result_periods,canonical=False,campaign_time_advanced=False,
                            ledger={"postable":False,"posting_count":0},notion={"write_attempted":False}))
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
    """Return a deterministic, non-postable prospective simulation and receipts."""
    with localcontext(Context(prec=64)):
        return _run(request)


def main():
    import argparse
    import json
    from pathlib import Path

    parser = argparse.ArgumentParser(description="Preview sourced biological populations and material flows")
    parser.add_argument("request", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    result = run_biology_simulation(json.loads(args.request.read_text(encoding="utf-8")))
    content = json.dumps(result,indent=2,ensure_ascii=False,allow_nan=False)+"\n"
    if args.output:
        with args.output.open("x",encoding="utf-8") as handle:
            handle.write(content)
    else:
        print(content,end="")


if __name__=="__main__":
    main()
