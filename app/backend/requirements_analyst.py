"""Feature 4 — Requirements Analyst agent (Claude Haiku 4.5).

Input:  intake.json (masked text from voice note / description / RFP + RFP tables + form fields)
Output: requirements.json — requirements, constraints, conflicts, unknowns, questions for the prospect
"""
from typing import Literal

from pydantic import BaseModel, Field

from backend.llm import run_structured
from services.aws import HAIKU_MODEL_ID

MAX_QUESTIONS = 3


# ---------------- output shape (the agent MUST return exactly this) ----------------
class Requirement(BaseModel):
    id: str = Field(description="R1, R2, ...")
    text: str = Field(description="What the solution must DO, one short sentence")
    source: str = Field(description="Where it came from: 'voice note', 'description', 'RFP §x', 'form', or combinations like 'voice note + RFP §3.2'")


class Constraint(BaseModel):
    id: str = Field(description="C1, C2, ...")
    text: str = Field(description="A limit the solution must RESPECT (budget, data location, compliance, sign-in, deadline)")
    severity: Literal["hard", "soft"]
    source: str


class Conflict(BaseModel):
    id: str = Field(description="K1, K2, ...")
    ref: str = Field(description="ID of the requirement/constraint affected, e.g. C2")
    summary: str = Field(description="One sentence describing the disagreement")
    source_a: str = Field(description="What source A says, with the source name, e.g. 'voice note: about $400/month'")
    source_b: str = Field(description="What source B says, e.g. 'RFP §6: up to $500/month'")


class Unknown(BaseModel):
    id: str = Field(description="U1, U2, ...")
    text: str = Field(description="The missing fact, phrased as a question")
    why: str = Field(description="Why it changes the design or the cost")


class ProspectQuestion(BaseModel):
    id: str = Field(description="PQ1, PQ2, PQ3")
    ref: str = Field(description="ID of the conflict or unknown this resolves, e.g. K1 or U1")
    text: str = Field(description="Friendly question for a non-technical customer")
    options: list[str] = Field(description="2 to 4 short answer options the customer can tap")


class RequirementsResult(BaseModel):
    summary: str = Field(description="1-2 sentences: who the customer is and what they want")
    requirements: list[Requirement]
    constraints: list[Constraint]
    conflicts: list[Conflict]
    unknowns: list[Unknown]
    questions_for_prospect: list[ProspectQuestion] = Field(description="At most 3")


SYSTEM_PROMPT = """You are the Requirements Analyst in an AWS solution-estimate team.
A potential customer described their business problem (voice note transcript and/or typed text,
optionally an RFP document). Your job is to turn it into a precise, checkable requirements list.

Rules:
1. Use ONLY facts found in the inputs. Never invent numbers, systems or needs.
2. Requirements = what the solution must DO. Constraints = limits it must RESPECT
   (budget, where data must stay, compliance, sign-in method, deadlines, human approval policies can be either).
3. Every item must have a source: 'voice note', 'description', 'RFP §<section>' (use the RFP's own section
   numbers when visible), or 'form'. If several sources say the same thing, combine them: 'voice note + RFP §2'.
4. Conflicts: when two sources give DIFFERENT values for the same thing (e.g. two budgets), record a conflict.
   Do not pick a winner.
5. Unknowns: facts that are missing but would change the AWS design or the monthly cost
   (e.g. whether a database is already on AWS, what share of emails have attachments). Max 4 unknowns.
6. Questions for the prospect: turn every conflict and the most important unknowns into questions.
   AT MOST 3 questions. Friendly plain language for a non-technical person, no AWS jargon.
   Each question has 2-4 short tappable options; add 'Not sure' when the customer may not know.
7. Placeholders like {NAME}, {EMAIL}, {PHONE} are masked personal details — ignore them.
8. Use IDs in order: R1.., C1.., K1.., U1.., PQ1.."""


def build_prompt(intake: dict) -> str:
    parts = ["Analyse the following customer inputs.\n"]
    form = intake.get("form") or {}
    parts.append("## Form fields\n" + "\n".join(f"- {k}: {v}" for k, v in form.items() if v))
    if "voice_note" in intake:
        parts.append("## Voice note transcript\n" + intake["voice_note"]["text"])
    if "description" in intake:
        parts.append("## Typed description\n" + intake["description"]["text"])
    if "rfp" in intake:
        pages = "\n\n".join(f"[Page {p}]\n{t}" for p, t in intake["rfp"]["text_by_page"].items())
        parts.append("## RFP document text\n" + pages)
        for i, t in enumerate(intake["rfp"].get("tables", []), 1):
            rows = "\n".join(" | ".join(r) for r in t["rows"])
            parts.append(f"## RFP table {i} (page {t['page']})\n{rows}")
    return "\n\n".join(parts)


def tidy(result: dict) -> dict:
    """Enforce the limits in code, whatever the model returned."""
    qs = result.get("questions_for_prospect", [])[:MAX_QUESTIONS]
    for q in qs:
        opts = [o for o in dict.fromkeys(q.get("options", [])) if o.strip()]
        q["options"] = opts[:4] if len(opts) >= 2 else opts + ["Not sure"]
    result["questions_for_prospect"] = qs
    return result


def analyse(intake: dict) -> tuple[dict, dict]:
    """Returns (requirements_dict, usage)."""
    out, usage = run_structured(SYSTEM_PROMPT, build_prompt(intake), RequirementsResult, HAIKU_MODEL_ID)
    return tidy(out.model_dump()), usage


def apply_answers(requirements: dict, answers: dict) -> dict:
    """Attach the prospect's answers. Deterministic — no model call needed."""
    final = {**requirements, "prospect_answers": []}
    by_ref = {}
    for q in requirements.get("questions_for_prospect", []):
        a = answers.get(q["id"])
        if a is None:
            continue
        entry = {"id": q["id"], "ref": q["ref"], "question": q["text"], "answer": a}
        final["prospect_answers"].append(entry)
        by_ref[q["ref"]] = a
    final["conflicts"] = [{**k, "resolution": by_ref.get(k["id"])} for k in requirements.get("conflicts", [])]
    final["unknowns"] = [{**u, "answer": by_ref.get(u["id"])} for u in requirements.get("unknowns", [])]
    return final
