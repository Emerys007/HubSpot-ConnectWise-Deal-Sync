"""Three-way deal reconciliation with CPQ-owned revenue."""

from __future__ import annotations

from collections import Counter
from datetime import date, datetime

from .revenue import money, number, summarize


def clean(value: object) -> str:
    return " ".join(str(value or "").split())


def close_date(value: object) -> str:
    if not value:
        return ""
    text = str(value).strip().replace("Z", "+00:00")
    try:
        return (datetime.fromisoformat(text).date() if "T" in text else date.fromisoformat(text)).isoformat()
    except ValueError:
        raise ValueError(f"invalid close date: {value!r}") from None


def amount(value: object) -> str:
    return "" if value in (None, "") else money(number(value, "deal amount"))


def choice(field: str, hubspot: str, connectwise: str, base: str | None,
           hubspot_id: str, connectwise_id: int) -> tuple[list[dict], str | None]:
    """Return one direction only when the other side still matches the shadow."""
    if hubspot == connectwise:
        return [], None
    if base is None:
        return [], f"{field}: no last-synced value to resolve the difference"
    if hubspot == base and connectwise != base:
        if not connectwise:
            return [], f"{field}: blank ConnectWise value needs review"
        return [{"system": "hubspot", "id": hubspot_id, "field": field,
                 "before": hubspot, "after": connectwise}], None
    if connectwise == base and hubspot != base:
        if not hubspot:
            return [], f"{field}: blank HubSpot value needs review"
        return [{"system": "connectwise", "id": connectwise_id, "field": field,
                 "before": connectwise, "after": hubspot}], None
    return [], f"{field}: both systems changed since the last sync"


def plan(hubspot_deals: list[dict], opportunities: list[dict], links: list[dict],
         stage_map: list[dict] | None = None) -> dict:
    stage_map = stage_map or []
    hs_to_cw = {str(row["hubspot"]): int(row["connectwise_id"]) for row in stage_map}
    cw_to_hs = {int(row["connectwise_id"]): str(row["hubspot"]) for row in stage_map}
    if len(hs_to_cw) != len(stage_map) or len(cw_to_hs) != len(stage_map):
        raise ValueError("stage mapping must be one-to-one")
    hs = {str(row["id"]): row for row in hubspot_deals}
    cw = {row["id"]: row for row in opportunities}
    if len(hs) != len(hubspot_deals) or len(cw) != len(opportunities):
        raise ValueError("duplicate deal or opportunity ID")
    decisions = []
    seen_hs, seen_cw = set(), set()
    for link in sorted(links, key=lambda item: str(item.get("hubspot_id", ""))):
        hs_id = str(link.get("hubspot_id", ""))
        cw_id = link.get("connectwise_id")
        if not hs_id or not isinstance(cw_id, int) or cw_id < 1:
            raise ValueError("each link needs a HubSpot ID and a positive ConnectWise ID")
        if hs_id in seen_hs or cw_id in seen_cw:
            raise ValueError("one-to-one ID links are required")
        seen_hs.add(hs_id)
        seen_cw.add(cw_id)
        if hs_id not in hs or cw_id not in cw:
            decisions.append({"hubspot_id": hs_id, "connectwise_id": cw_id,
                              "status": "review", "reasons": ["linked record is missing"],
                              "operations": []})
            continue
        hp = hs[hs_id].get("properties") or {}
        op = cw[cw_id]
        shadow = link.get("last_synced") or {}
        operations, reasons = [], []
        fields = [
            ("name", clean(hp.get("dealname")), clean(op.get("name")),
             clean(shadow["name"]) if "name" in shadow else None),
            ("close_date", close_date(hp.get("closedate")),
             close_date(op.get("expectedCloseDate")),
             close_date(shadow["close_date"]) if "close_date" in shadow else None),
        ]
        for field, hvalue, cvalue, base in fields:
            moves, warning = choice(field, hvalue, cvalue, base, hs_id, cw_id)
            operations.extend(moves)
            if warning:
                reasons.append(warning)
        hs_stage = clean(hp.get("dealstage"))
        cw_status = op.get("status") or {}
        cw_status_id = cw_status.get("id") if isinstance(cw_status, dict) else None
        if hs_stage not in hs_to_cw or cw_status_id not in cw_to_hs:
            reasons.append("stage: unmapped HubSpot stage or ConnectWise status")
        else:
            stage_moves, warning = choice("stage", hs_stage, cw_to_hs[cw_status_id],
                                          clean(shadow["stage"]) if "stage" in shadow else None,
                                          hs_id, cw_id)
            operations.extend(stage_moves)
            if warning:
                reasons.append(warning)
        revenue = None
        hs_currency = clean(hp.get("hs_currency_code"))
        cw_currency = clean(op.get("currency"))
        if not hs_currency or not cw_currency:
            reasons.append("revenue: currency is missing")
        elif hs_currency != cw_currency:
            reasons.append("revenue: currency mismatch")
        else:
            try:
                revenue = summarize(op.get("quoteLines"))
                current = amount(hp.get("amount"))
                if current != revenue["deal_amount"]:
                    operations.append({"system": "hubspot", "id": hs_id,
                                       "field": "amount", "before": current,
                                       "after": revenue["deal_amount"]})
                if link.get("sync_custom_revenue") is True:
                    for field, metric in (("cw_mrr", "mrr"), ("cw_arr", "arr"),
                                          ("cw_one_time_total", "one_time")):
                        current = amount(hp.get(field))
                        if current != revenue[metric]:
                            operations.append({"system": "hubspot", "id": hs_id,
                                               "field": field, "before": current,
                                               "after": revenue[metric]})
            except ValueError as exc:
                reasons.append(f"revenue: {exc}")
        next_shadow = None
        if not reasons:
            next_shadow = {
                "name": next((move["after"] for move in operations if move["field"] == "name"), fields[0][1]),
                "close_date": next((move["after"] for move in operations if move["field"] == "close_date"), fields[1][1]),
                "stage": next((move["after"] for move in operations if move["field"] == "stage"), hs_stage),
            }
        decisions.append({"hubspot_id": hs_id, "connectwise_id": cw_id,
                          "status": "review" if reasons else ("update" if operations else "unchanged"),
                          "reasons": reasons, "revenue": revenue,
                          "operations": operations, "next_shadow": next_shadow})
    return {"stage_map": stage_map,
            "summary": dict(Counter(item["status"] for item in decisions)),
            "decisions": decisions}
