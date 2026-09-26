"""Progress events — DynamoDB table advisor_events.

  partition key: lead_id (String)
  sort key:      sk      (String)  = "<epoch_ms 13 digits>#<4 random hex>"

Because sk starts with the time, a Query returns events in time order, and a page can
ask only for events newer than the last one it saw (sk > last_sk). The real agents will
call emit_event() exactly like the simulator does.
"""
import time
import uuid
from datetime import datetime, timezone

from boto3.dynamodb.conditions import Key

from services._ddb import plain
from services.aws import EVENTS_TABLE, table

KINDS = ("start", "result", "pause", "resume", "error", "human")
LEVELS = ("info", "success", "warn", "error")


def emit_event(lead_id: str, agent: str, stage: str, message: str,
               kind: str = "result", level: str = "info", artifact: str | None = None) -> dict:
    ms = time.time_ns() // 1_000_000
    event = {
        "lead_id": lead_id,
        "sk": f"{ms:013d}#{uuid.uuid4().hex[:4]}",
        "ts": datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
        "ms": ms,
        "agent": agent,
        "stage": stage,
        "kind": kind if kind in KINDS else "result",
        "level": level if level in LEVELS else "info",
        "message": message,
    }
    if artifact:
        event["artifact"] = artifact
    table(EVENTS_TABLE).put_item(Item=event)
    return event


def list_events_after(lead_id: str, after_key: str | None = None) -> tuple[list[dict], str | None]:
    """Events newer than after_key (an sk value), oldest first. Returns (events, newest_sk_seen)."""
    cond = Key("lead_id").eq(lead_id)
    if after_key:
        cond = cond & Key("sk").gt(after_key)
    kw = {"KeyConditionExpression": cond, "ScanIndexForward": True}
    items = []
    while True:
        resp = table(EVENTS_TABLE).query(**kw)
        items += resp.get("Items", [])
        if "LastEvaluatedKey" not in resp:
            break
        kw["ExclusiveStartKey"] = resp["LastEvaluatedKey"]
    events = [plain(i) for i in items]
    return events, (events[-1]["sk"] if events else after_key)


def clear_events(lead_id: str) -> int:
    events, _ = list_events_after(lead_id)
    with table(EVENTS_TABLE).batch_writer() as batch:
        for e in events:
            batch.delete_item(Key={"lead_id": lead_id, "sk": e["sk"]})
    return len(events)
