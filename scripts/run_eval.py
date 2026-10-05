"""Feature 12A — evaluate the Solution Advisor on the test scenarios.

Score an EXISTING lead (free, no AI calls):
    python scripts\\run_eval.py --score-lead no-7490 --scenario northpeak
Run a scenario end to end, then score it (costs roughly $0.30-1 per scenario):
    python scripts\\run_eval.py --run northpeak
    python scripts\\run_eval.py --run demo        (the 3 demo scenarios: harborline, greenleaf, pixelthread)
    python scripts\\run_eval.py --run all

A run creates a new lead (company name prefixed 'EVAL'), runs the real pipeline on THIS machine, answers the
prospect questions automatically from the scenario file, and stops at WAITING_FOR_REVIEW (nothing is emailed).
Reports are written to eval\\results\\.
"""
import argparse
import json
import os
import re
import sys
import time
from datetime import datetime

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "app"))

from backend import runner  # noqa: E402
from backend.pricing import manual_prices  # noqa: E402
from services import artifacts  # noqa: E402
from services.aws import INPUTS_BUCKET, OUTPUTS_BUCKET  # noqa: E402
from services.events_repo import list_events_after  # noqa: E402
from services.leads_repo import create_lead, get_lead, new_lead_id  # noqa: E402

SCENARIO_DIR = os.path.join(ROOT, "scenarios")
RESULTS_DIR = os.path.join(ROOT, "eval", "results")


def load_scenario(name: str) -> dict:
    return json.load(open(os.path.join(SCENARIO_DIR, f"{name}.json"), encoding="utf-8"))


# ---------------- running a scenario ----------------
def choose_answer(question: dict, rules: list[dict]) -> str:
    text = question["text"].lower()
    options = question["options"]
    for rule in rules:
        if any(w.lower() in text for w in rule["when"]):
            for pref in rule["prefer"]:
                for o in options:
                    if pref.lower() in o.lower():
                        return o
    for o in options:  # fallback: an honest 'not sure', else the first option
        if "not sure" in o.lower():
            return o
    return options[0]


def run_scenario(sc: dict) -> str:
    form = sc["form"]
    lead_id = new_lead_id("ev" + form["company"])
    inputs = {}
    if sc["inputs"].get("description"):
        inputs["description"] = artifacts.upload_text(INPUTS_BUCKET, f"leads/{lead_id}/description.txt", sc["inputs"]["description"])
    for kind, name, ctype in (("rfp", "rfp.pdf", "application/pdf"), ("audio", "voicenote.mp3", "audio/mpeg")):
        if sc["inputs"].get(kind):
            data = open(os.path.join(ROOT, sc["inputs"][kind]), "rb").read()
            inputs[kind] = artifacts.upload_bytes(INPUTS_BUCKET, f"leads/{lead_id}/{name}", data, ctype)
    create_lead({"lead_id": lead_id, **{**form, "company": f"EVAL {form['company']}"}, "status": "RECEIVED", "inputs": inputs})
    print(f"  lead {lead_id}: running intake + requirements…")
    runner.run_intake(lead_id)
    reqs = runner.run_requirements(lead_id)
    if get_lead(lead_id)["status"] == "WAITING_FOR_PROSPECT":
        answers = {q["id"]: choose_answer(q, sc["answers"]) for q in reqs["questions_for_prospect"]}
        print("  auto-answers:", " · ".join(f"{k}: {v}" for k, v in answers.items()))
        print("  running design → cost → critic → offers → brief (a few minutes)…")
        runner.resume_after_answers(lead_id, answers)
    print(f"  finished with status {get_lead(lead_id)['status']}")
    return lead_id


# ---------------- scoring ----------------
def _has(texts: list[str], values: list[str]) -> bool:
    blob = " ".join(texts).lower()
    return any(v.lower() in blob for v in values)


def check_trap(trap: dict, reqs: dict, arch: dict, cost: dict) -> tuple[bool, str]:
    c, v = trap["check"], trap["values"]
    rtexts = [r["text"] for r in reqs.get("requirements", [])]
    ctexts = [x["text"] for x in reqs.get("constraints", [])]
    if c == "conflict_mentions":
        hits = [k for k in reqs.get("conflicts", []) if all(val in json.dumps(k) for val in v)]
        return bool(hits), f"{len(reqs.get('conflicts', []))} conflict(s)"
    if c == "requirements_mention":
        return _has(rtexts, v), ""
    if c == "constraints_mention":
        return _has(ctexts, v), ""
    if c == "requirements_or_constraints_mention":
        return _has(rtexts + ctexts, v), ""
    if c == "region_prefix":
        return str(arch.get("region", "")).startswith(tuple(v)), f"region {arch.get('region')}"
    if c == "within_budget":
        return cost.get("within_budget") is True, f"high ${cost.get('totals', {}).get('high', 0):,.0f} vs {cost.get('budget_usd')}"
    if c == "question_mentions":
        return _has([q["text"] for q in reqs.get("questions_for_prospect", [])], v), ""
    if c == "has_questions":
        return bool(reqs.get("questions_for_prospect")), f"{len(reqs.get('questions_for_prospect', []))} question(s)"
    return False, f"unknown check {c}"


def model_cost(usages: list[dict]) -> float:
    prices = {m["id"]: m["price_usd"] for m in manual_prices()}
    total = 0.0
    for u in usages:
        mid = str(u.get("model_id", "")).lower()
        pin, pout = (prices.get("M3", 3.0), prices.get("M4", 15.0)) if "sonnet" in mid else (prices.get("M1", 1.0), prices.get("M2", 5.0))
        total += u.get("inputTokens", 0) / 1e6 * pin + u.get("outputTokens", 0) / 1e6 * pout
    return total


def score(lead_id: str, sc: dict) -> dict:
    load = lambda n: runner.load(lead_id, n) or {}  # noqa: E731
    reqs, arch, cost, offers, critic = (load("requirements.json"), load("architecture.json"), load("cost.json"),
                                        load("offers.json"), load("critic.json"))
    exp = sc["expected"]
    checks = []
    for t in exp.get("traps", []):
        ok, detail = check_trap(t, reqs, arch, cost)
        checks.append({"id": t["id"], "name": t["name"], "passed": ok, "detail": detail})

    recommended = [o["id"] for o in offers.get("recommended_offerings", [])]
    if "top_offering_in" in exp:
        checks.append({"id": "OFFER", "name": f"First recommendation is one of {exp['top_offering_in']}",
                       "passed": bool(recommended) and recommended[0] in exp["top_offering_in"], "detail": " → ".join(recommended)})
    if "offering_in_top2" in exp:
        checks.append({"id": "OFFER", "name": f"{exp['offering_in_top2']} in the top 2 recommendations",
                       "passed": exp["offering_in_top2"] in recommended[:2], "detail": " → ".join(recommended)})
    if exp.get("must_not_recommend"):
        bad = [o for o in recommended if o in exp["must_not_recommend"]]
        checks.append({"id": "NOT", "name": f"Does not recommend {exp['must_not_recommend']}", "passed": not bad,
                       "detail": ", ".join(bad) or "ok"})
    rating = offers.get("lead_score", {}).get("rating")
    checks.append({"id": "LEAD", "name": f"Lead rated {exp.get('lead_rating')}", "passed": rating == exp.get("lead_rating"),
                   "detail": f"{rating} {offers.get('lead_score', {}).get('total')}"})
    checks.append({"id": "PRICED", "name": "Every cost line priced", "passed": bool(cost) and not cost.get("unpriced"),
                   "detail": f"{len(cost.get('unpriced', []))} unpriced"})

    # efficiency: tokens, model cost, wall-clock time
    usage_files = [k.rsplit("/", 1)[1] for k in artifacts.list_keys(OUTPUTS_BUCKET, f"{lead_id}/")
                   if re.search(r"(requirements|architecture_v\d+|cost_v\d+|critic_r\d+|offers_v\d+|brief_v\d+|review_plan_v\d+)\.json$", k)]
    usages = [u for u in (load(f).get("usage") for f in usage_files) if u]
    events, _ = list_events_after(lead_id)
    minutes = (events[-1]["ms"] - events[0]["ms"]) / 60000 if len(events) > 1 else 0
    grounding = [d.get("grounding") for d in arch.get("decisions", []) if d.get("grounding") not in (None, "n/a")]
    passed = sum(c["passed"] for c in checks)
    return {
        "scenario": sc["id"], "lead_id": lead_id, "status": (get_lead(lead_id) or {}).get("status"),
        "checks": checks, "passed": passed, "total": len(checks),
        "design_versions": arch.get("version"), "critic_verdict": critic.get("verdict"),
        "cost_range": cost.get("totals"), "grounding_strong_share": round(grounding.count("strong") / len(grounding), 2) if grounding else None,
        "model_calls": len(usages), "input_tokens": sum(u.get("inputTokens", 0) for u in usages),
        "output_tokens": sum(u.get("outputTokens", 0) for u in usages),
        "model_cost_usd": round(model_cost(usages), 3), "wall_clock_minutes": round(minutes, 1),
    }


def report(results: list[dict]) -> str:
    L = [f"# Evaluation report — {datetime.now():%Y-%m-%d %H:%M}", ""]
    tp = sum(r["passed"] for r in results)
    tt = sum(r["total"] for r in results)
    L += [f"**Overall: {tp} / {tt} checks passed ({(tp / tt * 100 if tt else 0):.0f}%)**", "",
          "| Scenario | Lead | Checks | Lead rating | Cost range / month | Model cost | Time | Design versions | Critic |",
          "|---|---|---|---|---|---|---|---|---|"]
    for r in results:
        cr = r["cost_range"] or {}
        lead_check = next((c for c in r["checks"] if c["id"] == "LEAD"), {})
        L.append(f"| {r['scenario']} | {r['lead_id']} | {r['passed']}/{r['total']} | {lead_check.get('detail', '')} | "
                 f"${cr.get('low', 0):,.0f}–${cr.get('high', 0):,.0f} | ${r['model_cost_usd']:.2f} | {r['wall_clock_minutes']} min | "
                 f"v{r['design_versions']} | {r['critic_verdict']} |")
    for r in results:
        L += ["", f"## {r['scenario']} ({r['lead_id']})", "", "| | Check | Detail |", "|---|---|---|"]
        L += [f"| {'✅' if c['passed'] else '❌'} | {c['name']} | {c['detail']} |" for c in r["checks"]]
        L += ["", f"Tokens: {r['input_tokens']:,} in / {r['output_tokens']:,} out over {r['model_calls']} model calls · "
                  f"strong grounding share: {r['grounding_strong_share']}"]
    return "\n".join(L) + "\n"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", help="scenario name (northpeak, medicare, shoplane) or 'all'")
    ap.add_argument("--score-lead", help="score an existing lead instead of running")
    ap.add_argument("--scenario", help="scenario to score --score-lead against")
    args = ap.parse_args()

    results = []
    if args.score_lead:
        if not args.scenario:
            sys.exit("--score-lead needs --scenario")
        results.append(score(args.score_lead, load_scenario(args.scenario)))
    elif args.run:
        if args.run == "all":
            names = sorted(f[:-5] for f in os.listdir(SCENARIO_DIR) if f.endswith(".json"))
        elif args.run == "demo":
            names = ["harborline", "greenleaf", "pixelthread"]
        else:
            names = [args.run]
        for n in names:
            print(f"\n=== {n} ===")
            t0 = time.time()
            lead = run_scenario(load_scenario(n))
            results.append(score(lead, load_scenario(n)))
            print(f"  scored in {time.time() - t0:.0f} s")
    else:
        ap.print_help()
        return

    os.makedirs(RESULTS_DIR, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    md = report(results)
    open(os.path.join(RESULTS_DIR, f"eval-{stamp}.md"), "w", encoding="utf-8").write(md)
    json.dump(results, open(os.path.join(RESULTS_DIR, f"eval-{stamp}.json"), "w", encoding="utf-8"), indent=2)
    print("\n" + md)
    print(f"Saved eval\\results\\eval-{stamp}.md and .json")


if __name__ == "__main__":
    main()
