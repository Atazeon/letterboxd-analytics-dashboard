import hashlib
import os

import psycopg
import streamlit as st

from diary_data import read_export
from export_profile import read_profile
from recommendation_ui import render_recommendations
from saved_profiles import ProfileStore, export_username, username_key


@st.cache_resource
def open_store(_url, instance):
    store = ProfileStore(_url)
    store.initialize()
    return store


def render_saved_profiles(api_key):
    st.subheader("Saved profiles")
    url = os.environ.get("PROFILE_DATABASE_URL", "")
    if not url:
        try:
            url = st.secrets.get("PROFILE_DATABASE_URL", "")
        except (FileNotFoundError, st.errors.StreamlitSecretNotFoundError):
            pass
    if not url:
        st.info("Saved profiles are unavailable on this deployment. You can still upload a ZIP to find recommendations.")
        return

    try:
        store = open_store(url, hashlib.sha256(url.encode()).hexdigest())
        mode = st.radio("Saved profile action", ["Load profile", "Save or replace profile", "Delete profile"], horizontal=True)
        if mode == "Load profile":
            username = st.text_input("Letterboxd username")
            if username.strip():
                saved = store.load(username)
                if not saved:
                    st.info("No saved profile for that username.")
                    return
                profile, updated_at = saved
                st.caption(f"Last updated {updated_at:%b %d, %Y}")
                render_recommendations(profile, f"saved-{username_key(username)}-{updated_at.isoformat()}", api_key, True)
        elif mode == "Save or replace profile":
            upload = st.file_uploader("Full Letterboxd export ZIP", type=["zip"], key="profile_export")
            if upload is None:
                return
            content = upload.getvalue()
            username = export_username(content)
            st.write(f"Letterboxd username: **{username}**")
            st.caption("Anyone with your username can use this profile for recommendations. The app saves film data and ratings for matching. The database stores no ZIP and leaves out reviews, account details, and watched dates.")
            with st.form("save_profile", clear_on_submit=True):
                share_watchlist = st.checkbox("Include my watchlist")
                key = st.text_input("Management key for an existing profile", type="password")
                consent = st.checkbox("Allow anyone with my username to use this profile")
                submitted = st.form_submit_button("Save profile")
            if submitted:
                if not consent:
                    st.error("Confirm username access to save your profile.")
                    return
                diary = read_export(content, upload.name, allow_empty=True)
                new_key = store.save(username, read_profile(content, upload.name, diary), share_watchlist, key)
                st.success(f"Saved {username}. You can now load it by username.")
                if new_key:
                    st.write("Copy this management key now. You’ll need it to replace or delete the profile.")
                    st.code(new_key)
        else:
            with st.form("delete_profile", clear_on_submit=True):
                username = st.text_input("Letterboxd username")
                key = st.text_input("Management key", type="password")
                confirmed = st.checkbox("Delete this saved profile")
                submitted = st.form_submit_button("Delete profile")
            if submitted and confirmed:
                if store.delete(username, key):
                    st.session_state.pop("recommendations", None)
                    st.success("Deleted the saved profile.")
                else:
                    st.error("That username and key do not match a saved profile.")
    except ValueError as error:
        st.error(str(error))
    except psycopg.Error:
        st.error("Saved profiles are temporarily unavailable. Try again shortly.")
