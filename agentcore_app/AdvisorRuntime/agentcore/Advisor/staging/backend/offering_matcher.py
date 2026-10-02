"""Feature 8 — Offering Matcher agent (Claude Haiku 4.5) + scoring in code.

The AI scores each catalog offering (0-5 on four criteria) and the lead (0-25 on four criteria), with reasons.
CODE clamps the numbers, adds them up and applies the cut-offs, so the same answers always give the same result.
"""
import json
import os

from pydantic import BaseModel, Field

from backend.llm import run_structured
from services.aws import HAIKU_MODEL_ID

CATALOG_FILE = os.path.join(os.getenv("ADVISOR_DATA_DIR") or os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")),
                            "catalog", "catalog.json")
RECOMMEND_AT = 12            # out of 20
HOT_AT, WARM_AT = 75, 50     # out of 100


def load_catalog() -> list[dict]:
    return json.load(open(CATALOG_FILE, encoding="utf-8"))["offerings"]


class OfferingScore(BaseModel):
    id: str = Field(description="Offering ID from the catalog, e.g. OF1")
    problem: int = Field(description="0-5: does it solve what the customer needs NOW?")
    readiness: int = Field(description="0-5: is the customer at the right stage for it?")
    budget: int = Field(description="0-5: does it suit their budget situation?")
    timeline: int = Field(description="0-5: does it fit their timeline?")
    why: str = Field(description="One sentence explaining the scores, specific to this customer")


class LeadScore(BaseModel):
    budget: int = Field(description="0-25: 25 = budget stated, confirmed and the design fits; ~15 = stated but tight or vague; ~5 = none")
    timeline: int = Field(description="0-25: 25 = concrete date within ~3 months; ~15 = within a year; ~5 = none")
    use_case: int = Field(description="0-25: 25 = specific problem with volumes and systems; ~10 = vague")
    authority: int = Field(description="0-25: 25 = owner/executive decision maker; ~16-20 = director/head (influencer); ~5 = unknown")
    reasons: list[str] = Field(description="One short reason per criterion, in the order budget, timeline, use case, authority")


class MatchResult(BaseModel):
    offering_scores: list[OfferingScore] = Field(description="One entry for EVERY catalog offering")
    lead: LeadScore
    next_step: str = Field(description="One sentence: the single best next step for this customer")


SYSTEM_PROMPT = """You are the Offering Matcher for an AWS consulting company. After a solution estimate is ready,
you decide which of the company's services the customer should start with, and how promising the lead is.

Think like a good salesperson who wants the customer to succeed: recommend a sensible FIRST step, not the biggest sale.
- Score EVERY offering in the catalog on four criteria, 0-5 each, with one specific reason.
- An offering that doesn't apply at all (e.g. managed operations when nothing is live, cost review with no AWS spend)
  should score low on 'problem' and 'readiness'.
- A big build before anything is tested should score low on 'readiness'.
- Use the Critic's risks: unproven parts are a reason to test first (workshop, proof of concept).
- Score the lead on budget, timeline, use-case clarity and authority (0-25 each) using the rubric in the field
  descriptions. Judge the contact's role from the form.
- Never invent facts about the customer."""


def build_prompt(reqs: dict, arch: dict, cost: dict, critic: dict | None, form: dict, catalog: list[dict],
                 note: str | None = None) -> str:
    L = ["## Customer (form)"] + [f"- {k}: {v}" for k, v in form.items() if v]
    L += ["", "## Summary of needs", reqs.get("summary", "")]
    L += [f"- {c['id']}: {c['text']}" for c in reqs.get("constraints", [])]
    L += [f"- customer answer: {a['question']} -> {a['answer']}" for a in reqs.get("prospect_answers", [])]
    t = cost.get("totals", {})
    L += ["", f"## Proposed solution (design v{arch.get('version')}, region {arch.get('region')})", arch.get("summary", ""),
          f"Estimated running cost: ${t.get('low', 0):,.0f}-${t.get('high', 0):,.0f}/month; budget: {cost.get('budget_usd')}"]
    if critic:
        L += [f"Critic verdict: {critic.get('verdict')}"] + [f"- risk: {r}" for r in critic.get("risks", [])]
    L += ["", "## Catalog"]
    L += [f"- {o['id']} {o['name']}: {o['what_it_is']}. Best when: {o['best_when']}. Not when: {o['not_when']}. "
          f"Price: {o['typical_price']}. Duration: {o['duration']}." for o in catalog]
    if note:
        L += ["", "## Reviewer instruction (must follow)", note]
    return "\n".join(L)


def _clamp(x, hi) -> int:
    try:
        return max(0, min(hi, int(round(float(x)))))
    except (TypeError, ValueError):
        return 0


def score(raw: dict, catalog: list[dict]) -> dict:
    """Pure code: clamp, total, threshold, rank."""
    names = {o["id"]: o["name"] for o in catalog}
    by_id = {s["id"]: s for s in raw.get("offering_scores", []) if s.get("id") in names}
    offers = []
    for oid in names:  # every catalog offering, even if the model skipped one
        s = by_id.get(oid, {"problem": 0, "readiness": 0, "budget": 0, "timeline": 0, "why": "Not scored by the model."})
        parts = {k: _clamp(s.get(k), 5) for k in ("problem", "readiness", "budget", "timeline")}
        total = sum(parts.values())
        offers.append({"id": oid, "offering": names[oid], **parts, "total": total, "why": s.get("why", ""),
                       "decision": "recommend" if total >= RECOMMEND_AT else ("not_yet" if total >= RECOMMEND_AT - 4 else "no")})
    offers.sort(key=lambda o: -o["total"])
    recommended = [o for o in offers if o["decision"] == "recommend"]
    for rank, o in enumerate(recommended, 1):
        o["rank"] = rank

    lead_raw = raw.get("lead", {})
    parts = {k: _clamp(lead_raw.get(k), 25) for k in ("budget", "timeline", "use_case", "authority")}
    points = sum(parts.values())
    rating = "HOT" if points >= HOT_AT else "WARM" if points >= WARM_AT else "COLD"
    return {"offering_scores": offers,
            "recommended_offerings": [{"rank": o["rank"], "id": o["id"], "offering": o["offering"], "why": o["why"]} for o in recommended],
            "not_recommended": [{"id": o["id"], "offering": o["offering"], "total": o["total"], "decision": o["decision"], "why": o["why"]}
                                for o in offers if o["decision"] != "recommend"],
            "held_back": [],
            "lead_score": {**parts, "total": points, "rating": rating, "reasons": lead_raw.get("reasons", [])},
            "next_step": raw.get("next_step", "")}


def apply_hold_back(result: dict, hold_back: dict[str, str]) -> dict:
    """Reviewer said 'not now' for these IDs: code removes them from the recommendations (the AI can't overrule)."""
    if not hold_back:
        return result
    kept = [r for r in result["recommended_offerings"] if r["id"] not in hold_back]
    for rank, r in enumerate(kept, 1):
        r["rank"] = rank
    result["held_back"] = [{"id": oid, "reason": reason} for oid, reason in hold_back.items()
                           if any(o["id"] == oid for o in result["offering_scores"])]
    result["recommended_offerings"] = kept
    return result


def match(reqs: dict, arch: dict, cost: dict, critic: dict | None, form: dict, note: str | None = None,
          hold_back: dict[str, str] | None = None) -> tuple[dict, dict]:
    catalog = load_catalog()
    out, usage = run_structured(SYSTEM_PROMPT, build_prompt(reqs, arch, cost, critic, form, catalog, note), MatchResult,
                                HAIKU_MODEL_ID, max_tokens=3000)
    return apply_hold_back(score(out.model_dump(), catalog), hold_back or {}), usage
