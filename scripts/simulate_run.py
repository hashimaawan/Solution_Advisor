"""Feature 2 test: pretend to be the agents and write NorthPeak-style progress events for a lead.

Usage (from the project folder, venv active):
    python scripts\\simulate_run.py --lead no-058e
    python scripts\\simulate_run.py --lead no-058e --fast        (about 10 s instead of ~45 s)
    python scripts\\simulate_run.py --lead no-058e --clear       (delete this lead's old events first)
"""
import argparse
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "app"))

from services.events_repo import clear_events, emit_event  # noqa: E402
from services.leads_repo import get_lead, update_status  # noqa: E402

# (delay_before_seconds, agent, stage, kind, level, message)
SCRIPT = [
    (0.5, "Supervisor", "plan", "start", "info", "Plan: 10 steps · 1 prospect clarification · 1 reviewer check"),
    (2.0, "Intake", "intake", "start", "info", "Reading RFP (3 pages) and description"),
    (3.0, "Intake", "intake", "result", "success", "Text extracted · 1 table found (email mix)"),
    (1.5, "Guardrails", "guardrails", "result", "info", "Masked 2 personal details"),
    (3.0, "Req. Analyst", "requirements", "result", "info", "10 requirements · 4 constraints · 1 conflict · 2 unknowns"),
    (1.0, "Req. Analyst", "requirements", "result", "warn", "Budget conflict: $400 (description) vs $500 (RFP) — will ask prospect"),
    (3.0, "Architect", "architecture", "result", "info", "Design v1 · 9 KB citations"),
    (2.5, "Cost Estimator", "cost", "result", "warn", "v1 expected $619.50/month — over $400 budget"),
    (3.0, "Critic", "critic", "result", "warn", "REVISE · 1 blocker · 3 major · 1 minor"),
    (3.5, "Architect", "architecture", "result", "info", "Design v2 · all 5 fixes applied"),
    (2.0, "Cost Estimator", "cost", "result", "success", "v2 range $150–$238/month"),
    (2.5, "Critic", "critic", "result", "success", "APPROVE · R5 ungrounded, reviewer to verify"),
    (2.0, "Offering Matcher", "offers", "result", "info", "OF1 (20) · OF2 (18) · OF3 (13) · Lead HOT 88"),
    (2.0, "Brief Writer", "brief", "result", "success", "Draft brief ready"),
    (0.5, "Supervisor", "review", "pause", "info", "Waiting for reviewer…"),
]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--lead", required=True, help="lead id, e.g. no-058e")
    ap.add_argument("--fast", action="store_true", help="run ~4x faster")
    ap.add_argument("--clear", action="store_true", help="delete this lead's existing events first")
    args = ap.parse_args()

    if not get_lead(args.lead):
        sys.exit(f"Lead {args.lead} not found in the leads table. Copy the id from the reviewer console.")

    if args.clear:
        print(f"Deleted {clear_events(args.lead)} old events")

    speed = 0.25 if args.fast else 1.0
    update_status(args.lead, "PROCESSING")
    print(f"Simulating run for {args.lead} — watch both pages update…")
    for delay, agent, stage, kind, level, msg in SCRIPT:
        time.sleep(delay * speed)
        emit_event(args.lead, agent, stage, msg, kind=kind, level=level)
        print(f"  {agent:16} {msg}")
    update_status(args.lead, "WAITING_FOR_REVIEW")
    print("Done. Lead status is now WAITING_FOR_REVIEW.")


if __name__ == "__main__":
    main()
