"""Create and review a Deal ↔ Opportunity plan before any write."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import stat
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

from .api import ApiError, ConnectWise, HubSpot, JsonTransport
from .planner import amount, clean, close_date, plan


HS_FIELDS = {"name": "dealname", "close_date": "closedate", "stage": "dealstage",
             "amount": "amount", "cw_mrr": "cw_mrr", "cw_arr": "cw_arr",
             "cw_one_time_total": "cw_one_time_total"}
CW_FIELDS = {"name": "name", "close_date": "expectedCloseDate", "stage": "status"}
CUSTOM_REVENUE_FIELDS = {"cw_mrr", "cw_arr", "cw_one_time_total"}


def read_json(path: str):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write_json(path: str, value):
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(destination.name + ".tmp")
    temporary.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    temporary.chmod(stat.S_IRUSR | stat.S_IWUSR)
    temporary.replace(destination)


def file_hash(path: str) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def clients():
    transport = JsonTransport()
    return (HubSpot(os.getenv("HUBSPOT_TOKEN", ""), transport),
            ConnectWise(os.getenv("CW_BASE_URL", ""), os.getenv("CW_COMPANY", ""),
                        os.getenv("CW_PUBLIC_KEY", ""), os.getenv("CW_PRIVATE_KEY", ""),
                        os.getenv("CW_CLIENT_ID", ""), transport))


def make_plan(args, pair=None):
    links = read_json(args.links)
    stages = read_json(args.stages)
    if not isinstance(links, list) or not isinstance(stages, list):
        raise ValueError("links and stages must be JSON arrays")
    if bool(args.hubspot_json) != bool(args.connectwise_json):
        raise ValueError("provide both fixture files or neither")
    if args.hubspot_json:
        deals, opportunities = read_json(args.hubspot_json), read_json(args.connectwise_json)
        mode = "fixture"
    else:
        hs, cw = pair or clients()
        deals = [hs.deal(str(link["hubspot_id"]), include_custom_revenue=link.get("sync_custom_revenue") is True)
                 for link in links]
        opportunities = []
        for link in links:
            opportunity_id = link["connectwise_id"]
            item = cw.opportunity(opportunity_id)
            item["quoteLines"] = cw.quote_products(opportunity_id)
            opportunities.append(item)
        mode = "live"
    if not isinstance(deals, list) or not isinstance(opportunities, list):
        raise ValueError("deal and opportunity inputs must be JSON arrays")
    result = plan(deals, opportunities, links, stages)
    report = {"schema": 2, "mode": mode, "created_at": datetime.now(timezone.utc).isoformat(),
              "links_sha256": file_hash(args.links), **result}
    write_json(args.output, report)
    print(f"Wrote {args.output}: {report['summary']}")
    if mode == "fixture":
        print("Fixture plan cannot be applied to a tenant.")
    return 0


def current_value(system: str, field: str, record: dict, stages: list[dict]):
    if system == "hubspot":
        if field not in HS_FIELDS:
            raise ValueError(f"unsupported HubSpot field: {field}")
        raw = (record.get("properties") or {}).get(HS_FIELDS[field])
    elif system == "connectwise":
        if field not in CW_FIELDS:
            raise ValueError(f"unsupported ConnectWise field: {field}")
        raw = record.get(CW_FIELDS[field])
        if field == "stage":
            status_id = raw.get("id") if isinstance(raw, dict) else None
            mapping = {row["connectwise_id"]: row["hubspot"] for row in stages}
            if status_id not in mapping:
                raise ValueError("ConnectWise status changed or is unmapped")
            return mapping[status_id]
    else:
        raise ValueError(f"unsupported system: {system}")
    if field == "close_date":
        return close_date(raw)
    if field in ("amount", "cw_mrr", "cw_arr", "cw_one_time_total"):
        return amount(raw)
    return clean(raw)


def apply_plan(args, pair=None):
    if not args.commit:
        raise ValueError("apply requires --commit after reviewing the plan")
    report = read_json(args.plan)
    if report.get("schema") != 2 or report.get("mode") != "live":
        raise ValueError("only a live deal plan made by this version can be applied")
    if report.get("links_sha256") != file_hash(args.links):
        raise ValueError("links changed since planning; create a new plan")
    decisions = report.get("decisions")
    if not isinstance(decisions, list) or any(item.get("status") == "review" for item in decisions):
        raise ValueError("plan has unresolved records; review them and create a new plan")
    stages = report.get("stage_map")
    if not isinstance(stages, list):
        raise ValueError("plan is missing stage mappings")
    hs, cw = pair or clients()
    grouped = defaultdict(dict)
    for decision in decisions:
        for op in decision.get("operations", []):
            system, record_id, field = op["system"], op["id"], op["field"]
            key = (system, record_id)
            if field in grouped[key]:
                raise ValueError("plan repeats a field update")
            grouped[key][field] = op
    # Check every target before the first write. The two services cannot make a
    # cross-system transaction, so later failures are recorded in the audit.
    for (system, record_id), changes in grouped.items():
        record = (hs.deal(str(record_id), include_custom_revenue=bool(CUSTOM_REVENUE_FIELDS & changes.keys()))
                  if system == "hubspot" else cw.opportunity(int(record_id)))
        for field, op in changes.items():
            if current_value(system, field, record, stages) != op["before"]:
                raise ValueError(f"{system} record {record_id} changed since planning: {field}")
            if not isinstance(op["after"], str) or not op["after"]:
                raise ValueError("plan contains a blank or invalid proposed value")
    audit_path = Path(args.audit)
    audit_path.parent.mkdir(parents=True, exist_ok=True)
    with audit_path.open("a", encoding="utf-8") as audit:
        for (system, record_id), changes in grouped.items():
            entry = {"at": datetime.now(timezone.utc).isoformat(),
                     "system": system, "record_id": record_id, "fields": sorted(changes)}
            try:
                if system == "hubspot":
                    payload = {HS_FIELDS[field]: op["after"] for field, op in changes.items()}
                    hs.patch_deal(str(record_id), payload)
                else:
                    lookup = {row["hubspot"]: row["connectwise_id"] for row in stages}
                    payload = {CW_FIELDS[field]: ({"id": lookup[op["after"]]} if field == "stage"
                                                  else op["after"])
                               for field, op in changes.items()}
                    cw.patch_opportunity(int(record_id), payload)
                entry["result"] = "applied"
            except Exception as exc:
                entry["result"] = "failed"
                entry["error"] = type(exc).__name__
                audit.write(json.dumps(entry) + "\n")
                audit.flush()
                raise
            audit.write(json.dumps(entry) + "\n")
            audit.flush()
    # Advance the shadow only after all writes complete. On a partial failure,
    # the audit shows what happened and the old shadow keeps conflicts visible.
    links = read_json(args.links)
    shadows = {item["hubspot_id"]: item.get("next_shadow") for item in decisions}
    for link in links:
        if shadows.get(str(link["hubspot_id"])) is not None:
            link["last_synced"] = shadows[str(link["hubspot_id"])]
    write_json(args.links, links)
    print(f"Applied {len(grouped)} record updates; audit: {audit_path}")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(prog="h2cw", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    planning = commands.add_parser("plan", help="create a reviewable sync plan")
    planning.add_argument("--hubspot-json", help="local HubSpot deal fixture array")
    planning.add_argument("--connectwise-json", help="local opportunity fixture array")
    planning.add_argument("--links", required=True, help="explicit one-to-one ID links")
    planning.add_argument("--stages", required=True, help="HubSpot stage to ConnectWise status map")
    planning.add_argument("--output", default="plans/deal-plan.json")
    applying = commands.add_parser("apply", help="apply a reviewed live plan")
    applying.add_argument("plan")
    applying.add_argument("--links", required=True)
    applying.add_argument("--commit", action="store_true")
    applying.add_argument("--audit", default="audit/deal-sync.jsonl")
    args = parser.parse_args(argv)
    try:
        return make_plan(args) if args.command == "plan" else apply_plan(args)
    except (ApiError, ValueError, KeyError, OSError, json.JSONDecodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
