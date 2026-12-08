import io
import unittest
from urllib.error import HTTPError

from h2cw.api import ApiError, ConnectWise, HubSpot, JsonTransport


class FakeTransport:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def request(self, method, url, headers, body=None):
        self.calls.append((method, url, headers, body))
        return self.responses.pop(0)


class FakeResponse:
    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def read(self):
        return b'{"ok":true}'


class ApiTests(unittest.TestCase):
    def test_hubspot_deal_read_and_patch(self):
        transport = FakeTransport([{"id": "7", "properties": {}}, {"id": "7"}])
        client = HubSpot("secret", transport)
        self.assertEqual(client.deal("7")["id"], "7")
        client.patch_deal("7", {"amount": "500.00"})
        self.assertIn("/crm/v3/objects/deals/7", transport.calls[0][1])
        self.assertIn("dealstage", transport.calls[0][1])
        self.assertNotIn("cw_mrr", transport.calls[0][1])
        self.assertEqual(transport.calls[1][3], {"properties": {"amount": "500.00"}})

    def test_custom_revenue_properties_are_requested_only_when_enabled(self):
        transport = FakeTransport([{"id": "7", "properties": {}}])
        HubSpot("secret", transport).deal("7", include_custom_revenue=True)
        self.assertIn("cw_mrr", transport.calls[0][1])

    def test_connectwise_opportunity_and_products(self):
        transport = FakeTransport([{"id": 42}, [{"quantity": 1}], {"id": 42}])
        client = ConnectWise("https://example.test/v4_6_release/apis/3.0", "org", "pub", "priv", "cid", transport)
        self.assertEqual(client.opportunity(42)["id"], 42)
        self.assertEqual(client.quote_products(42), [{"quantity": 1}])
        client.patch_opportunity(42, {"status": {"id": 2}})
        self.assertIn("/sales/opportunities/42/products", transport.calls[1][1])
        self.assertEqual(transport.calls[2][3], [{"op": "replace", "path": "/status", "value": {"id": 2}}])

    def test_http_connectwise_base_is_refused(self):
        with self.assertRaisesRegex(ValueError, "HTTPS"):
            ConnectWise("http://example.test/api", "org", "pub", "priv", "cid", FakeTransport([]))

    def test_retry_after_rate_limit(self):
        errors = [HTTPError("https://example.test", 429, "slow", {"Retry-After": "2"}, io.BytesIO())]
        sleeps = []

        def opener(request, timeout):
            if errors:
                raise errors.pop()
            return FakeResponse()

        self.assertEqual(JsonTransport(opener, sleeps.append).request("GET", "https://example.test", {}), {"ok": True})
        self.assertEqual(sleeps, [2.0])

    def test_malformed_opportunity_is_rejected(self):
        client = ConnectWise("https://example.test", "org", "pub", "priv", "cid", FakeTransport([{"id": 99}]))
        with self.assertRaises(ApiError):
            client.opportunity(42)


if __name__ == "__main__":
    unittest.main()
