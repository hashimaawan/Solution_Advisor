"""Feature 13, step 2: create the AgentCore Gateway that hosts the price tool.

    python scripts\\setup_gateway.py              create everything and print the .env lines
    python scripts\\setup_gateway.py --show       show what already exists
    python scripts\\setup_gateway.py --delete     remove the gateway, target and Cognito pool

What it creates, in order:
  1. a Cognito user pool + domain + resource server + machine-to-machine app client (inbound auth)
  2. an IAM role the gateway uses to invoke the Lambda (outbound auth is IAM)
  3. the gateway itself (MCP protocol, JWT authorizer)
  4. a Lambda target carrying the two tool definitions from lambda/price_tool/handler.py
  5. permission on the Lambda so the gateway's role may invoke it
"""
import argparse
import json
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "app"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lambda", "price_tool"))

from services.aws import REGION, client  # noqa: E402

NAME = "advisor-tools"
TARGET = "advisor-prices"
FUNCTION = "advisor-price-tool"
POOL_NAME = "advisor-gateway-pool"
GATEWAY_ROLE = "advisor-gateway-role"
SCOPE = "tools/invoke"
TAGS = dict(t.split("=", 1) for t in os.getenv("RESOURCE_TAGS", "").split(",") if "=" in t)


def tool_schema() -> list:
    import handler                                  # the schema lives next to the code it describes
    return handler.TOOL_SCHEMA


# ---------------- 1. Cognito (inbound auth) ----------------
def ensure_cognito() -> dict:
    idp = client("cognito-idp")
    pool = next((p for p in idp.list_user_pools(MaxResults=60)["UserPools"] if p["Name"] == POOL_NAME), None)
    if pool:
        pool_id = pool["Id"]
        print(f"  user pool            reusing {pool_id}")
    else:
        kw = {"PoolName": POOL_NAME}
        if TAGS:
            kw["UserPoolTags"] = TAGS
        pool_id = idp.create_user_pool(**kw)["UserPool"]["Id"]
        print(f"  user pool            created {pool_id}")

    domain = f"advisor-gw-{pool_id.split('_')[-1].lower()}"
    try:
        idp.create_user_pool_domain(Domain=domain, UserPoolId=pool_id)
        print(f"  domain               created {domain}")
        time.sleep(5)
    except idp.exceptions.InvalidParameterException as e:
        if "already" not in str(e).lower():
            raise
        print(f"  domain               reusing {domain}")

    try:
        idp.create_resource_server(UserPoolId=pool_id, Identifier="advisor-tools", Name="advisor-tools",
                                   Scopes=[{"ScopeName": "invoke", "ScopeDescription": "Call the advisor tools"}])
        print("  resource server      created advisor-tools")
    except idp.exceptions.InvalidParameterException:
        print("  resource server      reusing advisor-tools")

    scope = "advisor-tools/invoke"
    clients = idp.list_user_pool_clients(UserPoolId=pool_id, MaxResults=60)["UserPoolClients"]
    existing = next((c for c in clients if c["ClientName"] == "advisor-gateway-client"), None)
    if existing:
        client_id = existing["ClientId"]
        print(f"  app client           reusing {client_id}")
    else:
        client_id = idp.create_user_pool_client(
            UserPoolId=pool_id, ClientName="advisor-gateway-client", GenerateSecret=True,
            AllowedOAuthFlows=["client_credentials"], AllowedOAuthScopes=[scope],
            AllowedOAuthFlowsUserPoolClient=True,
            ExplicitAuthFlows=["ALLOW_REFRESH_TOKEN_AUTH"])["UserPoolClient"]["ClientId"]
        print(f"  app client           created {client_id}")
    secret = idp.describe_user_pool_client(UserPoolId=pool_id, ClientId=client_id)["UserPoolClient"]["ClientSecret"]
    return {"pool_id": pool_id, "client_id": client_id, "client_secret": secret, "scope": scope,
            "token_url": f"https://{domain}.auth.{REGION}.amazoncognito.com/oauth2/token",
            "discovery_url": f"https://cognito-idp.{REGION}.amazonaws.com/{pool_id}/.well-known/openid-configuration"}


# ---------------- 2. the gateway's own role (outbound auth) ----------------
def ensure_gateway_role(lambda_arn: str) -> str:
    iam = client("iam")
    trust = {"Version": "2012-10-17", "Statement": [{
        "Effect": "Allow", "Principal": {"Service": "bedrock-agentcore.amazonaws.com"},
        "Action": "sts:AssumeRole"}]}
    try:
        arn = iam.get_role(RoleName=GATEWAY_ROLE)["Role"]["Arn"]
        print(f"  gateway role         reusing {GATEWAY_ROLE}")
    except iam.exceptions.NoSuchEntityException:
        kw = {"RoleName": GATEWAY_ROLE, "AssumeRolePolicyDocument": json.dumps(trust),
              "Description": "AgentCore Gateway role for the Solution Advisor price tool"}
        if TAGS:
            kw["Tags"] = [{"Key": k, "Value": v} for k, v in TAGS.items()]
        arn = iam.create_role(**kw)["Role"]["Arn"]
        print(f"  gateway role         created {GATEWAY_ROLE}")
        time.sleep(10)
    iam.put_role_policy(RoleName=GATEWAY_ROLE, PolicyName="invoke-price-tool", PolicyDocument=json.dumps(
        {"Version": "2012-10-17", "Statement": [
            {"Effect": "Allow", "Action": "lambda:InvokeFunction", "Resource": lambda_arn}]}))
    print("  gateway role policy  may invoke only the price tool Lambda")
    return arn


# ---------------- 3 + 4. the gateway and its target ----------------
def ensure_gateway(auth: dict, role_arn: str) -> dict:
    ac = client("bedrock-agentcore-control")
    found = next((g for g in ac.list_gateways(maxResults=60).get("items", []) if g.get("name") == NAME), None)
    if found:
        gw = ac.get_gateway(gatewayIdentifier=found["gatewayId"])
        print(f"  gateway              reusing {gw['gatewayId']}")
    else:
        gw = ac.create_gateway(
            name=NAME, roleArn=role_arn, protocolType="MCP", authorizerType="CUSTOM_JWT",
            description="Shared AWS price lookup tools for solution estimates",
            authorizerConfiguration={"customJWTAuthorizer": {
                "discoveryUrl": auth["discovery_url"], "allowedClients": [auth["client_id"]]}})
        print(f"  gateway              created {gw['gatewayId']}")
        for _ in range(30):
            gw = ac.get_gateway(gatewayIdentifier=gw["gatewayId"])
            if gw.get("status") in ("READY", "ACTIVE", None):
                break
            time.sleep(4)
    return gw


def ensure_target(gateway_id: str, lambda_arn: str) -> None:
    ac = client("bedrock-agentcore-control")
    existing = [t for t in ac.list_gateway_targets(gatewayIdentifier=gateway_id, maxResults=60).get("items", [])
                if t.get("name") == TARGET]
    config = {"mcp": {"lambda": {"lambdaArn": lambda_arn, "toolSchema": {"inlinePayload": tool_schema()}}}}
    creds = [{"credentialProviderType": "GATEWAY_IAM_ROLE"}]
    if existing:
        ac.update_gateway_target(gatewayIdentifier=gateway_id, targetId=existing[0]["targetId"], name=TARGET,
                                 targetConfiguration=config, credentialProviderConfigurations=creds)
        print(f"  target               updated {TARGET} ({len(tool_schema())} tools)")
    else:
        ac.create_gateway_target(gatewayIdentifier=gateway_id, name=TARGET,
                                 description="AWS Price List lookups", targetConfiguration=config,
                                 credentialProviderConfigurations=creds)
        print(f"  target               created {TARGET} ({len(tool_schema())} tools)")


def allow_gateway_to_invoke(lambda_arn: str, role_arn: str) -> None:
    lam = client("lambda")
    try:
        lam.add_permission(FunctionName=FUNCTION, StatementId="agentcore-gateway",
                           Action="lambda:InvokeFunction", Principal=role_arn)
        print("  lambda permission    gateway role may invoke the function")
    except lam.exceptions.ResourceConflictException:
        print("  lambda permission    already granted")


# ---------------- commands ----------------
def lambda_arn() -> str:
    return client("lambda").get_function(FunctionName=FUNCTION)["Configuration"]["FunctionArn"]


def setup() -> None:
    print(f"Setting up the AgentCore Gateway in {REGION}…\n")
    arn = lambda_arn()
    auth = ensure_cognito()
    role_arn = ensure_gateway_role(arn)
    gw = ensure_gateway(auth, role_arn)
    ensure_target(gw["gatewayId"], arn)
    allow_gateway_to_invoke(arn, role_arn)
    url = gw.get("gatewayUrl") or f"https://{gw['gatewayId']}.gateway.bedrock-agentcore.{REGION}.amazonaws.com/mcp"
    print("\nAdd these lines to .env (replace any existing ones), then restart Streamlit:\n")
    print(f"PRICE_TOOL_MODE=gateway")
    print(f"GATEWAY_URL={url}")
    print(f"GATEWAY_TOKEN_URL={auth['token_url']}")
    print(f"GATEWAY_CLIENT_ID={auth['client_id']}")
    print(f"GATEWAY_CLIENT_SECRET={auth['client_secret']}")
    print(f"GATEWAY_SCOPE={auth['scope']}")
    print("\nThen check it with:  python scripts\\gateway_ping.py")


def show() -> None:
    ac = client("bedrock-agentcore-control")
    for g in ac.list_gateways(maxResults=60).get("items", []):
        mine = " <- ours" if g.get("name") == NAME else ""
        print(f"{g.get('name'):28} {g.get('gatewayId'):24} {g.get('status', '')}{mine}")
        if g.get("name") == NAME:
            for t in ac.list_gateway_targets(gatewayIdentifier=g["gatewayId"], maxResults=60).get("items", []):
                print(f"   target {t.get('name')} ({t.get('status', '')})")


def delete() -> None:
    ac, idp = client("bedrock-agentcore-control"), client("cognito-idp")
    for g in ac.list_gateways(maxResults=60).get("items", []):
        if g.get("name") != NAME:
            continue
        for t in ac.list_gateway_targets(gatewayIdentifier=g["gatewayId"], maxResults=60).get("items", []):
            ac.delete_gateway_target(gatewayIdentifier=g["gatewayId"], targetId=t["targetId"])
            print(f"  deleted target {t.get('name')}")
        ac.delete_gateway(gatewayIdentifier=g["gatewayId"])
        print(f"  deleted gateway {g['gatewayId']}")
    for p in idp.list_user_pools(MaxResults=60)["UserPools"]:
        if p["Name"] == POOL_NAME:
            idp.delete_user_pool(UserPoolId=p["Id"])
            print(f"  deleted user pool {p['Id']}")
    print("\nThe Lambda and its role are left in place (delete them in the console if you want them gone).")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--show", action="store_true")
    ap.add_argument("--delete", action="store_true")
    a = ap.parse_args()
    show() if a.show else delete() if a.delete else setup()
