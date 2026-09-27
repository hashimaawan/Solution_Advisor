"""Safe text for Streamlit markdown: '$' starts a maths formula, so escape it."""


def md(text) -> str:
    return str(text or "").replace("$", "\\$")
