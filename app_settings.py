import os

import streamlit as st


def setting(name, default=""):
    value = os.getenv(name)
    if not value:
        try:
            value = st.secrets.get(name)
        except (FileNotFoundError, st.errors.StreamlitSecretNotFoundError):
            value = None
    return (value or default).strip()
