"""Prospect page — FORM view (Feature 1) + live PROCESSING view (Feature 2)."""
import re

import streamlit as st

from components.event_feed import fetch_events
from components.brief_panel import preview
from components.progress_steps import render_progress
from services.artifacts import upload_bytes, upload_text
from backend.runner import load, load_text, resume_in_background, start_in_background
from services.aws import AUTO_RUN, BOOKING_URL, INPUTS_BUCKET
from services.leads_repo import create_lead, get_lead, new_lead_id, update_status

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


@st.fragment(run_every=2)
def live_progress(lead_id: str) -> None:
    """Re-runs every 2 s on its own, without reloading the rest of the page."""
    lead = get_lead(lead_id) or {}
    status = lead.get("status", "RECEIVED")
    if status == "WAITING_FOR_PROSPECT":
        st.rerun()  # reload the whole page so the questions appear
    events = fetch_events(lead_id)
    render_progress(events, status)
    with st.expander("Developer check (remove later)"):
        st.write(f"Status: `{status}` · events received: {len(events)}")
        if events:
            st.json(events[-1])


def questions_view(lead_id: str) -> None:
    reqs = load(lead_id, "requirements.json") or {}
    questions = reqs.get("questions_for_prospect", [])
    st.subheader("A few quick questions so your estimate is accurate")
    with st.form(f"questions_{lead_id}"):
        answers = {}
        for i, q in enumerate(questions, 1):
            answers[q["id"]] = st.pills(f"{i}. {q['text']}", q["options"], selection_mode="single",
                                        key=f"ans_{lead_id}_{q['id']}")
        go = st.form_submit_button("Continue", type="primary")
    if go:
        missing = [i for i, q in enumerate(questions, 1) if not answers.get(q["id"])]
        if missing:
            st.error("Please answer question " + ", ".join(map(str, missing)) + " before continuing.")
            return
        update_status(lead_id, "PROCESSING")  # stops the questions showing twice
        resume_in_background(lead_id, answers)
        st.rerun()


# ---------------- page ----------------
st.title("Get a free AWS solution estimate")

# Keep the lead across page refreshes: ?lead=no-xxxx in the address bar
if "lead_id" not in st.session_state and st.query_params.get("lead"):
    if get_lead(st.query_params["lead"]):
        st.session_state["lead_id"] = st.query_params["lead"]

if "lead_id" in st.session_state:
    lead_id = st.session_state["lead_id"]
    lead = get_lead(lead_id, include_contact=True) or {}
    first = (lead.get("contact_name") or "").split(" ")[0]
    if lead.get("status") == "WAITING_FOR_PROSPECT":
        st.success(f"Thanks{', ' + first if first else ''} — we've read your request.")
        questions_view(lead_id)
    elif lead.get("status") == "BRIEF_SENT":
        from backend.mailer import mask_email
        st.success(f"Your estimate is on its way to {mask_email(lead.get('contact_email', ''))}.")
        st.caption(f"Reference: {lead_id} · sent {lead.get('sent_at', '')}")
        final = load_text(lead_id, "solution-brief-final.md")
        if final:
            with st.container(border=True):
                preview(final)
        st.link_button("Book your free Discovery Workshop", BOOKING_URL, type="primary")
    else:
        st.success(f"Thanks{', ' + first if first else ''} — we're working on your estimate.")
        st.caption(f"Reference: {lead_id}")
        live_progress(lead_id)
    if st.button("Submit another request"):
        del st.session_state["lead_id"]
        st.query_params.clear()
        st.rerun()
    st.stop()

st.write("Describe your problem. You'll get a reviewed estimate by email, usually within minutes.")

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
                lead_id = save_submission(company, name, email, role, country, industry, audio, text, pdf)
                st.session_state["lead_id"] = lead_id
                st.query_params["lead"] = lead_id
                if AUTO_RUN:
                    start_in_background(lead_id)  # the agents start working now
            except Exception as ex:  # shown to developer during building
                st.error("Something went wrong on our side while saving your request.")
                st.exception(ex)
                st.stop()
        st.rerun()
