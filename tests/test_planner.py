import unittest

from h2cw.planner import plan


STAGES = [{"hubspot": "open", "connectwise_id": 1},
          {"hubspot": "won", "connectwise_id": 2}]


def deal(name="Old", stage="open", amount="120.00", close="2027-01-01", currency="USD"):
    return {"id": "10", "properties": {"dealname": name, "dealstage": stage,
                                      "amount": amount, "closedate": close,
                                      "hs_currency_code": currency}}


def opportunity(name="Old", stage=1, close="2027-01-01", currency="USD", lines=None):
    return {"id": 20, "name": name, "status": {"id": stage},
            "expectedCloseDate": close, "currency": currency,
            "quoteLines": lines if lines is not None else [
                {"kind": "recurring", "quantity": 1, "unitPrice": 10,
                 "billingCycle": "monthly", "termMonths": 12}]}


LINK = {"hubspot_id": "10", "connectwise_id": 20,
        "last_synced": {"name": "Old", "close_date": "2027-01-01", "stage": "open"}}


class PlannerTests(unittest.TestCase):
    def result(self, h=None, c=None, link=None):
        return plan([h or deal()], [c or opportunity()], [link or LINK], STAGES)["decisions"][0]

    def test_hubspot_name_flows_to_connectwise(self):
        result = self.result(h=deal(name="New"))
        self.assertEqual(result["status"], "update")
        self.assertIn({"system": "connectwise", "id": 20, "field": "name",
                       "before": "Old", "after": "New"}, result["operations"])

    def test_connectwise_name_flows_to_hubspot(self):
        result = self.result(c=opportunity(name="New"))
        self.assertIn({"system": "hubspot", "id": "10", "field": "name",
                       "before": "Old", "after": "New"}, result["operations"])

    def test_stage_flows_both_directions(self):
        self.assertIn("connectwise", [op["system"] for op in self.result(h=deal(stage="won"))["operations"]])
        self.assertIn("hubspot", [op["system"] for op in self.result(c=opportunity(stage=2))["operations"]])

    def test_both_sides_changed_is_conflict(self):
        result = self.result(h=deal(name="HubSpot edit"), c=opportunity(name="PSA edit"))
        self.assertEqual(result["status"], "review")
        self.assertTrue(any("both systems changed" in reason for reason in result["reasons"]))

    def test_amount_only_flows_from_cpq(self):
        result = self.result(h=deal(amount="1.00"))
        money_ops = [op for op in result["operations"] if op["field"] == "amount"]
        self.assertEqual(len(money_ops), 1)
        self.assertEqual(money_ops[0]["system"], "hubspot")
        self.assertEqual(money_ops[0]["after"], "120.00")

    def test_currency_mismatch_blocks_record(self):
        result = self.result(h=deal(currency="CAD"))
        self.assertEqual(result["status"], "review")
        self.assertIn("revenue: currency mismatch", result["reasons"])

    def test_missing_currency_blocks_record(self):
        result = self.result(h=deal(currency=""))
        self.assertEqual(result["status"], "review")
        self.assertIn("revenue: currency is missing", result["reasons"])

    def test_invalid_quote_blocks_record(self):
        result = self.result(c=opportunity(lines=[]))
        self.assertEqual(result["status"], "review")
        self.assertTrue(any("no lines" in reason for reason in result["reasons"]))

    def test_unmapped_stage_blocks_record(self):
        result = self.result(c=opportunity(stage=99))
        self.assertEqual(result["status"], "review")

    def test_duplicate_link_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "one-to-one"):
            plan([deal()], [opportunity()], [LINK, LINK], STAGES)


if __name__ == "__main__":
    unittest.main()
