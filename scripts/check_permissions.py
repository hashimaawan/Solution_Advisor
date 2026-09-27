"""Feature 3 pre-check: are the services we need allowed in this account/region (SCP)?

    python scripts\\check_permissions.py
Each check makes a harmless read-only call. 'ALLOWED' = not blocked.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "app"))

from botocore.exceptions import ClientError  # noqa: E402

from services.aws import REGION, client, session  # noqa: E402

CHECKS = [
    ("Transcribe", lambda: client("transcribe").list_transcription_jobs(MaxResults=1)),
    ("Textract", lambda: client("textract").get_document_analysis(JobId="0" * 64)),
    ("Polly", lambda: client("polly").describe_voices(LanguageCode="en-US")),
    ("Bedrock Guardrails", lambda: client("bedrock").list_guardrails(maxResults=1)),
    ("Bedrock (models)", lambda: client("bedrock").list_foundation_models(byProvider="Anthropic")),
    ("Bedrock Knowledge Bases", lambda: client("bedrock-agent").list_knowledge_bases(maxResults=1)),
    ("S3 Vectors", lambda: client("s3vectors").list_vector_buckets(maxResults=1)),
    ("AgentCore", lambda: client("bedrock-agentcore-control").list_agent_runtimes(maxResults=1)),
    ("SES", lambda: client("sesv2").get_account()),
    ("Price List API", lambda: session().client("pricing", region_name="us-east-1").describe_services(MaxResults=1)),
]

print(f"Region: {REGION}\n")
for name, call in CHECKS:
    try:
        call()
        print(f"  ALLOWED   {name}")
    except ClientError as e:
        code, msg = e.response["Error"]["Code"], e.response["Error"].get("Message", "")
        if "service control policy" in msg.lower() or "explicit deny" in msg.lower():
            print(f"  BLOCKED   {name}  <- SCP: {msg[:120]}")
        elif code in ("AccessDeniedException", "AccessDenied", "UnauthorizedOperation"):
            print(f"  DENIED    {name}  <- {code}: {msg[:120]}")
        else:
            print(f"  ALLOWED   {name}  (call reached the service: {code})")
    except Exception as e:  # unknown service name in old boto3, network, etc.
        print(f"  ?         {name}  <- {type(e).__name__}: {str(e)[:120]}")
