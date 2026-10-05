"""MCP client for the AgentCore Gateway that hosts the AWS price tool.

Inbound auth is a Cognito JWT (client credentials), outbound from the gateway to the Lambda is IAM.
The access token and the MCP session are created once and reused; tools are addressed by their short
name here, and the gateway's '<target>___<tool>' prefix is resolved from the tool listing.
"""
import json
import threading
import time

import requests

from services.aws import (GATEWAY_CLIENT_ID, GATEWAY_CLIENT_SECRET, GATEWAY_SCOPE, GATEWAY_TOKEN_URL, GATEWAY_URL)

CALL_TIMEOUT_SECONDS = 150          # a cold Lambda plus a first price-list download can be slow
_lock = threading.Lock()
_token = {"value": None, "expires": 0.0}
_session = {"client": None, "tools": {}}


def configured() -> bool:
    return bool(GATEWAY_URL and GATEWAY_TOKEN_URL and GATEWAY_CLIENT_ID and GATEWAY_CLIENT_SECRET)


def _require_config() -> None:
    if not configured():
        raise RuntimeError("Gateway is not configured — set GATEWAY_URL, GATEWAY_TOKEN_URL, GATEWAY_CLIENT_ID and "
                           "GATEWAY_CLIENT_SECRET in .env (see scripts/setup_gateway.py), or set PRICE_TOOL_MODE=local")


def access_token() -> str:
    """Cognito client-credentials token, cached until shortly before it expires."""
    if _token["value"] and time.time() < _token["expires"]:
        return _token["value"]
    _require_config()
    data = {"grant_type": "client_credentials"}
    if GATEWAY_SCOPE:
        data["scope"] = GATEWAY_SCOPE
    resp = requests.post(GATEWAY_TOKEN_URL, data=data, auth=(GATEWAY_CLIENT_ID, GATEWAY_CLIENT_SECRET), timeout=20)
    if resp.status_code != 200:
        raise RuntimeError(f"Could not get a gateway token ({resp.status_code}): {resp.text[:200]}")
    body = resp.json()
    _token["value"] = body["access_token"]
    _token["expires"] = time.time() + int(body.get("expires_in", 3600)) - 120
    return _token["value"]


def _transport():
    """Open the MCP transport, carrying the bearer token.

    The mcp package changed this API: older versions take headers directly, current ones want a
    pre-built HTTP client (streamablehttp_client -> streamable_http_client). Support both.
    """
    import importlib
    import inspect

    mod = importlib.import_module("mcp.client.streamable_http")
    make = getattr(mod, "streamable_http_client", None) or getattr(mod, "streamablehttp_client")
    url = GATEWAY_URL if GATEWAY_URL.endswith("/mcp") else f"{GATEWAY_URL.rstrip('/')}/mcp"
    headers = {"Authorization": f"Bearer {access_token()}"}

    if "headers" in inspect.signature(make).parameters:          # older mcp
        return make(url=url, headers=headers)

    http_client = mod.create_mcp_http_client(headers=headers, timeout=_timeout(mod))   # current mcp
    return make(url, http_client=http_client)


def _timeout(mod):
    """A read timeout long enough for a cold Lambda plus a first price-list download."""
    try:
        import httpx2 as httpx
    except ImportError:
        try:
            import httpx
        except ImportError:
            return None
    try:
        return httpx.Timeout(connect=15.0, read=float(CALL_TIMEOUT_SECONDS), write=30.0, pool=15.0)
    except Exception:  # noqa: BLE001
        return None


def _client():
    """One MCP session for the process, with the gateway's tool names resolved once."""
    if _session["client"] is not None:
        return _session["client"]
    _require_config()
    from strands.tools.mcp.mcp_client import MCPClient
    client = MCPClient(_transport)
    client.start()
    for tool in client.list_tools_sync():
        full = getattr(tool, "tool_name", None) or getattr(tool, "name", "")
        if full:
            _session["tools"][full.split("___")[-1]] = full
    _session["client"] = client
    return client


def list_tools() -> dict:
    with _lock:
        _client()
        return dict(_session["tools"])


def _text_of(result) -> str:
    """Pull the text out of an MCP tool result, whatever shape this version uses."""
    content = result.get("content") if isinstance(result, dict) else getattr(result, "content", None)
    parts = []
    for block in content or []:
        text = block.get("text") if isinstance(block, dict) else getattr(block, "text", None)
        if text:
            parts.append(text)
    return "\n".join(parts)


def call(tool: str, arguments: dict) -> dict:
    """Call a gateway tool by its short name and return its parsed JSON result."""
    with _lock:
        client = _client()
        full = _session["tools"].get(tool, tool)
        result = client.call_tool_sync(tool_use_id=f"{tool}-{int(time.time() * 1000)}", name=full,
                                       arguments=arguments,
                                       read_timeout_seconds=__import__("datetime").timedelta(seconds=CALL_TIMEOUT_SECONDS))
    status = result.get("status") if isinstance(result, dict) else getattr(result, "status", None)
    text = _text_of(result)
    if status == "error":
        raise RuntimeError(f"Gateway tool '{tool}' failed: {text[:300]}")
    try:
        payload = json.loads(text)
    except json.JSONDecodeError:
        raise RuntimeError(f"Gateway tool '{tool}' returned non-JSON: {text[:200]}") from None
    if isinstance(payload, dict) and payload.get("error"):
        raise ValueError(payload["error"])        # the tool's own refusal, e.g. "add a filter"
    return payload


def reset() -> None:
    """Drop the cached session and token (used by the ping script and after config changes)."""
    with _lock:
        client = _session["client"]
        _session["client"], _session["tools"] = None, {}
        _token["value"], _token["expires"] = None, 0.0
    if client is not None:
        try:
            client.stop(None, None, None)
        except Exception:  # noqa: BLE001  shutting down a dead session is never interesting
            pass
