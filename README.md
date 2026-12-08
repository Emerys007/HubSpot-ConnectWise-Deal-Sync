# HubSpot ↔ ConnectWise Deal Sync

A review-first Deal ↔ Opportunity integration for MSP sales teams. Sales can update a deal in HubSpot while operations works the corresponding opportunity in ConnectWise PSA. The sync plans changes in either direction for the name, expected close date, and configured stage/status mapping. ConnectWise/CPQ remains authoritative for quote lines and the deal amount; revenue never writes from HubSpot back into CPQ.

HubSpot's [ConnectWise PSA Data Sync app](https://ecosystem.hubspot.com/marketplace/listing/connectwise-manage-data-sync) already advertises two-way Opportunity ↔ Deal record syncing. This project addresses more specific control problems. A review on that listing reports one-way Deal Stage/Status behavior and missing deal line items in that customer's setup. Those observations motivate explicit per-field direction, conflict checks, and a CPQ-owned revenue path; they are not a claim that the existing app cannot sync deals at all.

## Working slice

- Explicit one-to-one HubSpot Deal ↔ ConnectWise Opportunity links. It will not guess pairs from names.
- Three-way comparison against the last synchronized name, close date, and stage. A change on one side is proposed for the other; simultaneous divergent edits go to review.
- Configured stage/status map. An unknown stage or status blocks the record instead of guessing.
- CPQ quote-line calculator for one-time, monthly, quarterly, semiannual, and annual charges. It calculates MRR, ARR, one-time revenue, and total contract value using decimal arithmetic. Unknown billing cycles, incomplete terms, and currency mismatches are held for review.
- The quote total can update HubSpot `amount`. Optional `cw_mrr`, `cw_arr`, and `cw_one_time_total` properties can also be updated when those custom properties exist in the portal. No revenue operation targets ConnectWise.
- A JSON plan, stale-value preflight, explicit `--commit` gate, and audit log. A fixture plan can never be applied to a live tenant.

This is an active project, not a completed commercial connector. The offline plan and tests work. Live tenant behavior, ConnectWise quote-product field adaptation, webhook ingestion, creation of missing deal pairs, and the eventual deployment flow remain to be verified and built. The raw ConnectWise product endpoint may use tenant-specific fields; the planner will hold revenue for review until those records are adapted to the documented quote-line shape below.

## Local demo

Python 3.10+ with no runtime dependencies:

```sh
python3 -m h2cw plan \
  --hubspot-json examples/hubspot-deals.json \
  --connectwise-json examples/connectwise-opportunities.json \
  --links examples/links.json --stages examples/stages.json \
  --output plans/demo.json
python3 -m unittest discover -s tests -v
```

Open `plans/demo.json`. The sample includes a ConnectWise-to-HubSpot name change and revenue update, a HubSpot-to-ConnectWise name change, and a divergent edit that must be reviewed. The fixture plan cannot be applied.

## Quote line shape

The revenue calculator accepts normalized CPQ lines like:

```json
{"kind":"recurring","quantity":"2","unitPrice":"90.00","billingCycle":"quarterly","termMonths":12}
```

`kind` is `recurring` or `one_time`. A recurring line needs a supported `billingCycle` and a whole-month `termMonths` divisible by that cycle's months. `unitPrice` is the charge per unit per billing cycle. One-time lines use quantity and unit price. The project does not assume that a raw ConnectWise product record already has this exact shape; the live adapter must be checked against a real tenant before enabling writes.

## Live planning, after tenant setup

Set `HUBSPOT_TOKEN`, `CW_BASE_URL`, `CW_COMPANY`, `CW_PUBLIC_KEY`, `CW_PRIVATE_KEY`, and `CW_CLIENT_ID` in a local secrets manager or shell. `CW_BASE_URL` must be an HTTPS PSA REST root ending in `/v4_6_release/apis/3.0`. Keep the real `links.json`, stage map, plans, and audit logs outside the repository; these may contain customer data. The `.gitignore` excludes the default `plans/` and `audit/` directories.

```sh
python3 -m h2cw plan --links /secure/links.json --stages /secure/stages.json --output plans/live.json
# Review each operation and resolve every review item first.
python3 -m h2cw apply plans/live.json --links /secure/links.json --commit --audit audit/live.jsonl
```

`apply` refuses plans with unresolved records and checks every target value before its first write. HubSpot and ConnectWise cannot share a transaction: a later API error can leave earlier writes committed. The audit log records each result. After a fully successful run, the link file's last-synced values advance. Never retry a partially applied plan blindly.

## Roadmap

1. Validate ConnectWise product and forecast payloads from a permitted test tenant, then add a field adapter with saved contract tests.
2. Verify HubSpot custom revenue properties and ConnectWise status patch behavior before a live write.
3. Add paired-record creation and a reconciliation screen for conflicts and missing links.
4. Add authenticated callbacks and periodic reconciliation to replace manual snapshot runs.
5. Exercise failure recovery and idempotency against tenant sandboxes.

## Rights

Copyright © 2026 Joel Katako Anansambi. All rights reserved. This repository is source-visible for evaluation, but it is not offered under an open-source license. Contact the owner for commercial licensing. GitHub's terms still permit viewing and forking public repositories through GitHub.
