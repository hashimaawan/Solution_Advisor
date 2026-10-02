"""Entry point: streamlit run app/streamlit_app.py"""
import os

import streamlit as st

from components.ui import inject_css

HERE = os.path.dirname(os.path.abspath(__file__))
st.set_page_config(page_title="AWS Solution Advisor", page_icon=os.path.join(HERE, "assets", "icon.svg"), layout="wide")
st.logo(os.path.join(HERE, "assets", "logo.svg"), icon_image=os.path.join(HERE, "assets", "icon.svg"))
inject_css()

pages = [
    st.Page("pages/prospect.py", title="Get an estimate", icon=":material/request_quote:", default=True),
    st.Page("pages/reviewer_console.py", title="Reviewer console", icon=":material/dashboard:"),
]
st.navigation(pages).run()
