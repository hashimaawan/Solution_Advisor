"""Feature 5A: download the AWS Well-Architected guides and upload them to the KB bucket.

    python scripts\\download_kb_docs.py            (download to kb_docs\\ and upload to s3://<KB_BUCKET>/well-architected/)
    python scripts\\download_kb_docs.py --no-upload
"""
import argparse
import os
import sys
import urllib.request

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "app"))

from services.aws import KB_BUCKET, client  # noqa: E402

BASE = "https://docs.aws.amazon.com/pdfs/wellarchitected/latest"
DOCS = {
    "well-architected-framework.pdf": f"{BASE}/framework/wellarchitected-framework.pdf",
    "generative-ai-lens.pdf": f"{BASE}/generative-ai-lens/generative-ai-lens.pdf",
    "serverless-applications-lens.pdf": f"{BASE}/serverless-applications-lens/wellarchitected-serverless-applications-lens.pdf",
    "security-pillar.pdf": f"{BASE}/security-pillar/wellarchitected-security-pillar.pdf",
    "cost-optimization-pillar.pdf": f"{BASE}/cost-optimization-pillar/wellarchitected-cost-optimization-pillar.pdf",
}

ap = argparse.ArgumentParser()
ap.add_argument("--no-upload", action="store_true")
args = ap.parse_args()

folder = os.path.join(os.path.dirname(__file__), "..", "kb_docs")
os.makedirs(folder, exist_ok=True)
ok = []
for name, url in DOCS.items():
    path = os.path.join(folder, name)
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=60) as r, open(path, "wb") as f:
            f.write(r.read())
        print(f"  downloaded  {name}  ({os.path.getsize(path) // 1024} KB)")
        ok.append(name)
    except Exception as e:  # noqa: BLE001
        print(f"  FAILED      {name}  <- {e}\n              Open the guide's web page, click 'PDF' at the top, save it as kb_docs\\{name}")

if args.no_upload:
    sys.exit(0)
if not KB_BUCKET:
    sys.exit("KB_BUCKET is not set in .env")
for name in sorted(os.listdir(folder)):
    if name.lower().endswith(".pdf"):
        client("s3").upload_file(os.path.join(folder, name), KB_BUCKET, f"well-architected/{name}")
        print(f"  uploaded    s3://{KB_BUCKET}/well-architected/{name}")
print("\nNext: in the Knowledge Base console, click Sync on the data source.")
