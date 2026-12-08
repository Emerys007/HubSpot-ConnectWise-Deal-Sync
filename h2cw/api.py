"""Small HTTP clients with bounded retries and explicit pagination."""

from __future__ import annotations

import base64
import json
import time
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.parse import urlsplit
from urllib.request import Request, urlopen


class ApiError(RuntimeError):
    pass


class JsonTransport:
    def __init__(self, opener=urlopen, sleep=time.sleep):
        self.opener = opener
        self.sleep = sleep

    def request(self, method: str, url: str, headers: dict, body: object = None):
        data = None if body is None else json.dumps(body).encode("utf-8")
        request = Request(url, method=method, headers=headers, data=data)
        for attempt in range(4):
            try:
                with self.opener(request, timeout=30) as response:
                    payload = response.read()
                    return json.loads(payload) if payload else None
            except HTTPError as exc:
                if exc.code not in (429, 500, 502, 503, 504) or attempt == 3:
                    raise ApiError(f"{method} failed: HTTP {exc.code}") from None
                delay = exc.headers.get("Retry-After") if exc.headers else None
                try:
                    seconds = min(30, max(0, float(delay))) if delay else 2**attempt
                except ValueError:
                    seconds = 2**attempt
                self.sleep(seconds)
            except (URLError, TimeoutError) as exc:
                if attempt == 3:
                    raise ApiError(f"{method} failed: network unavailable") from exc
                self.sleep(2**attempt)
        raise AssertionError("retry loop exited")


class HubSpot:
    BASE = "https://api.hubapi.com/crm/v3/objects/deals"

    def __init__(self, token: str, transport: JsonTransport):
        if not token:
            raise ValueError("HUBSPOT_TOKEN is required")
        self.transport = transport
        self.headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}

    def deal(self, deal_id: str, include_custom_revenue: bool = False):
        fields = "dealname,closedate,dealstage,amount,hs_currency_code"
        if include_custom_revenue:
            fields += ",cw_mrr,cw_arr,cw_one_time_total"
        query = urlencode({"properties": fields})
        result = self.transport.request("GET", f"{self.BASE}/{quote(deal_id, safe='')}?{query}", self.headers)
        if not isinstance(result, dict) or str(result.get("id")) != str(deal_id):
            raise ApiError("HubSpot returned an invalid deal")
        return result

    def patch_deal(self, deal_id: str, properties: dict):
        return self.transport.request("PATCH", f"{self.BASE}/{quote(deal_id, safe='')}",
                                      {**self.headers, "Content-Type": "application/json"},
                                      {"properties": properties})


class ConnectWise:
    def __init__(self, base_url: str, company: str, public_key: str, private_key: str,
                 client_id: str, transport: JsonTransport):
        if not all((base_url, company, public_key, private_key, client_id)):
            raise ValueError("ConnectWise URL, company, keys, and client ID are required")
        parsed = urlsplit(base_url)
        if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
            raise ValueError("ConnectWise URL must be an HTTPS API root without embedded credentials")
        self.base = base_url.rstrip("/") + "/sales/opportunities"
        encoded = base64.b64encode(f"{company}+{public_key}:{private_key}".encode()).decode()
        self.headers = {
            "Authorization": f"Basic {encoded}", "clientId": client_id,
            "Accept": "application/json", "Content-Type": "application/json",
        }
        self.transport = transport

    def opportunity(self, opportunity_id: int):
        result = self.transport.request("GET", f"{self.base}/{opportunity_id}", self.headers)
        if not isinstance(result, dict) or result.get("id") != opportunity_id:
            raise ApiError("ConnectWise returned an invalid opportunity")
        return result

    def quote_products(self, opportunity_id: int):
        rows = []
        page = 1
        while True:
            url = f"{self.base}/{opportunity_id}/products?" + urlencode({"page": page, "pageSize": 1000})
            batch = self.transport.request("GET", url, self.headers)
            if not isinstance(batch, list):
                raise ApiError("ConnectWise returned an invalid quote products page")
            rows.extend(batch)
            if len(batch) < 1000:
                return rows
            page += 1
            if page > 10000:
                raise ApiError("ConnectWise quote pagination exceeded 10,000 pages")

    def patch_opportunity(self, opportunity_id: int, values: dict):
        payload = [{"op": "replace", "path": "/" + key, "value": value}
                   for key, value in values.items()]
        return self.transport.request("PATCH", f"{self.base}/{opportunity_id}", self.headers, payload)
