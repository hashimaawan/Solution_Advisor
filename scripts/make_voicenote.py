"""Create a test voice note with Amazon Polly (one neural voice). About 2 US cents each.

    python scripts\\make_voicenote.py                         (NorthPeak, as before -> testdata\\northpeak_voicenote.mp3)
    python scripts\\make_voicenote.py --scenario harborline   (British voice 'Amy' -> testdata\\harborline_voicenote.mp3)
"""
import argparse
import json
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "app"))

from services.aws import client  # noqa: E402

NORTHPEAK = (
    "Hi, I'm Ayesha Khan, Head of Support at NorthPeak Logistics. We're a freight forwarder in Lahore, "
    "and most of our clients are in Germany. My team is forty agents and we get around eight thousand emails "
    "a month: tracking questions, billing, customs, and damage claims. Honestly, half of them are repetitive. "
    "We'd like AI to draft replies, but a human must always click send. One wrong email about a damage claim "
    "could cost us a client. Our answers come from about sixty SOP documents on SharePoint, and emails come "
    "into an Outlook shared mailbox on Microsoft 365. Some customers write in Urdu, maybe fifteen percent. "
    "Our German clients require their data to stay in the EU. That's in our contracts. Shipment status is in "
    "a MySQL database. We're planning to move it to AWS. Budget for running costs is around four hundred "
    "dollars a month, and we'd like a pilot within eight weeks. You can reach me at ayesha dot khan at "
    "northpeak dot p k, or on zero three zero zero, one two three four five six seven."
)

ap = argparse.ArgumentParser()
ap.add_argument("--scenario")
args = ap.parse_args()
if args.scenario:
    sc = json.load(open(os.path.join(ROOT, "scenarios", f"{args.scenario}.json"), encoding="utf-8"))
    if "voice" not in sc:
        sys.exit(f"Scenario {args.scenario} has no voice script")
    text, voice, out = sc["voice"]["script"], sc["voice"].get("voice_id", "Joanna"), os.path.join(ROOT, sc["voice"]["file"])
else:
    text, voice, out = NORTHPEAK, "Joanna", os.path.join(ROOT, "testdata", "northpeak_voicenote.mp3")

os.makedirs(os.path.dirname(out), exist_ok=True)
resp = client("polly").synthesize_speech(Engine="neural", VoiceId=voice, OutputFormat="mp3", Text=text)
with open(out, "wb") as f:
    f.write(resp["AudioStream"].read())
print(f"Saved {out} ({os.path.getsize(out) // 1024} KB, {len(text)} characters, voice {voice})")
