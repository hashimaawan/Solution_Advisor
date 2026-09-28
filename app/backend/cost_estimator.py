"""Feature 6 — Cost Estimator agent (Claude Haiku 4.5) + calculator.

The AGENT only matches each bill-of-materials line to a real price (via tools) and says how many
BOM units make one priced unit. CODE does all arithmetic, three times: low / expected / high.
"""
import re

from pydantic import BaseModel, Field

from backend.calc import evaluate
from backend.llm import run_structured
from backend.pricing import PriceBook, find_service_codes
from services.aws import HAIKU_MODEL_ID

MAX_SEARCHES = 60
SCENARIOS = ("low", "expected", "high")


class LinePrice(BaseModel):
    line: int = Field(description="BOM line number")
    price_id: str = Field(description="ID of the chosen price, e.g. P7 or M1. Empty string if no suitable price exists")
    units_per_price_unit: float = Field(description="How many BOM units make ONE priced unit. e.g. BOM in tokens and price "
                                                    "per 1M tokens -> 1000000; BOM in pages and price per page -> 1; "
                                                    "BOM in requests and price per 1K requests -> 1000")
    note: str = Field(description="One short line: why this price fits, or why none was found")


class CostMapping(BaseModel):
    budget_usd: float | None = Field(description="The customer's monthly running-cost budget in USD after their answers, or null if none")
    budget_source: str = Field(description="Where the budget comes from, e.g. 'C2 resolved by prospect: $400'")
    lines: list[LinePrice]


SYSTEM_PROMPT = f"""You are the Cost Estimator in an AWS solution-estimate team. You receive a bill of materials (BOM):
each line is a billable AWS item with a unit and a quantity formula. Your ONLY job is to find the correct unit price
for every line using your tools. You never calculate totals — code does that.

Tools:
- find_service_code(keyword): finds AWS Price List service codes, e.g. 'lambda' -> AWSLambda.
- search_prices(service_code, keywords): searches prices for the customer's region. Returns candidates [P1], [P2]...
  with description, unit and USD price. Use service_code='manual' for Claude model tokens and managed Knowledge Base prices.

Huge services (AmazonEC2, AmazonRDS, AmazonSageMaker, AmazonElastiCache, AmazonES, AmazonRedshift) MUST include an exact
filter in the keywords, e.g. search_prices("AmazonEC2", "instanceType=t4g.small linux") or
search_prices("AmazonRDS", "instanceType=db.t4g.medium mysql"). Field names are case-sensitive.

Common service codes: AWSLambda, AmazonSQS, AmazonApiGateway, AmazonDynamoDB, AmazonS3, AmazonTextract, transcribe,
AmazonVPC (Site-to-Site VPN connection hours, VPC interface endpoints), AmazonCloudWatch, AmazonCognito, AmazonSES,
AmazonStates (Step Functions), AmazonQuickSight, AmazonEC2, AmazonRDS, AmazonEventBridge, AWSSecretsManager.

Rules:
1. Search with 1-3 short keywords (e.g. 'request', 'expense page', 'vpn connection', 'endpoint hour', 'pay per request write').
   If nothing fits, try different or fewer words. Max {MAX_SEARCHES} searches in total.
2. Pick the standard on-demand price. Ignore free-tier entries.
3. Use service_code='manual' (not the API) for: Claude model tokens; Titan embeddings; managed Knowledge Base storage
   and Retrieve/query calls; CloudFront data transfer and HTTPS requests; data transfer out to the internet (VPN, EC2,
   S3 egress); QuickSight users/readers. The API files those under location codes our region filter can't match.
   Claude model tokens: always service_code='manual'. If the design names an older or different Claude model, use the
   closest current one (Haiku -> Claude Haiku 4.5, Sonnet -> Claude Sonnet 4.x) and say so in the note.
4. units_per_price_unit converts the BOM unit into the price's unit (see field description). Get this right.
   Read the price's UNIT, not its description: 'ReadRequestUnits', 'Requests', 'Pages', 'Hrs', 'GB-Mo' = 1 unit each (-> 1);
   '1M tokens' -> 1000000; '1K requests' -> 1000; '10K requests' -> 10000. EventBridge '64K-Chunks' means one chunk per
   event up to 64 KB -> 1 per event.
5. If no reasonable price exists after 3 tries, use price_id '' and explain in the note. Never invent a price.
6. budget_usd: read the budget constraint and the customer's answers (answers override the documents)."""


def build_prompt(arch: dict, reqs: dict, note: str | None = None) -> str:
    lines = [f"Customer region: {arch.get('region')}", "", "## Bill of materials"]
    for b in arch.get("bill_of_materials", []):
        lines.append(f"- line {b['line']}: {b['aws_service']} · {b['item']} · unit: {b['unit']} · qty formula: {b['qty_formula']}")
    lines += ["", "## Sizing assumptions (for context)"]
    lines += [f"- {a['id']}: {a['text']} ({a['unit']}) expected {a['expected']}" for a in arch.get("sizing_assumptions", [])]
    lines += ["", "## Budget-related constraints and answers"]
    lines += [f"- {c['id']}: {c['text']}" for c in reqs.get("constraints", [])]
    lines += [f"- conflict {k['id']} resolved as: {k.get('resolution')}" for k in reqs.get("conflicts", [])]
    lines += [f"- answer: {a['question']} -> {a['answer']}" for a in reqs.get("prospect_answers", [])]
    if note:
        lines += ["", "## Reviewer instruction (must follow)", note]
    return "\n".join(lines)


def make_tools(book: PriceBook, searches: list, on_search=None):
    def find_service_code(keyword: str) -> str:
        """Find AWS Price List service codes whose name contains the keyword.

        Args:
            keyword: Part of the service name, e.g. "lambda", "textract", "vpc".
        """
        codes = find_service_codes(keyword)
        return ", ".join(codes) if codes else "No service code found. Try another keyword."

    def search_prices(service_code: str, keywords: str) -> str:
        """Search AWS prices for the customer's region (or service_code='manual' for Claude tokens / managed KB).

        Args:
            service_code: AWS Price List service code, e.g. "AmazonTextract", or "manual".
            keywords: 1-3 short words that must all appear in the price entry, e.g. "expense page".
        """
        if len(searches) >= MAX_SEARCHES:
            return "Search limit reached. Finish with the prices you already have."
        try:
            results = book.search(service_code, keywords)
        except Exception as e:  # noqa: BLE001  (e.g. wrong service code)
            return f"Search failed for service code '{service_code}': {e}. Use find_service_code first."
        searches.append({"service_code": service_code, "keywords": keywords, "results": [r["id"] for r in results]})
        if on_search:
            on_search(service_code, keywords, results)
        if not results:
            return "No prices matched. Try different or fewer keywords."
        return "\n".join(f"[{r['id']}] ${r['price_usd']:g} per {r['unit']} — {r['description']}"
                         + (f" (usagetype {r['usagetype']})" if r.get("usagetype") else "") for r in results)
    return find_service_code, search_prices


def _unit_warning(line: dict, price: dict, upu: float) -> str | None:
    """Checks the price UNIT only (descriptions often say 'per million' even when the unit is a single request)."""
    unit = str(price.get("unit", "")).lower()
    m = re.match(r"^\s*(\d+(?:\.\d+)?)\s*([km])\b", unit)       # '1M tokens', '1K requests', '10K requests'
    if "chunk" in unit:                                              # EventBridge '64K-Chunks' = 1 per event
        expected = 1
    elif m:
        expected = float(m.group(1)) * (1_000_000 if m.group(2) == "m" else 1_000)
    elif re.match(r"^(request|pages?|hrs?|hours?|gb|gb-mo|secrets?|lambda-gb-second|readrequestunits|writerequestunits)", unit):
        expected = 1
    else:
        return None
    if expected and upu != expected:
        return f"line {line['line']}: price is per {price.get('unit')} but units_per_price_unit = {upu:g}"
    return None


def compute(arch: dict, mapping: dict, book: PriceBook) -> dict:
    """Pure arithmetic. No model involved."""
    assumptions = {a["id"]: a for a in arch.get("sizing_assumptions", [])}
    values = {s: {aid: a[s] for aid, a in assumptions.items()} for s in SCENARIOS}
    by_line = {m["line"]: m for m in mapping.get("lines", [])}
    lines, unpriced, warnings = [], [], []
    totals = {s: 0.0 for s in SCENARIOS}

    for b in arch.get("bill_of_materials", []):
        m = by_line.get(b["line"])
        price = book.candidates.get(m["price_id"]) if m and m.get("price_id") else None
        row = {"line": b["line"], "aws_service": b["aws_service"], "item": b["item"], "unit": b["unit"],
               "qty_formula": b["qty_formula"], "component": b.get("component", ""), "note": (m or {}).get("note", "")}
        try:
            qty = {s: evaluate(b["qty_formula"], values[s]) for s in SCENARIOS}
        except Exception as e:  # noqa: BLE001
            unpriced.append({**row, "reason": f"bad formula: {e}"})
            continue
        row["qty"] = qty
        upu = float((m or {}).get("units_per_price_unit") or 0)
        if price is None or upu <= 0:
            unpriced.append({**row, "reason": (m or {}).get("note") or "no price chosen"})
            continue
        w = _unit_warning(b, price, upu)
        if w:
            warnings.append(w)
        cost = {s: qty[s] / upu * price["price_usd"] for s in SCENARIOS}
        for s in SCENARIOS:
            totals[s] += cost[s]
        lines.append({**row, "price_id": price["id"], "unit_price_usd": price["price_usd"], "price_unit": price.get("unit"),
                      "price_description": price.get("description"), "price_source": price.get("source"),
                      "units_per_price_unit": upu, "cost": {s: round(cost[s], 2) for s in SCENARIOS}})

    budget = mapping.get("budget_usd")
    return {
        "region": arch.get("region"), "architecture_version": arch.get("version"),
        "lines": lines, "unpriced": unpriced, "warnings": warnings,
        "totals": {s: round(totals[s], 2) for s in SCENARIOS},
        "budget_usd": budget, "budget_source": mapping.get("budget_source", ""),
        "within_budget": None if budget is None else totals["high"] <= budget,
        "complete": not unpriced,
    }


def estimate(arch: dict, reqs: dict, on_search=None, on_download=None, note: str | None = None) -> tuple[dict, dict]:
    from strands import tool  # imported here so tests can run without Strands

    book = PriceBook(arch.get("region") or "us-east-1", on_download=on_download)
    searches: list = []
    tools = [tool(t) for t in make_tools(book, searches, on_search)]
    out, usage = run_structured(SYSTEM_PROMPT, build_prompt(arch, reqs, note), CostMapping, HAIKU_MODEL_ID,
                                max_tokens=6000, tools=tools)
    mapping = out.model_dump()
    result = compute(arch, mapping, book)
    result.update(searches=searches, mapping=mapping)
    return result, usage
