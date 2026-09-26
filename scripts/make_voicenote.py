"""Create the NorthPeak test voice note with Amazon Polly (one neural voice).

    python scripts\\make_voicenote.py
    -> testdata\\northpeak_voicenote.mp3   (about 2 minutes, costs ~2 US cents)
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "app"))

from services.aws import client  # noqa: E402

TEXT = (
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

out = os.path.join(os.path.dirname(__file__), "..", "testdata", "northpeak_voicenote.mp3")
os.makedirs(os.path.dirname(out), exist_ok=True)
resp = client("polly").synthesize_speech(Engine="neural", VoiceId="Joanna", OutputFormat="mp3", Text=TEXT)
with open(out, "wb") as f:
    f.write(resp["AudioStream"].read())
print(f"Saved {os.path.abspath(out)} ({os.path.getsize(out) // 1024} KB, {len(TEXT)} characters)")
