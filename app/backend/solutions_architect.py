"""Feature 5B — Solutions Architect agent (Claude Sonnet).

Input:  requirements_final.json (+ form fields from intake.json)
Tool:   search_aws_guidance(query) -> passages from the Knowledge Base (AWS Well-Architected guides)
Output: architecture_v<N>.json — decisions (with checked evidence), components, Mermaid diagram,
        sizing assumptions (low/expected/high) and a bill of materials with quantity formulas.
"""
import re
from typing import Literal

from pydantic import BaseModel, Field

from backend import kb
from backend.llm import run_structured
from services.aws import SONNET_MODEL_ID

# Grounding thresholds, calibrated from the managed KB's real scores (relevant ≈ 0.44–0.75)
STRONG = 0.55
PARTIAL = 0.42
MAX_SEARCHES = 25
RESULTS_PER_SEARCH = 4


# ---------------- output shape ----------------
class Decision(BaseModel):
    ref: str = Field(description="Requirement or constraint ID this decision covers, e.g. R3 or C1")
    type: Literal["design", "configuration", "planning"]
    design_question: str = Field(description="The design question, in one sentence ('' for planning items)")
    decision: str = Field(description="What we will do, concretely, in 1-3 sentences")
    components: list[str] = Field(description="Names of components (from the components list) that implement it")
    evidence_ids: list[str] = Field(description="IDs like E3 of search results that genuinely support this decision; [] if none")


class Component(BaseModel):
    name: str = Field(description="Short unique name, e.g. 'Draft generator'")
    aws_service: str = Field(description="The AWS service, e.g. 'AWS Lambda', 'Amazon Bedrock (Claude Haiku 4.5)'")
    purpose: str
    serves: list[str] = Field(description="Requirement/constraint IDs it serves")


class Assumption(BaseModel):
    id: str = Field(description="A1, A2, ...")
    text: str = Field(description="What is being estimated, e.g. 'Emails per month'")
    unit: str = Field(description="e.g. 'emails/month', 'tokens/email', 'fraction', 'pages/invoice', 'hours/month'")
    low: float
    expected: float
    high: float
    basis: Literal["stated", "prospect answer", "estimate"] = Field(description="Where the number comes from")
    source: str = Field(description="e.g. 'RFP §2', 'PQ3 answer', or a one-line reason for the estimate")


class BomLine(BaseModel):
    line: int
    aws_service: str
    item: str = Field(description="The billable unit, e.g. 'Claude Haiku 4.5 input tokens', 'Textract AnalyzeExpense pages'")
    unit: str = Field(description="e.g. 'tokens/month', 'pages/month', 'hours/month', 'requests/month'")
    qty_formula: str = Field(description="Arithmetic using assumption IDs and numbers only, e.g. 'A1 * A2' or 'A1 * 0.2 * A5 * A6' or '730'")
    component: str = Field(description="Component name this line belongs to")


class ArchitectureResult(BaseModel):
    summary: str = Field(description="2-3 sentences describing the solution in plain words")
    region: str = Field(description="AWS Region for the customer's solution, chosen from the constraints")
    decisions: list[Decision]
    components: list[Component]
    mermaid: str = Field(description="Mermaid 'flowchart LR' diagram of the solution")
    sizing_assumptions: list[Assumption]
    bill_of_materials: list[BomLine]
    risks: list[str] = Field(description="Top 3-5 design risks or open points in plain words")


SYSTEM_PROMPT = f"""You are the Solutions Architect in an AWS solution-estimate team. You design an AWS solution
for a potential customer from their final requirements (the customer's answers to clarifying questions are included
and OVERRIDE anything they contradict).

You have a tool: search_aws_guidance(query). It searches AWS Well-Architected guides (Framework, Generative AI Lens,
Serverless Lens, Security pillar, Cost Optimization pillar) and returns numbered passages [E1], [E2], ... with scores.

How to work:
1. Classify every requirement and constraint: 'design' (needs architecture), 'configuration' (a setting on a
   component) or 'planning' (timeline, delivery). Write one decision per item, referencing its ID.
2. For each DESIGN item, search the guides (1-2 focused queries; max {MAX_SEARCHES} searches in total). Read the passages.
   Cite in evidence_ids ONLY passages that genuinely support the decision. Glossary entries or passages that merely
   mention a keyword do not count. If nothing relevant is found, leave evidence_ids empty — never pretend.
3. Prefer simple, serverless, pay-per-use services. Respect every hard constraint (data location, budget, sign-in,
   human approval). Choose the Region from the data-location constraint.
4. Components: every AWS service in the design, what it does, and which IDs it serves. Every requirement must be served.
5. Mermaid: 'flowchart LR', max ~20 nodes, subgraphs for 'Customer systems' and 'AWS <region>'. Node IDs are short
   letters/digits; ALWAYS put labels in double quotes, e.g. A["Amazon SQS queue"]. No parentheses outside quotes.
6. Sizing assumptions: every number needed for pricing, each with low / expected / high. Use the customer's stated
   numbers (low = expected = high when stated exactly) and their answers; estimate the rest and say why.
7. Bill of materials: EVERY billable item (model input tokens and output tokens as separate lines, Textract pages,
   always-on hours, requests, storage, users…). qty_formula uses ONLY assumption IDs, numbers and + - * / ( ).
   Do NOT include any prices — the Cost Estimator prices it from the AWS Price List.
8. List the top design risks honestly."""


def build_prompt(reqs: dict, form: dict) -> str:
    lines = ["## Customer", "\n".join(f"- {k}: {v}" for k, v in form.items() if v), "",
             "## Summary", reqs.get("summary", ""), "", "## Requirements"]
    lines += [f"- {r['id']}: {r['text']} (source: {r['source']})" for r in reqs.get("requirements", [])]
    lines += ["", "## Constraints"]
    lines += [f"- {c['id']} [{c['severity']}]: {c['text']} (source: {c['source']})" for c in reqs.get("constraints", [])]
    if reqs.get("conflicts"):
        lines += ["", "## Conflicts and how the customer resolved them"]
        lines += [f"- {k['id']} (affects {k['ref']}): {k['source_a']} vs {k['source_b']} -> RESOLVED: {k.get('resolution') or 'not answered'}"
                  for k in reqs["conflicts"]]
    if reqs.get("unknowns"):
        lines += ["", "## Unknowns and the customer's answers"]
        lines += [f"- {u['id']}: {u['text']} -> ANSWER: {u.get('answer') or 'not answered'}" for u in reqs["unknowns"]]
    if reqs.get("prospect_answers"):
        lines += ["", "## Customer answers (verbatim)"]
        lines += [f"- {a['question']} -> {a['answer']}" for a in reqs["prospect_answers"]]
    return "\n".join(lines)


def make_search_tool(evidence: dict, searches: list, on_search=None):
    """Plain function; wrapped as a Strands tool in design(). Records every search and passage."""
    def search_aws_guidance(query: str) -> str:
        """Search the AWS Well-Architected guides (Framework, Generative AI Lens, Serverless Lens,
        Security pillar, Cost Optimization pillar). Returns numbered passages [E1], [E2]... with a
        relevance score and source file. Use short, focused queries about ONE design topic.

        Args:
            query: The design topic to look up, e.g. "human review of generative AI output".
        """
        if len(searches) >= MAX_SEARCHES:
            return "Search limit reached. Finish the design with the evidence you already have."
        results = kb.retrieve(query, n=RESULTS_PER_SEARCH)
        searches.append({"query": query, "results": []})
        lines = []
        for r in results:
            eid = f"E{len(evidence) + 1}"
            evidence[eid] = {"query": query, "score": r["score"], "file": r["file"], "text": r["text"][:1200]}
            searches[-1]["results"].append(eid)
            lines.append(f"[{eid}] score={r['score']:.2f} source={r['file']}\n{r['text'][:900]}")
        if on_search:
            on_search(query, results)
        return "\n\n".join(lines) or "No passages found."
    return search_aws_guidance


def grounding(decision: dict, evidence: dict) -> str:
    if decision["type"] != "design":
        return "n/a"
    scores = [evidence[e]["score"] for e in decision.get("evidence_ids", []) if e in evidence and evidence[e]["score"] is not None]
    best = max(scores, default=0)
    return "strong" if best >= STRONG else "partial" if best >= PARTIAL else "none"


FORMULA_OK = re.compile(r"^[A\d\s\.\+\-\*/\(\)]+$")


def check(result: dict, evidence: dict, reqs: dict) -> dict:
    """Code checks on what the model returned: citations, coverage, formulas, diagram."""
    warnings = []
    for d in result["decisions"]:
        bad = [e for e in d.get("evidence_ids", []) if e not in evidence]
        if bad:
            warnings.append(f"{d['ref']}: cited unknown evidence {bad} (removed)")
            d["evidence_ids"] = [e for e in d["evidence_ids"] if e in evidence]
        d["grounding"] = grounding(d, evidence)
        d["evidence"] = [{"id": e, **evidence[e]} for e in d["evidence_ids"]]

    ids = {r["id"] for r in reqs.get("requirements", [])} | {c["id"] for c in reqs.get("constraints", [])}
    covered = {d["ref"] for d in result["decisions"]}
    served = {i for c in result["components"] for i in c.get("serves", [])}
    result["unmapped"] = sorted(ids - covered - served)
    if result["unmapped"]:
        warnings.append(f"No decision/component for: {', '.join(result['unmapped'])}")

    known = {a["id"] for a in result["sizing_assumptions"]}
    for line in result["bill_of_materials"]:
        f = line["qty_formula"]
        refs = set(re.findall(r"A\d+", f))
        if not FORMULA_OK.match(f) or refs - known:
            warnings.append(f"BOM line {line['line']}: formula '{f}' uses unknown IDs {sorted(refs - known)} or invalid characters")

    if not result["mermaid"].strip().startswith(("flowchart", "graph")):
        warnings.append("Diagram does not start with 'flowchart' — may not render")
    result["warnings"] = warnings
    return result


def revision_prompt(previous: dict, feedback: str) -> str:
    comp = "\n".join(f"- {c['name']} ({c['aws_service']}): {c['purpose']}" for c in previous.get("components", []))
    bom = "\n".join(f"- line {b['line']}: {b['aws_service']} · {b['item']} · {b['qty_formula']}" for b in previous.get("bill_of_materials", []))
    return (f"\n\n## REVISION REQUEST\nYou are revising your previous design v{previous.get('version')}. Produce a COMPLETE "
            f"new design (not a list of changes). Fix every blocker and major finding below; fix minor ones where cheap. "
            f"In 'risks', mention any finding you deliberately did not fix and why. You may search the guides again.\n\n"
            f"### Previous summary (region {previous.get('region')})\n{previous.get('summary', '')}\n\n"
            f"### Previous components\n{comp}\n\n### Previous bill of materials\n{bom}\n\n### Critic findings\n{feedback}")


def design(reqs: dict, form: dict, on_search=None, previous: dict | None = None,
           feedback: str | None = None) -> tuple[dict, dict, list]:
    """Returns (architecture_dict, usage, searches). With previous+feedback it produces a revised design."""
    from strands import tool  # imported here so tests can run without Strands

    evidence, searches = {}, []
    search_tool = tool(make_search_tool(evidence, searches, on_search))
    prompt = build_prompt(reqs, form) + (revision_prompt(previous, feedback) if previous and feedback else "")
    out, usage = run_structured(SYSTEM_PROMPT, prompt, ArchitectureResult, SONNET_MODEL_ID,
                                max_tokens=12000, tools=[search_tool])
    result = check(out.model_dump(), evidence, reqs)
    result["searches"] = searches
    return result, usage, searches
