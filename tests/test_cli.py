import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from h2cw.cli import apply_plan, file_hash


class FakeHubSpot:
    def __init__(self, record):
        self.record = record
        self.writes = []

    def deal(self, deal_id, include_custom_revenue=False):
        return self.record

    def patch_deal(self, deal_id, values):
        self.writes.append((deal_id, values))


class FakeConnectWise:
    def __init__(self, record):
        self.record = record
        self.writes = []

    def opportunity(self, opportunity_id):
        return self.record

    def patch_opportunity(self, opportunity_id, values):
        self.writes.append((opportunity_id, values))


class CliTests(unittest.TestCase):
    def setup_plan(self, folder, mode="live"):
        links = folder / "links.json"
        links.write_text(json.dumps([{"hubspot_id": "10", "connectwise_id": 20,
                                      "last_synced": {"name": "Old", "close_date": "2027-01-01", "stage": "open"}}]))
        report = {"schema": 2, "mode": mode, "links_sha256": file_hash(str(links)),
                  "stage_map": [{"hubspot": "open", "connectwise_id": 1},
                                {"hubspot": "won", "connectwise_id": 2}],
                  "decisions": [{"hubspot_id": "10", "connectwise_id": 20,
                                 "status": "update", "next_shadow": {"name": "New", "close_date": "2027-01-01", "stage": "open"},
                                 "operations": [{"system": "connectwise", "id": 20, "field": "name", "before": "Old", "after": "New"},
                                                {"system": "hubspot", "id": "10", "field": "amount", "before": "120.00", "after": "240.00"}]}]}
        path = folder / "plan.json"
        path.write_text(json.dumps(report))
        args = SimpleNamespace(plan=str(path), links=str(links), commit=True, audit=str(folder / "audit.jsonl"))
        clients = (FakeHubSpot({"id": "10", "properties": {"amount": "120.00"}}),
                   FakeConnectWise({"id": 20, "name": "Old", "status": {"id": 1}}))
        return args, clients

    def test_example_fixture_plan(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(__file__).resolve().parents[1]
            output = Path(temp) / "plan.json"
            command = [sys.executable, "-m", "h2cw", "plan", "--hubspot-json", str(root / "examples/hubspot-deals.json"),
                       "--connectwise-json", str(root / "examples/connectwise-opportunities.json"),
                       "--links", str(root / "examples/links.json"), "--stages", str(root / "examples/stages.json"),
                       "--output", str(output)]
            run = subprocess.run(command, cwd=root, capture_output=True, text=True)
            self.assertEqual(run.returncode, 0, run.stderr)
            report = json.loads(output.read_text())
            self.assertEqual(report["summary"], {"update": 2, "review": 1})
            self.assertEqual(report["decisions"][0]["revenue"]["mrr"], "100.00")

    def test_fixture_plan_cannot_apply(self):
        with tempfile.TemporaryDirectory() as temp:
            args, clients = self.setup_plan(Path(temp), mode="fixture")
            with self.assertRaisesRegex(ValueError, "only a live"):
                apply_plan(args, clients)

    def test_stale_hubspot_blocks_both_writes(self):
        with tempfile.TemporaryDirectory() as temp:
            args, clients = self.setup_plan(Path(temp))
            clients[0].record["properties"]["amount"] = "999.00"
            with self.assertRaisesRegex(ValueError, "changed since planning"):
                apply_plan(args, clients)
            self.assertEqual(clients[0].writes, [])
            self.assertEqual(clients[1].writes, [])

    def test_success_advances_shadow_and_audits(self):
        with tempfile.TemporaryDirectory() as temp:
            args, clients = self.setup_plan(Path(temp))
            self.assertEqual(apply_plan(args, clients), 0)
            self.assertEqual(clients[0].writes, [("10", {"amount": "240.00"})])
            self.assertEqual(clients[1].writes, [(20, {"name": "New"})])
            self.assertEqual(json.loads(Path(args.links).read_text())[0]["last_synced"]["name"], "New")
            self.assertEqual(len(Path(args.audit).read_text().splitlines()), 2)


if __name__ == "__main__":
    unittest.main()
