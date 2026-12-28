"""Optional fail-closed material-family registry for industrial receipts.

Use with a separately authorized private source export. Taxonomy alone is
not evidence of inventory or supply; unknown families remain blocked. No
built-in campaign names, quantities, prices, or source connectors.
"""
from .materials import label, need, evidence, FLOWS, RANK


class MaterialRegistry:
    def __init__(self, rows, period, mode):
        need(isinstance(rows, list) and bool(rows), "explicit nonempty material registry required")
        self.rows = {}
        for row in rows:
            family = label(row["family"])
            need(family not in self.rows, "duplicate material registry family")
            status = row["status"]
            need(status in {"qualified", "unavailable"}, "unrecognized registry status")
            if status == "qualified":
                evidence(row["source"], period, mode)
                for key, known in (("owners", None), ("sites", None), ("units", None),
                                   ("flows", FLOWS), ("grades", {"G0","G1","G2","G3","G4"}),
                                   ("releases", RANK)):
                    vals = row[key]
                    need(isinstance(vals,list) and vals and len(vals)==len(set(vals)),
                         f"missing or duplicate registry {key}")
                    for val in vals:
                        label(val)
                        need(known is None or val in known, f"invalid registry {key}")
                label(row["qualification"])
            else:
                label(row["reason"])
            self.rows[family] = row

    def validate(self, lot):
        row = self.rows.get(lot.family)
        need(row is not None and row["status"] == "qualified",
             f"material family unavailable or unmapped: {lot.family}")
        # Quarantine of a rejected/held lot is always allowed as a more restrictive
        # classification; no new family, owner, site, or unit can be fabricated.
        for key, value in (("owners",lot.owner),("sites",lot.site),("units",lot.unit),
                           ("flows",lot.flow)):
            need(value in row[key], f"material registry {key} mismatch: {lot.family}")
        if lot.release != "Q":
            need(lot.grade in row["grades"] and lot.release in row["releases"],
                 f"material registry grade/release mismatch: {lot.family}")

    def coverage(self):
        return {"qualified_count":sum(r["status"]=="qualified" for r in self.rows.values()),
                "unavailable_count":sum(r["status"]=="unavailable" for r in self.rows.values()),
                "unavailable":[{"family":f,"reason":r["reason"]} for f,r in self.rows.items()
                               if r["status"]=="unavailable"],
                "external_sources_authenticated":False}
