"""Feature 10: check SES and send a test email.

    python scripts\\ses_check.py                        (sandbox status + verified identities)
    python scripts\\ses_check.py --send-test you@x.com  (sends a tiny test email from SES_SENDER)
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "app"))

from backend import mailer  # noqa: E402
from services.aws import REGION, SES_SENDER, client  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--send-test")
args = ap.parse_args()
ses = client("sesv2")
acct = ses.get_account()
print(f"Region {REGION} · production access: {acct.get('ProductionAccessEnabled')} "
      f"({'can send to anyone' if acct.get('ProductionAccessEnabled') else 'SANDBOX: only to verified addresses'})")
print(f"Sending enabled: {acct.get('SendingEnabled')} · quota: {acct.get('SendQuota', {}).get('Max24HourSend')} emails / 24 h")
ids = ses.list_email_identities().get("EmailIdentities", [])
print("Identities:")
for i in ids:
    print(f"  {i['IdentityName']:40} {i.get('IdentityType'):14} verified={i.get('VerificationStatus', i.get('SendingEnabled'))}")
print(f"SES_SENDER in .env: {SES_SENDER or '(not set)'}")
if args.send_test:
    mid = mailer.send(args.send_test, "Solution Advisor — SES test", "<p>It works.</p>", "It works.")
    print(f"Test email sent · message id {mid}")
