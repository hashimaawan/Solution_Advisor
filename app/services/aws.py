"""One shared AWS connection for the whole app, using the profile and region in .env."""
import os
from functools import lru_cache

import boto3
from dotenv import load_dotenv

load_dotenv()

REGION = os.getenv("AWS_REGION", "us-east-1")
PROFILE = os.getenv("AWS_PROFILE") or None

INPUTS_BUCKET = os.getenv("INPUTS_BUCKET", "")
OUTPUTS_BUCKET = os.getenv("OUTPUTS_BUCKET", "")
LEADS_TABLE = os.getenv("LEADS_TABLE", "advisor_leads")
EVENTS_TABLE = os.getenv("EVENTS_TABLE", "advisor_events")
REVIEWER_PASSWORD = os.getenv("REVIEWER_PASSWORD", "")

HAIKU_MODEL_ID = os.getenv("HAIKU_MODEL_ID", "")
SONNET_MODEL_ID = os.getenv("SONNET_MODEL_ID", "")

KB_BUCKET = os.getenv("KB_BUCKET", "")
KB_ID = os.getenv("KB_ID", "")

SES_SENDER = os.getenv("SES_SENDER", "")
BOOKING_URL = os.getenv("BOOKING_URL", "#")

GUARDRAIL_ID = os.getenv("GUARDRAIL_ID", "")
GUARDRAIL_VERSION = os.getenv("GUARDRAIL_VERSION", "1")
AUTO_RUN = os.getenv("AUTO_RUN", "true").lower() in ("1", "true", "yes")

# Feature 11: where the agents run. 'local' = background thread on this machine; 'agentcore' = AgentCore Runtime
BACKEND_MODE = os.getenv("BACKEND_MODE", "local").lower()
AGENT_RUNTIME_ARN = os.getenv("AGENT_RUNTIME_ARN", "")

# Feature 13: where the price tool runs: local (in this process) or gateway (AgentCore Gateway over MCP)
PRICE_TOOL_MODE = os.getenv("PRICE_TOOL_MODE", "local").lower()
GATEWAY_URL = os.getenv("GATEWAY_URL", "")
GATEWAY_TOKEN_URL = os.getenv("GATEWAY_TOKEN_URL", "")
GATEWAY_CLIENT_ID = os.getenv("GATEWAY_CLIENT_ID", "")
GATEWAY_CLIENT_SECRET = os.getenv("GATEWAY_CLIENT_SECRET", "")
GATEWAY_SCOPE = os.getenv("GATEWAY_SCOPE", "")


@lru_cache(maxsize=1)
def session() -> boto3.Session:
    return boto3.Session(profile_name=PROFILE, region_name=REGION)


@lru_cache(maxsize=None)
def client(name: str):
    return session().client(name)


@lru_cache(maxsize=None)
def table(name: str):
    """DynamoDB table object (high-level API: plain Python dicts in and out)."""
    return session().resource("dynamodb").Table(name)
