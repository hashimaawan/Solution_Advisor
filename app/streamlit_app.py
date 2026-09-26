"""Entry point: streamlit run app/streamlit_app.py"""
import streamlit as st

st.set_page_config(page_title="AWS Solution Advisor", page_icon="☁️", layout="wide")

pages = [
    st.Page("pages/prospect.py", title="Get an estimate", icon="☁️", default=True),
    st.Page("pages/reviewer_console.py", title="Reviewer console", icon="🧭"),
]
st.navigation(pages).run()
