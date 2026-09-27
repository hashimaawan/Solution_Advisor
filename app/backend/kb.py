"""Knowledge Base search, shared by kb_query.py and (Feature 5B) the Solutions Architect.

Works with both KB types:
  - Managed KB      -> retrievalConfiguration.managedSearchConfiguration  (hybrid search + managed reranker)
  - Self-managed KB -> retrievalConfiguration.vectorSearchConfiguration
It tries the managed form first and falls back automatically.
"""
from botocore.exceptions import ClientError

from services.aws import KB_ID, client

_mode = {"value": None}  # remembers which form worked, so we only fall back once


def _config(mode: str, n: int) -> dict:
    key = "managedSearchConfiguration" if mode == "managed" else "vectorSearchConfiguration"
    return {key: {"numberOfResults": n}}


def retrieve(query: str, n: int = 5, kb_id: str | None = None) -> list[dict]:
    """Returns [{'score', 'source', 'file', 'text'}], best first."""
    kb_id = kb_id or KB_ID
    if not kb_id or kb_id == "REPLACE_ME":
        raise RuntimeError("KB_ID is not set in .env")
    rt = client("bedrock-agent-runtime")
    modes = [_mode["value"]] if _mode["value"] else ["managed", "vector"]
    last_error = None
    for mode in modes:
        try:
            resp = rt.retrieve(knowledgeBaseId=kb_id, retrievalQuery={"text": query},
                               retrievalConfiguration=_config(mode, n))
            _mode["value"] = mode
            break
        except ClientError as e:
            if e.response["Error"]["Code"] != "ValidationException":
                raise
            last_error = e
    else:
        raise last_error

    results = []
    for r in resp.get("retrievalResults", []):
        loc = r.get("location", {})
        uri = loc.get("s3Location", {}).get("uri") or next(
            (v.get("uri") or v.get("url") for v in loc.values() if isinstance(v, dict) and (v.get("uri") or v.get("url"))), "?")
        results.append({
            "score": r.get("score"),
            "source": uri,
            "file": str(uri).rsplit("/", 1)[-1],
            "text": " ".join(r.get("content", {}).get("text", "").split()),
        })
    return results


def search_mode() -> str | None:
    return _mode["value"]
