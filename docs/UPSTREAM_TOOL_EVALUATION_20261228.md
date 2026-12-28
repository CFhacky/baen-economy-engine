# Fresh public-source software evaluation — 2026-12-28

Scope: reusable code for agricultural and livestock production, biological stockflows, manufacturing, inventory, optimization, supply chains, freight, markets, contracts, financial accounting and event simulation. Public GitHub source metadata, repository/readme files, and package declarations were retrieved on this date. Commit hashes below are verified through the GitHub connector; where a release tag was resolved it is distinguished from the inspected default-branch head. Only synthetic public examples were executed; no campaign source was shared with an upstream service or written to a campaign record.

## Decisions

| Category / product | Source and revision | License | Decision and precise boundary |
|---|---|---|---|
| Production optimization — **SciPy** | [v1.17.0](https://github.com/scipy/scipy/tree/8c75ae75176236f233824e9a0483c26a69e6dfec), installed version 1.17.0; [HiGHS](https://github.com/ERGO-Code/HiGHS) upstream head `ae2dc9ee986af5687dc9c0bf2759f3d5e8b558da` (not a claim that this head is the wheel's bundled binary) | BSD-3-Clause; MIT solver | **Adopted actual library**: `scipy.optimize.milp` using HiGHS. Shared lot/reserve, site labour, recipe capacity, confirmed order and operating-cash constraints. Exact Decimal post-check plus materials execution preview; no solver fallback; objective weights caller-supplied, not forecast income. See `PRODUCTION_PLANNER.md`. |
| Independent contract accounting — **Beancount** | [3.2.3](https://github.com/beancount/beancount/tree/eeda2aa2a3204ffb980dab11220b2abde5e80b38), installed version 3.2.3 | GPL-2.0-only (distribution metadata and repository README) | **Adopted real external CLI**: `python -m beancount.scripts.check --no-cache`; ephemeral ledger, explicit audit-only date/currency; independently checks actual synthetic ContractBook period journal. No GPL code copied into Baen, no actual posting. See `CONTRACT_JOURNAL_VALIDATION.md`. The Baen ledger still owns source authority and exact account policy. |
| Production scheduling optimization — OR-Tools | [v9.15](https://github.com/google/or-tools/tree/551ad10d94835c99e5e1e684500d3db398c0e345), package available 9.15.6755 | Apache-2.0 | **Defer duplicate**. Actual CP-SAT package is a good alternative if interval/job-shop resource scheduling is needed later, particularly integer-only constraints. Do not run two competing batch optimizers or claim tested integration. SciPy selected because the installed upstream was exercised and solves current batch model. |
| Inventory optimization — Stockpyl | [v1.0.2](https://github.com/LarrySnyder/stockpyl/tree/097d99e2c0cd469465933f1aec3608796177010d), package 1.0.2 | MIT | **Executed upstream probe; defer campaign adapter.** EOQ, newsvendor and multi-echelon replenishment planning aid. Needs actual demand distributions, shortage/holding costs, lead times. Not a lot ledger; numerical forecast output cannot create orders or canon. |
| Supply chain and disruption simulation — SupplyNetPy | [v0.5.1](https://github.com/SupplyChainSimulation/SupplyNetPy/tree/75a38be36049a8857b9937a303195cd1a1ca3c4a), package 0.5.1 | MIT | **Executed upstream probe; defer integration.** Actual network nodes, links, inventory policies, delays and disruptions. Its finite supplier means finite **warehouse capacity**, not a finite geological/biological source; mining replenishes when inventory drops. Raw supplier not perishable per source. Infinite supplier example only a synthetic smoke test. Float-valued cost/profit outputs not canonical financial postings. Existing Brunnfeld/OpenTTD/Mesa boundaries cover overlapping work. |
| Facility-scale manufacturing queues — FactorySimPy | [inspected main](https://github.com/FactorySimPy/FactorySimPy/tree/1cc6ad89e01a277662e68d16ca91d4cc5ef956c2) | MIT | **Defer**. Actual SimPy-based machines, splitters, combiners, buffers, conveyors and fleet blocks, useful for later sub-month factory scheduling. No PyPI distribution found; isolated git fetch blocked by certificate, not a completed runtime probe. Existing batch optimizer/Unknown Horizons production boundary addresses immediate gap. |
| General discrete events — SimPy | [official repository on GitLab](https://gitlab.com/team-simpy/simpy/), package 4.1.2 (not misrepresented as a GitHub upstream); dependency of GitHub factory/network packages above | MIT | **Executed actual library; defer standalone adoption** because existing Mesa already owns deterministic scheduling. Consider only for separate factory/network simulation. The library provides resource scheduling, not campaign economics or rules. |
| Crop/forage/water system — PCSE/WOFOST/LINGRA | [inspected master](https://github.com/ajwdewit/pcse/tree/ecd5648803fd23e6d81bb0bfa9e2abef3f212c4f), declared version 6.1.1 | EUPL-1.2 in `pyproject.toml` | **Executed upstream reference-crop probe; candidate for sourced conventional agriculture**, rather than rewriting crop water/stress simulation. Requires crop, soil, weather, area, management parameters and explicit unit mapping, absent for current fictional programmes. Keep independent execution boundary and comply with EUPL. Do not extrapolate demo crop yields into campaign. |
| Herd demographic projection — HerdDynamics | [inspected main](https://github.com/penguinnick/HerdDynamics/tree/e907787ae24ab5445f67a5e9d10f6ce28f3b4dda), DESCRIPTION development v0.0.0.9000 | MIT (DESCRIPTION plus LICENSE) | **Defer**. Actual age/sex structured demographic projection with mortality, fecundity and offtake, sensible independent population model; R and GitLab `mmage` dependency not installed, and projection needs ratified species-specific ages/rates/census. Use as cross-check when available, not fantasy-species defaults. |
| Livestock systems and feed/energy — FAO GLEAM-X | [inspected main](https://github.com/un-fao/GLEAM/tree/b6301186032ec1ac2158a72f226902d44fa4d0f2), DESCRIPTION 0.8.0 | AGPL-3 per DESCRIPTION | **Defer**. Actual steady-state cohort, feed/energy and conventional animal product outputs; R >=4.4 required, not available. Steady-age distribution and annual product assumptions are not a month-by-month breeding state machine. Independent conventional herd comparison only. No fictional-species donor values. |
| Dynamic population/husbandry — GBADs DPM | [inspected main](https://github.com/GBADsInformatics/GBADsDPM.R/tree/10072e75bc5167e1260c0f7e646c27e1cc08752d) | GPL-3.0 | **Defer**. R model of age×sex (juvenile/subadult/adult, male/female), weekly/monthly disease/production scenarios; R unavailable; monthly transition inputs and permitted actual recovery law remain source-dependent. Existing exact cohort ledger continues to own irreversible counts. |
| Inventory, serial traceability, purchasing, BOM/builds — InvenTree | [inspected master](https://github.com/inventree/InvenTree/tree/8e5005a7b0c3df83242c952f41f506e91ba2c0e5) | MIT | **Defer deployment, do not duplicate inventory authority.** Actual Django/REST/Python/plug-in integration, serial lots, procurement, BOMs, build allocations, QC history. Useful as optional independent operational system if a separate persistent endpoint is wanted later. Cannot autonomously resolve campaign prices/dice; copying a second inventory ledger creates reconciliation risk. |
| Farm records — farmOS | [inspected 4.x](https://github.com/farmOS/farmOS/tree/c5c2b5933f42f062d8e6499095dcbc5b227c33a2) | GPL-2.0 | **Defer deployment**. Actual web farm record/planning system; not a biological simulator. Existing private registry and controller are canonical; no duplicated live farm records or unauthorized hosting. |
| ERP/accounting/manufacturing/contracts — ERPNext | [inspected develop](https://github.com/frappe/erpnext/tree/956e59c898b4700a39ef186ddfa62496f484db09) | GPL-3.0 | **Defer heavyweight alternate system**. Actual ERP potentially handles production planning, purchase/sales orders and accounts, but deployment requires stack and mutable company ledgers. For this engine, exact contract book plus separate Beancount validation substitutes no ERP product claim; private authority remains existing accounting. |
| Market simulation, logistics, production chain and actor-event orchestration | Existing pinned products and versions in [the upstream product integration register](UPSTREAM_PRODUCT_INTEGRATION.md): Brunnfeld, Veloren, OpenTTD, FreeCol, Unknown Horizons, Mesa | Per existing register | **Preserve previous real integrations rather than reimplement their behavior.** Market price discovery, freight, worker and production semantics still require authoritative campaign bindings and product-specific tests; no external simulation default is a canonical result. |

Other biology candidates seen in public search included TorchHerd (PyTorch age/sex projection) but repository metadata returned a moved endpoint and no installable package appeared in the Python index; not adopted or represented as pinned/tested. APSIM has restrictive use/licence agreement terms, not accepted here; PCSE's stated licence was the clearer candidate. No universal public simulator for fictional-species anatomical recovery, strategic classification, breeding consent, magical ward hold or grade assay was found. Existing exact material ledger remains necessary to preserve these authoritative rules; do not substitute generic animal biology for them.

## Actual isolated runtime probes

On Python 3.12.16, SciPy 1.17.0 and NumPy 2.3.5 were already installed. Other selected release packages were installed into an isolated target, not the authoritative runtime:

```sh
python -m pip install --target /tmp/baen-upstream-deps --no-deps \
  simpy==4.1.2 beancount==3.2.3 stockpyl==1.0.2 supplynetpy==0.5.1 \
  networkx python-dateutil regex
```

### SciPy/HiGHS batch choice — executed upstream

```python
from scipy.optimize import milp, Bounds, LinearConstraint
import numpy as np
r = milp(c=[-3., -4.], integrality=[1,1],
         bounds=Bounds([0,0],[np.inf,np.inf]),
         constraints=LinearConstraint([[2,1],[1,2]], [-np.inf,-np.inf], [10,8]))
assert r.success and list(r.x)==[4.,2.] and r.fun==-20.
```

Result: `True [4. 2.] -20.0`. The delivered adapter used a stronger synthetic independent-oracle acceptance suite (13/13 passed), including rejection of protected stock, confirmed-demand ceiling, shared stock/labour/recipe caps, costs, exact subgram measurement, missing solver and a forged overbooking response. It exercises the result through the actual materials engine instead of deeming the optimizer sufficient.

### Beancount independent journal check — executed upstream

```python
from beancount import loader
s='''2026-01-01 open Assets:Operating USD
2026-01-01 open Income:Commerce USD
2026-01-02 * "sale"
  Assets:Operating 25.00 USD
  Income:Commerce -25.00 USD
'''
entries, errs, _ = loader.load_string(s)
assert not errs and len(entries)==3
entries, errs, _ = loader.load_string(s.replace('-25.00','-24.00'))
assert errs
```

Result: balanced `errors [] entries 3`; altered imbalance produced `1 ValidationError`. Delivered adapter independently invokes the actual external CLI, not an imitation. Four synthetic contract lifecycle periods checked (seven entries / 18 postings); 7/7 acceptance tests passed including altered imbalance rejected by actual Beancount and balanced-but-incorrect transfer rejected by separate Decimal chart logic.

### Stockpyl — executed upstream, exploratory only

```python
from stockpyl.newsvendor import newsvendor_normal
q,cost = newsvendor_normal(2,18,100,20)
```

Result: `q=125.63103131089201`, `cost=70.19933277299474` under synthetic normal demand, holding 2 and shortage 18. No transaction or inventory mutation; not implemented in campaign scheduling.

### SupplyNetPy — executed upstream, exploratory only

```python
import SupplyNetPy.Components as scm
supplier={'ID':'S1','name':'Supplier1','node_type':'infinite_supplier'}
distributor={'ID':'D1','name':'Distributor1','node_type':'distributor',
  'capacity':150,'initial_level':50,'inventory_holding_cost':.2,
  'replenishment_policy':scm.SSReplenishment,'policy_param':{'s':100,'S':150},
  'product_buy_price':100,'product_sell_price':105}
link={'ID':'L1','source':'S1','sink':'D1','cost':5,'lead_time':lambda:2}
demand={'ID':'d1','name':'Demand1','demand_node':'D1',
        'order_arrival_model':lambda:1,'order_quantity_model':lambda:10}
net=scm.create_sc_net(nodes=[supplier,distributor],links=[link],demands=[demand])
net=scm.simulate_sc_net(net,sim_time=20,logging=False)
```

Upstream result: customer demand `[20, 200]`, fulfilled `[20, 200]`, 100 ending available inventory. This product example uses an explicitly infinite supplier and illustrative price assumptions, so it cannot pass finite source or canonical fiscal acceptance. Not adopted into the authoritative production path.

### SimPy — executed upstream, exploratory only

```python
import simpy
env=simpy.Environment(); store=simpy.Container(env, init=10, capacity=20)
def consume():
    yield env.timeout(2); yield store.get(6)
def deliver():
    yield env.timeout(3); yield store.put(8)
env.process(consume());env.process(deliver());env.run()
assert store.level==12
```

Actual result `12`, matching stock conservation for the synthetic event queue. This demonstrates a functioning external event engine, not a new integration or mandate to replace Mesa.

### PCSE — actual public reference crop executed, not campaign output

Installed `pcse==6.1.1` and its declared dependencies in the isolated target; added transitive `six`, `ipython_genutils`, `sqlalchemy` and `greenlet` needed by the packaged reference demo. Executed:

```python
import pcse
model=pcse.start_wofost()
model.run_till_terminate()
summary=model.get_summary_output()
assert summary and summary[0]['TWSO']>0
```

Actual upstream reference output: `DVS=2.0`, `TAGP=15261.754008006246`, `TWSO=7179.804492059393`, emergence `2000-01-01`, maturity `2000-05-31` from the packaged demonstration database. This proves the actual crop model can run; no authority to apply its reference weather, crop parameters, yields or dates to Baen. Not integrated into campaign production yet.

## Decision policy

Adopt upstream binaries/libraries at narrow execution boundaries where useful and viable; preserve source and version evidence, license obligations, and private campaign authority. Avoid a second mutable inventory/finance/GM record. Every new external forecast is speculative until matched to source parameters, validated with exact material and journal conservation, and independently approved. A successful smoke probe does not imply an adopted product or campaign acceptance. The two new chosen actual integrations are optional (SciPy optimizer, Beancount checker); the remaining projects were evaluated and deferred with reasons, not rewritten.
