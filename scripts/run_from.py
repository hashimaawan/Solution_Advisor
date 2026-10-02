"""Re-run the pipeline for an existing lead FROM a chosen stage, reusing saved files.
Saves time and money: e.g. testing the Architect doesn't repeat Transcribe, Textract or the questions.

    python scripts\\run_from.py --lead no-xxxx --from architecture
    python scripts\\run_from.py --lead no-xxxx --from cost             (re-price only, cheapest)
    python scripts\\run_from.py --lead no-xxxx --from critic           (review the latest design; may revise up to v+1)
    python scripts\\run_from.py --lead no-xxxx --from offers           (recommendations + lead score only)
    python scripts\\run_from.py --lead no-xxxx --from brief            (write the brief -> WAITING_FOR_REVIEW)
    python scripts\\run_from.py --lead no-xxxx --from requirements     (asks the prospect again)
    python scripts\\run_from.py --lead no-xxxx --from intake           (full run, like a new submission)
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "app"))

from backend import runner  # noqa: E402

STAGES = {
    "intake": runner.run_pipeline,             # intake -> requirements -> (pause)
    "requirements": runner.run_requirements,   # requirements -> (pause, or continues)
    "architecture": runner.continue_after_requirements,   # architect -> cost -> critic loop
    "cost": runner.run_cost,                              # re-price the latest design only
    "critic": runner.run_review_loop,                     # critic loop on the latest design + cost
    "offers": runner.run_offers,                          # offering matcher + lead score only (about 1 cent)
    "brief": runner.run_brief,                            # rewrite the brief only (about 1 cent) -> waits for reviewer
    "send": runner.send_brief,                            # email the APPROVED brief (after the reviewer approved)
}

ap = argparse.ArgumentParser()
ap.add_argument("--lead", required=True)
ap.add_argument("--from", dest="stage", required=True, choices=list(STAGES))
ap.add_argument("--remote", action="store_true", help="run it on AgentCore Runtime instead of this machine")
args = ap.parse_args()
if args.remote:
    from services import runtime_client  # noqa: E402
    print(runtime_client.from_stage(args.lead, args.stage))
    print("Started on AgentCore Runtime — watch the console's activity log.")
    sys.exit()
print(f"Running {args.lead} from '{args.stage}' — watch the console's activity log…")
STAGES[args.stage](args.lead)
print("Done. Status:", runner.get_lead(args.lead).get("status"))
