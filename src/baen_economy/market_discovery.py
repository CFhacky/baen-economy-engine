"""Private-catalogue market survey: visibility, not demand creation.

The trusted host supplies the hidden catalogue; player-facing results expose
only known/revealed opportunities. Each search channel gets one stable 3d6
roll independent of the number of hidden rows; no hidden row IDs or counts.
A discovered lead is not a signed contract, booked revenue or available stock.
"""
from decimal import Context, localcontext

from .gm_preview import _source
from .materials import integer, label, money, need, num
from .operator_codec import canonical_hash, json_safe
from .operator_dice import _die, classify_3d6

SCHEMA="tnp.economy.market-survey/1"


def survey_market(request, catalogue, *, allowed_sources, seed):
    """Trusted host only. Returns only explicit visibility-limited leads."""
    with localcontext(Context(prec=64)):
        need(type(request) is dict and set(request)=={"schema","scope","period","site","family","side","channels","known","source"}
             and request["schema"]==SCHEMA,"invalid source-bound market survey")
        scope=label(request["scope"]);period=integer(request["period"],"survey period")
        site=label(request["site"]);family=label(request["family"])
        side=request["side"];need(side in {"supply","demand"},"invalid market side")
        _source(request["source"],allowed_sources,period,require_actual=True)
        need(type(seed) is str and bool(seed) and len(seed)<=256,"trusted survey seed required")
        need(type(request["channels"]) is list and 1<=len(request["channels"])<=50,"explicit authorized search channels required")
        checks={};rolls=[]
        for row in sorted(request["channels"],key=lambda x:x["id"]):
            need(type(row) is dict and set(row)=={"id","target","authority","source"},"invalid market search channel")
            channel=label(row["id"]);label(row["authority"]);need(channel not in checks,"duplicate market search channel")
            _source(row["source"],allowed_sources,period,require_actual=True)
            target=integer(row["target"],"merchant effective target",3,30)
            dice=[_die(sides=6,seed=seed,coordinate=("market-search-v1",scope,str(period),site,family,side,channel,str(i))) for i in range(3)]
            total=sum(dice);outcome=classify_3d6(total=total,effective_target=target)
            success=outcome in {"critical_success","success_by_5_plus","success","exact_target"}
            checks[channel]=(success,target-total)
            rolls.append({"channel":channel,"dice":dice,"total":total,"target":target,"outcome":outcome})
        known=set();need(type(request["known"]) is list,"explicit known-contact register required")
        for row in request["known"]:
            need(type(row) is dict and set(row)=={"id","source"},"invalid known-contact evidence")
            key=label(row["id"]);need(key not in known,"duplicate known lead")
            _source(row["source"],allowed_sources,period,require_actual=True);known.add(key)
        need(type(catalogue) is list and len(catalogue)<=100000,"invalid private market catalogue")
        seen=set();visible=[]
        for row in catalogue:
            need(type(row) is dict and set(row)=={"id","site","family","side","channel","margin_required","valid_from","valid_until","counterparty","quantity","unit","indicative_unit_price","source"},"invalid market catalogue row")
            key=label(row["id"]);need(key not in seen,"duplicate catalogue lead");seen.add(key)
            label(row["site"]);label(row["family"]);label(row["channel"]);label(row["counterparty"]);label(row["unit"])
            need(row["side"] in {"supply","demand"},"invalid catalogue side")
            start=integer(row["valid_from"],"lead start");end=integer(row["valid_until"],"lead end",start)
            required=integer(row["margin_required"],"discovery threshold",0,27)
            quantity=num(row["quantity"],positive=True);price=money(row["indicative_unit_price"])
            if (row["site"],row["family"],row["side"])!=(site,family,side) or not start<=period<=end:continue
            check=checks.get(row["channel"])
            already=key in known
            if not already and not (check and check[0] and check[1]>=required):continue
            # Only a visible lead must have prepared evidence for disclosure.
            # Inaccessible sources do not affect the result or reveal existence.
            _source(row["source"],allowed_sources,period,require_actual=True)
            visible.append({"id":key,"site":site,"family":family,"side":side,"counterparty":row["counterparty"],
                "quantity":quantity,"unit":row["unit"],"indicative_unit_price":price,"valid_until":end,
                "visibility":"known" if already else "discovered_in_preview", "source":row["source"],
                "confirmed_order":False,"stock_reserved":False,"payment_authorized":False})
        body=json_safe({"schema":"tnp.economy.market-survey-result/1","scope":scope,"period":period,
              "site":site,"family":family,"side":side,"rolls":rolls,"visible_leads":sorted(visible,key=lambda x:x["id"]),
              "canonical":False,"postable":False,"writes":0,"campaign_time_advanced":False})
        body["result_hash"]=canonical_hash(body)
        return body
