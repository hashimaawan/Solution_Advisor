"""Prospect page — Feature 1: the FORM view (submit request)."""
import re

import streamlit as st

from services.artifacts import upload_bytes, upload_text
from services.aws import INPUTS_BUCKET
from services.leads_repo import create_lead, get_lead, new_lead_id

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
MAX_PDF_MB = 10
MAX_AUDIO_MB = 20


def validate(company, name, email, audio, text, pdf) -> list[str]:
    errors = []
    if not company.strip():
        errors.append("Please enter your company name.")
    if not name.strip():
        errors.append("Please enter your name.")
    if not EMAIL_RE.match(email.strip()):
        errors.append("Please enter a valid email address.")
    if audio is None and len(text.strip()) < 50:
        errors.append("Please record/upload a voice note, or type at least 50 characters about your problem.")
    if pdf is not None and pdf.size > MAX_PDF_MB * 1024 * 1024:
        errors.append(f"The PDF must be under {MAX_PDF_MB} MB.")
    if audio is not None and audio.size > MAX_AUDIO_MB * 1024 * 1024:
        errors.append(f"The audio file must be under {MAX_AUDIO_MB} MB.")
    return errors


def save_submission(company, name, email, role, country, industry, audio, text, pdf) -> str:
    lead_id = new_lead_id(company)
    prefix = f"leads/{lead_id}"
    inputs = {}

    if audio is not None:
        ext = (audio.name.rsplit(".", 1)[-1] if "." in audio.name else "wav").lower()
        inputs["audio"] = upload_bytes(INPUTS_BUCKET, f"{prefix}/voicenote.{ext}", audio.getvalue(), audio.type or "audio/wav")
    if text.strip():
        inputs["description"] = upload_text(INPUTS_BUCKET, f"{prefix}/description.txt", text.strip())
    if pdf is not None:
        inputs["rfp"] = upload_bytes(INPUTS_BUCKET, f"{prefix}/rfp.pdf", pdf.getvalue(), "application/pdf")

    create_lead({
        "lead_id": lead_id,
        "company": company.strip(),
        "contact_name": name.strip(),
        "contact_email": email.strip(),
        "role": role.strip(),
        "country": country,
        "industry": industry,
        "status": "RECEIVED",
        "inputs": inputs,
    })
    return lead_id


# ---------------- page ----------------
st.title("Get a free AWS solution estimate")
st.write("Describe your problem. You'll get a reviewed estimate by email, usually within minutes.")

if "lead_id" in st.session_state:
    lead = get_lead(st.session_state["lead_id"], include_contact=True)
    st.success(f"Thanks, {(lead or {}).get('contact_name', '')} — we've received your request.")
    st.caption(f"Reference: {st.session_state['lead_id']}  ·  Status: {(lead or {}).get('status', 'unknown')}")
    st.info("Next feature: a live progress list will appear here.")
    with st.expander("Developer check (remove later): saved lead record"):
        st.json(lead or {})
    if st.button("Submit another request"):
        del st.session_state["lead_id"]
        st.rerun()
    st.stop()

with st.form("request_form"):
    c1, c2 = st.columns(2)
    company = c1.text_input("Company *")
    name = c2.text_input("Your name *")
    email = c1.text_input("Email *")
    role = c2.text_input("Your role")
    country = c1.selectbox("Country", ["Pakistan", "Germany", "United Kingdom", "United States", "UAE", "Other"])
    industry = c2.selectbox("Industry", ["Logistics", "Healthcare", "Retail / E-commerce", "Finance", "Education", "Other"])

    st.subheader("Tell us about your problem")
    st.caption("Record or upload a voice note, or type it below — either is fine.")
    recorded = st.audio_input("Record a voice note")
    uploaded_audio = st.file_uploader("…or upload an audio file", type=["mp3", "wav", "m4a"])
    text = st.text_area("…or type it here", height=150, placeholder="What problem are you trying to solve? Volumes, systems, budget, timeline…")

    pdf = st.file_uploader("Requirements document (optional)", type=["pdf"])
    submitted = st.form_submit_button("Get my estimate", type="primary")

if submitted:
    audio = recorded or uploaded_audio
    errors = validate(company, name, email, audio, text, pdf)
    if errors:
        for e in errors:
            st.error(e)
    else:
        with st.spinner("Saving your request…"):
            try:
                st.session_state["lead_id"] = save_submission(company, name, email, role, country, industry, audio, text, pdf)
            except Exception as ex:  # shown to developer during building
                st.error("Something went wrong on our side while saving your request.")
                st.exception(ex)
                st.stop()
        st.rerun()
