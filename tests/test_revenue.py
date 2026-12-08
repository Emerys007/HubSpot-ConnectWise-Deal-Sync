import unittest

from h2cw.revenue import summarize


class RevenueTests(unittest.TestCase):
    def test_mixed_quote(self):
        result = summarize([
            {"kind": "recurring", "quantity": "2", "unitPrice": "90", "billingCycle": "quarterly", "termMonths": 12},
            {"kind": "one_time", "quantity": 1, "unitPrice": "125"},
        ])
        self.assertEqual(result, {"mrr": "60.00", "arr": "720.00",
                                  "one_time": "125.00", "deal_amount": "845.00"})

    def test_unknown_cycle_is_not_assumed_monthly(self):
        with self.assertRaisesRegex(ValueError, "unknown billing cycle"):
            summarize([{"kind": "recurring", "quantity": 1, "unitPrice": 10,
                        "billingCycle": "bimonthly", "termMonths": 12}])

    def test_incomplete_cycle_is_held(self):
        with self.assertRaisesRegex(ValueError, "whole number of billing cycles"):
            summarize([{"kind": "recurring", "quantity": 1, "unitPrice": 10,
                        "billingCycle": "quarterly", "termMonths": 5}])

    def test_negative_price_is_held(self):
        with self.assertRaisesRegex(ValueError, "nonnegative"):
            summarize([{"kind": "one_time", "quantity": 1, "unitPrice": -10}])

    def test_no_quote_is_held(self):
        with self.assertRaisesRegex(ValueError, "no lines"):
            summarize([])


if __name__ == "__main__":
    unittest.main()
