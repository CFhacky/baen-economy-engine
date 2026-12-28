# Autonomous biological simulation — bounded preview operator

**Status:** prospective software capability, not a new campaign census or a
simulation of an actual named biological program. All committed example data
are explicitly synthetic. The private campaign source gaps remain unresolved.
The historical explicit-event entry point `biology.run_biology` is unchanged.

## Run it

```sh
PYTHONPATH=src python -m baen_economy.biology_simulation \
    fixtures/biology/autonomous-synthetic.json --output biology-preview.json
PYTHONPATH=src:tests python -m unittest test_biology_simulation -v
```

The CLI refuses to overwrite an existing output file. The library entry point
is `baen_economy.biology_simulation.run_biology_simulation(request)`. This is a
pure, in-memory calculation. It returns a canonical-content hash, period hash
chain, complete dice/rate rounding receipts, and no write authorization.

## Request contract

Schema: `tnp.economy.biology-simulation-request/1`; mode must be `preview`.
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
| `periods` | Consecutive periods (1–120) with evidence, held-site list, and explicit feed receipt arrivals/hold releases where applicable. |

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
   qualified nonliving feed receipt with declared cost; the materials engine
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
   gestation; reservations do not make a head biologically immune.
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
8. Independently reconcile population, site/sex/reserved adult totals,
   pregnancy counts and every material lot. If checks fail, no result is
   returned. Reconcile each period's event stream with the materials preview
   before GM use.

The stochastic rule is reproducible stochastic rounding of an explicitly
sourced rate times an integer population: floor(expected count) plus one if a
stable 256-bit uniform hash falls below the fractional remainder. This is
bounded and exact, not a claim to be independent per-animal binomial sampling.
The hash coordinate includes scope, period, cohort, event type and relevant
segment, so extending the horizon does not reroll completed prior periods.
Every calculation records coordinate, population, supplied rate, expected
count, hash draw and rounded count. The existing business/research 3d6
mechanics remain separate; biological rates must not be construed as a
research success roll or campaign-approved species specification.

## Material/GM integration

The output uses schema `tnp.economy.biology-simulation-result/1`. Each period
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
- A biological feed allocation is one unique `consume` for the exact lot and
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

## Model boundaries

- Forecast only. Does not create campaign species, rates, pedigree, actual
  site census, material qualification, research progress or canonical status.
- A cohort model is not an individual genetic simulation. The source assigns
  allowable lineages; no incest avoidance, inheritance or mutation rules are
  guessed. Species procedures with different seasonal windows, postpartum
  intervals, disease, nutritional mixtures, feed shelf-life, meat processing,
  facility staffing, or independent animal-level random variation need
  additional sourced rules or explicitly controlled periods before forecasting.
- One exact feed family and unit per species; multiple species may compete for
  the same qualified finite feed lots. Different site/species capacity policies
  are independent; a shared physical pen across multiple species requires an
  already allocated capacity split by the caller.
- Feed/harvest operating labor and procurement prices are not guessed from
  biology. The materials and procurement modules account for explicit expenses.
- No Notion, cloud, source connector, financial posting or campaign-clock calls.
