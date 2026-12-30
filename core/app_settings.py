import os
from pathlib import Path

import streamlit as st


DATA_DIR = Path(__file__).resolve().parents[1] / "data"


def setting(name, default=""):
    value = os.getenv(name)
    if not value:
        try:
            value = st.secrets.get(name)
        except (FileNotFoundError, st.errors.StreamlitSecretNotFoundError):
            value = None
    return (value or default).strip()
