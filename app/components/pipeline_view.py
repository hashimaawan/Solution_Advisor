"""Live pipeline diagram for the reviewer console: which agent is working right now.

State is derived ONLY from the lead's events + status (no backend changes). The SVG is built only from that
state — no timestamps — so between refreshes the HTML stays identical and the CSS animation keeps flowing.
"""
import base64

import streamlit as st

from components.ui import esc

# Main row, in pipeline order. kind: agent | human | code
NODES = [
    ("intake", "Intake", "speech · PDF", "code"),
    ("requirements", "Requirements", "Claude Haiku", "agent"),
    ("prospect", "Prospect", "answers", "human"),
    ("architect", "Architect", "Claude Sonnet", "agent"),
    ("cost", "Cost Estimator", "Claude Haiku", "agent"),
    ("critic", "Critic", "Sonnet + rules", "agent"),
    ("offers", "Offer Matcher", "Claude Haiku", "agent"),
    ("brief", "Brief Writer", "Claude Haiku", "agent"),
    ("reviewer", "Reviewer", "approves", "human"),
    ("email", "Email", "Amazon SES", "code"),
]
ORDER = [n[0] for n in NODES]
STAGE_TO_NODE = {
    "plan": "intake", "intake": "intake", "guardrails": "intake",
    "requirements": "requirements", "clarify": "prospect",
    "architecture": "architect", "cost": "cost", "critic": "critic",
    "offers": "offers", "brief": "brief", "review": "reviewer", "send": "email",
}

# geometry
W, H, NW, NH, Y = 1120, 300, 100, 60, 128
X0, GAP = 12, 111


def _x(i: int) -> int:
    return X0 + i * GAP


def compute_state(events: list[dict], status: str) -> dict:
    """Returns {"nodes": {id: todo|active|done|waiting|error}, "kb": bool, "prices": bool, "loop": bool,
                "revise_rounds": int, "kb_searches": int, "price_searches": int}."""
    state = {n: "todo" for n in ORDER}
    active = None
    loop = False
    revise_rounds = kb_searches = price_searches = 0
    for e in events:
        kind, level, msg = e.get("kind"), e.get("level"), e.get("message", "")
        if kind == "error" and e.get("stage") == "plan":   # "Run failed" from the Supervisor: blame the running agent
            if active:
                state[active] = "error"
                active = None
            continue
        node = STAGE_TO_NODE.get(e.get("stage"))
        if node is None:
            continue
        if kind == "human":                      # prospect answered / reviewer acted
            state[node] = "done"
            if active == node:
                active = None
            continue
        if kind == "pause":                      # waiting for a human
            if active and active != node:
                state[active] = "done"
            if node == "reviewer" and state["brief"] == "active":
                state["brief"] = "done"
            state[node] = "waiting"
            active = None
            continue
        if kind in ("start", "resume") or (node != active and state[node] != "done"):
            if active and active != node:
                state[active] = "done"
            state[node] = "active"
            active = node
            if node == "architect":
                loop = "Revising" in msg
                kb_searches = 0
            if node == "cost" and kind == "start":
                price_searches = 0
        if node == "architect" and "🔎" in msg:
            kb_searches += 1
        if node == "cost" and ("💲" in msg or "Downloading" in msg):
            price_searches += 1
        if node == "critic" and "REVISE" in msg and kind == "result":
            revise_rounds += 1
        if level == "error":
            state[node] = "error"
            active = None
        elif level == "success" and node in ("intake",) and "complete" in msg.lower():
            state[node] = "done"
            active = None if active == node else active

    # status overrides the derived picture where it is authoritative
    if status in ("WAITING_FOR_PROSPECT",):
        state["prospect"] = "waiting"
    if status == "WAITING_FOR_REVIEW":
        for n in ORDER[:ORDER.index("reviewer")]:
            if state[n] in ("active", "waiting", "todo"):
                state[n] = "done"
        state["reviewer"] = "waiting"
    if status in ("APPROVED", "BRIEF_SENT"):
        for n in ORDER[:ORDER.index("email")]:
            state[n] = "done"
        state["email"] = "done" if status == "BRIEF_SENT" else "active"
    if status == "SEND_FAILED":
        state["email"] = "error"
    if status == "FAILED" and active:
        state[active] = "error"
    if status in ("FAILED", "SEND_FAILED") or status.endswith("_DONE") or status.startswith("CRITIC_"):
        for n, s in state.items():          # nothing runs in these states
            if s == "active":
                state[n] = "done"

    last = events[-1].get("message", "") if events else ""
    return {"nodes": state,
            "kb": state["architect"] == "active" and "🔎" in last,
            "prices": state["cost"] == "active" and ("💲" in last or "Downloading" in last),
            "loop": loop and state["architect"] == "active",
            "revise_rounds": revise_rounds, "kb_searches": kb_searches, "price_searches": price_searches}


OUTER_CSS = """
<style>
.sa-pipe {background:#FFFFFF; border:1px solid #E2E2DE; border-radius:8px; padding:8px 10px 2px; margin:6px 0 12px;}
.sa-pipe img {width:100%; height:auto; display:block;}
.sa-pipe .legend {display:flex; gap:16px; font-size:.75rem; color:#64748B; padding:2px 4px 6px; flex-wrap:wrap;}
.sa-pipe .legend i {display:inline-block; width:10px; height:10px; border-radius:2px; margin-right:5px; vertical-align:-1px; border:1.5px solid;}
</style>
"""

CSS = """
<style>
.n rect {fill:#FFFFFF; stroke:#CBD5E1; stroke-width:1.2;}
.n .t {font:600 13.5px 'Segoe UI',Arial,sans-serif; fill:#94A3B8;}
.n .s {font:11.5px 'Segoe UI',Arial,sans-serif; fill:#A8B1BD;}
.n.human rect {stroke-dasharray:4 3;}
.n.done rect {fill:#F0FDFA; stroke:#0F766E;}
.n.done .t {fill:#134E4A;} .n.done .s {fill:#4B7A75;}
.n.active rect {fill:#FFFFFF; stroke:#0F766E; stroke-width:2.6; animation:sa-glow 1.6s ease-in-out infinite;}
.n.active .t {fill:#0F172A;} .n.active .s {fill:#0F766E;}
.n.waiting rect {fill:#FFFBEB; stroke:#D97706; stroke-width:2;}
.n.waiting .t {fill:#78350F;} .n.waiting .s {fill:#B45309;}
.n.error rect {fill:#FEF2F2; stroke:#DC2626; stroke-width:2;}
.n.error .t {fill:#7F1D1D;}
.badge {font:700 11px 'Segoe UI',Arial,sans-serif;}
.e {fill:none; stroke:#D4D4D0; stroke-width:1.6;}
.e.done {stroke:#0F766E; opacity:.55;}
.e.flow {stroke:#0F766E; stroke-width:2.4; stroke-dasharray:7 5; animation:sa-flow .9s linear infinite;}
.e.loop {stroke:#D97706; stroke-width:2.2; stroke-dasharray:7 5; animation:sa-flow .9s linear infinite;}
.e.side {stroke-dasharray:3 4;}
.e.side.on {stroke:#0F766E; stroke-width:2.2; stroke-dasharray:6 4; animation:sa-flow .7s linear infinite;}
.tool rect {fill:#F8FAFC; stroke:#CBD5E1;} .tool .t {font:600 11.5px 'Segoe UI',Arial,sans-serif; fill:#64748B;}
.tool.on rect {fill:#F0FDFA; stroke:#0F766E; stroke-width:2; animation:sa-glow 1.2s ease-in-out infinite;}
.tool.on .t {fill:#0F766E;}
.lbl {font:11px 'Segoe UI',Arial,sans-serif; fill:#94A3B8;}
.lbl.loop {fill:#B45309; font-weight:600;}
@keyframes sa-flow {to {stroke-dashoffset:-24;}}
@keyframes sa-glow {0%,100% {stroke-opacity:1;} 50% {stroke-opacity:.35;}}
</style>
"""

ARROW = '<marker id="sa-arr" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="#94A3B8"/></marker>'
ARROW_ON = '<marker id="sa-arr-on" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="#0F766E"/></marker>'
ARROW_LOOP = '<marker id="sa-arr-loop" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="#D97706"/></marker>'


def _node(i: int, nid: str, title: str, sub: str, kind: str, s: str) -> str:
    x = _x(i)
    sub_text = "waiting…" if s == "waiting" else ("working…" if s == "active" else sub)
    cx, cy = x + NW - 10, Y + 10                      # small status badge, drawn as shapes (no font glyphs)
    if s == "done":
        b = (f'<circle cx="{cx}" cy="{cy}" r="7" fill="#0F766E"/>'
             f'<path d="M{cx - 3.5},{cy} l2.5,2.6 l4.6,-5" fill="none" stroke="#fff" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>')
    elif s == "waiting":
        b = (f'<circle cx="{cx}" cy="{cy}" r="7" fill="#D97706"/>'
             f'<rect x="{cx - 3}" y="{cy - 3.5}" width="2" height="7" fill="#fff"/><rect x="{cx + 1}" y="{cy - 3.5}" width="2" height="7" fill="#fff"/>')
    elif s == "error":
        b = (f'<circle cx="{cx}" cy="{cy}" r="7" fill="#DC2626"/>'
             f'<rect x="{cx - 1}" y="{cy - 4}" width="2" height="5" fill="#fff"/><rect x="{cx - 1}" y="{cy + 2}" width="2" height="2" fill="#fff"/>')
    else:
        b = ""
    return (f'<g class="n {kind} {s}"><rect x="{x}" y="{Y}" width="{NW}" height="{NH}" rx="7"/>'
            f'<text class="t" x="{x + NW / 2}" y="{Y + 27}" text-anchor="middle">{esc(title)}</text>'
            f'<text class="s" x="{x + NW / 2}" y="{Y + 45}" text-anchor="middle">{esc(sub_text)}</text>{b}</g>')


def render_svg(st_: dict) -> str:
    nodes = st_["nodes"]
    parts = [f'<svg viewBox="0 0 {W} {H}" width="{W}" height="{H}" xmlns="http://www.w3.org/2000/svg" role="img" '
             f'aria-label="Agent pipeline">{CSS.replace("<style>", "<style>").strip()}<defs>{ARROW}{ARROW_ON}{ARROW_LOOP}</defs>']
    # main edges
    for i in range(len(ORDER) - 1):
        a, b = ORDER[i], ORDER[i + 1]
        cls = "flow" if nodes[b] in ("active", "waiting") and nodes[a] == "done" else ("done" if nodes[b] == "done" else "")
        marker = "sa-arr-on" if cls else "sa-arr"
        parts.append(f'<line class="e {cls}" x1="{_x(i) + NW}" y1="{Y + NH / 2}" x2="{_x(i + 1) - 3}" y2="{Y + NH / 2}" marker-end="url(#{marker})"/>')
    # revise loop: Critic -> Architect (above the row)
    ia, ic = ORDER.index("architect"), ORDER.index("critic")
    xa, xc = _x(ia) + NW / 2, _x(ic) + NW / 2
    loop_cls = "loop" if st_["loop"] else ""
    parts.append(f'<path class="e {loop_cls}" d="M{xc},{Y - 2} C{xc},{Y - 46} {xa + 30},{Y - 46} {xa + 22},{Y - 4}" '
                 f'marker-end="url(#{"sa-arr-loop" if loop_cls else "sa-arr"})"/>')
    rounds = st_["revise_rounds"]
    loop_label = f"REVISE · round {rounds}" if st_["loop"] else (f"revised {rounds}×" if rounds else "revise (max 2)")
    parts.append(f'<text class="lbl {"loop" if st_["loop"] else ""}" x="{(xa + xc) / 2 + 10}" y="{Y - 40}" text-anchor="middle">{esc(loop_label)}</text>')
    # side tools
    tools = [("architect", "Knowledge Base", f"{st_['kb_searches']} guide searches" if st_["kb_searches"] else "AWS Well-Architected guides", 16, st_["kb"]),
             ("cost", "AWS Price List API", f"{st_['price_searches']} price lookups" if st_["price_searches"] else "+ rate card", 236, st_["prices"]),
             ("intake", "Guardrails", "masks personal data", 236, nodes["intake"] == "active")]
    for nid, title, sub, ty, on in tools:
        i = ORDER.index(nid)
        tx, tw = _x(i) - 10, NW + 20
        y_edge1, y_edge2 = (ty + 44, Y) if ty < Y else (Y + NH, ty)
        parts.append(f'<line class="e side {"on" if on else ""}" x1="{_x(i) + NW / 2}" y1="{y_edge1}" x2="{_x(i) + NW / 2}" y2="{y_edge2}"/>')
        parts.append(f'<g class="tool {"on" if on else ""}"><rect x="{tx}" y="{ty}" width="{tw}" height="44" rx="6"/>'
                     f'<text class="t" x="{tx + tw / 2}" y="{ty + 18}" text-anchor="middle">{esc(title)}</text>'
                     f'<text class="lbl" x="{tx + tw / 2}" y="{ty + 34}" text-anchor="middle">{esc(sub)}</text></g>')
    # nodes on top
    for i, (nid, title, sub, kind) in enumerate(NODES):
        parts.append(_node(i, nid, title, sub, kind, nodes[nid]))
    parts.append("</svg>")
    return "".join(parts)


def render_pipeline(events: list[dict], status: str) -> None:
    s = compute_state(events, status or "")
    legend = ('<div class="legend"><span><i style="border-color:#0F766E;background:#fff"></i>working</span>'
              '<span><i style="border-color:#0F766E;background:#F0FDFA"></i>done</span>'
              '<span><i style="border-color:#D97706;background:#FFFBEB"></i>waiting for a person</span>'
              '<span><i style="border-color:#CBD5E1;background:#fff"></i>not started</span>'
              '<span><i style="border-color:#DC2626;background:#FEF2F2"></i>error</span></div>')
    # The SVG (with its own <style> + CSS animations) is shown as an <img> data URI: browsers animate it,
    # nothing in it can run script, and the same state gives the same src, so the animation isn't restarted.
    svg64 = base64.b64encode(render_svg(s).encode("utf-8")).decode("ascii")
    st.markdown(OUTER_CSS + f'<div class="sa-pipe"><img alt="Agent pipeline" src="data:image/svg+xml;base64,{svg64}"/>{legend}</div>',
                unsafe_allow_html=True)
