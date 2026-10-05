"""Feature 13, step 3: check the gateway answers, end to end.

    python scripts\\gateway_ping.py

Gets a Cognito token, opens an MCP session to the gateway, lists the tools it exposes and calls
both of them. If this works, the Cost Estimator will work.
"""
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "app"))

from services import gateway_client  # noqa: E402
from services.aws import GATEWAY_URL, PRICE_TOOL_MODE  # noqa: E402

print(f"PRICE_TOOL_MODE = {PRICE_TOOL_MODE}")
print(f"Gateway         = {GATEWAY_URL or '(not set)'}\n")

t0 = time.time()
token = gateway_client.access_token()
print(f"1. token         ok ({len(token)} characters, {time.time() - t0:.1f}s)")

t0 = time.time()
tools = gateway_client.list_tools()
print(f"2. tools         {', '.join(f'{k} -> {v}' for k, v in tools.items())}  ({time.time() - t0:.1f}s)")

t0 = time.time()
codes = gateway_client.call("find_service_code", {"keyword": "textract"})
print(f"3. find_service_code('textract') -> {codes.get('service_codes')}  ({time.time() - t0:.1f}s)")

t0 = time.time()
prices = gateway_client.call("search_prices", {"service_code": "AmazonTextract", "keywords": "expense",
                                               "region": "eu-west-2", "limit": 3})
print(f"4. search_prices  {prices.get('count')} result(s)  ({time.time() - t0:.1f}s, first call is slow)")
for r in prices.get("results", []):
    print(f"     ${r['price_usd']:g} per {r['unit']:10} {r['description'][:70]}")

print("\nGateway is working. Set PRICE_TOOL_MODE=gateway in .env, restart Streamlit, and the "
      "Cost Estimator will price through it.")
