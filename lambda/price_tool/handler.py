"""AgentCore Gateway Lambda target: AWS price lookups as two MCP tools.

The gateway passes the tool name in the Lambda context, prefixed with the target name:
    context.client_context.custom['bedrockAgentCoreToolName']  ->  "advisor-prices___search_prices"
The tool arguments arrive as the event, and whatever this function returns becomes the tool result.
"""
import json

import pricing_core

DELIM = "___"


def _tool_name(context) -> str:
    custom = getattr(getattr(context, "client_context", None), "custom", None) or {}
    name = custom.get("bedrockAgentCoreToolName", "")
    return name.split(DELIM)[-1] if DELIM in name else name


def lambda_handler(event, context):
    tool = _tool_name(context)
    event = event or {}
    try:
        if tool == "find_service_code":
            keyword = event.get("keyword", "")
            if not keyword:
                return {"error": "keyword is required"}
            return {"service_codes": pricing_core.find_service_codes(keyword)}

        if tool == "search_prices":
            service_code = event.get("service_code", "")
            if not service_code:
                return {"error": "service_code is required"}
            results = pricing_core.search_prices(
                service_code=service_code,
                keywords=event.get("keywords", ""),
                region=event.get("region", "us-east-1"),
                limit=int(event.get("limit", 8)),
            )
            return {"results": results, "count": len(results)}

        return {"error": f"unknown tool '{tool}'"}
    except ValueError as e:                       # e.g. a huge service searched without a filter
        return {"error": str(e)}
    except Exception as e:                        # noqa: BLE001  never fail the tool call opaquely
        return {"error": f"{type(e).__name__}: {e}"}


TOOL_SCHEMA = [
    {
        "name": "find_service_code",
        "description": "Find AWS Price List service codes whose name contains the keyword, e.g. 'lambda' -> AWSLambda.",
        "inputSchema": {"type": "object", "properties": {
            "keyword": {"type": "string", "description": "Part of the service name, e.g. 'textract'."}},
            "required": ["keyword"]},
    },
    {
        "name": "search_prices",
        "description": ("Search current AWS on-demand list prices for a service in a region. Returns matching priced "
                        "items with their description, unit and USD price. Huge services (AmazonEC2, AmazonRDS and "
                        "similar) need a 'field=value' filter inside keywords, e.g. 'instanceType=t4g.small linux'."),
        "inputSchema": {"type": "object", "properties": {
            "service_code": {"type": "string", "description": "AWS Price List service code, e.g. 'AmazonTextract'."},
            "keywords": {"type": "string", "description": "1-3 words that must all appear, e.g. 'expense page'."},
            "region": {"type": "string", "description": "Region code the prices are for, e.g. 'eu-west-2'."},
            "limit": {"type": "integer", "description": "Maximum results to return (default 8)."}},
            "required": ["service_code", "keywords", "region"]},
    },
]

if __name__ == "__main__":        # print the schema for the setup script
    print(json.dumps(TOOL_SCHEMA, indent=2))
