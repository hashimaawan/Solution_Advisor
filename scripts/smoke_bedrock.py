"""Step 0.6: confirm Bedrock + Claude Haiku 4.5 work from your machine."""
import os

import boto3
from dotenv import load_dotenv

load_dotenv()
session = boto3.Session(profile_name=os.getenv("AWS_PROFILE") or None, region_name=os.getenv("AWS_REGION", "us-east-1"))
bedrock = session.client("bedrock-runtime")

model_id = os.environ["HAIKU_MODEL_ID"]
resp = bedrock.converse(
    modelId=model_id,
    messages=[{"role": "user", "content": [{"text": "Reply in one short sentence: are you working?"}]}],
    inferenceConfig={"maxTokens": 50},
)
print("Model:", model_id)
print("Reply:", resp["output"]["message"]["content"][0]["text"])
print("Tokens:", resp["usage"])
