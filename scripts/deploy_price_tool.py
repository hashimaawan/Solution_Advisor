"""Feature 13, step 1: deploy the price tool as a Lambda function.

    python scripts\\deploy_price_tool.py            create or update the function
    python scripts\\deploy_price_tool.py --test     invoke it once and print the result

Creates (and reuses) the role advisor-price-tool-role with pricing + logs permissions only.
Re-run it any time lambda/price_tool/*.py changes.
"""
import argparse
import io
import json
import os
import sys
import time
import zipfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "app"))

from services.aws import REGION, client  # noqa: E402

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
SRC = os.path.join(ROOT, "lambda", "price_tool")
FUNCTION = "advisor-price-tool"
ROLE = "advisor-price-tool-role"
TAGS = dict(t.split("=", 1) for t in os.getenv("RESOURCE_TAGS", "").split(",") if "=" in t)

TRUST = {"Version": "2012-10-17", "Statement": [
    {"Effect": "Allow", "Principal": {"Service": "lambda.amazonaws.com"}, "Action": "sts:AssumeRole"}]}


def ensure_role() -> str:
    iam = client("iam")
    try:
        arn = iam.get_role(RoleName=ROLE)["Role"]["Arn"]
        print(f"  role                 reusing {ROLE}")
    except iam.exceptions.NoSuchEntityException:
        kw = {"RoleName": ROLE, "AssumeRolePolicyDocument": json.dumps(TRUST),
              "Description": "AWS Solution Advisor price tool (AgentCore Gateway target)"}
        if TAGS:
            kw["Tags"] = [{"Key": k, "Value": v} for k, v in TAGS.items()]
        arn = iam.create_role(**kw)["Role"]["Arn"]
        print(f"  role                 created {ROLE}")
        time.sleep(10)                      # IAM is eventually consistent; Lambda create fails if we rush
    iam.put_role_policy(RoleName=ROLE, PolicyName="price-tool-access",
                        PolicyDocument=open(os.path.join(ROOT, "infra", "price-tool-policy.json")).read())
    print("  policy               price-tool-access attached (pricing + logs only)")
    return arn


def zip_source() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name in sorted(os.listdir(SRC)):
            if name.endswith(".py"):
                z.write(os.path.join(SRC, name), name)
    print(f"  package              {len(buf.getvalue()) // 1024 or 1} KB from lambda/price_tool/")
    return buf.getvalue()


def deploy() -> str:
    lam = client("lambda")
    role_arn = ensure_role()
    code = zip_source()
    settings = dict(Runtime="python3.12", Handler="handler.lambda_handler", Timeout=120, MemorySize=512,
                    Description="AWS price lookups for AgentCore Gateway")
    try:
        lam.get_function(FunctionName=FUNCTION)
        lam.update_function_code(FunctionName=FUNCTION, ZipFile=code)
        waiter = lam.get_waiter("function_updated_v2")
        waiter.wait(FunctionName=FUNCTION)
        lam.update_function_configuration(FunctionName=FUNCTION, Role=role_arn, **settings)
        print(f"  function             updated {FUNCTION}")
    except lam.exceptions.ResourceNotFoundException:
        kw = dict(FunctionName=FUNCTION, Role=role_arn, Code={"ZipFile": code}, **settings)
        if TAGS:
            kw["Tags"] = TAGS
        lam.create_function(**kw)
        print(f"  function             created {FUNCTION}")
    lam.get_waiter("function_active_v2").wait(FunctionName=FUNCTION)
    arn = lam.get_function(FunctionName=FUNCTION)["Configuration"]["FunctionArn"]
    print(f"\nLambda ARN: {arn}")
    return arn


def test(arn: str) -> None:
    """Invoke exactly as the gateway would: tool name in the client context, arguments as the event."""
    import base64
    lam = client("lambda")
    for tool, payload in (("find_service_code", {"keyword": "textract"}),
                          ("search_prices", {"service_code": "AmazonTextract", "keywords": "expense",
                                             "region": "eu-west-2", "limit": 3})):
        ctx = base64.b64encode(json.dumps({"custom": {"bedrockAgentCoreToolName": f"advisor-prices___{tool}"}}).encode())
        resp = lam.invoke(FunctionName=FUNCTION, Payload=json.dumps(payload).encode(), ClientContext=ctx.decode())
        body = json.loads(resp["Payload"].read())
        print(f"\n{tool}:")
        print(json.dumps(body, indent=2)[:700])


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--test", action="store_true")
    args = ap.parse_args()
    print(f"Deploying the price tool to {REGION}…")
    arn = deploy()
    if args.test:
        test(arn)
