"""Run (or re-run) intake for an existing lead from the terminal — shows full errors.

    python scripts\\run_intake.py --lead no-xxxx
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "app"))

from backend.runner import run_intake  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--lead", required=True)
args = ap.parse_args()
result = run_intake(args.lead)
print(json.dumps({k: (v if k != "rfp" else {**v, "text_by_page": "…"}) for k, v in result.items()}, indent=2)[:3000])
print("\nSaved to advisor-outputs/%s/intake.json" % args.lead)
