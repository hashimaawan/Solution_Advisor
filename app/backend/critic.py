"""Feature 7 — Critic agent (Claude Sonnet) + rule checks in code.

Verdict = APPROVE only if there is no blocker or major finding from EITHER the Critic or the code rules.
Code rules can't be argued with: over budget, unpriced lines, unmapped requirements, unit warnings.
"""
from typing import Literal

from pydantic import BaseModel, Field

from backend.llm import run_structured
from services.aws import SONNET_MODEL_ID


class Finding(BaseModel):
    severity: Literal["blocker", "major", "minor"] = Field(
        description="blocker = breaks a hard constraint or leaves a requirement unmet; major = significant cost waste, "
                    "risk or error; minor = worthwhile improvement")
    ref: str = Field(description="What it's about: a requirement/constraint ID (R3, C1), 'BOM line 7', a component name, or 'cost'")
    issue: str = Field(description="What is wrong, specifically, in one or two sentences")
    fix: str = Field(description="Concrete change the Architect should make")


class CriticResult(BaseModel):
    summary: str = Field(description="One or two sentences: overall quality of the design and estimate")
    findings: list[Finding] = Field(description="At most 10, most important first")
    satisfied: list[str] = Field(description="IDs of requirements/constraints that the design clearly satisfies")
    risks: list[str] = Field(description="Remaining risks a human reviewer should know about (plain words)")


SYSTEM_PROMPT = """You are the Critic: a senior AWS solutions architect reviewing a junior colleague's design and cost
estimate before a customer sees it. Be rigorous, specific and fair. Do not praise; find what matters.

Check, in this order:
1. Every hard constraint (data location/Region, budget, sign-in, human approval, deadlines) is respected.
2. Every requirement is actually delivered by some component — not just mentioned.
3. Cost: the HIGH estimate vs the budget; unpriced lines; lines that look wrong in quantity or unit;
   expensive services that a simpler/cheaper option could replace (e.g. a BI tool for one weekly report,
   orchestration services where a queue + function would do, always-on resources that could be serverless).
4. Correctness and currency: outdated model or service names, services unavailable in the chosen Region,
   missing pieces (e.g. a function inside a VPC that must reach AWS APIs needs VPC endpoints or NAT).
5. Security and privacy basics for this customer (least privilege, personal data handling, encryption).
6. Feasibility within the customer's timeline.

Rules:
- Every finding must name what it is about (ref), what is wrong, and a concrete fix.
- Use 'blocker' only for broken hard constraints or unmet requirements. Use 'major' for real cost or risk problems.
  Use 'minor' for improvements.
- Grounding labels: 'none' means no AWS guidance was found for that decision — mention it only if it matters.
- At most 10 findings. If the design is genuinely good, return few or no findings."""


def build_prompt(reqs: dict, arch: dict, cost: dict) -> str:
    L = ["## Requirements"]
    L += [f"- {r['id']}: {r['text']}" for r in reqs.get("requirements", [])]
    L += ["", "## Constraints"]
    L += [f"- {c['id']} [{c['severity']}]: {c['text']}" for c in reqs.get("constraints", [])]
    L += [f"- conflict {k['id']} resolved by customer as: {k.get('resolution')}" for k in reqs.get("conflicts", [])]
    L += [f"- customer answer: {a['question']} -> {a['answer']}" for a in reqs.get("prospect_answers", [])]
    L += ["", f"## Design v{arch.get('version')} — Region {arch.get('region')}", arch.get("summary", ""), "", "### Decisions"]
    L += [f"- {d['ref']} [{d['type']}, grounding {d.get('grounding')}]: {d['decision']}" for d in arch.get("decisions", [])]
    L += ["", "### Components"]
    L += [f"- {c['name']} ({c['aws_service']}): {c['purpose']} — serves {', '.join(c.get('serves', []))}" for c in arch.get("components", [])]
    L += ["", "### Sizing assumptions (low / expected / high)"]
    L += [f"- {a['id']} {a['text']}: {a['low']:g} / {a['expected']:g} / {a['high']:g} {a['unit']} ({a['basis']})"
          for a in arch.get("sizing_assumptions", [])]
    t = cost.get("totals", {})
    L += ["", "## Cost estimate", f"Monthly: low ${t.get('low', 0):,.2f} / expected ${t.get('expected', 0):,.2f} / high ${t.get('high', 0):,.2f}",
          f"Budget: {cost.get('budget_usd')} ({cost.get('budget_source', '')})", "### Priced lines (expected)"]
    L += [f"- line {x['line']}: {x['aws_service']} · {x['item']} · {x['qty']['expected']:,.0f} {x['unit']} × "
          f"${x['unit_price_usd']:g}/{x['price_unit']} = ${x['cost']['expected']:,.2f}" for x in cost.get("lines", [])]
    if cost.get("unpriced"):
        L += ["### Unpriced lines"] + [f"- line {x['line']}: {x['item']} — {x['reason']}" for x in cost["unpriced"]]
    checks = arch.get("warnings", []) + cost.get("warnings", [])
    if checks:
        L += ["", "## Automatic checks already raised"] + [f"- {w}" for w in checks]
    return "\n".join(L)


def rule_findings(reqs: dict, arch: dict, cost: dict) -> list[dict]:
    """Findings that code raises by itself — the Critic cannot overrule these."""
    out = []
    budget, high = cost.get("budget_usd"), cost.get("totals", {}).get("high", 0)
    if budget is not None and high > budget:
        out.append({"severity": "blocker", "ref": "cost", "issue": f"High estimate ${high:,.2f}/month is over the ${budget:,.0f} budget.",
                    "fix": "Replace or remove the most expensive components, or lower always-on capacity."})
    for u in cost.get("unpriced", []):
        out.append({"severity": "blocker", "ref": f"BOM line {u['line']}", "issue": f"'{u['item']}' could not be priced: {u['reason']}",
                    "fix": "Use a service/item that can be priced, or restate the BOM line with a standard billable unit."})
    for ref in arch.get("unmapped", []):
        out.append({"severity": "blocker", "ref": ref, "issue": f"{ref} has no decision or component in the design.",
                    "fix": f"Add a decision and component that delivers {ref}."})
    for w in cost.get("warnings", []):
        out.append({"severity": "major", "ref": "cost", "issue": f"Unit check: {w}", "fix": "Correct the unit conversion for that line."})
    none = [d["ref"] for d in arch.get("decisions", []) if d.get("grounding") == "none"]
    if none:
        out.append({"severity": "minor", "ref": ", ".join(none), "issue": "No AWS guidance was found for these decisions.",
                    "fix": "Reviewer should verify them; cite guidance if available."})
    return out


def review(reqs: dict, arch: dict, cost: dict, round_no: int) -> tuple[dict, dict]:
    out, usage = run_structured(SYSTEM_PROMPT, build_prompt(reqs, arch, cost), CriticResult, SONNET_MODEL_ID, max_tokens=5000)
    r = out.model_dump()
    findings = [{**f, "by": "critic"} for f in r["findings"]] + [{**f, "by": "rule"} for f in rule_findings(reqs, arch, cost)]
    order = {"blocker": 0, "major": 1, "minor": 2}
    findings.sort(key=lambda f: order[f["severity"]])
    for i, f in enumerate(findings, 1):
        f["id"] = f"F{i}"
    counts = {s: sum(1 for f in findings if f["severity"] == s) for s in order}
    verdict = "REVISE" if counts["blocker"] or counts["major"] else "APPROVE"
    return {"round": round_no, "design_version": arch.get("version"), "verdict": verdict, "counts": counts,
            "summary": r["summary"], "findings": findings, "satisfied": r["satisfied"], "risks": r["risks"],
            "cost_totals": cost.get("totals"), "budget_usd": cost.get("budget_usd")}, usage


def feedback_text(critic: dict) -> str:
    """What the Architect receives for the next version."""
    lines = [f"Critic round {critic['round']} verdict: {critic['verdict']}. Fix every blocker and major; fix minors if cheap."]
    lines += [f"- {f['id']} [{f['severity']}] ({f['ref']}): {f['issue']} FIX: {f['fix']}" for f in critic["findings"]]
    return "\n".join(lines)


def version_rank(review: dict, cost: dict) -> tuple:
    """Lower is better. Compared in order: blockers, majors, over budget, unpriced lines, then newer version wins ties."""
    c = review.get("counts", {})
    return (c.get("blocker", 0), c.get("major", 0), 0 if cost.get("within_budget") in (True, None) else 1,
            len(cost.get("unpriced", [])), -int(review.get("design_version") or 0))


def explain_choice(best: dict, other: dict) -> str:
    """One plain sentence: why `best` beats `other` (both = {"review": …, "cost": …})."""
    rb, ro = best["review"]["counts"], other["review"]["counts"]
    vb, vo = best["review"]["design_version"], other["review"]["design_version"]
    if rb["blocker"] != ro["blocker"]:
        return f"v{vo} had {ro['blocker']} blocker(s) vs {rb['blocker']} for v{vb}"
    if rb["major"] != ro["major"]:
        return f"v{vo} had {ro['major']} major finding(s) vs {rb['major']} for v{vb}"
    if best["cost"].get("within_budget") != other["cost"].get("within_budget"):
        return f"v{vo} is over budget, v{vb} is within it"
    return f"v{vo} had {len(other['cost'].get('unpriced', []))} unpriced line(s) vs {len(best['cost'].get('unpriced', []))} for v{vb}"
