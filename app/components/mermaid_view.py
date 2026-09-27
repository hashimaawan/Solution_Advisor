"""Render a Mermaid diagram in Streamlit (loads Mermaid from a CDN; needs internet).

The diagram text comes from the model, so it is HTML-escaped and Mermaid runs with
securityLevel 'strict' (no scripts or clickable links inside the diagram).
"""
import html

import streamlit as st


def render_mermaid(code: str, height: int = 520) -> None:
    page = f"""<!doctype html><html><body style="margin:0;background:#ffffff">
<div style="padding:8px;overflow:auto">
  <pre class="mermaid">{html.escape(code)}</pre>
</div>
<script type="module">
  import mermaid from "https://cdn.jsdelivr.net/npm/mermaid@11/dist/mermaid.esm.min.mjs";
  mermaid.initialize({{ startOnLoad: true, theme: "default", securityLevel: "strict" }});
</script></body></html>"""
    st.iframe(page, height=height)
