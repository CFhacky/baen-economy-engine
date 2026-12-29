"""Exact, source-bound contract lifecycle for the industrial preview.

Customer advances are held outside spendable/research cash until acceptance.
Accepted delivery creates earned revenue and receivables; release of customer
funds clears receivables. Refunds only return unapplied advance liabilities.
No actual journal posting, campaign authority, or automatic negotiation.
"""
from dataclasses import dataclass, asdict
from decimal import Decimal
from .materials import ZERO, label, num, money, need, boolean, integer, evidence
from .source_values import ACTUAL_AUTHORITIES, AuthorityClass, EvidenceLayer


@dataclass
class Contract:
    id: str
    seller: str
    buyer: str
    family: str
    unit: str
    quantity: Decimal
    unit_price: Decimal
    due_period: int
    delivered: Decimal = ZERO
    rejected: Decimal = ZERO
    received: Decimal = ZERO
    refunded: Decimal = ZERO
    cleared: Decimal = ZERO
    closed: bool = False

    @property
    def earned(self):
        return money(str(self.delivered * self.unit_price), "earned revenue")

    @property
    def advance(self):
        return self.received - self.refunded - self.cleared

    @property
    def receivable(self):
        return self.earned - self.cleared

    def state(self, period):
        return {**asdict(self), "earned": self.earned, "advance": self.advance,
                "receivable": self.receivable,
                "overdue": period >= self.due_period and not self.closed
                and (self.delivered < self.quantity or self.receivable > ZERO)}


class ContractBook:
    def __init__(self):
        self.contracts = {}
        self.journal = []
        self.documents = set()

    def load_opening(self, rows, period, mode, owner_ids):
        """Import a current actual contract register without rebooking history.

        Historical document identities are retained for future duplicate
        rejection. Cumulative payments already cleared into operating capital
        are NOT new revenue; only outstanding advances are segregated cash.
        """
        need(type(rows) is list and len(rows)<=10000,"invalid opening contract register")
        for row in rows:
            src=evidence(row["source"],period,mode)
            need(src["period"]==period and AuthorityClass(src["authority"]) in ACTUAL_AUTHORITIES
                 and (mode=="replay" or EvidenceLayer(src["layer"])==EvidenceLayer.CURRENT_ACTUAL),
                 "opening contracts require current actual balance evidence")
            cid=label(row["id"]); seller=label(row["seller"]); buyer=label(row["buyer"])
            need(cid not in self.contracts and seller in owner_ids and buyer not in owner_ids,
                 "duplicate or nonexternal opening contract")
            label(row["agreement"]);label(row["price_authority"])
            c=Contract(cid,seller,buyer,label(row["family"]),label(row["unit"]),
                       num(row["quantity"],positive=True),money(row["unit_price"],"opening unit price"),
                       integer(row["due_period"],"opening due period"),
                       num(row["delivered"]),num(row["rejected"]),money(row["received"]),
                       money(row["refunded"]),money(row["cleared"]),boolean(row["closed"],"opening closed"))
            value=money(str(c.quantity*c.unit_price),"contract value")
            need(c.delivered<=c.quantity and c.refunded<=c.received and c.advance>=ZERO
                 and c.receivable>=ZERO and c.received-c.refunded<=value,
                 "opening contract balances do not reconcile")
            if c.closed:
                need(c.advance==ZERO and c.receivable==ZERO,"closed contract has unresolved balances")
                if c.delivered!=c.quantity:label(row["cancellation_authority"])
            docs=row["documents"]
            need(type(docs) is list and len(docs)<=10000,"opening contract documents required")
            kinds=set()
            for doc in docs:
                need(type(doc) is dict and set(doc)=={"kind","reference"} and doc["kind"] in
                     {"payment","delivery","quality","refund"},"invalid opening contract document")
                self.document(doc["kind"],doc["reference"]);kinds.add(doc["kind"])
            need((not c.received or "payment" in kinds) and (not c.refunded or "refund" in kinds)
                 and (not (c.delivered or c.rejected) or {"delivery","quality"}<=kinds),
                 "opening contract missing original receipt identities")
            self.contracts[cid]=c

    def document(self, kind, reference):
        key = (kind, label(reference))
        need(key not in self.documents, "duplicate contract source receipt")
        self.documents.add(key)

    def add(self, e, period, owner_ids):
        cid = label(e["contract_id"])
        need(cid not in self.contracts, "duplicate contract")
        seller, buyer = label(e["seller"]), label(e["buyer"])
        need(seller in owner_ids and buyer not in owner_ids, "not an external contract")
        label(e["agreement"]); label(e["price_authority"])
        self.contracts[cid] = Contract(
            cid, seller, buyer, label(e["family"]), label(e["unit"]),
            num(e["quantity"], positive=True), money(e["unit_price"], "unit price"),
            integer(e["due_period"], "due period", period))
        # Committed commercial value must be representable in exact cents.
        money(str(self.contracts[cid].quantity * self.contracts[cid].unit_price))
        return self.contracts[cid]

    def get(self, e):
        cid = label(e["contract_id"])
        need(cid in self.contracts, "unknown contract")
        c = self.contracts[cid]
        need(not c.closed, "contract already closed")
        return c

    def post(self, c, event_id, kind, entries):
        if not entries:
            return
        need(sum((a for _, a in entries), ZERO) == ZERO, "unbalanced contract journal")
        self.journal.append({"event_id": event_id, "contract_id": c.id,
                             "seller": c.seller, "kind": kind, "postings": [
                                 {"account": account, "amount": amount}
                                 for account, amount in entries if amount != ZERO]})

    def clear(self, c, event_id):
        amount = min(c.advance, c.receivable)
        need(amount >= ZERO, "negative contract balance")
        c.cleared += amount
        if amount:
            self.post(c, event_id, "clear_accepted_receivable", [
                ("Assets:OperatingCash", amount), ("Assets:EscrowCash", -amount),
                ("Liabilities:CustomerAdvances", amount), ("Assets:Receivable", -amount)])
        return amount

    def pay(self, e):
        c = self.get(e)
        amount = money(e["amount"])
        need(amount > ZERO, "empty payment")
        self.document("payment", e["payment_receipt"])
        need(c.received - c.refunded + amount <= c.quantity * c.unit_price,
             "payment exceeds contract value")
        c.received += amount
        self.post(c, e["id"], "receive_payment", [
            ("Assets:EscrowCash", amount), ("Liabilities:CustomerAdvances", -amount)])
        return self.clear(c, e["id"])

    def delivery(self, e, lot, cut):
        c = self.get(e)
        need(lot.owner == c.seller and lot.family == c.family and lot.unit == c.unit
             and e["unit"] == c.unit, "wrong contract stock identity")
        need(not lot.living and lot.release in {"C0", "C1", "C2"} and lot.grade != "G0",
             "stock not released for external delivery")
        if lot.release == "C2":
            label(e["buyer_authorization"])
        self.document("delivery", e["delivery_receipt"]); self.document("quality", e["quality_receipt"])
        accepted = num(e["accepted"])
        rejected = num(e["rejected"])
        need(accepted + rejected > ZERO and accepted + rejected <= c.quantity - c.delivered,
             "delivery exceeds remaining order or empty")
        need(accepted + rejected <= lot.available, "attempted delivery exceeds free stock")
        if rejected:
            # Rejected goods remain in seller custody under quarantine. A distinct
            # assay/reclassification or discard must account for their disposition.
            need(e.get("rejected_disposition") == "returned_to_seller",
                 "rejected goods require explicit return; loss is separate")
        amount = money(str(accepted * c.unit_price))
        if accepted or rejected:
            cut(accepted, rejected)
        c.delivered += accepted
        c.rejected += rejected
        if amount:
            self.post(c, e["id"], "accepted_delivery", [
                ("Assets:Receivable", amount), ("Income:AcceptedSales", -amount)])
        return accepted, rejected, self.clear(c, e["id"])

    def refund(self, e):
        c = self.get(e)
        amount = money(e["amount"])
        self.document("refund", e["refund_receipt"])
        need(ZERO < amount <= c.advance, "refund exceeds unearned customer advance")
        c.refunded += amount
        self.post(c, e["id"], "refund_advance", [
            ("Liabilities:CustomerAdvances", amount), ("Assets:EscrowCash", -amount)])

    def close(self, e):
        c = self.get(e)
        need(c.receivable == ZERO and c.advance == ZERO, "contract has unresolved financial balances")
        if c.delivered != c.quantity:
            need(boolean(e.get("cancel_remaining"), "cancel_remaining"), "undelivered contract")
            label(e["cancellation_authority"])
        c.closed = True

    def snapshot(self, period):
        return [c.state(period) for c in self.contracts.values()]
