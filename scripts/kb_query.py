"""Feature 5A: test the Knowledge Base from code (works for Managed and self-managed KBs).

    python scripts\\kb_query.py                              (runs 4 NorthPeak design questions)
    python scripts\\kb_query.py "how to keep data in one region"
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "app"))

from backend.kb import retrieve, search_mode  # noqa: E402

QUESTIONS = sys.argv[1:] or [
    "human review of generative AI output before it is sent",
    "grounding answers in company documents with retrieval augmented generation",
    "keeping customer data and processing in a specific region for data residency",
    "event-driven serverless processing of incoming messages with a queue",
]

for q in QUESTIONS:
    results = retrieve(q, n=5)
    print(f"\nQ: {q}   [{search_mode()} search]")
    if not results:
        print("  (no results — has the data source finished syncing?)")
    for r in results:
        score = f"{r['score']:.3f}" if isinstance(r["score"], (int, float)) else "  n/a"
        print(f"  {score}  {r['file'][:38]:38}  {r['text'][:150]}…")
