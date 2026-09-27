"""The leads register — DynamoDB table advisor_leads (partition key: lead_id).

Contact details (name, email) are stored in the item but are only returned when
include_contact=True. Pages and, later, agents get the lead WITHOUT contact details
by default; only the email-sending step will ask for them.
"""
import re
import uuid
from datetime import datetime, timezone

from services._ddb import plain
from services.aws import LEADS_TABLE, table

CONTACT_FIELDS = ("contact_name", "contact_email")


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def new_lead_id(company: str) -> str:
    """Short readable id, e.g. 'no-3fa2' for NorthPeak."""
    prefix = re.sub(r"[^a-z]", "", company.lower())[:2] or "ld"
    return f"{prefix}-{uuid.uuid4().hex[:4]}"


def _strip_contact(item: dict) -> dict:
    return {k: v for k, v in item.items() if k not in CONTACT_FIELDS}


def create_lead(item: dict) -> None:
    item = {**item, "created": now_iso(), "updated": now_iso()}
    # Fails instead of overwriting if the id already exists
    table(LEADS_TABLE).put_item(Item=item, ConditionExpression="attribute_not_exists(lead_id)")


def get_lead(lead_id: str, include_contact: bool = False) -> dict | None:
    item = table(LEADS_TABLE).get_item(Key={"lead_id": lead_id}).get("Item")
    if item is None:
        return None
    item = plain(item)
    return item if include_contact else _strip_contact(item)


def update_status(lead_id: str, status: str) -> None:
    table(LEADS_TABLE).update_item(
        Key={"lead_id": lead_id},
        UpdateExpression="SET #s = :s, updated = :u",
        ConditionExpression="attribute_exists(lead_id)",
        ExpressionAttributeNames={"#s": "status"},
        ExpressionAttributeValues={":s": status, ":u": now_iso()},
    )


def update_fields(lead_id: str, **fields) -> None:
    """Set extra attributes on a lead, e.g. lead_score=88, lead_rating='HOT'."""
    if not fields:
        return
    names = {f"#f{i}": k for i, k in enumerate(fields)}
    values = {f":v{i}": v for i, v in enumerate(fields.values())}
    expr = ", ".join(f"#f{i} = :v{i}" for i in range(len(fields)))
    table(LEADS_TABLE).update_item(
        Key={"lead_id": lead_id},
        UpdateExpression=f"SET {expr}, updated = :u",
        ConditionExpression="attribute_exists(lead_id)",
        ExpressionAttributeNames=names,
        ExpressionAttributeValues={**values, ":u": now_iso()},
    )


def list_leads() -> list[dict]:
    """Scan is fine at capstone scale (tens of leads). Never returns contact details."""
    resp = table(LEADS_TABLE).scan()
    items = resp.get("Items", [])
    while "LastEvaluatedKey" in resp:
        resp = table(LEADS_TABLE).scan(ExclusiveStartKey=resp["LastEvaluatedKey"])
        items += resp.get("Items", [])
    items = [_strip_contact(plain(i)) for i in items]
    return sorted(items, key=lambda i: i.get("created", ""), reverse=True)
