import hashlib
import json
import os

import psycopg
import streamlit as st

from movie_metadata import title_key
from saved_profiles import ProfileStore, export_timestamp, export_username, older_export_warning


@st.cache_resource
def open_profile_store(_url, instance):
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
    return open_profile_store(url, hashlib.sha256(url.encode()).hexdigest())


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


def offer_save_profile(store, content, profile, diary, context, filename):
    if store is None:
        return
    with st.expander("Save this profile"):
        try:
            username = export_username(content)
            previous = store.load(username)
            undo = st.session_state.get("undo_profile_save")
            if previous and undo and undo[:2] == (username, previous[1]) and undo[3] == context:
                st.success(f"Saved {username}.")
                render_profile_summary(username, *previous)
                label = "Remove newly saved profile" if undo[2] else "Undo last update"
                if st.button(label, key=f"undo_{context}"):
                    if not store.undo_save(*undo[:3]):
                        st.warning("The profile has changed since your save.")
                        return
                    st.session_state.pop("undo_profile_save")
                    st.session_state.pop("movie_pair", None)
                    st.session_state["save_undone"] = True
                    st.rerun()
                return
            if st.session_state.pop("save_undone", False):
                st.success("Save undone.")
            timestamp = export_timestamp(filename)
            warning = older_export_warning(timestamp, diary, previous[0]) if previous else None
            changes = profile_changes(profile, previous[0]) if previous is not None else []
            version = previous[1] if previous else None
            with st.form(f"save_profile_{context}_{version}", clear_on_submit=True):
                st.write(f"Save as **{username}**")
                st.caption("Anyone with this username can load the saved diary and watchlist. A ZIP with the same username can replace them. The app can’t verify who owns the account.")
                if previous is not None:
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
                updated = store.save(
                    username, profile, share_watchlist=True, exported_at=timestamp,
                    diary=json.loads(entries.to_json(orient="records")),
                    expected_update=version,
                )
                if username in st.session_state.get("movie_pair", {}).get("names", ()):
                    st.session_state.pop("movie_pair")
                st.session_state["undo_profile_save"] = (username, updated, previous is None, context)
                st.rerun()
        except ValueError as error:
            st.error(str(error))
        except psycopg.Error:
            st.error("Could not save the profile. Try again shortly.")
