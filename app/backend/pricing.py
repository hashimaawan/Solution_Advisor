"""AWS prices for the Cost Estimator.

1. AWS Price List API (free): pricing.get_products, filtered by service + regionCode, cached locally for 7 days.
2. pricing/manual_prices.json: Claude token prices etc. that the Price List API doesn't reliably have.

search() returns candidate prices with short IDs (P1.. for API, M1.. for manual) that the agent picks from.
"""
import json
import os
import time
from datetime import date

from services.aws import PRICE_TOOL_MODE, session

ROOT = os.getenv("ADVISOR_DATA_DIR") or os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
CACHE_DIR = os.getenv("PRICING_CACHE_DIR", os.path.join(ROOT, "pricing_cache"))
MANUAL_FILE = os.path.join(ROOT, "pricing", "manual_prices.json")
CACHE_DAYS = 7
MAX_PAGES = 30          # 30 x 100 = 3,000 price entries max per download
# Services whose full price list is huge: they must be searched with a field=value filter (server-side).
NEEDS_FILTER = {"AmazonEC2": "instanceType=t4g.small", "AmazonRDS": "instanceType=db.t4g.medium",
                "AmazonSageMaker": "instanceName=ml.t3.medium", "AmazonElastiCache": "instanceType=cache.t4g.small",
                "AmazonES": "instanceType=t3.small.search", "AmazonRedshift": "instanceType=ra3.xlplus"}


def _pricing():
    # The Price List API is served from us-east-1 (and a few others) but returns prices for every region.
    return session().client("pricing", region_name="us-east-1")


# ---------------- service codes ----------------
def service_codes() -> list[str]:
    path = os.path.join(CACHE_DIR, "_service_codes.json")
    if os.path.exists(path) and time.time() - os.path.getmtime(path) < CACHE_DAYS * 86400:
        return json.load(open(path))
    codes, token = [], None
    while True:
        kw = {"FormatVersion": "aws_v1", "MaxResults": 100}
        if token:
            kw["NextToken"] = token
        resp = _pricing().describe_services(**kw)
        codes += [s["ServiceCode"] for s in resp.get("Services", [])]
        token = resp.get("NextToken")
        if not token:
            break
    os.makedirs(CACHE_DIR, exist_ok=True)
    json.dump(sorted(codes), open(path, "w"))
    return sorted(codes)


def find_service_codes(keyword: str) -> list[str]:
    if PRICE_TOOL_MODE == "gateway":                       # the same lookup, hosted on AgentCore Gateway
        from services import gateway_client
        return gateway_client.call("find_service_code", {"keyword": keyword}).get("service_codes", [])
    k = keyword.lower().replace(" ", "")
    return [c for c in service_codes() if k in c.lower()][:15]


# ---------------- products ----------------
def _first_paid_dimension(terms: dict) -> dict | None:
    dims = []
    for term in (terms.get("OnDemand") or {}).values():
        for d in term.get("priceDimensions", {}).values():
            try:
                price = float(d.get("pricePerUnit", {}).get("USD", "0"))
            except ValueError:
                continue
            begin = float(d.get("beginRange", "0") or 0)
            dims.append((begin, price, d))
    dims.sort(key=lambda x: x[0])
    for begin, price, d in dims:
        if price > 0:
            return {"price_usd": price, "unit": d.get("unit", ""), "description": d.get("description", ""),
                    "tiered": len(dims) > 1, "begin_range": begin}
    return None


def _cache_path(service_code: str, region: str, filters: dict) -> str:
    extra = "".join(f"_{k}-{v}" for k, v in sorted(filters.items())).replace("/", "-").replace(" ", "")
    return os.path.join(CACHE_DIR, f"{service_code}_{region}{extra}.json")


def is_cached(service_code: str, region: str, filters: dict | None = None) -> bool:
    path = _cache_path(service_code, region, filters or {})
    return os.path.exists(path) and time.time() - os.path.getmtime(path) < CACHE_DAYS * 86400


def products(service_code: str, region: str, filters: dict | None = None) -> list[dict]:
    """Priced products for a service in a region (+ optional exact-match filters), flattened.
    Capped at MAX_PAGES pages; cached for 7 days."""
    filters = filters or {}
    path = _cache_path(service_code, region, filters)
    if is_cached(service_code, region, filters):
        return json.load(open(path))
    api_filters = [{"Type": "TERM_MATCH", "Field": "regionCode", "Value": region}]
    api_filters += [{"Type": "TERM_MATCH", "Field": k, "Value": v} for k, v in filters.items()]
    items, token, pages = [], None, 0
    while pages < MAX_PAGES:
        kw = {"ServiceCode": service_code, "FormatVersion": "aws_v1", "MaxResults": 100, "Filters": api_filters}
        if token:
            kw["NextToken"] = token
        resp = _pricing().get_products(**kw)
        pages += 1
        for raw in resp.get("PriceList", []):
            p = json.loads(raw) if isinstance(raw, str) else raw
            dim = _first_paid_dimension(p.get("terms", {}))
            if not dim:
                continue
            attrs = p.get("product", {}).get("attributes", {})
            items.append({
                "sku": p.get("product", {}).get("sku"),
                "family": p.get("product", {}).get("productFamily", ""),
                "usagetype": attrs.get("usagetype", ""),
                "operation": attrs.get("operation", ""),
                "group": attrs.get("group", "") or attrs.get("groupDescription", ""),
                "attrs": {k: attrs[k] for k in ("instanceType", "operatingSystem", "databaseEngine", "storageClass",
                                                 "volumeApiName", "tenancy", "deploymentOption") if k in attrs},
                **dim,
            })
        token = resp.get("NextToken")
        if not token:
            break
    os.makedirs(CACHE_DIR, exist_ok=True)
    json.dump(items, open(path, "w"))
    return items


def manual_prices() -> list[dict]:
    if not os.path.exists(MANUAL_FILE):
        return []
    return json.load(open(MANUAL_FILE, encoding="utf-8")).get("prices", [])


# ---------------- search (used by the agent's tool) ----------------
class PriceBook:
    """Collects every candidate shown to the agent, so code can look up what it picked."""

    def __init__(self, region: str, on_download=None):
        self.region = region
        self.on_download = on_download  # callback(service_code) before a slow first-time download
        self.candidates: dict[str, dict] = {}
        for m in manual_prices():
            self.candidates[m["id"]] = {**m, "source": "manual (Bedrock pricing page)", "region": "list price"}

    def search(self, service_code: str, keywords: str, limit: int = 8) -> list[dict]:
        words = [w for w in keywords.lower().split() if w]
        found = []
        if service_code.lower() in ("manual", "bedrock-manual"):
            pool = [(m["id"], m) for m in manual_prices()]
            for mid, m in pool:
                text = f"{m['service']} {m['description']}".lower()
                if all(w in text for w in words):
                    found.append(self.candidates[mid])
            return found[:limit]
        filters = {}
        for w in list(words):
            if "=" in w:  # 'instanceType=t4g.small' -> server-side exact filter (field names are case-sensitive)
                field = keywords.split()[[x.lower() for x in keywords.split()].index(w)]
                k, v = field.split("=", 1)
                filters[k] = v
                words.remove(w)
        if service_code in NEEDS_FILTER and not filters:
            raise ValueError(f"{service_code} has a huge price list. Add a filter to the keywords, "
                             f"e.g. '{NEEDS_FILTER[service_code]} linux'")
        if PRICE_TOOL_MODE == "gateway":
            # Same results, fetched through the gateway tool. IDs and the price registry stay local (below),
            # so the model still only ever names a price ID and code still owns the numbers.
            from services import gateway_client
            if self.on_download:
                self.on_download(service_code)
            found = gateway_client.call("search_prices", {"service_code": service_code, "keywords": keywords,
                                                          "region": self.region, "limit": limit}).get("results", [])
            return self._register(found, service_code, limit)

        if not is_cached(service_code, self.region, filters) and self.on_download:
            self.on_download(service_code)
        for p in products(service_code, self.region, filters):
            text = " ".join(str(p.get(k, "")) for k in ("description", "usagetype", "operation", "group", "family")).lower()
            text += " " + " ".join(str(v) for v in p.get("attrs", {}).values()).lower()
            if all(w in text for w in words):
                found.append(p)
        found.sort(key=lambda p: (len(p["description"]), p["price_usd"]))
        return self._register(found, service_code, limit)

    def _register(self, found: list[dict], service_code: str, limit: int) -> list[dict]:
        """Give each candidate a P-id and keep the authoritative price here, in this process."""
        out = []
        for p in found[:limit]:
            pid = f"P{len([k for k in self.candidates if k.startswith('P')]) + 1}"
            self.candidates[pid] = {**p, "id": pid, "service": service_code, "region": self.region,
                                    "source": f"AWS Price List API ({date.today().isoformat()})"
                                              + (" via AgentCore Gateway" if PRICE_TOOL_MODE == "gateway" else "")}
            out.append(self.candidates[pid])
        return out
