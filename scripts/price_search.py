"""Look up AWS prices from the terminal (same search the Cost Estimator uses).

    python scripts\\price_search.py --find textract
    python scripts\\price_search.py AmazonTextract "expense page" --region eu-central-1
    python scripts\\price_search.py manual "haiku"
    python scripts\\price_search.py AmazonEC2 "instanceType=t4g.small linux"   (huge services need a filter)
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "app"))

from backend.pricing import PriceBook, find_service_codes  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("service_code", nargs="?")
ap.add_argument("keywords", nargs="?", default="")
ap.add_argument("--region", default="eu-central-1")
ap.add_argument("--find")
args = ap.parse_args()

if args.find:
    print(find_service_codes(args.find) or "no match")
    sys.exit()
book = PriceBook(args.region, on_download=lambda c: print(f"(downloading {c} price list for {args.region} — first time only)…"))
results = book.search(args.service_code, args.keywords, limit=10)
print(f"{len(results)} result(s) for {args.service_code} '{args.keywords}' in {args.region}:")
for r in results:
    print(f"  [{r['id']}] ${r['price_usd']:g} per {r['unit']:12} {r['description'][:90]}  {r.get('usagetype', '')}")
