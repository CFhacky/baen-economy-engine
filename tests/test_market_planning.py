"""Synthetic acceptance of visibility -> separate evidence -> non-posting planner."""
import copy
from decimal import Decimal as D
import importlib.util
import unittest

from baen_economy.economy_optimizer import plan_joint_period
from baen_economy.market_discovery import survey_market, SCHEMA as SURVEY_SCHEMA
from baen_economy.market_planning import plan_from_market, followup_grant_hash, FOLLOWUP_ERROR
from baen_economy.materials import MaterialsError
from baen_economy.operator_codec import canonical_hash
from test_economy_optimizer import scenario
from test_procurement import demand, quote, controls, current

SEED="f"*64
SOURCES={"fixture":"a"*64,"synthetic-fixture":"b"*64,"market":"c"*64,"commercial-record":"d"*64}
AUTHORITIES=["survey-approved", "qualified-vendor", "authorized-procurement"]


def commercial_source(path, role="commercial-record"):
    return dict(current(0),source_id=role,source_path=f"synthetic/{path}")


def survey(family, side, counterparty, quantity="20", id="visible"):
    request=dict(schema=SURVEY_SCHEMA,scope="synthetic",period=0,site="workshop",family=family,side=side,
                 channels=[dict(id="guild",target=30,authority="survey-approved",source=commercial_source("channel","market"))],
                 known=[],source=commercial_source("survey","market"))
    lead=dict(id=id,site="workshop",family=family,side=side,channel="guild",margin_required=0,valid_from=0,valid_until=2,
              counterparty=counterparty,quantity=quantity,unit="g",indicative_unit_price="5",
              source=commercial_source(f"lead/{side}/{id}","market"))
    return dict(request=request,catalogue=[lead,
        dict(lead,id="hidden",channel="secret",counterparty="private-inaccessible-name",margin_required=0,
             source=commercial_source("hidden-source","unprepared-private-role")),
        dict(lead,id="future",valid_from=1)])


def followup(survey_packet, record, approval, lead_id="visible"):
    view=survey_market(survey_packet["request"],survey_packet["catalogue"],allowed_sources=SOURCES,seed=SEED)
    selected=next((l for l in view["visible_leads"] if l["id"]==lead_id),None)
    return dict(survey={k:survey_packet["request"][k] for k in ("site","family","side")},
                survey_result_hash=view["result_hash"],lead_id=lead_id,approval=approval,record=record,
                record_source_sha256=SOURCES.get(record["source"]["source_id"],"0"*64),
                lead_source_sha256=SOURCES[selected["source"]["source_id"]] if selected else "0"*64)


def fixture():
    r,c,d=scenario();r["seed"]=None
    supply=survey("fibrous material","supply","vendor-a")
    demand_view=survey("cloth","demand","external",quantity="5")
    q=quote(unit_price="3",concession_prices={},source=commercial_source("verified-quote"))
    d[0].update(order_reference="verified-customer-order",source=commercial_source("verified-order"))
    return dict(materials_request=r,surveys=[supply,demand_view],
        followups=[followup(supply,q,"supply-granted"),followup(demand_view,d[0],"demand-granted")],
        allowed_sources=SOURCES,authorizations=AUTHORITIES,seed=SEED,controls=controls(),
        procurement_demands=[demand(quantity="6")],procurement_weights={"d":"2"},production_candidates=c)


def grants(packet):
    r=packet["materials_request"]
    return {row["approval"]: followup_grant_hash(row,scope=r["scope"],period=r["opening_period"],
             opening_request_hash=canonical_hash(r)) for row in packet["followups"]}


def run(p=None, approval_override=None):
    p=p if p is not None else fixture()
    return plan_from_market(**p,approved_followups=grants(p) if approval_override is None else approval_override)


class MarketPlanningGateTests(unittest.TestCase):
    def test_ungranted_and_mutated_same_error_as_unknown_hidden_lead(self):
        p=fixture();approved=grants(p)
        variants=[]
        x=copy.deepcopy(p);x["followups"][0]["record"]["available_quantity"]="19";variants.append((x,approved))
        x=copy.deepcopy(p);x["followups"][0]["lead_id"]="hidden";variants.append((x,grants(x)))
        x=copy.deepcopy(p);x["followups"][0]["lead_id"]="unknown";variants.append((x,grants(x)))
        x=copy.deepcopy(p);x["followups"][0]["lead_id"]="future";variants.append((x,grants(x)))
        x=copy.deepcopy(p);x["materials_request"]["cash"]["free"]="101";variants.append((x,approved))
        x=copy.deepcopy(p);x["surveys"][0]["catalogue"][0]["indicative_unit_price"]="6";variants.append((x,approved))
        variants.append((p,{}))
        for x,grant in variants:
            with self.subTest(record=x["followups"][0]["lead_id"]),self.assertRaises(MaterialsError) as err: run(x,grant)
            self.assertEqual(str(err.exception),FOLLOWUP_ERROR)

    def test_lead_cannot_be_used_as_its_own_confirmation(self):
        for index in (0,1):
            p=fixture();p["followups"][index]["record"]["source"]=p["surveys"][index]["catalogue"][0]["source"]
            p["followups"][index]["record_source_sha256"]=SOURCES["market"]
            with self.assertRaisesRegex(MaterialsError,"separate current quote/order"): run(p)

    def test_explicit_actual_order_and_actual_quote_fields(self):
        supply={"approved_supplier":False,"supplier":"another","unit":"kg","available_quantity":"21", "source":current(1)}
        demand_fields={"confirmed":False,"buyer":"another","unit":"kg","net_unfilled":"6",
                       "source":dict(commercial_source("projection"),authority="projection",layer="forward_scenario")}
        for index,changes in enumerate((supply,demand_fields)):
            for field,value in changes.items():
                p=fixture();p["followups"][index]["record"][field]=value
                with self.subTest(index=index,field=field),self.assertRaises(MaterialsError):run(p)

    def test_host_authorizations_and_prepared_source_receipts(self):
        for authority in AUTHORITIES:
            p=fixture();p["authorizations"]=[v for v in AUTHORITIES if v!=authority]
            with self.subTest(authority=authority),self.assertRaises(MaterialsError):run(p)
        p=fixture();p["followups"][0]["record"]["source"]=commercial_source("bad","not-prepared")
        with self.assertRaisesRegex(MaterialsError,"unprepared"):run(p)
        p=fixture();p["allowed_sources"]={"fixture":"invalid"}
        with self.assertRaisesRegex(MaterialsError,"prepared market source receipts"):run(p)

    def test_changed_prepared_receipt_requires_new_grant(self):
        p=fixture();approved=grants(p);p["allowed_sources"]=dict(SOURCES)
        p["allowed_sources"]["commercial-record"]="e"*64
        with self.assertRaisesRegex(MaterialsError,"source receipt changed"):run(p,approved)
        for row in p["followups"]:row["record_source_sha256"]="e"*64
        with self.assertRaisesRegex(MaterialsError,FOLLOWUP_ERROR):run(p,approved)

    def test_existing_material_inputs_cannot_bypass_source_boundary(self):
        p=fixture();p["materials_request"]["opening_lots"][0]["source"]["source_id"]="forged"
        with self.assertRaisesRegex(MaterialsError,"unprepared"):run(p)
        p=fixture();p["procurement_demands"][0]["source"]["authority"]="projection"
        with self.assertRaisesRegex(MaterialsError,"current actual"):run(p)
        p=fixture();p["production_candidates"][0]["event"]["source"]["source_id"]="unprepared"
        with self.assertRaisesRegex(MaterialsError,"unprepared"):run(p)
        p=fixture();p["materials_request"]["seed"]="client-seed"
        with self.assertRaisesRegex(MaterialsError,"trusted seed"):run(p)

    def test_hidden_role_not_needed_until_revealed_and_no_private_leak(self):
        p=fixture();s=p["surveys"][0];before=survey_market(s["request"],s["catalogue"],allowed_sources=SOURCES,seed=SEED)
        self.assertNotIn("private-inaccessible-name",str(before))
        self.assertEqual(before,survey_market(s["request"],s["catalogue"][:1],allowed_sources=SOURCES,seed=SEED))
        s["request"]["known"]=[dict(id="hidden",source=commercial_source("known","market"))]
        with self.assertRaisesRegex(MaterialsError,"unprepared"):survey_market(s["request"],s["catalogue"],allowed_sources=SOURCES,seed=SEED)

    def test_duplicate_surveys_grants_and_documents(self):
        p=fixture();p["surveys"].append(copy.deepcopy(p["surveys"][0]))
        with self.assertRaisesRegex(MaterialsError,"duplicate or mismatched survey"):run(p)
        p=fixture();p["followups"].append(copy.deepcopy(p["followups"][0]))
        with self.assertRaisesRegex(MaterialsError,"duplicate selected lead"):run(p)
        p=fixture();s=p["surveys"][0];s["catalogue"].append(dict(s["catalogue"][0],id="second-visible"))
        q=copy.deepcopy(p["followups"][0]["record"])
        p["followups"][0]=followup(s,q,"supply-granted")
        # Same real document under distinct row/lead IDs cannot duplicate money or capacity.
        q2=dict(q,id="b",supply_id="other-capacity",source=commercial_source("other-quote"))
        p["followups"].append(followup(s,q2,"second-granted",lead_id="second-visible"))
        with self.assertRaisesRegex(MaterialsError,"duplicate independently confirmed"):run(p)
        p["followups"][-1]["record"].update(quote_reference="distinct-reference",source=q["source"])
        with self.assertRaisesRegex(MaterialsError,"duplicate independently confirmed"):run(p)

    def test_no_caller_supplied_rehashed_survey_result(self):
        p=fixture();s=p["surveys"][0];p["surveys"][0]=survey_market(s["request"],s["catalogue"],allowed_sources=SOURCES,seed=SEED)
        with self.assertRaisesRegex(MaterialsError,"trusted host survey request and catalogue"):run(p)


@unittest.skipUnless(importlib.util.find_spec("scipy") is not None,"optional optimizer not installed")
class MarketPlanningTests(unittest.TestCase):
    def test_exact_joint_plan_and_nonposting(self):
        p=fixture();prior=copy.deepcopy(p);out=run(p)
        self.assertEqual(p,prior);self.assertEqual(out,run(p))
        self.assertEqual(out["result_hash"],canonical_hash({k:v for k,v in out.items() if k!="result_hash"}))
        r=copy.deepcopy(p["materials_request"]);r["seed"]=SEED
        oracle=plan_joint_period(r,p["production_candidates"],[p["followups"][1]["record"]],
                 p["procurement_demands"],[p["followups"][0]["record"]],controls=p["controls"],
                 procurement_weights=p["procurement_weights"])
        self.assertEqual(out["plan"],oracle)
        self.assertEqual(out["plan"]["planned_batches"],{"cloth-order":3})
        self.assertEqual(out["plan"]["procurement"]["proposed_orders"][0]["quantity"],"6")
        self.assertEqual(D(out["plan"]["procurement"]["proposed_orders"][0]["unit_price"]),3)
        # The separately evidenced quote differs from the visible indicative value.
        self.assertEqual(out["survey_results"][1]["visible_leads"][0]["indicative_unit_price"],"5")
        self.assertEqual(out["confirmed_orders_created"],0);self.assertEqual(out["placed_orders"],0)
        self.assertFalse(out["payment_authorized"]);self.assertFalse(out["postable"])
        self.assertEqual(out["writes"],0);self.assertFalse(out["campaign_time_advanced"])
        close=out["plan"]["materials_result"]["periods"][0]
        self.assertEqual(D(close["financial"]["gross"]),0)
        self.assertFalse(any(e["op"] in {"sale","receipt"} for e in out["plan"]["events"]))

    def test_visibility_noninterference_in_plan(self):
        p=fixture();out=run(p);old=grants(p)
        for s in p["surveys"]:
            s["catalogue"].append(dict(s["catalogue"][1],id="yet-another-hidden",counterparty="different-secret"))
            s["catalogue"].reverse()
        p["surveys"].reverse();p["followups"].reverse()
        self.assertEqual(out,run(p,old))
        for token in ("private-inaccessible-name","different-secret","yet-another-hidden","unprepared-private-role","supply-granted","demand-granted",SEED):
            self.assertNotIn(token,str(out))

    def test_visible_leads_without_confirmed_followups_do_not_enter_planner(self):
        p=fixture();p["followups"]=[];p["production_candidates"]=[]
        out=run(p)
        self.assertEqual(out["selected_followups"],[])
        self.assertEqual(out["plan"]["procurement"]["proposed_orders"],[])
        self.assertEqual(out["plan"]["planned_batches"],{})
        self.assertTrue(all(v["visible_leads"] for v in out["survey_results"]))
        p=fixture();p["followups"]=p["followups"][:1]
        with self.assertRaisesRegex(MaterialsError,"confirmed demand"):run(p)

    def test_no_overspending_or_stock_from_market_leads(self):
        p=fixture();p["controls"]["budget"]="0";out=run(p)
        self.assertFalse(out["plan"]["procurement"]["proposed_orders"])
        self.assertEqual(out["plan"]["procurement"]["funding"]["restricted_and_research_used"],"0")
        self.assertEqual(D(out["plan"]["materials_result"]["periods"][0]["financial"]["gross"]),0)
        p=fixture();p["followups"][0]["record"]["valid_until"]=0
        out=run(p);self.assertFalse(out["plan"]["procurement"]["proposed_orders"])


if __name__=="__main__":unittest.main()
