import os
import secrets
import re
import time
from dataclasses import dataclass

import requests
import streamlit as st


def auth_url():
    value = os.getenv("NEON_AUTH_URL")
    if not value:
        try:
            value = st.secrets.get("NEON_AUTH_URL")
        except (FileNotFoundError, st.errors.StreamlitSecretNotFoundError):
            value = None
    return (value or "https://ep-bitter-glade-bmhsv1xu.neonauth.c-18.us-east-1.aws.neon.tech/neondb/auth").strip().rstrip("/")


def request_auth(path, **body):
    url = auth_url()
    if not url.startswith("https://"):
        raise ValueError("Email verification isn’t configured. Your diary is still available.")
    try:
        response = requests.post(f"{url}/{path}", json=body, timeout=12, allow_redirects=False,
                                 headers={"Origin": "https://letterboxdanalytics.streamlit.app"})
        if response.status_code == 429:
            raise ValueError("Too many requests. Wait a few minutes before trying again.")
        if response.status_code in (400, 401, 403) and path == "sign-in/email-otp":
            raise ValueError("The verification code is incorrect or expired.")
        if response.status_code != 200:
            raise ValueError("Email verification is unavailable. Please try again later.")
        return response.json()
    except requests.RequestException:
        raise ValueError("Couldn’t reach the email service. Please try again later.") from None


@dataclass
class Challenge:
    action: tuple
    email: str
    started: float
    attempts: int = 0

    @classmethod
    def send(cls, store, action, email):
        if not email or len(email) > 254 or not re.fullmatch(r"[^@\s,;<>]+@[^@\s,;<>]+\.[^@\s,;<>]+", email):
            raise ValueError("A valid email address is required in profile.csv. Download a fresh export.")
        store.reserve_email(email)
        result = request_auth("email-otp/send-verification-otp", email=email, type="sign-in")
        if result.get("success") is not True:
            raise ValueError("Couldn’t send a code. Please try again later.")
        return cls(action, email, time.monotonic())

    def verify(self, action, code):
        if self.action != action or self.attempts >= 3 or time.monotonic() - self.started >= 600:
            raise ValueError("Request a new code to continue.")
        code = code.strip()
        if not re.fullmatch("[0-9]{6}", code):
            raise ValueError("Enter the six digits from the email.")
        self.attempts += 1
        result = request_auth("sign-in/email-otp", email=self.email, otp=code)
        user = result.get("user") or {}
        if not result.get("token") or user.get("emailVerified") is not True or user.get("email", "").lower() != self.email:
            raise ValueError("Could not verify the email address.")
        self.attempts = 3
        return self.email


device_storage = st.components.v2.component(
    "profile_device",
    js="""
    export default function ({data, setStateValue}) {
        try {
            const key = "letterboxd-analytics:device:" + data.username;
            if (data.token) localStorage.setItem(key, data.token);
            const token = localStorage.getItem(key);
            if (token && token !== data.current) setStateValue("token", token);
        } catch {}
    }
    """,
)


def device_token(username):
    key = "browser_" + username
    token = st.session_state.get(key)
    result = device_storage(key="device_" + username,
                            data={"username": username, "token": st.session_state.pop("write_" + key, None),
                                  "current": token}, on_token_change=lambda: None)
    value = result.get("token")
    if token is None and isinstance(value, str) and len(value) == 43:
        st.session_state[key] = value
        return value
    return token


def remember_browser(username):
    token = secrets.token_urlsafe(32)
    st.session_state["browser_" + username] = token
    st.session_state["write_browser_" + username] = token
    return token


def send_code(store, action, email):
    st.session_state["challenge"] = Challenge.send(store, action, email)
    st.rerun()


def code_form(store, challenge, label, allow_remember=False):
    st.caption("Check your email for a six-digit code. Use it within 10 minutes. Never share it with anyone.")
    with st.form(f"code_{challenge.started}", clear_on_submit=True):
        code = st.text_input("Verification code", max_chars=6, type="password")
        remember = allow_remember and st.checkbox("Remember this browser for updates for 30 days")
        verify = st.form_submit_button(label, type="primary")
        resend = st.form_submit_button("Send another code")
        cancel = st.form_submit_button("Cancel")
    if cancel:
        st.session_state.pop("challenge", None)
        st.rerun()
    if resend:
        send_code(store, challenge.action, challenge.email)
    if verify:
        challenge.verify(challenge.action, code)
        st.session_state.pop("challenge", None)
        return True, remember
    return False, False
