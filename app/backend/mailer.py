"""Feature 10 — send the approved brief by email (Amazon SES). No AI here: a fixed template + one API call.

This is the ONLY step that reads the prospect's contact details (straight from DynamoDB).
Logs and the audit trail only ever show a masked address like a***@northpeak.pk.
"""
import re

import markdown as md_lib

from services.aws import BOOKING_URL, SES_SENDER, client

MERMAID = re.compile(r"```mermaid\s*\n.*?```", re.S)
DIAGRAM_NOTE = "*(The architecture diagram is shown in your online estimate.)*"


def mask_email(email: str) -> str:
    if not email or "@" not in email:
        return "—"
    name, domain = email.split("@", 1)
    return f"{name[:1]}***@{domain}"


def build_email(company: str, first_name: str, brief_md: str) -> tuple[str, str, str]:
    """Returns (subject, html, text)."""
    body_md = MERMAID.sub(DIAGRAM_NOTE, brief_md).replace("](#)", f"]({BOOKING_URL})")
    greeting = f"Hi {first_name}," if first_name else "Hello,"
    intro = ("Thank you for describing your project. Here is your AWS solution estimate, "
             "reviewed by one of our solutions architects.")
    sign = "Kind regards,\nThe Solutions team"
    text = f"{greeting}\n\n{intro}\n\n{body_md}\n\n{sign}\n"
    html_body = md_lib.markdown(body_md, extensions=["tables"])
    html = f"""<!doctype html><html><body style="font-family:Arial,Helvetica,sans-serif;color:#1f2937;max-width:680px;margin:auto;line-height:1.5">
<p>{greeting}</p><p>{intro}</p>
<div style="border:1px solid #e5e7eb;border-radius:8px;padding:16px 20px">{html_body}</div>
<p style="margin-top:20px">Kind regards,<br>The Solutions team</p>
</body></html>"""
    return f"Your AWS solution estimate — {company}", html, text


def send(to_email: str, subject: str, html: str, text: str) -> str:
    if not SES_SENDER or "your.verified" in SES_SENDER:
        raise RuntimeError("SES_SENDER is not set in .env — verify an email identity in SES first (Feature 10, step 10.2)")
    resp = client("sesv2").send_email(
        FromEmailAddress=SES_SENDER,
        Destination={"ToAddresses": [to_email]},
        Content={"Simple": {"Subject": {"Data": subject, "Charset": "UTF-8"},
                            "Body": {"Html": {"Data": html, "Charset": "UTF-8"}, "Text": {"Data": text, "Charset": "UTF-8"}}}},
    )
    return resp["MessageId"]
