"""Render a Mermaid diagram in Streamlit (loads Mermaid from a CDN; needs internet).

The diagram text comes from the model, so it is HTML-escaped and Mermaid runs with securityLevel 'strict'.
Tabs create the frame while it is still hidden (zero width), so we draw only once the frame is visible.
We use mermaid.render() into a fresh container (never re-running on the same element) and never start
a second drawing while one is in progress — both of which could break the diagram.
"""
import html
import re

import streamlit as st


def render_mermaid(code: str, height: int = 620, top_down: bool = True) -> None:
    """top_down: draw left-to-right diagrams top-to-bottom instead — much more readable in a narrow column."""
    if top_down:
        code = re.sub(r"^\s*(flowchart|graph)\s+(LR|RL)\b", r"\1 TB", code.strip(), count=1)
    page = f"""<!doctype html><html><body style="margin:0;background:#FFFFFF;font-family:Segoe UI,Arial,sans-serif">
<textarea id="src" style="display:none">{html.escape(code)}</textarea>
<div style="position:sticky;top:0;z-index:2;display:flex;gap:6px;padding:6px 8px;background:#FFFFFF;border-bottom:1px solid #EEE">
  <button id="zo" title="Zoom out">−</button><button id="fit" title="Fit to width">Fit</button><button id="zi" title="Zoom in">+</button>
  <span id="zl" style="font-size:12px;color:#64748B;align-self:center">fit</span>
</div>
<style>button{{border:1px solid #D4D4D0;background:#FFF;border-radius:4px;padding:2px 10px;cursor:pointer;color:#1E293B}}
button:hover{{background:#F3F3F0}}</style>
<div id="out" style="padding:8px;overflow:auto"></div>
<script type="module">
  import mermaid from "https://cdn.jsdelivr.net/npm/mermaid@11/dist/mermaid.esm.min.mjs";
  mermaid.initialize({{ startOnLoad: false, theme: "neutral", securityLevel: "strict",
                      flowchart: {{ useMaxWidth: true }}, themeVariables: {{ fontSize: "15px" }} }});
  const source = document.getElementById("src").value;
  const out = document.getElementById("out");
  let busy = false, drawnWidth = 0, n = 0;
  async function draw() {{
    const w = document.documentElement.clientWidth;
    if (busy || w < 50 || Math.abs(w - drawnWidth) < 40) return;   // hidden, busy, or no real size change
    busy = true; drawnWidth = w;
    try {{
      const {{ svg }} = await mermaid.render("d" + (++n), source);
      out.innerHTML = svg;
      applyZoom();
    }} catch (e) {{
      const msg = (e && (e.message || e.str)) || String(e);
      out.innerHTML = "<pre style='white-space:pre-wrap;color:#991B1B;font-size:12px'></pre>";
      out.firstChild.textContent = "The diagram could not be drawn (Mermaid syntax error):\\n" + msg;
    }} finally {{ busy = false; }}
  }}
  let scale = 0;  // 0 = fit to width
  function applyZoom() {{
    const el = out.querySelector("svg"); if (!el) return;
    const vb = (el.getAttribute("viewBox") || "0 0 800 600").split(/\\s+/).map(Number);
    if (scale === 0) {{ el.style.maxWidth = "100%"; el.style.width = "100%"; el.style.height = "auto";
                        document.getElementById("zl").textContent = "fit"; }}
    else {{ el.style.maxWidth = "none"; el.style.width = (vb[2] * scale) + "px"; el.style.height = "auto";
           document.getElementById("zl").textContent = Math.round(scale * 100) + "%"; }}
  }}
  document.getElementById("zi").onclick = () => {{ scale = scale === 0 ? 1 : Math.min(scale * 1.25, 4); applyZoom(); }};
  document.getElementById("zo").onclick = () => {{ scale = scale === 0 ? 0 : (scale / 1.25 < 0.4 ? 0 : scale / 1.25); applyZoom(); }};
  document.getElementById("fit").onclick = () => {{ scale = 0; applyZoom(); }};
  new ResizeObserver(() => draw()).observe(document.documentElement);
  setInterval(draw, 800);
  draw();
</script></body></html>"""
    st.iframe(page, height=height)
