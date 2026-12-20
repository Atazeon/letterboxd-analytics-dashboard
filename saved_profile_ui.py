import hashlib
import json
import os

import psycopg
import streamlit as st

from saved_profiles import ProfileStore, export_username


@st.cache_resource
def open_store(_url, instance):
    store = ProfileStore(_url)
    store.initialize()
    return store


def profile_store():
    url = os.environ.get("PROFILE_DATABASE_URL", "")
    if not url:
        try:
            url = st.secrets.get("PROFILE_DATABASE_URL", "")
        except (FileNotFoundError, st.errors.StreamlitSecretNotFoundError):
            pass
    if not url:
        return None
    return open_store(url, hashlib.sha256(url.encode()).hexdigest())


def offer_save_profile(store, content, profile, diary, context):
    if store is None:
        return
    with st.expander("Save this profile"):
        try:
            username = export_username(content)
            with st.form(f"save_profile_{context}", clear_on_submit=True):
                st.write(f"Save as **{username}**")
                st.caption("Anyone with this username can load the saved diary, including watched dates, and use it for recommendations. A ZIP with the same username can replace it.")
                share_watchlist = st.checkbox("Include my watchlist")
                consent = st.checkbox("Allow anyone with my username to load this profile")
                submitted = st.form_submit_button("Save profile")
            if submitted:
                if not consent:
                    st.error("Confirm username access to save your profile.")
                    return
                entries = diary[["Name", "Year", "Rating", "Watched Date"]].copy()
                entries["Watched Date"] = entries["Watched Date"].dt.strftime("%Y-%m-%d")
                key = store.save(username, profile, share_watchlist, json.loads(entries.to_json(orient="records")))
                st.success(f"Saved {username}.")
                if key:
                    st.write("Copy this key to delete the saved profile later.")
                    st.code(key)
        except ValueError as error:
            st.error(str(error))
        except psycopg.Error:
            st.error("Could not save the profile. Try again shortly.")


def offer_delete_profile(store, username, context):
    with st.expander("Delete saved profile"):
        with st.form(f"delete_profile_{context}", clear_on_submit=True):
            key = st.text_input("Management key", type="password")
            confirmed = st.checkbox("Delete this saved profile")
            submitted = st.form_submit_button("Delete profile")
        if submitted and confirmed:
            try:
                if store.delete(username, key):
                    st.session_state.pop("diary_source", None)
                    st.session_state.pop("recommendations", None)
                    st.success("Deleted the saved profile.")
                    st.stop()
                st.error("That key does not match this profile.")
            except psycopg.Error:
                st.error("Could not delete the profile. Try again shortly.")
