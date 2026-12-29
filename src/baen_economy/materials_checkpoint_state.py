"""Internal, versioned state of the deterministic materials calculator.

The public request schema cannot choose this state. Only a validated compact
journal can restore it; the externally retained checkpoint commitment is
verified before any restoration. These hashes are not source authority.
"""
from __future__ import annotations

from decimal import Decimal

from .materials import Cash, Lot, ZERO, boolean, evidence, integer, label, money, need, num, maturity_schedule
from .operator_codec import canonical_hash, json_safe
from .source_values import exact_decimal

SCHEMA = "tnp.economy.materials-checkpoint-state/1"


def opening_hash(request):
    return canonical_hash({key: value for key, value in request.items() if key != "periods"})


def capture_state(request, period, parent_hash, lots, cash, cohorts, seen,
                  recovery_seen, purchase_documents, contract_book):
    return json_safe({
        "schema": SCHEMA, "opening_hash": opening_hash(request),
        "period": period, "close_hash": parent_hash, "lots": list(lots.values()),
        "cash": cash, "cohorts": cohorts, "event_ids": sorted(seen),
        "recovery_ids": sorted(recovery_seen), "purchase_documents": sorted(purchase_documents),
        "contracts": [c.record() for c in contract_book.contracts.values()],
        "contract_documents": sorted(contract_book.documents),
    })


def _keys(row, keys, message):
    need(type(row) is dict and set(row) == set(keys), message)


def _unique(values, size=None, *, event_ids=False):
    need(type(values) is list, "checkpoint identity list malformed")
    out = set()
    for row in values:
        if size is None:
            # The internal contract namespace prepends nine characters to
            # a valid source identifier, which may itself be 256 chars.
            if event_ids and isinstance(row,str) and len(row)>256 and row.startswith("contract:"):
                item = "contract:" + label(row[len("contract:"):])
            else:
                item = label(row)
        else:
            need(type(row) is list and len(row) == size, "checkpoint composite identity malformed")
            item = tuple(map(label, row))
        need(item not in out, "duplicate checkpoint identity")
        out.add(item)
    return out


def restore_state(state, request, registry):
    """Restore only the already authenticated internal continuation state."""
    from .industrial_contracts import Contract, ContractBook
    _keys(state, {"schema", "opening_hash", "period", "close_hash", "lots", "cash",
                  "cohorts", "event_ids", "recovery_ids", "purchase_documents",
                  "contracts", "contract_documents"}, "unsupported checkpoint state")
    need(state["schema"] == SCHEMA and state["opening_hash"] == opening_hash(request),
         "checkpoint opening or calculation schema changed")
    period = integer(state["period"], "checkpoint period", request["opening_period"] + 1)
    close = state["close_hash"]
    need(type(close) is str and len(close) == 64 and all(x in "0123456789abcdef" for x in close),
         "invalid checkpoint close")
    mode = request["mode"]
    lots = {}
    need(type(state["lots"]) is list, "checkpoint lots malformed")
    for row in state["lots"]:
        _keys(row, {"id", "family", "site", "owner", "flow", "unit", "grade", "release",
                    "renewable", "living", "quantity", "reserved", "source", "parents"},
              "unsupported checkpoint lot")
        parents = row["parents"]
        need(type(parents) is list, "checkpoint parents malformed")
        source_period = integer(row["source"]["period"], "checkpoint lot source period", 0, period)
        # A product of two valid input coefficients can have more than 24
        # decimal places. The lot balance (including any protected reserve)
        # is derived arithmetic, not a fresh request/event quantity.
        quantity = exact_decimal(row["quantity"], label="checkpoint lot quantity")
        reserved = exact_decimal(row["reserved"], label="checkpoint lot reserved")
        need(ZERO <= reserved <= quantity <= Decimal("1e18"),
             "checkpoint lot quantity or reserve out of bounds")
        lot = Lot(row["id"], row["family"], row["site"], row["owner"], row["flow"],
                  row["unit"], row["grade"], row["release"], row["renewable"], row["living"],
                  quantity, reserved, evidence(row["source"], source_period, mode),
                  tuple(map(label, parents)))
        need(lot.id not in lots, "duplicate checkpoint lot id")
        # Lots are retained even when depleted, including their parent IDs.
        need(all(parent in lots for parent in lot.parents), "checkpoint lost lot ancestry")
        if registry is not None:
            registry.validate(lot)
        lots[lot.id] = lot
    cash = Cash.parse(state["cash"])
    cohorts = {}
    need(type(state["cohorts"]) is dict, "checkpoint cohorts malformed")
    for cid, row in state["cohorts"].items():
        _keys({k:v for k,v in row.items() if k!="maturity_schedule"}, {"adults","reserve","eggs","juveniles","site","owner","held"},
              "unsupported checkpoint cohort")
        # Individual updates can accumulate above the single-event cap. Do
        # not incorrectly apply that cap to the already-reconciled census.
        counts = {k: row[k] for k in ("adults", "reserve", "eggs", "juveniles")}
        need(all(type(v) is int and v >= 0 for v in counts.values())
             and counts["reserve"] <= counts["adults"], "invalid checkpoint census")
        cohorts[label(cid)] = {**counts, "site": label(row["site"]), "owner": label(row["owner"]),
                               "held": boolean(row["held"], "checkpoint cohort hold")}
        if "maturity_schedule" in row:
            cohorts[cid]["maturity_schedule"]=maturity_schedule(
                row["maturity_schedule"],counts["juveniles"],request["opening_period"],mode)
    seen = _unique(state["event_ids"], event_ids=True)
    recoveries = _unique(state["recovery_ids"], 2)
    purchases = _unique(state["purchase_documents"], 2)
    need(all(k in {"delivery_receipt", "quality_receipt", "payment_receipt"} for k, _ in purchases),
         "unsupported checkpoint purchase document")
    book = ContractBook()
    book.documents = _unique(state["contract_documents"], 2)
    need(all(k in {"payment", "delivery", "quality", "refund"} for k, _ in book.documents),
         "unsupported checkpoint contract document")
    need(type(state["contracts"]) is list, "checkpoint contracts malformed")
    for row in state["contracts"]:
        need(type(row) is dict, "unsupported checkpoint contract")
        _keys({k:v for k,v in row.items() if k not in {"grade","release","invoice_rounding","rounding_authority"}},
              {"id","seller","buyer","family","unit","quantity","unit_price","due_period",
               "delivered","rejected","received","refunded","cleared","closed"}, "unsupported checkpoint contract")
        cid = label(row["id"])
        need(cid not in book.contracts and "contract:" + cid in seen, "lost checkpoint contract identity")
        seller, buyer = label(row["seller"]), label(row["buyer"])
        need(seller in request["eligible_owners"] and buyer not in request["eligible_owners"],
             "checkpoint contract outside perimeter")
        rejected = exact_decimal(row["rejected"], label="checkpoint lifetime rejections")
        need(rejected >= ZERO, "negative checkpoint rejections")
        cumulative = [exact_decimal(row[k], label="checkpoint " + k) for k in ("received","refunded","cleared")]
        need(all(v>=ZERO and v==v.quantize(money("0.01")) for v in cumulative),
             "invalid checkpoint cumulative contract cash")
        c = Contract(cid, seller, buyer, label(row["family"]), label(row["unit"]),
                     num(row["quantity"], positive=True), money(row["unit_price"]),
                     integer(row["due_period"], "checkpoint due period"),
                     num(row["delivered"]), rejected, *cumulative,
                     boolean(row["closed"], "checkpoint contract closed")).set_terms(row)
        need(c.delivered <= c.quantity and c.refunded <= c.received and c.advance >= ZERO
             and c.receivable >= ZERO and c.received-c.refunded <= c.value
             and (not c.closed or (c.advance == ZERO and c.receivable == ZERO)),
             "checkpoint contract balance mismatch")
        book.contracts[cid] = c
    # Past journal postings are in the deterministic period receipts; only
    # current contract balances and all prior document identities affect the
    # next period. The new segment starts its own journal-entry list.
    return period, close, lots, cash, cohorts, seen, recoveries, purchases, book
