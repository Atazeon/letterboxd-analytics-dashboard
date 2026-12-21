import hashlib
import json
import os
import secrets

import psycopg
import streamlit as st

from movie_metadata import title_key
from saved_profiles import ProfileStore, export_timestamp, export_username, older_export_warning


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


def render_profile_summary(username, profile, updated):
    with st.container(border=True):
        st.markdown(f"**{username}**")
        st.caption(f"Last updated {updated:%b %d, %Y}")
        watched, rated, watchlist = st.columns(3)
        watched.metric("Watched films", len(profile["watched"]))
        rated.metric("Rated films", len(profile["rated"]))
        watchlist.metric("Watchlist films", len(profile["watchlist"]))


def profile_changes(profile, previous):
    def index(films):
        return {(title_key(f["title"]), f["year"]): f.get("rating") for f in films}

    changes = []
    for group, label in (("watched", "Watched"), ("rated", "Ratings"), ("watchlist", "Watchlist")):
        current, old = index(profile[group]), index(previous.get(group, []))
        added, removed = len(current.keys() - old.keys()), len(old.keys() - current.keys())
        counts = []
        if added:
            counts.append(f"{added} added")
        if removed:
            counts.append(f"{removed} removed")
        if group == "rated":
            updated = sum(current[key] != old[key] for key in current.keys() & old.keys())
            if updated:
                counts.append(f"{updated} changed")
        if counts:
            changes.append(f"{label} · {', '.join(counts)}")
    return changes


def show_credentials(key, recovery):
    st.write("Save your management key to update, restore or delete this profile.")
    st.code(key)
    st.write("Store this one-time recovery code separately. These codes are shown only once.")
    st.code(recovery)


def offer_save_profile(store, content, profile, diary, context, filename):
    if store is None:
        return
    with st.expander("Save this profile"):
        try:
            username = export_username(content)
            previous = store.load(username)
            timestamp = export_timestamp(filename)
            warning = older_export_warning(timestamp, diary, previous[0]) if previous else None
            changes = profile_changes(profile, previous[0]) if previous is not None else []
            with st.form(f"save_profile_{context}", clear_on_submit=True):
                st.write(f"Save as **{username}**")
                st.caption("Anyone with this username can load the saved diary and use it, along with the saved watchlist, for recommendations and movie-night pairing. Updates require the management key.")
                if previous is not None:
                    credential = st.text_input("Management key", type="password")
                    st.markdown("**Update preview**")
                    if changes:
                        st.text("\n".join(changes))
                    else:
                        st.caption("Watched films, ratings and watchlist are unchanged.")
                if warning:
                    st.warning(warning)
                    overwrite = st.checkbox("Replace the saved profile with this older export", key=f"overwrite_{context}_{previous[1]}")
                submitted = st.form_submit_button("Save profile")
            if submitted and warning and not overwrite:
                st.info("Confirm the replacement or upload a newer ZIP.")
                return
            if submitted:
                entries = diary[["Name", "Year", "Rating", "Watched Date"]].copy()
                entries["Watched Date"] = entries["Watched Date"].dt.strftime("%Y-%m-%d")
                recovery = secrets.token_urlsafe(32)
                key = store.save(username, profile, share_watchlist=True, management_key=credential if previous else "",
                                 recovery_code=recovery, exported_at=timestamp, diary=json.loads(entries.to_json(orient="records")))
                if username in st.session_state.get("movie_pair", {}).get("names", ()):
                    st.session_state.pop("movie_pair")
                st.success(f"Saved {username}.")
                if key:
                    show_credentials(key, recovery)
                saved = store.load(username)
                if saved is not None:
                    render_profile_summary(username, *saved)
            elif previous:
                st.caption("Lost your key? Open the saved username and choose Manage profile → Replace keys.")
        except ValueError as error:
            st.error(str(error))
        except psycopg.Error:
            st.error("Could not save the profile. Try again shortly.")


def manage_profile(store, username, context, updated):
    if st.session_state.pop("profile_restored", False):
        st.success("Restored the previous profile.")
    with st.expander("Replace keys"):
        st.caption("Use your management key or recovery code to get a new pair. Both old codes will expire. Older profiles need their original key to set up recovery.")
        with st.form(f"replace_keys_{context}", clear_on_submit=True):
            credential = st.text_input("Management key or recovery code", type="password")
            replace = st.form_submit_button("Replace keys")
        if replace:
            try:
                codes = store.regenerate_key(username, updated, credential)
                if codes:
                    show_credentials(*codes)
                else:
                    st.error("Check your key or recovery code and reload the profile.")
            except psycopg.Error:
                st.error("Could not replace keys. Try again shortly.")

    with st.expander("Restore previous profile"):
        st.caption("Undo the last change to your saved films and diary. Each profile keeps one backup.")
        with st.form(f"restore_profile_{context}", clear_on_submit=True):
            key = st.text_input("Management key", type="password")
            restore = st.form_submit_button("Restore previous profile")
        if restore:
            try:
                if store.restore(username, key, updated):
                    st.session_state.pop("movie_pair", None)
                    st.session_state.pop("recommendations", None)
                    st.session_state["profile_restored"] = True
                    st.rerun()
                st.error("Couldn’t restore. Check your key and reload the profile. A previous version must exist.")
            except psycopg.Error:
                st.error("Could not restore the profile. Try again shortly.")

    with st.expander("Delete saved profile"):
        with st.form(f"delete_profile_{context}", clear_on_submit=True):
            key = st.text_input("Management key", type="password")
            confirmed = st.checkbox("Delete this saved profile")
            submitted = st.form_submit_button("Delete profile")
        if submitted and confirmed:
            try:
                if store.delete(username, key):
                    st.session_state.pop("movie_pair", None)
                    st.session_state.pop("diary_source", None)
                    st.session_state.pop("recommendations", None)
                    st.success("Deleted the saved profile.")
                    st.stop()
                st.error("That key does not match this profile.")
            except psycopg.Error:
                st.error("Could not delete the profile. Try again shortly.")
