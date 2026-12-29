# Autonomous biological simulation — bounded preview operator

**Status:** prospective software capability, not a new campaign census or a
simulation of an actual named biological program. All committed example data
are explicitly synthetic. The private campaign source gaps remain unresolved.
The historical explicit-event entry point `biology.run_biology` is unchanged.

## Run it

```sh
PYTHONPATH=src python -m baen_economy.biology_simulation \
    fixtures/biology/autonomous-v2-synthetic.json --output biology-preview.json
PYTHONPATH=src:tests python -m unittest test_biology_simulation -v
```

The CLI refuses to overwrite an existing output file. The library entry point
is `baen_economy.biology_simulation.run_biology_simulation(request)`. This is a
pure, in-memory calculation. It returns a canonical-content hash, period hash
chain, complete dice/rate rounding receipts, and no write authorization.

## Request contract

Current forecast schema: `tnp.economy.biology-simulation-request/2`; mode
must be `preview`. The algorithm and generated identities use the explicit
`biology-v2` domain, with versioned result and period hash receipts. Literal
`/1` requests are retained only to reproduce prior preview receipts for
historical audit; they contain the pre-fix fragmentation and whole-cohort
partial-collection semantics. The current GM workflow requires `/2` before
new attempts. Do not upgrade an old forecast to an actual opening just by
changing its schema; recover the actual census and per-head recovery states
from their authority sources. Individual collection records that cannot be
reconciled must remain unresolved rather than be guessed.
Every amount is exact decimal text, not JSON floating-point. Every headcount is
an integer; null is not zero. The synthetic fixture is a complete runnable
request, not a species template to adopt without evidence.

| Field | Content |
|---|---|
| `scope`, `seed`, `opening_period`, `source` | Explicit preview scope, replayable seed, integer opening-period coordinate and evidence reference. |
| `opening_basis` | `scenario` for a hypothetical opening, or `actual` for a preview starting from a current, source-backed census and stock snapshot. Neither authorizes execution. |
| `species_rules` | Per-species, dated source, reproduction mode, gestation/egg/maturation durations, optional explicit natural adult-period limit (null means none supplied), stage diet/rates, fed/unfed mortality, fecundity, conception rate, male mating capacity, sex and offspring reserve fractions, underfed delivery rule, authorized lineage crosses, detached harvest actions. |
| `stock_policies` | Per owner/site/species dated source, minimum adults, adult female/male counts and reserved adults, maximum total heads, maximum mating attempts, breeding permission, selected harvest action IDs. |
| `groups` | Unique cohort IDs, owner/site/species/lineage, sex, life stage, count, reserve, stage-entry period and evidence. |
| `pregnancies` | Explicit opening gestations with unique identity, female cohort, father cohort/lineage, authorized offspring lineage, number of pregnant and reserved females, conception and due period, evidence. An empty list explicitly means no opening gestations in this request. |
| `opening_lots`, `registry` | Existing material lot and strict qualified-family registry shapes; all lots are validated. |
| `opening_held_sites` | Explicit opening site holds, including an empty list if none. |
| `periods` | Consecutive periods (1–120) with evidence, held-site list, and explicit feed or qualified treatment-stock receipt arrivals/hold releases where applicable. |

The actual-opening basis requires ratified/observed authority, current-opening
evidence for opening populations, gestations and lots, and non-scenario
authority-backed evidence for rule, permission, policy and qualified registry
rows. It cannot independently authenticate those references; that is the
authorized source adapter's responsibility. Scenario basis permits synthetic or
projected inputs, never future/unconfirmed claims. The engine does not fill
missing rules with assumed rates. An unavailable registry entry is not supply.

A site hold persists until the next period explicitly provides a matching
`hold_releases` row with site, authorization, independent assay and source.
Prospective holds do not authorize any actual release of a campaign facility.

## One period's dependency order

1. Validate dates, authority, registry, unique receipts, explicit arrivals,
   cohorts, pedigree permits, capacity and stock floors. An arrival must be a
   qualified nonliving feed or treatment-stock receipt with declared cost; the materials engine
   separately validates and pays that cost from operating cash.
2. Allocate finite feed to opening cohorts. Reserved segments take priority,
   then pregnant segments, then stable cohort/pregnancy identity. Use FIFO by
   source period and lot ID across eligible grades. Exact owner, site, family
   and unit must match. Never consume living, quarantined, controlled or
   reserved feed. Fully fed heads and partial ration are separately recorded.
   Egg/juvenile/adult rations are explicit; newborns enter next period's feed
   census. This care-priority ordering is a documented management policy in
   software, not an inferred campaign biological fact.
3. Apply explicitly sourced fed/unfed per-stage mortality to reserved and
   unreserved segments, pregnant and nonpregnant separately. A supplied adult
   age limit supersedes the stage rate. Deaths can reduce an actual reserve or
   gestation; reservations do not make a head biologically immune. Optional
   explicitly supplied chronic conditions progress after ordinary and acute
   mortality, with any qualified treatment drawn from finite shared stock.
4. Hatch or mature surviving fully fed groups only at the sourced stage age
   and outside holds; retain reserve and lineage through splits. Oviparous
   offspring are unsexed until hatch; viviparous offspring are born juveniles.
   Newly transitioned adults are eligible next period, not twice this period.
5. Resolve due gestations, conserving individual mother allocations and
   offspring counts. Sites on hold, underfed births not expressly permitted,
   or births exceeding sourced capacity remain pending and are surfaced as
   `delivery_blocked`, never silently erased. A blocked due gestation is
   **an unresolved planning exception for GM adjudication**, not a biological
   assertion that it can physically remain pregnant indefinitely.
6. Autonomously allocate compatible fully fed adult mating pairs according to
   explicit lineage permissions and male capacities, one attempt per female
   per period and the site's mating ceiling. Account for all outstanding
   gestations against site head capacity before initiating new conception.
   A failed conception still consumes the attempted mating capacity.
7. Detached renewable output only from fully fed unreserved, nonpregnant
   opening-adult survivors. Terminal harvesting can occur only under an
   explicitly authorized action, and deducts the same unreserved heads from
   the living census exactly once, with multiple byproducts tied to one
   recovery identity. Apply sex-specific, total and reserve floors across
   the whole owner/site/species census, not independently per cohort.
   Renewable and terminal quotas are per site/action/period, not per group.
   No collection while held or while any required floor is below target.
8. Compact unnamed, same-state cohort-mode groups after a period (and
   normalize comparable opening groups before the first period). Match
   source, owner, site, species, lineage, stage, sex, stage-entry age,
   active recovery clocks and all other biological state; never merge named
   individuals, individually tracked species, chronic conditions, genotypes
   or individual pedigree. Reserved and free headcounts are aggregated but
   remain distinct care/harvest categories; pregnancy identities follow the
   merged living mother, with conception-time mother/sire references retained.
   Exact component counts, reserves, parents and provenance are recorded in
   `cohort_merge` / `pregnancy_merge` receipts. Pregnancy compaction also
   preserves source, sire, due and conception dates, and reservation category.
9. Independently reconcile population, site/sex/reserved adult totals,
   pregnancy counts and every material lot. If checks fail, no result is
   returned. Reconcile each period's event stream with the materials preview
   before GM use.

The stochastic rule is reproducible stochastic rounding of an explicitly
sourced rate times an integer population: floor(expected count) plus one if a
stable 256-bit uniform hash falls below the fractional remainder. This is
bounded and exact, not a claim to be independent per-animal binomial sampling.
The hash coordinate includes scope, period, cohort, event type and relevant
segment, so extending the horizon does not reroll completed prior periods.
Cohort identifiers and stochastic coordinates are versioned; genuinely
different identified inputs may yield different deterministic samples.
The `/2` model does not claim to reproduce old random outputs.
Every calculation records coordinate, population, supplied rate, expected
count, hash draw and rounded count. The existing business/research 3d6
mechanics remain separate; biological rates must not be construed as a
research success roll or campaign-approved species specification.

## Material/GM integration

The current output uses schema `tnp.economy.biology-simulation-result/2`. Each period and the result declare `simulation_algorithm: biology-v2`. Each period
includes `groups`, `pregnancies`, opening/closing population and all birth,
mortality and terminal harvest headcounts, `feed` segment summaries and
`feed_totals` by owner/site/family/unit (required, consumed, shortage),
`reserve_status`, `biological_events`, `rolls`, a complete closing
`lots` list, `lot_deltas`, and `materials_events`. The
`requires_adjudication` flag surfaces blocked due deliveries or a capacity
breach; resolve those before treating a path as satisfactory. A reserve
shortfall is independently visible in `reserve_status` and blocks harvesting.

Use identical opening material lots, scope, period, and qualified registry
in `run_materials`. Its preview can consume the returned material events:

- An explicit input arrival is passed through unchanged as a `receipt` and
  must be funded by the materials engine.
- A biological feed or treatment-stock allocation is one unique `consume` for the exact lot and
  amount. Do not debit it again independently.
- Renewable collections are `harvest_observed` in the **legacy material API
  preview**; the generated source is explicitly projection/forward scenario.
- Terminal outputs are `recover` receipts with a common recovery record for
  all legitimate material families from the same taken group.

The generated output and feed events always use projection/forward-scenario
source classification even when an actual opening source was provided. They
cannot be promoted to observed receipts or used in historical replay. Do not
route a preview directly to a live ledger; GM authorization and source-bound
observations/approved execution remain a separate workflow.

When combining with procurement or manufacturing, process arrival/debit IDs
only once, hold lot quantities/reserves to the same opening snapshot, and
cross-check all overlapping lot balances. This prevents a manufacturing
planner and biology operator simultaneously consuming the same feed lot.
Other operations that consume or produce different amounts require an
explicitly reconciled shared material stream, not a second independent feed
debit. Sourced `feed_totals` can inform prospective procurement demand, but
a reported shortage is not a receipt or a purchase authority.

## Tested behavior

The focused automated tests cover oviparous and viviparous lifecycles, sex and
lineage constraints, mating capacity, persistent gestation, mortality even
when reserved, reserve floors, terminal recovery of multiple byproducts,
site capacity, blocked births, feed shortage and FIFO, protection of
controlled/reserved stock, no harvest of pregnant mothers, source authority,
hold release checks, replay/hash stability, exact materials ledger
reconciliation and arrival funding.

A five-period synthetic CLI fixture starts with four adults and 100 kg feed
(5 kg reserved), closing at 4/8/10/14/16 heads and 92/84/76/64/50 kg feed.
This verifies the life-cycle/debit implementation; no figure describes the
campaign.

## Extended husbandry, optional rules

All optional biological rule refinements remain source-bound. The original
`/1` synthetic examples retain exactly the same serialized results and
hashes for explicit historical reproduction, while `/2` examples use the
current corrected mechanics and new RNG and receipt domains.

Run the extended example and black-box acceptance suite:

```sh
PYTHONPATH=src python -m baen_economy.biology_simulation \
    fixtures/biology/autonomous-refined-synthetic.json --legacy-reproduce --output refined-preview.json
PYTHONPATH=src:tests python -m unittest test_biology_simulation test_biology_refinements -v
```

The six-period synthetic example closes at 4, 4, 6, 6, 8, and 8 heads. It
demonstrates one quarantine-blocked delivery, an independently authorized
release, individual offspring, a recurring breeding window, recovery time,
age-dependent collection, two separate finite dietary resources and an
explicit expired-feed discard. It is not a new campaign state or an
interpretation of any particular farm.

### Nutrition

A species may provide either the original singular `diet` object, or
`diets`, a nonempty list of up to 32 uniquely identified required components:

```json
{
  "diets": [
    {"family": "food", "unit": "kg", "eligible_grades": ["G2"],
     "per_head": {"egg": "0", "juvenile": "1", "adult": "2"},
     "source": "<typed dated evidence>"},
    {"family": "water", "unit": "litre", "eligible_grades": ["G2"],
     "per_head": {"egg": "0", "juvenile": ".5", "adult": "1"},
     "source": "<typed dated evidence>"}
  ]
}
```

The source placeholder in this illustrative fragment is not a valid
source object; consult the complete executable fixture.

All components are required, never substitutable. Each is consumed in the
same existing reserve/pregnancy/stable-cohort care order. For a cohort
segment, its fully-fed count is the minimum fully-fed prefix across
components; partial rations are still consumed, so supplying sufficient
food cannot hide missing water. This is a deterministic ration-priority
policy rather than nutritional optimization or a model of individual
digestion. Multi-component `feed` entries contain `components`, each with
its own unit, required, consumed, shortage and component-fully-fed count,
and a single segment-level fully-fed and loss count. Legacy entries retain
their original flat shape. `feed_totals` still aggregates by exact
owner/site/family/unit and is not changed to mix incompatible units.
Material consumption and arrival receipts remain separately reconciled by
the existing materials engine.

Supply qualified disposable feed expiration records as
`opening_feed_expiries: [{lot_id, expiry_period, source}]` for explicit
opening lots, and `periods[n].feed_expiries` for new arrivals in that same
period. The date is the **first unusable period**, not the lot's source date
or an inferred manufacture date. Expired unreserved supply is discarded
before feeding, using a unique projected material `discard` event.
Existing reservations cannot be removed by this preview; their expiry is
a visible `expired_reserved_feed` adjudication exception. Each affected
close carries the dated expiry metadata and `expiry_exceptions`.
Undated lots are not implicitly assigned a shelf life. The caller must
provide dates from actual inventory/operating records to assess spoilage.

### Named individuals and breeding

Opening cohorts can optionally specify `individual_id` (unique with
`count: 1`) and `parent_individual_ids` (zero to two known distinct parent
IDs). These identities survive hatching and maturation, even as the
stage-specific cohort ID changes. Species reproduction rule
`offspring_tracking: "individual"` generates individual newborn or egg
records with stable identities and known parent IDs from the mating
record. Existing grouped offspring behavior is the default. Large
individual simulations are bounded by the existing 10,000 active-group
limit; use cohort tracking when aggregate headcount is all that matters.

`reproduction.require_known_unrelated_individuals: true` requires both
selected breeders to have individual IDs and two known parents. It blocks
known parent-child and sibling pairings (including half-siblings), and
blocks candidates with incomplete pedigree rather than inferring unrelated
status. This is only an immediate-family guard, not a genetic relatedness
coefficient or a complete genealogy search.

The species may provide source-defined
`lineage_traits: [{lineage, traits: {trait_id: marker}, source}]` where
markers are explicit labels (e.g. a declared phenotype class). The profile
is carried into each matching cohort or individual; offspring lineage
still derives only from the authorized cross. A site stock policy may
supply an ordered `preferred_offspring_lineages` list, restricted to
lineages produced by permitted pairings. Available compatible males
producing these lineages are considered before other compatible males
within the same site. Preferences do not supersede a quarantine, reserve,
capacity or pedigree condition and do not invent a new mating permission.

The optional source-backed
`reproduction.season: {cycle_periods, origin_period, mating_offsets, source}`
restricts conception to integer offsets modulo the stated cycle.
`origin_period` must be at or before the opening. Existing gestations
complete on their normal schedule when site and care conditions permit;
the seasonal rule does not erase or suspend them.

### Acute illness, quarantine and recovery

The optional per-species `acute_diseases` list defines each named disease
with `id`, `course: "acute_in_period"`, `source`,
`quarantine_required`, and explicit `infection_rates` and
`case_fatality_rates` for each life stage. A period can expose a qualified
site/species via `disease_exposures: [{owner, site, species, disease, source}]`.
An exposure must be explicit; the engine does not invent outbreaks or
assume exposure based on population size. If required, the same period
must specify an active site hold. The hold still requires independent
assay and authorization to release in a later period.

After ordinary feeding and mortality, the engine applies the supplied
infection and conditional fatality rates to surviving fed and underfed
segments using separately recorded deterministic rate-rounding draws.
The modeled acute course resolves within the period: surviving infected
heads are recorded as recovered. Disease deaths reduce live, reserved and
pregnant headcounts exactly once and are visible in `acute_disease` events.
Additional concurrent acute exposures are resolved in stable site/disease
order against remaining survivors. The acute course itself does not infer
chronic carriers, spread, incubation, immunity, treatment or disease cost.

Renewable actions may supply `cooldown_periods` (integer interval from a
collection to the next eligible one). Opening adult groups then require
an explicit `last_collections` map of action IDs to last collection
periods, with an empty map meaning there is no known previous collection
requiring recovery. Newly matured adults begin with no collection history.
In `/2`, partial renewable collection splits exactly the eligible fully fed,
unreserved, nonpregnant heads into a recovery cohort. Other heads retain
their previous clocks. Later actions in the same period still have their
own independent clocks; no head is counted twice for the same action.
Expired clocks are removed from the compaction key only when the next
collection period is eligible; `collection_recovery_completed` receipts
retain the old values. A `collection_split` receipt ties the source group,
new recovery cohort, actual count, action and material recovery record.
The original `/1` conservative whole-cohort cooldown is only available
for explicitly versioned historical reproduction. Separate actions have
separate clocks. No cooldown is permitted for terminal recovery. A harvest
output may also provide `adult_age_yields`, dated/sourced bands
`{min_adult_periods, per_head, source}`; the highest applicable threshold
replaces its base per-head yield. This defines the quantity of a sourced
output, not a guessed growth curve or saleable grade.

All new static rules and opening records use the same actual-opening
evidence restrictions as the original model. Period-dependent exposures,
receipts and expiry records are prospective and generate only projected
events. No source inputs authorize a canonical posting.

## Persistent fictional conditions and abstract heritable markers

The implementation also accepts explicitly supplied, optional chronic
conditions. No species or disease rule is inferred, and no real pathogen,
clinical treatment, biomedical or genetic procedure is represented. These
are bounded game-level state transitions backed by the caller's rules.

### Persistent health

Per-species `chronic_diseases` consists of up to 32 separately sourced rules:

- `id`, `course: "persistent_individual"`, `source`,
  `quarantine_required`.
- `infection_rates`, `untreated_fatality_rates`, and
  `untreated_recovery_rates`, each explicitly mapped to egg, juvenile and
  adult stages. Probabilities are exact decimal values between zero and one.
- Optional `contact_exposure: {source, infection_rates}` defines an
  abstract, within-site exposure chance for a healthy individual if at
  least one opening active case of that condition is present within the
  same owner/site/species. No population-size multiplier, cross-site or
  environmental spread, or contact behavior is inferred. Cases acquired
  this period do not expose others until the next period. Explicit exposure
  takes precedence over local contact for the same condition, without
  stacking the two chances.
- Optional `treatment: {source, family, unit, eligible_grades, per_head,
  treated_fatality_rates, treated_recovery_rates}` supplies a qualified
  fictional care item and abstract alternate transition rates. The stock
  quantity per head is strictly positive, with exact units and grade.

Persistent-condition rules require individual tracking, including
`reproduction.offspring_tracking: "individual"`. Each opening head needs a
unique individual identity and explicit `chronic_condition`: null means
the sourced opening health record has no modeled active condition;
`{disease, onset_period, source}` records an existing active condition.
Omission is rejected rather than construed as healthy. Actual openings
require current authoritative condition evidence and non-scenario
authority for the static condition, local-contact and treatment rules.
Closing preview groups retain the active condition until resolution;
groups without an active condition omit the field, which is not authority
to create a new actual health record.

A period's optional `chronic_disease_exposures` list uses the same explicit
owner/site/species/disease/source shape as the acute exposure list. A newly
affected head remains active at least until the following period. On each
following period, after natural and acute losses, the existing condition
uses the supplied fatality rate, then the corresponding conditional
recovery rate among survivors. Only a full qualified treatment changes
which rates apply. No treatment means untreated rates, not an assumed
recovery. Persistent conditions block hatching, maturity, mating, delivery
and harvest until resolution. A blocked due delivery remains an
adjudication exception; the engine makes no claim that indefinitely
delayed gestation is biologically possible. A quarantined site remains
held for the entire period in which an active opening case exists, even
if the last case resolves. Independent assay and explicit authorization
remain required in a later period before release.

A period may authorize a bounded `treatment_plans` list of
`{owner, site, species, disease, max_heads, source}`. No plan or exhausted
capacity means an untreated outcome. Each plan is a separate allocated
capacity; the caller must have allocated shared labor explicitly rather
than reusing one specialist's hours in multiple plans. The established
reserved-first/pregnant-first/stable-ID care order applies. Each segment's
ration and condition progression precede the next segment. If an item is
qualified for both feed and treatment, this documented care order applies
to the same finite lots. Treatment requires the full specified amount
before any debit; inadequate stock causes no partial treatment. Exact
FIFO lot reductions are reconciled by the materials engine, which also
funds declared supply arrivals. Reserved or controlled stock is protected.
No additional labor, prices, pharmacy, immunity or treatment efficacy is
inferred.

Period output includes active `chronic_status` counts, the treatment plans,
`chronic_onset`, `chronic_progress` and `chronic_treatment` events, and a
`treatment_report` with per-case required/consumed quantity and status.
`stock_gap_at_attempt` is the shortfall at that particular attempt, not
an aggregate procurement amount; a failed attempt leaves unspent stock
available to the next case, so summing these gaps would be misleading.
Any still-active condition is an explicit `requires_adjudication` reason.
The GM preview protects both feed and treatment stock from competing
material operations across every projected monthly close. All events and
draws remain non-postable.

### Marker inheritance and selective breeding

Species may supply an optional `inheritance: {source, loci}`, with one
to eight independent, abstract loci, each `{id, alleles: [label, label]}`
defining two distinct sourced marker alternatives. This requires
individual offspring tracking. An opening head must have an exact
`genotype: {locus: [marker, marker]}` with all declared loci and only
permitted marker labels; the two markers at each locus are normalized as
an unordered pair. There is no guessed genotype or mutation.

Every inherited gestation freezes the mother's and father's individual
marker pairs at conception. An opening gestation must provide two named
parents and explicit `parent_genotypes: {mother: genotype, father: genotype}`,
consistent with every parent still in the opening census. A missing sire
does not trigger an inferred genotype: the actual historical pregnancy
record must contain the snapshot. Each individual birth selects one
marker from each parent at each independent locus using separate stable
50/50 draw coordinates. The resulting marker pair persists across hatch
and maturity. It is an abstract Mendelian-style marker model, not an
assertion about phenotype, physiology, environmental expression, mutation,
linkage, chromosomal behavior or fertility.

An optional stock-policy `preferred_sire_markers: [{locus, allele}]` (one
preference per declared locus) ranks compatible available sires by the
number of preferred marker copies. Explicit offspring lineage rank remains
the first priority, marker score breaks that rank, and stable cohort
order is the final tie-break. No preference creates a forbidden cross,
overrides pedigree, season, disease, reserve or capacity restrictions, or
guarantees the desired offspring genotype.

The combined six-period synthetic fixture
`fixtures/biology/autonomous-persistent-synthetic.json` demonstrates
existing gestation delayed by illness and hold, exact treatment-stock
debits, recovery and authorized release followed by inherited offspring
markers. It finishes monthly populations 2/2/2/4/4/6 and active condition
counts 0/2/0/0/0/0; all materials reconcile with the independent materials
operator. Older fixtures without these optional rules retain their exact
previous result hashes.

## Model boundaries

- Forecast only. Does not create campaign species, rates, pedigree, actual
  site census, material qualification, research progress or canonical status.
- Optional individual tracking, known immediate-family guards, declared
  lineage phenotypes and independent abstract markers are not a complete
  genetic, mutation, fertility-trait or distant kinship model. No genetics
  is inferred from an unsourced species description.
- Persistent health is individual-only, single-condition at a time;
  optional same-site exposure is a sourced abstract rate, not a detailed
  epidemiology or clinical treatment model. No arbitrary diet substitution,
  nutrient-level formulation, postpartum interval, automated capacity
  expansion, broad storage-process spoilage or meat processing model.
  Biology-specific expiry continues to operate on explicitly dated feed only.
- Multiple required feed families and units may compete for qualified
  finite lots; no units are combined. Different site/species capacity
  policies remain independent; a shared physical pen across multiple
  species requires an already allocated capacity split by the caller.
- Feed/harvest operating labor and procurement prices are not guessed from
  biology. The materials and procurement modules account for explicit expenses.
- No Notion, cloud, source connector, financial posting or campaign-clock calls.

## Review regression coverage (E8, E9, E12)

The new tests exercise 120 source-bounded synthetic periods from two
unnamed animals, exact cohort/reserve/pregnancy conservation, stable
prefix receipts, and a grouped 18-head versus six 3-head partial
harvest with a per-period cap of 3 and recovery interval 3. Both
representations collect 3 each period without taking pregnant, reserved
or underfed heads. Different active recovery states and sourced
phenotypes must not be conflated, and the named-individual tracking cap
remains intentional. More complex genuinely distinct states may still
hit the explicit workload limit, which is a failed preview rather than
an inferred simplification. The acute disease test checks infection
against the survivors of preceding ordinary mortality.

No new model output is a campaign census, dice reroll, actual material
receipt, or posting authorization.
