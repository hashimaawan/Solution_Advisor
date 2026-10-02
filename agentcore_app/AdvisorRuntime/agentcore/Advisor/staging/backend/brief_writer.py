"""Feature 9 — Brief Writer agent (Claude Haiku 4.5) + document assembly in code.

The AI writes plain-language sections. CODE inserts every number (cost range, budget) and checks that
next steps are only offerings the Offering Matcher recommended. No personal data goes into the brief.
"""
import csv
import io
import math

from pydantic import BaseModel, Field

from backend.llm import run_structured
from services.aws import HAIKU_MODEL_ID


class NextStep(BaseModel):
    offering_id: str = Field(description="ID from the recommended offerings, e.g. OF1")
    reason: str = Field(description="One friendly sentence: why this step, for this customer")


class BriefSections(BaseModel):
    what_you_told_us: list[str] = Field(description="3-6 short bullets restating the customer's needs and limits in their own terms")
    what_we_would_build: str = Field(description="One paragraph (4-7 sentences), plain language, no jargon, no prices")
    what_we_would_confirm: list[str] = Field(description="2-4 bullets: open points to confirm together (from risks and open findings)")
    next_steps: list[NextStep] = Field(description="The recommended offerings in order, each with a reason")


SYSTEM_PROMPT = """You write the customer-facing solution brief for an AWS consulting company.
The reader is a non-technical business person. Be warm, clear and concrete. Use short sentences.

Rules:
- Use only facts from the inputs. Never invent features, numbers, dates or promises.
- Do NOT write any prices or cost figures — the cost section is added automatically.
- Mention AWS services only when it helps understanding, and explain them in plain words.
- 'What we'd confirm together' comes from the risks and any open review findings — be honest, not alarming.
- next_steps: use ONLY the recommended offerings given, in the same order.
- Never include personal names, emails or phone numbers.
- If a reviewer instruction is given, follow it."""


def build_prompt(company: str, reqs: dict, arch: dict, offers: dict, critic: dict | None, note: str | None) -> str:
    L = [f"## Customer: {company}", reqs.get("summary", ""), "", "## Needs"]
    L += [f"- {r['text']}" for r in reqs.get("requirements", [])]
    L += [f"- (limit) {c['text']}" for c in reqs.get("constraints", [])]
    L += [f"- customer answer: {a['question']} -> {a['answer']}" for a in reqs.get("prospect_answers", [])]
    L += ["", f"## Proposed solution (region {arch.get('region')})", arch.get("summary", "")]
    L += [f"- {c['name']}: {c['purpose']}" for c in arch.get("components", [])]
    L += ["", "## Risks / open points"] + [f"- {r}" for r in (critic or {}).get("risks", []) + arch.get("risks", [])]
    open_f = [f for f in (critic or {}).get("findings", []) if f["severity"] in ("blocker", "major")]
    if (critic or {}).get("verdict") == "REVISE" and open_f:
        L += [f"- open review point: {f['issue']}" for f in open_f]
    L += ["", "## Recommended offerings (in order)"]
    L += [f"- {o['id']} {o['offering']}: {o['why']}" for o in offers.get("recommended_offerings", [])]
    if note:
        L += ["", "## Reviewer instruction (must follow)", note]
    return "\n".join(L)


def friendly_range(totals: dict) -> tuple[int, int, int]:
    lo = int(math.floor(totals.get("low", 0) / 10.0) * 10)
    hi = int(math.ceil(totals.get("high", 0) / 10.0) * 10)
    ex = int(round(totals.get("expected", 0) / 10.0) * 10)
    return lo, ex, hi


def render_brief(company: str, sections: dict, cost: dict, arch: dict, offers: dict, catalog: dict) -> str:
    lo, ex, hi = friendly_range(cost.get("totals", {}))
    budget = cost.get("budget_usd")
    if budget is None:
        budget_text = ""
    elif hi <= budget:
        budget_text = f", within your ${budget:,.0f} budget"
    else:
        budget_text = f". That is above your ${budget:,.0f} budget, so we'll go through options together"
    allowed = [o["id"] for o in offers.get("recommended_offerings", [])]
    steps = [s for s in sections.get("next_steps", []) if s["offering_id"] in allowed]
    missing = [oid for oid in allowed if oid not in [s["offering_id"] for s in steps]]
    steps += [{"offering_id": oid, "reason": next(o["why"] for o in offers["recommended_offerings"] if o["id"] == oid)} for oid in missing]

    md = [f"# Your AWS Solution Estimate — {company}", "", "## What you told us"]
    md += [f"- {b}" for b in sections.get("what_you_told_us", [])]
    md += ["", "## What we'd build", sections.get("what_we_would_build", ""), ""]
    if arch.get("mermaid"):
        md += ["```mermaid", arch["mermaid"].strip(), "```", ""]
    md += ["## Estimated running cost",
           f"**${lo:,} – ${hi:,} per month** (expected about ${ex:,}){budget_text}.",
           f"This is an early estimate for AWS running costs in {arch.get('region')}, based on the volumes you shared. "
           "We'll confirm it with you.", "", "## What we'd confirm together"]
    md += [f"- {b}" for b in sections.get("what_we_would_confirm", [])]
    md += ["", "## Recommended next steps"]
    for i, s in enumerate(steps, 1):
        o = catalog.get(s["offering_id"], {})
        md.append(f"{i}. **{o.get('name', s['offering_id'])}** ({o.get('duration', '')}) — {s['reason']}")
    if steps and steps[0]["offering_id"] == "OF1":
        md += ["", "[Book your free Discovery Workshop](#)"]
    return "\n".join(md) + "\n"


def lead_summary(lead: dict, reqs: dict, arch: dict, cost: dict, critic: dict | None, offers: dict) -> str:
    lo, ex, hi = friendly_range(cost.get("totals", {}))
    ls = offers.get("lead_score", {})
    L = [f"# Lead {lead.get('lead_id')} — {lead.get('company')} · {ls.get('rating')} {ls.get('total')}/100", "",
         f"- Industry / country: {lead.get('industry')} / {lead.get('country')} · contact role: {lead.get('role')} (contact details in the leads table)",
         f"- Need: {reqs.get('summary', '')}",
         f"- Design: v{arch.get('version')} in {arch.get('region')} · Critic: {(critic or {}).get('verdict', '—')}",
         f"- Cost: ${lo:,}–${hi:,}/month (expected ${ex:,}) vs budget {cost.get('budget_usd')}",
         "- Recommended: " + " → ".join(f"{o['id']} {o['offering']}" for o in offers.get("recommended_offerings", []))]
    if offers.get("held_back"):
        L.append("- Held back by reviewer: " + ", ".join(h["id"] for h in offers["held_back"]))
    L += ["", "## Prospect answers"] + [f"- {a['question']} → {a['answer']}" for a in reqs.get("prospect_answers", [])]
    L += ["", "## Risks"] + [f"- {r}" for r in (critic or {}).get("risks", [])]
    open_f = [f for f in (critic or {}).get("findings", []) if f["severity"] in ("blocker", "major")]
    if open_f:
        L += ["", "## Open review findings"] + [f"- {f['id']} [{f['severity']}] {f['ref']}: {f['issue']}" for f in open_f]
    return "\n".join(L) + "\n"


def cost_csv(cost: dict) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["line", "service", "item", "qty_expected", "unit", "unit_price_usd", "price_unit", "low_usd", "expected_usd", "high_usd", "price_source"])
    for x in cost.get("lines", []):
        w.writerow([x["line"], x["aws_service"], x["item"], round(x["qty"]["expected"], 2), x["unit"], x["unit_price_usd"],
                    x["price_unit"], x["cost"]["low"], x["cost"]["expected"], x["cost"]["high"], x.get("price_source", "")])
    for x in cost.get("unpriced", []):
        w.writerow([x["line"], x["aws_service"], x["item"], "", x["unit"], "", "", "", "", "", "UNPRICED: " + x["reason"]])
    t = cost.get("totals", {})
    w.writerow(["TOTAL", "", "", "", "", "", "", t.get("low"), t.get("expected"), t.get("high"), ""])
    return buf.getvalue()


def write(company: str, reqs: dict, arch: dict, offers: dict, critic: dict | None, note: str | None = None) -> tuple[dict, dict]:
    out, usage = run_structured(SYSTEM_PROMPT, build_prompt(company, reqs, arch, offers, critic, note), BriefSections,
                                HAIKU_MODEL_ID, max_tokens=2500, temperature=0.3)
    return out.model_dump(), usage
