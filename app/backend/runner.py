"""Runs the backend pipeline for a lead.

Features 3-10: runs on your laptop in a background thread.
Feature 11: the same steps move to AgentCore Runtime.

Pipeline so far:
  intake (F3) -> requirements (F4) -> [PAUSE: prospect answers] -> apply answers (F4) -> ... (F5+)
"""
import threading
import traceback

from backend import brief_writer, mailer, cost_estimator, critic, intake, offering_matcher, requirements_analyst, solutions_architect, supervisor
from datetime import datetime, timezone

MAX_CRITIC_ROUNDS = 2
from services import artifacts
from services.aws import OUTPUTS_BUCKET, PRICE_TOOL_MODE
from services.events_repo import emit_event
from services.leads_repo import get_lead, update_fields, update_status


def key(lead_id: str, name: str) -> str:
    return f"{lead_id}/{name}"


def load(lead_id: str, name: str) -> dict | None:
    return artifacts.get_json(OUTPUTS_BUCKET, key(lead_id, name))


def save(lead_id: str, name: str, data: dict) -> str:
    return artifacts.put_json(OUTPUTS_BUCKET, key(lead_id, name), data)


def save_text(lead_id: str, name: str, text: str, content_type: str = "text/markdown; charset=utf-8") -> str:
    return artifacts.upload_bytes(OUTPUTS_BUCKET, key(lead_id, name), text.encode("utf-8"), content_type)


def load_text(lead_id: str, name: str) -> str | None:
    try:
        return artifacts.get_text(OUTPUTS_BUCKET, key(lead_id, name))
    except Exception:  # noqa: BLE001
        return None


def append_audit(lead_id: str, entry: dict) -> None:
    """Every human action: who, what, when."""
    trail = (load(lead_id, "audit.json") or {}).get("entries", [])
    trail.append({**entry, "at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")})
    save(lead_id, "audit.json", {"lead_id": lead_id, "entries": trail})


# ---------------- Feature 3: intake ----------------
def run_intake(lead_id: str) -> dict:
    lead = get_lead(lead_id)  # contact details are NOT included
    if lead is None:
        raise ValueError(f"Lead {lead_id} not found")
    inputs = lead.get("inputs", {})
    update_status(lead_id, "PROCESSING")
    emit_event(lead_id, "Supervisor", "plan", "Run started · intake → requirements → prospect questions", kind="start")

    result = {"lead_id": lead_id, "form": {k: lead.get(k) for k in ("company", "industry", "country", "role")}}
    pii_total: dict = {}

    if "audio" in inputs:
        emit_event(lead_id, "Intake", "intake", "Transcribing voice note (Amazon Transcribe)…", kind="start")
        tr = intake.transcribe_audio(lead_id, inputs["audio"])
        masked, counts = intake.mask_pii(tr["text"])
        intake._merge(pii_total, counts)
        result["voice_note"] = {"duration_sec": tr["duration_sec"], "text": masked, "source": inputs["audio"]}
        emit_event(lead_id, "Intake", "intake",
                   f"Voice note transcribed · {tr['duration_sec'] or '?'} s · {len(tr['text'].split())} words", level="success")

    if "description" in inputs:
        raw = artifacts.get_text(*artifacts.split_uri(inputs["description"]))
        masked, counts = intake.mask_pii(raw)
        intake._merge(pii_total, counts)
        result["description"] = {"text": masked, "source": inputs["description"]}
        emit_event(lead_id, "Intake", "intake", f"Typed description read · {len(raw.split())} words")

    if "rfp" in inputs:
        emit_event(lead_id, "Intake", "intake", "Reading RFP PDF (Amazon Textract · tables + layout)…", kind="start")
        rfp = intake.analyze_pdf(inputs["rfp"])
        masked_pages = {}
        for page, text in rfp["text_by_page"].items():
            masked_pages[page], counts = intake.mask_pii(text)
            intake._merge(pii_total, counts)
        result["rfp"] = {"pages": rfp["pages"], "text_by_page": masked_pages, "tables": rfp["tables"], "source": inputs["rfp"]}
        emit_event(lead_id, "Intake", "intake",
                   f"RFP read · {rfp['pages']} pages · {len(rfp['tables'])} table(s) found", level="success")

    result["pii_masked"] = pii_total
    n = sum(pii_total.values())
    detail = ", ".join(f"{v} {k.lower()}" for k, v in pii_total.items()) or "none found"
    emit_event(lead_id, "Guardrails", "guardrails", f"Masked {n} personal detail(s) · {detail}",
               level="success" if n else "info")

    uri = save(lead_id, "intake.json", result)
    emit_event(lead_id, "Intake", "intake", "Intake complete · saved intake.json", level="success", artifact=uri)
    update_status(lead_id, "INTAKE_DONE")
    return result


# ---------------- Feature 4: requirements + prospect questions ----------------
def run_requirements(lead_id: str) -> dict:
    data = load(lead_id, "intake.json")
    if data is None:
        raise RuntimeError("intake.json not found — run intake first")
    update_status(lead_id, "PROCESSING")
    emit_event(lead_id, "Req. Analyst", "requirements", "Analysing needs (Claude Haiku 4.5)…", kind="start")
    reqs, usage = requirements_analyst.analyse(data)
    reqs["usage"] = usage
    uri = save(lead_id, "requirements.json", reqs)

    emit_event(lead_id, "Req. Analyst", "requirements",
               f"{len(reqs['requirements'])} requirements · {len(reqs['constraints'])} constraints · "
               f"{len(reqs['conflicts'])} conflict(s) · {len(reqs['unknowns'])} unknown(s) · "
               f"{usage['inputTokens']}/{usage['outputTokens']} tokens", level="success", artifact=uri)
    for k in reqs["conflicts"]:
        emit_event(lead_id, "Req. Analyst", "requirements", f"Conflict {k['id']}: {k['source_a']} vs {k['source_b']}", level="warn")

    if reqs["questions_for_prospect"]:
        emit_event(lead_id, "Supervisor", "clarify",
                   f"Waiting for prospect to answer {len(reqs['questions_for_prospect'])} question(s)…", kind="pause")
        update_status(lead_id, "WAITING_FOR_PROSPECT")
    else:
        finish_requirements(lead_id, reqs, {})
        continue_after_requirements(lead_id)
    return reqs


def finish_requirements(lead_id: str, reqs: dict, answers: dict) -> dict:
    final = requirements_analyst.apply_answers(reqs, answers)
    uri = save(lead_id, "requirements_final.json", final)
    emit_event(lead_id, "Req. Analyst", "requirements", "Requirements final · saved requirements_final.json",
               level="success", artifact=uri)
    update_status(lead_id, "REQUIREMENTS_DONE")
    return final


def resume_after_answers(lead_id: str, answers: dict) -> dict:
    reqs = load(lead_id, "requirements.json")
    if reqs is None:
        raise RuntimeError("requirements.json not found")
    save(lead_id, "answers.json", {"lead_id": lead_id, "answers": answers})
    summary = " · ".join(f"{k}: {v}" for k, v in answers.items())
    append_audit(lead_id, {"step": "CLARIFY_WITH_PROSPECT", "by": "prospect", "action": "answered", "details": answers})
    emit_event(lead_id, "Prospect", "clarify", f"Answered — {summary}", kind="human", level="success")
    update_status(lead_id, "PROCESSING")
    emit_event(lead_id, "Supervisor", "clarify", "Resuming with the prospect's answers", kind="resume")
    final = finish_requirements(lead_id, reqs, answers)
    continue_after_requirements(lead_id)
    return final


def continue_after_requirements(lead_id: str) -> None:
    """Everything after the requirements are final: design → cost → critic loop → offers → brief → ⏸ reviewer."""
    run_architecture(lead_id)
    run_cost(lead_id)
    run_review_loop(lead_id)
    run_offers(lead_id)
    run_brief(lead_id)


# ---------------- Feature 5B: Solutions Architect ----------------
def _next_version(lead_id: str, prefix: str) -> int:
    """architecture -> counts architecture_v*.json; critic_r -> counts critic_r*.json."""
    stem = prefix if prefix.endswith("_r") else f"{prefix}_v"
    keys = artifacts.list_keys(OUTPUTS_BUCKET, f"{lead_id}/{stem}")
    return len([k for k in keys if k.endswith(".json")]) + 1


def run_architecture(lead_id: str, previous: dict | None = None, feedback: str | None = None) -> dict:
    reqs = load(lead_id, "requirements_final.json")
    if reqs is None:
        raise RuntimeError("requirements_final.json not found — finish requirements first")
    form = (load(lead_id, "intake.json") or {}).get("form", {})
    version = _next_version(lead_id, "architecture")
    update_status(lead_id, "PROCESSING")
    what = f"Revising → v{version} using the Critic's findings" if feedback else f"Designing v{version}"
    emit_event(lead_id, "Architect", "architecture", f"{what} (Claude Sonnet + AWS guidance search)…", kind="start")

    def on_search(query, results):
        top = results[0] if results else None
        detail = f"top: {top['file']} ({top['score']:.2f})" if top and top.get("score") is not None else "no results"
        emit_event(lead_id, "Architect", "architecture", f"🔎 {query} — {detail}")

    arch, usage, searches = solutions_architect.design(reqs, form, on_search=on_search, previous=previous, feedback=feedback)
    arch.update(version=version, usage=usage)
    save(lead_id, f"architecture_v{version}.json", arch)
    uri = save(lead_id, "architecture.json", arch)  # always the latest version

    g = [d["grounding"] for d in arch["decisions"] if d["grounding"] != "n/a"]
    emit_event(lead_id, "Architect", "architecture",
               f"Design v{version} · {len(arch['components'])} components · {len(arch['bill_of_materials'])} BOM lines · "
               f"grounding {g.count('strong')} strong / {g.count('partial')} partial / {g.count('none')} none · "
               f"{len(searches)} searches · {usage['inputTokens']}/{usage['outputTokens']} tokens",
               level="success", artifact=uri)
    for w in arch["warnings"]:
        emit_event(lead_id, "Architect", "architecture", f"Check: {w}", level="warn")
    update_status(lead_id, "ARCHITECTURE_DONE")
    return arch


# ---------------- Feature 6: Cost Estimator ----------------
def run_cost(lead_id: str, note: str | None = None) -> dict:
    arch = load(lead_id, "architecture.json")
    reqs = load(lead_id, "requirements_final.json")
    if arch is None or reqs is None:
        raise RuntimeError("architecture.json / requirements_final.json not found — run the Architect first")
    version = arch.get("version", 1)
    update_status(lead_id, "PROCESSING")
    emit_event(lead_id, "Cost Estimator", "cost",
               f"Pricing design v{version} · {len(arch['bill_of_materials'])} BOM lines · region {arch.get('region')}…", kind="start")

    def on_search(code, keywords, results):
        emit_event(lead_id, "Cost Estimator", "cost", f"💲 {code} · '{keywords}' → {len(results)} price(s)")

    def on_download(code):
        where = "via AgentCore Gateway" if PRICE_TOOL_MODE == "gateway" else "first time; cached 7 days"
        emit_event(lead_id, "Cost Estimator", "cost", f"⏳ Fetching AWS price list for {code} ({where})…")

    cost, usage = cost_estimator.estimate(arch, reqs, on_search=on_search, on_download=on_download, note=note)
    cost.update(version=version, usage=usage)
    save(lead_id, f"cost_v{version}.json", cost)
    uri = save(lead_id, "cost.json", cost)

    t, b = cost["totals"], cost["budget_usd"]
    verdict = "no budget given" if b is None else ("within budget" if cost["within_budget"] else "OVER budget")
    emit_event(lead_id, "Cost Estimator", "cost",
               f"v{version} range ${t['low']:,.2f} / ${t['expected']:,.2f} / ${t['high']:,.2f} per month · "
               f"budget {('$' + format(b, ',.0f')) if b is not None else '—'} → {verdict} · "
               f"{len(cost['lines'])} priced, {len(cost['unpriced'])} unpriced · {len(cost['searches'])} searches",
               level="success" if cost["within_budget"] in (True, None) and cost["complete"] else "warn", artifact=uri)
    for u in cost["unpriced"]:
        emit_event(lead_id, "Cost Estimator", "cost", f"Unpriced line {u['line']} ({u['item']}): {u['reason']}", level="warn")
    for w in cost["warnings"]:
        emit_event(lead_id, "Cost Estimator", "cost", f"Check: {w}", level="warn")
    update_status(lead_id, "COST_DONE")
    return cost


# ---------------- Feature 7: Critic + revise loop ----------------
def run_critic(lead_id: str, round_no: int) -> dict:
    reqs, arch, cost = load(lead_id, "requirements_final.json"), load(lead_id, "architecture.json"), load(lead_id, "cost.json")
    if not (reqs and arch and cost):
        raise RuntimeError("requirements_final / architecture / cost not found — run the earlier stages first")
    update_status(lead_id, "PROCESSING")
    emit_event(lead_id, "Critic", "critic", f"Round {round_no}: reviewing design v{arch.get('version')} + cost (Claude Sonnet)…", kind="start")
    result, usage = critic.review(reqs, arch, cost, round_no)
    result["usage"] = usage
    save(lead_id, f"critic_r{round_no}.json", result)
    uri = save(lead_id, "critic.json", result)
    c = result["counts"]
    emit_event(lead_id, "Critic", "critic",
               f"Round {round_no}: {result['verdict']} · {c['blocker']} blocker · {c['major']} major · {c['minor']} minor · "
               f"{usage['inputTokens']}/{usage['outputTokens']} tokens",
               level="success" if result["verdict"] == "APPROVE" else "warn", artifact=uri)
    for f in result["findings"]:
        if f["severity"] in ("blocker", "major"):
            who = "rule" if f["by"] == "rule" else "critic"
            emit_event(lead_id, "Critic", "critic", f"{f['id']} {f['severity']} ({f['ref']}, {who}): {f['issue']}", level="warn")
    return result


def run_review_loop(lead_id: str) -> dict:
    """Critic → (revise → cost → critic) … at most MAX_CRITIC_ROUNDS reviews per run.
    Review numbers continue across re-runs (review 3, 4 … if you re-run), so no file is overwritten.
    If the run ends with open issues, the BEST design reviewed in THIS run is kept (it may be an earlier version)."""
    result = None
    reviewed = []                                   # [{"review": critic result, "cost": cost of that version}] this run
    done_before = _next_version(lead_id, "critic_r") - 1
    first, last = done_before + 1, done_before + MAX_CRITIC_ROUNDS
    for round_no in range(first, last + 1):
        result = run_critic(lead_id, round_no)
        reviewed.append({"review": result, "cost": load(lead_id, "cost.json") or {}})
        if result["verdict"] == "APPROVE":
            _mark_in_use(lead_id, result["design_version"], "approved by the Critic")
            emit_event(lead_id, "Supervisor", "critic", f"Design v{result['design_version']} approved by the Critic", level="success")
            update_status(lead_id, "CRITIC_APPROVED")
            return result
        if round_no == last:
            break
        run_architecture(lead_id, previous=load(lead_id, "architecture.json"), feedback=critic.feedback_text(result))
        run_cost(lead_id)
    emit_event(lead_id, "Supervisor", "critic",
               f"Round limit ({MAX_CRITIC_ROUNDS}) reached — open findings go to the human reviewer", level="warn")
    result = _keep_best_version(lead_id, reviewed) or result
    update_status(lead_id, "CRITIC_OPEN_ISSUES")
    return result


def _mark_in_use(lead_id: str, version: int, reason: str) -> None:
    """Record on architecture.json which version is in use and why (the console shows it)."""
    arch = load(lead_id, "architecture.json") or {}
    if arch.get("version") == version:
        arch["in_use"] = {"version": version, "reason": reason}
        save(lead_id, "architecture.json", arch)


def _keep_best_version(lead_id: str, reviewed: list[dict]) -> dict | None:
    """Compare the versions reviewed in this run with code (no AI) and restore the best one as the 'latest' files."""
    if not reviewed:
        return None
    latest = reviewed[-1]
    best = min(reviewed, key=lambda r: critic.version_rank(r["review"], r["cost"]))
    vb = best["review"]["design_version"]
    if best is latest:
        _mark_in_use(lead_id, vb, "latest version (no earlier version in this run was better)")
        return latest["review"]
    reason = critic.explain_choice(best, latest)
    arch = load(lead_id, f"architecture_v{vb}.json")
    cost = load(lead_id, f"cost_v{vb}.json")
    if not (arch and cost):                         # files missing: keep what we have rather than mix versions
        return latest["review"]
    arch["in_use"] = {"version": vb, "reason": f"kept instead of v{latest['review']['design_version']}: {reason}"}
    save(lead_id, "architecture.json", arch)
    save(lead_id, "cost.json", cost)
    save(lead_id, "critic.json", best["review"])     # architecture, cost and critic must describe the same version
    emit_event(lead_id, "Supervisor", "critic", f"Kept design v{vb}: {reason}", level="warn",
               artifact=f"s3://{OUTPUTS_BUCKET}/{key(lead_id, 'architecture.json')}")
    return best["review"]


# ---------------- Feature 8: Offering Matcher + lead score ----------------
def run_offers(lead_id: str, note: str | None = None) -> dict:
    reqs, arch, cost = load(lead_id, "requirements_final.json"), load(lead_id, "architecture.json"), load(lead_id, "cost.json")
    if not (reqs and arch and cost):
        raise RuntimeError("requirements_final / architecture / cost not found — run the earlier stages first")
    crit = load(lead_id, "critic.json")
    form = (load(lead_id, "intake.json") or {}).get("form", {})
    status_before = (get_lead(lead_id) or {}).get("status")
    update_status(lead_id, "PROCESSING")
    emit_event(lead_id, "Offering Matcher", "offers", "Matching services from the catalog + scoring the lead (Claude Haiku 4.5)…",
               kind="start")
    hold_back = (load(lead_id, "hold_back.json") or {}).get("offerings", {})
    offers, usage = offering_matcher.match(reqs, arch, cost, crit, form, note=note, hold_back=hold_back)
    offers.update(usage=usage, design_version=arch.get("version"), critic_status=status_before)
    version = _next_version(lead_id, "offers")
    save(lead_id, f"offers_v{version}.json", offers)
    uri = save(lead_id, "offers.json", offers)
    ls = offers["lead_score"]
    update_fields(lead_id, lead_score=ls["total"], lead_rating=ls["rating"])
    recs = " → ".join(f"{o['id']} {o['offering']}" for o in offers["recommended_offerings"]) or "none"
    emit_event(lead_id, "Offering Matcher", "offers",
               f"Recommended: {recs} · Lead {ls['rating']} {ls['total']}/100 · {usage['inputTokens']}/{usage['outputTokens']} tokens",
               level="success", artifact=uri)
    update_status(lead_id, "OFFERS_DONE")
    return offers


# ---------------- Feature 9: Brief Writer + reviewer actions ----------------
def run_brief(lead_id: str, note: str | None = None) -> dict:
    reqs, arch, cost, offers = (load(lead_id, n) for n in ("requirements_final.json", "architecture.json", "cost.json", "offers.json"))
    if not (reqs and arch and cost and offers):
        raise RuntimeError("requirements_final / architecture / cost / offers not found — run the earlier stages first")
    crit = load(lead_id, "critic.json")
    lead = get_lead(lead_id) or {}  # contact details are NOT included
    company = lead.get("company", "your company")
    update_status(lead_id, "PROCESSING")
    emit_event(lead_id, "Brief Writer", "brief", "Writing the solution brief (Claude Haiku 4.5)…", kind="start")
    sections, usage = brief_writer.write(company, reqs, arch, offers, crit, note)
    catalog = {o["id"]: o for o in offering_matcher.load_catalog()}
    md = brief_writer.render_brief(company, sections, cost, arch, offers, catalog)
    version = _next_version(lead_id, "brief")
    save(lead_id, f"brief_v{version}.json", {"version": version, "source": "writer", "note": note, "sections": sections,
                                               "usage": usage, "design_version": arch.get("version")})
    save_text(lead_id, f"solution-brief_v{version}.md", md)
    uri = save_text(lead_id, "solution-brief.md", md)
    save_text(lead_id, "lead-summary.md", brief_writer.lead_summary(lead, reqs, arch, cost, crit, offers))
    save_text(lead_id, "cost-range.csv", brief_writer.cost_csv(cost), "text/csv; charset=utf-8")
    save_text(lead_id, "architecture.mmd", arch.get("mermaid", ""), "text/plain; charset=utf-8")
    emit_event(lead_id, "Brief Writer", "brief", f"Brief v{version} ready · {len(md.split())} words · "
               f"{usage['inputTokens']}/{usage['outputTokens']} tokens", level="success", artifact=uri)
    emit_event(lead_id, "Supervisor", "review", "Waiting for the reviewer…", kind="pause")
    update_status(lead_id, "WAITING_FOR_REVIEW")
    return {"version": version, "markdown": md}


def review_decision(lead_id: str, decision: str, reviewer: str, feedback: str | None = None,
                    edited_md: str | None = None) -> dict:
    """The human reviewer's action. decision: approve | edit | request_changes."""
    if decision == "approve":
        md = load_text(lead_id, "solution-brief.md") or ""
        save_text(lead_id, "solution-brief-final.md", md)
        append_audit(lead_id, {"step": "SA_REVIEW", "by": reviewer, "action": "approved"})
        emit_event(lead_id, "Reviewer", "review", f"Approved by {reviewer}", kind="human", level="success")
        update_status(lead_id, "APPROVED")
        return {"decision": "approve", **send_brief(lead_id)}

    if decision == "edit":
        version = _next_version(lead_id, "brief")
        save(lead_id, f"brief_v{version}.json", {"version": version, "source": f"edited by {reviewer}"})
        save_text(lead_id, f"solution-brief_v{version}.md", edited_md or "")
        save_text(lead_id, "solution-brief.md", edited_md or "")
        append_audit(lead_id, {"step": "SA_REVIEW", "by": reviewer, "action": "edited", "details": f"brief v{version}"})
        emit_event(lead_id, "Reviewer", "review", f"Brief edited by {reviewer} → v{version} (no agents re-run)",
                   kind="human", level="success")
        update_status(lead_id, "WAITING_FOR_REVIEW")
        return {"decision": "edit", "version": version}

    if decision == "resend":
        return send_brief(lead_id)

    if decision != "request_changes" or not feedback:
        raise ValueError("request_changes needs feedback")
    append_audit(lead_id, {"step": "SA_REVIEW", "by": reviewer, "action": "requested changes", "details": feedback})
    emit_event(lead_id, "Reviewer", "review", f"Requested changes: {feedback}", kind="human", level="warn")
    update_status(lead_id, "PROCESSING")
    plan, usage = supervisor.plan(feedback, load(lead_id, "offers.json"))
    plan.update(feedback=feedback, reviewer=reviewer, usage=usage)
    save(lead_id, f"review_plan_v{_next_version(lead_id, 'review_plan')}.json", plan)
    emit_event(lead_id, "Supervisor", "review",
               f"Restart from '{plan['restart_from']}' (confidence {plan['confidence']:.2f}) → re-run: {' → '.join(plan['rerun'])} · {plan['reason']}",
               kind="resume")
    if plan["hold_back_offering_ids"]:
        hb = load(lead_id, "hold_back.json") or {"offerings": {}}
        for oid in plan["hold_back_offering_ids"]:
            hb["offerings"][oid] = f"Reviewer: {feedback}"
        save(lead_id, "hold_back.json", hb)
    note = plan["instructions"]
    start = plan["restart_from"]
    if start == "requirements":
        run_requirements(lead_id)            # asks the prospect again; the chain continues after their answers
    elif start == "architecture":
        run_architecture(lead_id, previous=load(lead_id, "architecture.json"), feedback=f"Human reviewer: {note}")
        run_cost(lead_id)
        run_review_loop(lead_id)
        run_offers(lead_id)
        run_brief(lead_id, note)
    elif start == "cost":
        run_cost(lead_id, note)
        run_review_loop(lead_id)
        run_offers(lead_id)
        run_brief(lead_id, note)
    elif start == "offers":
        run_offers(lead_id, note)
        run_brief(lead_id, note)
    else:
        run_brief(lead_id, note)
    return plan


# ---------------- background runners ----------------
def _safe(fn, lead_id: str, *args) -> None:
    """Runs a pipeline step; failures become an error event + FAILED status instead of a crash."""
    try:
        fn(lead_id, *args)
    except Exception as ex:  # noqa: BLE001
        traceback.print_exc()
        try:
            emit_event(lead_id, "Supervisor", "plan", f"Run failed: {type(ex).__name__}: {ex}", kind="error", level="error")
            update_status(lead_id, "FAILED")
        except Exception:  # noqa: BLE001
            traceback.print_exc()


def run_pipeline(lead_id: str) -> None:
    run_intake(lead_id)
    run_requirements(lead_id)  # pauses here if there are questions


def start_in_background(lead_id: str) -> None:
    threading.Thread(target=_safe, args=(run_pipeline, lead_id), daemon=True, name=f"pipeline-{lead_id}").start()


# ---------------- Feature 10: send by email ----------------
def send_brief(lead_id: str) -> dict:
    """Email the approved brief. Never raises: a failure becomes SEND_FAILED + an error event (retry from the console)."""
    lead = get_lead(lead_id, include_contact=True) or {}   # the ONLY place contact details are read
    to = lead.get("contact_email", "")
    masked = mailer.mask_email(to)
    md = load_text(lead_id, "solution-brief-final.md")
    try:
        if not to or not md:
            raise RuntimeError("missing contact email or approved brief")
        first = (lead.get("contact_name") or "").split(" ")[0]
        subject, html, text = mailer.build_email(lead.get("company", ""), first, md)
        emit_event(lead_id, "Mailer", "send", f"Sending the brief to {masked} (Amazon SES)…", kind="start")
        message_id = mailer.send(to, subject, html, text)
    except Exception as ex:  # noqa: BLE001
        emit_event(lead_id, "Mailer", "send", f"Send failed: {type(ex).__name__}: {ex}", kind="error", level="error")
        update_status(lead_id, "SEND_FAILED")
        return {"sent": False, "error": str(ex)}
    sent_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    update_fields(lead_id, sent_at=sent_at, ses_message_id=message_id)
    append_audit(lead_id, {"step": "SEND", "by": "system", "action": "emailed brief", "details": f"to {masked} · SES {message_id}"})
    emit_event(lead_id, "Mailer", "send", f"Brief emailed to {masked} · SES message {message_id}", level="success")
    update_status(lead_id, "BRIEF_SENT")
    return {"sent": True, "message_id": message_id, "to": masked}


def review_in_background(lead_id: str, decision: str, reviewer: str, feedback: str | None = None) -> None:
    threading.Thread(target=_safe, args=(review_decision, lead_id, decision, reviewer, feedback), daemon=True,
                     name=f"review-{lead_id}").start()


def resume_in_background(lead_id: str, answers: dict) -> None:
    threading.Thread(target=_safe, args=(resume_after_answers, lead_id, answers), daemon=True,
                     name=f"resume-{lead_id}").start()
