import json
from datetime import date

import psycopg
import streamlit as st

from core.app_settings import setting
from storage.email_verification import code_form, device_token, remember_browser, send_code
from storage.metadata_cache import MovieCache
from core.movie_metadata import MATCHER_VERSION, title_key, use_movie_cache
from core.recommendations import MODEL
from storage.saved_profiles import PrivateProfile, ProfileStore, export_timestamp, older_export_warning, username_key


profile_memory = st.components.v2.component(
    "last_profile",
    js="""
    export default function ({data, setStateValue}) {
        const key = "letterboxd-analytics:last-profile";
        try {
            if (data.action === "read") {
                const name = localStorage.getItem(key);
                if (name) setStateValue("username", {name, page: localStorage.getItem(key + ":page")});
            } else if (data.action === "save") {
                localStorage.setItem(key, data.username);
                localStorage.setItem(key + ":page", data.page || "Dashboard");
            } else if (data.action === "delete") {
                if (localStorage.getItem(key) === data.username) {
                    localStorage.removeItem(key);
                    localStorage.removeItem(key + ":page");
                }
                for (const prefix of ["device:", "feedback:profile-", "feedback:series-profile-", "feedback:recent-"]) {
                    localStorage.removeItem("letterboxd-analytics:" + prefix + data.username);
                }
            } else {
                localStorage.removeItem(key);
                localStorage.removeItem(key + ":page");
                if (data.action === "forget") {
                    for (const item of Object.keys(localStorage)) {
                        if (item.startsWith("letterboxd-analytics:device:") || item.startsWith("letterboxd-analytics:feedback:recent-")) localStorage.removeItem(item);
                    }
                }
            }
        } catch {}
    }
    """,
)


def clear_profile_link():
    st.query_params.pop("profile", None)
    st.query_params.pop("page", None)


def sync_profile_memory():
    state = st.session_state
    action = state.pop("profile_memory_action", None)
    if action:
        username = state.pop("deleted_profile", None) or state.get("last_profile")
        profile_memory(data={"action": action, "username": username}, key="profile_write")
    elif "profile" in st.query_params and "diary_source" not in state:
        try:
            state["diary_source"] = ("saved", username_key(st.query_params["profile"]))
        except ValueError:
            clear_profile_link()
            state["profile_error"] = "This profile link has an invalid username."
    elif "diary_source" not in state and "last_profile" not in state:
        name = profile_memory(data={"action": "read"}, key="profile_read", on_username_change=lambda: None).get("username")
        if isinstance(name, dict):
            state["resume_page"] = name.get("page")
            name = name.get("name")
        if isinstance(name, str) and name:
            try:
                state["last_profile"] = username_key(name)
                state["diary_source"] = ("saved", state["last_profile"])
            except ValueError:
                clear_last_profile()


def clear_last_profile():
    st.session_state["last_profile"] = None
    st.session_state.pop("resume_page", None)
    st.session_state["profile_memory_action"] = "clear"
    st.session_state.pop("diary_source", None)
    st.rerun()


def forget_device():
    clear_profile_link()
    st.session_state.clear()
    st.session_state["last_profile"] = None
    st.session_state["profile_memory_action"] = "forget"


@st.cache_resource
def open_profile_store(url):
    store = ProfileStore(url)
    store.cleanup()
    try:
        use_movie_cache(MovieCache(store.connect))
    except psycopg.Error:
        pass
    return store


def profile_store():
    url = setting("PROFILE_DATABASE_URL")
    return open_profile_store(url) if url else None


def require_current_profile():
    saved = st.session_state.get("saved_version")
    if not saved:
        return
    name, version = saved
    try:
        store = profile_store()
        public = st.session_state.get("private_access") != saved
        if store and store.versions_current({name: version}, public=public):
            return
    except psycopg.Error:
        st.warning("Unable to check profile access. Please try again.")
        st.stop()
    st.rerun()


def render_profile_summary(username, profile, updated, *, share=True, dashboard=False):
    with st.container(border=True, key=f"profile_summary_{share}_{username}"):
        with st.container(horizontal=True, vertical_alignment="center"):
            if dashboard:
                st.caption(f"Last updated {updated:%b %d, %Y} · {len(profile['watchlist']):,} on watchlist")
            else:
                st.markdown(f"**{username}**", width="content")
            if profile.get("_private"):
                st.caption("Private")
            elif share:
                with st.popover("Share profile"):
                    st.caption("Anyone with this link can view your saved films, ratings, diary and watchlist.")
                    st.code(f"https://letterboxdanalytics.streamlit.app/?profile={username_key(username)}", language=None, wrap_lines=True)
        if dashboard:
            return
        st.caption(f"Last updated {updated:%b %d, %Y}")
        if not share:
            st.write(f"{len(profile['watched']):,} watched · {len(profile['rated']):,} rated · "
                     f"{len(profile['watchlist']):,} on watchlist")
            return
        st.caption(f"{len(profile['rated']):,} rated · {len(profile['watchlist']):,} on watchlist")


@st.dialog("Since last export")
def show_changes(store, username, updated, profile):
    require_current_profile()
    try:
        previous = store.previous_export(username, updated)
    except psycopg.Error:
        st.warning("Couldn’t load the previous export. Try again later.")
        return
    if previous is None:
        st.info("Save an updated export to compare it with this one.")
        return
    for change in profile_changes(profile, previous) or ["No changes to films, ratings or watchlist."]:
        st.write(change)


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


def recovery_help():
    st.caption("Lost email access or a disputed username? [Request manual review](https://github.com/Atazeon/letterboxd-analytics-dashboard/blob/main/docs/features.md#account-recovery).")


def load_profile(store, username, get=None):
    name = username_key(username)
    unlocked = st.session_state.get("private_access")
    try:
        if unlocked and unlocked[0] == name:
            return store.load(name, get=get, unlocked=unlocked[1])
        return store.load(name, get=get)
    except PrivateProfile as locked:
        st.session_state.pop("movie_pair", None)
        st.session_state.pop("compare_films", None)
        st.info("This profile is private. Verify the linked email to open it in this session.")
        recovery_help()
        action = ("unlock", name, locked.version)
        challenge = st.session_state.get("challenge")
        try:
            if challenge and challenge.action == action:
                if code_form(store, challenge, "Open private profile")[0]:
                    st.session_state["private_access"] = (name, locked.version)
                    st.rerun()
            elif st.button("Send verification code"):
                send_code(store, action, store.owner(name))
        except ValueError as error:
            st.error(str(error))
        raise


def offer_save_profile(store, account, profile, diary, context, filename, get=None):
    if store is None:
        return
    with st.expander("Save this profile"):
        try:
            if account.error:
                st.error(account.error)
                return
            username = account.username
            try:
                previous = load_profile(store, username)
            except PrivateProfile:
                return
            version = previous[1] if previous else None
            matches = previous[0].get("matches", {}).copy() if previous else {}
            matches.update(st.session_state.get("match_edits", {}))
            profile["matches"] = {key: value for key, value in matches.items() if value}
            token = device_token(username)
            undo = st.session_state.get("undo_profile_save")
            if previous and undo == (username, version, context):
                st.success(f"Saved {username}.")
                render_profile_summary(username, *previous)
                if st.session_state.get("can_undo") and st.button("Undo last update", key=f"undo_{context}"):
                    if not store.undo_save(username, version):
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
            if previous and st.session_state.get("owner_version") != (username, version):
                st.session_state["has_owner"] = bool(store.owner(username))
                st.session_state["owner_version"] = (username, version)
            action = ("save", username, context, version)
            challenge = st.session_state.get("challenge")
            remember = False
            st.write(f"Save as **{username}**")
            private = bool(previous and previous[0].get("_private"))
            if challenge and challenge.action[:4] == action:
                private = challenge.action[4]
            elif not previous:
                private = st.checkbox("Private profile", key=f"private_{context}")
            action = (*action, private)
            if private:
                st.caption("Only you can open this profile with email verification. Movie Night is unavailable.")
            else:
                st.caption("Anyone with your username can see your diary, watched films, ratings and watchlist (including dates added).")
            st.caption("Your email stays private. Saved predictions are compared with later ratings.")
            if previous:
                changes = profile_changes(profile, previous[0])
                st.markdown("**Update preview**")
                if changes:
                    st.text("\n".join(changes))
                else:
                    st.caption("Watched films, ratings and watchlist are unchanged.")
            if challenge and challenge.action == action:
                submitted, remember = code_form(store, challenge, "Verify and save", allow_remember=True)
                if not submitted:
                    return
                email = challenge.email
            else:
                entered_email = ""
                with st.form(f"save_profile_{context}_{version}", clear_on_submit=True):
                    if warning:
                        st.warning(warning)
                        overwrite = st.checkbox("Replace the saved profile with this older export")
                    if previous and st.session_state["has_owner"]:
                        st.caption("Updates require a code sent to the verified address unless this browser is remembered.")
                    else:
                        entered_email = st.text_input("Email address", max_chars=254, autocomplete="email",
                                                      key=f"save_email_{context}").strip()
                        st.caption("We’ll send a verification code here now and for future updates.")
                    submitted = st.form_submit_button("Save profile", type="primary", width="stretch")
                if not submitted:
                    return
                if warning and not overwrite:
                    st.info("Confirm the replacement or upload a newer ZIP.")
                    return
                owner = store.owner(username) if previous else None
                email = owner or entered_email
                if not owner or not store.trusted(username, token):
                    return send_code(store, action, email)
            entries = diary[["Name", "Year", "Rating", "Watched Date"]].copy()
            entries["Watched Date"] = entries["Watched Date"].dt.strftime("%Y-%m-%d")
            updated = store.save(
                username, profile, exported_at=timestamp, get=get, private=private,
                diary=json.loads(entries.to_json(orient="records")), expected_update=version,
                verified_email=email, remember_token=remember_browser(username) if remember else None,
            )
            if private:
                st.session_state["private_access"] = (username, updated)
            if username in st.session_state.get("movie_pair", {}).get("names", ()):
                st.session_state.pop("movie_pair")
            st.session_state["last_profile"] = username
            st.session_state["profile_memory_action"] = "save"
            st.session_state["undo_profile_save"] = (username, updated, context)
            st.session_state["can_undo"] = previous is not None
            st.rerun()
        except ValueError as error:
            st.error(str(error))
        except psycopg.Error:
            st.error("Could not save the profile. Try again shortly.")


def saved_result(section, value=None):
    current = st.session_state.get("saved_version")
    if current:
        stamp = str(MATCHER_VERSION) if section == "matched_ids" else f"2:{MODEL}:{MATCHER_VERSION}:{date.today()}"
        return profile_store().result(*current, section, stamp, value)


def manage_profile(store, username, version, private=False, coverage=None, *, can_edit=False):
    username = username_key(username)
    with st.expander("Manage profile"):
        if coverage is not None:
            coverage.append(st.empty())
        if can_edit:
            from ui.match_review import open_match_editor
            st.button("Edit film match", key="edit_film", type="tertiary", on_click=open_match_editor)
        recovery_help()
        try:
            challenge = st.session_state.get("challenge")
            action = ("privacy", username, version, not private)
            if challenge and challenge.action == action:
                st.write(f"Make **{username}** {'public' if private else 'private'}?")
                if code_form(store, challenge, "Verify and change privacy")[0]:
                    updated = store.set_private(username, version, challenge.email, not private)
                    st.session_state["private_access"] = None if private else (username, updated)
                    st.session_state.pop("movie_pair", None)
                    st.session_state["profile_notice"] = "Profile is now public." if private else "Profile is now private."
                    st.rerun()
                return
            if not challenge or challenge.action[:3] != ("manage", username, version):
                with st.form(f"manage_{username}_{version}", clear_on_submit=True, enter_to_submit=False):
                    st.caption("Changes require a fresh code sent to the verified address, even on a remembered browser.")
                    st.caption("Public profiles are visible by username and link, including diary dates, ratings and watchlist dates. Private profiles cannot join Movie Night.")
                    visibility = st.form_submit_button("Make public" if private else "Make private")
                    new = st.text_input("New email address").strip().lower()
                    change = st.form_submit_button("Change email")
                    confirm = st.checkbox("Permanently delete this profile, its backup and saved predictions")
                    delete = st.form_submit_button("Delete profile")
                if not (change or delete or visibility):
                    return
                owner = store.owner(username)
                if not owner:
                    st.info("Upload your Letterboxd ZIP and verify your email under Save this profile first.")
                    return
                if visibility:
                    send_code(store, action, owner)
                if change:
                    if not new:
                        raise ValueError("Enter a new email address.")
                    send_code(store, ("manage", username, version, new, "current"), owner)
                if delete:
                    if not confirm:
                        raise ValueError("Confirm deletion first.")
                    send_code(store, ("manage", username, version, None, "current"), owner)
                return
            owner = store.owner(username)
            new, stage = challenge.action[3:]
            if new:
                st.caption("Verify your new address." if stage == "new" else "Verify your current address first.")
            label = "Verify and delete profile" if not new else "Verify email"
            verified, _ = code_form(store, challenge, label)
            if not verified:
                return
            if new and stage == "current":
                if new == owner:
                    raise ValueError("That address is already verified.")
                send_code(store, ("manage", username, version, new, "new"), new)
            store.manage(username, version, owner, new)
            st.session_state.pop("movie_pair", None)
            st.session_state.pop("undo_profile_save", None)
            if not new:
                clear_profile_link()
                st.session_state.clear()
                st.session_state["last_profile"] = None
                st.session_state["deleted_profile"] = username
                st.session_state["profile_memory_action"] = "delete"
            st.session_state["profile_notice"] = "Email updated." if new else "Saved profile deleted."
            st.rerun()
        except ValueError as error:
            st.error(str(error))
        except psycopg.Error:
            st.error("Could not update the profile. Try again shortly.")
