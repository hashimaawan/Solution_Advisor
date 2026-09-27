"""Run (or re-run) the Requirements Analyst for a lead that already has intake.json.
Shows full errors and prints the result. The lead will pause for prospect answers as usual.

    python scripts\\run_requirements.py --lead no-xxxx
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "app"))

from backend.runner import run_requirements  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--lead", required=True)
args = ap.parse_args()
print(json.dumps(run_requirements(args.lead), indent=2))
