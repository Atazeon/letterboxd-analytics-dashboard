import hashlib
from html import escape
from pathlib import Path
from time import perf_counter
from urllib.parse import urlencode

import pandas as pd
import psycopg
import streamlit as st
from dotenv import load_dotenv

from core.app_settings import setting
from core.diary_data import normalize_diary, read_export
from core.export_profile import read_profile
from core.movie_metadata import MATCHER_VERSION, apply_matches, flush_movies, tmdb_get
from storage.saved_profiles import PrivateProfile, export_identity
from ui.discover import navigate, render_discover
from ui.library import (
    EXAMPLE_ZIP,
    example_diary,
    example_profile,
    saved_diary,
)
from ui.match_review import open_match_editor
from ui.overview import render_overview
from ui.pairing_ui import render_pairing
from ui.presentation import PALETTES, loading_films, remember_theme, sync_theme
from ui.saved_profile_ui import (
    clear_last_profile,
    clear_profile_link,
    forget_device,
    load_profile,
    manage_profile,
    offer_save_profile,
    profile_memory,
    profile_store,
    render_profile_summary,
    sync_profile_memory,
)
from ui.streaming_preferences import sync_streaming_preferences
from ui.taste import render_taste_page

started = perf_counter()
load_dotenv(Path(__file__).with_name(".env"))

TMDB_NOTICE = "This product uses the TMDB API but is not endorsed or certified by TMDB."

st.set_page_config(page_title="Letterboxd Analytics", layout="wide")
st.html(Path(__file__).parent / "ui" / "dashboard.css")


PAGES = {
    "Overview": {"Dashboard": "dashboard", "Achievements": "emoji_events"},
    "Your taste": {"Personality": "fingerprint", "Preferences": "tune", "Evolution": "timeline",
                   "World Cinema": "public", "People": "groups"},
    "Discover": {"Recommendations": "auto_awesome", "Film search": "search", "Cinema blind spots": "explore"},
    "Your library": {"Watchlist": "bookmark", "List progress": "checklist", "Franchises": "collections"},
    "Movie Night": {"Find a film": "theaters", "Compatibility": "group"},
}


PROFILE_WIDGETS = ("filter_", "pair_use_loaded_", "watchlist_filter_", "recommendation_mood_", "pair_mood_",
                   "result_", "search_title_", "overview_", "series_", "world_", "wrapped_period_",
                   "wrapped_dates_", "taste_", "pair_input_")
VIEW_KEYS = ("search_kind",)
PROFILE_RESULTS = ("shortlists", "blind_results", "shared_tastes", "people_suggestions", "world_cache", "recommendation_cache", "parsed_export", "favorite_details", "diary_metadata", "prediction_history", "watchlist_ranking",
                   "movie_pair", "recommendations", "random_pick", "search_queries", "franchise_progress", "world_picks",
                   "list_source", "list_ranking", "compare_films", "similar_seed", "similar_results", "search_origin", "match_results")


def reset_views():
    st.session_state.pop("edit_match", None)
    st.session_state.pop("page", None)
    st.session_state.pop("saved_version", None)
    for key in list(st.session_state):
        if key in PROFILE_RESULTS + VIEW_KEYS or key.startswith(PROFILE_WIDGETS):
            st.session_state.pop(key)


sync_profile_memory()
sync_theme()
opened = "diary_source" in st.session_state
if opened:
    with st.sidebar:
        st.markdown("**Letterboxd Analytics**")
        account_slot = st.empty()
        navigation = st.container(key="navigation", gap=None)
        settings = st.container(key="sidebar_settings", gap="xsmall")
else:
    with st.container(horizontal=True, vertical_alignment="center", key="welcome"):
        st.title("Letterboxd Analytics", anchor=False, width="stretch")
        settings = st.container(width="content")

with settings.popover("Colors", icon=":material/palette:", key="colors"):
    palette = st.radio("Color theme", list(PALETTES), key="color_theme", on_change=remember_theme)

background, panel, line, accent, stars = PALETTES[palette]
st.html(f"""<style>
:root {{ --canvas: {background}; --panel: {panel}; --line: {line}; --accent: {accent}; --stars: {stars}; }}
</style>""")

if error := st.session_state.pop("profile_error", None):
    st.warning(error)
if notice := st.session_state.pop("profile_notice", None):
    st.success(notice)
if st.session_state.get("matcher_version") != MATCHER_VERSION:
    reset_views()
    st.session_state["matcher_version"] = MATCHER_VERSION

picker = settings.expander("Switch profile") if opened else st.container()
with picker, st.form("diary_input", clear_on_submit=True, border=not opened):
    if not opened:
        st.subheader("Open your diary", anchor=False)
        st.write("Upload a Letterboxd export or enter a username saved here.")
    upload_column, username_column = (st.container(), st.container()) if opened else st.columns(2)
    with upload_column:
        upload = st.file_uploader("Letterboxd export ZIP", type=["zip"], help="Download your ZIP from Letterboxd under Settings → Data → Export your data. Limit 20 MB.")
        st.caption("[Get your ZIP from Letterboxd](https://letterboxd.com/settings/data/)")
    with username_column:
        username = st.text_input("Saved Letterboxd username", placeholder="Username", help="This browser remembers the last saved profile you open. Select Forget this device to remove it.")
    open_column, example_column = (st.container(), st.container()) if opened else st.columns(2)
    with open_column:
        submitted = st.form_submit_button("Open diary", type="primary", width="stretch")
    with example_column:
        try_example = st.form_submit_button("Try Atazeon’s example", width="stretch")

if try_example or submitted:
    username = username.strip()
    if try_example:
        selection = ("example",)
    elif upload is not None:
        if username:
            st.error("Choose either a ZIP or a saved username.")
            st.stop()
        selection = ("upload", upload.getvalue(), upload.name)
    elif username:
        selection = ("saved", username)
    else:
        st.info("Upload a Letterboxd export ZIP or enter a saved Letterboxd username.")
        st.stop()
    clear_profile_link()
    if selection != st.session_state.get("diary_source"):
        reset_views()
        st.session_state.pop("private_access", None)
        st.session_state.pop("match_edits", None)
        st.session_state.pop("challenge", None)
    st.session_state["diary_source"] = selection
    st.rerun()

st.session_state.pop("export_location", None)
selection = st.session_state.get("diary_source")
if st.session_state.get("last_profile") or (selection and selection[0] == "saved"):
    (settings if opened else st).button("Forget this device", type="tertiary", on_click=forget_device,
              help="Clear the last username and verified update access in this browser.")

api_key = setting("TMDB_API_KEY")
if selection is None:
    with st.expander("Movie Night · Find a film together"):
        render_pairing(api_key)
        flush_movies()
        st.caption(TMDB_NOTICE)
    st.stop()

source = selection[0]
previous_version = st.session_state.pop("saved_version", None)
lookup = (lambda path, **params: tmdb_get(path, api_key, **params)) if api_key else None

df = None
coverage = []
store = None
try:
    if source in ("upload", "saved"):
        try:
            store = profile_store()
        except psycopg.Error:
            st.info("Saved profiles are temporarily unavailable.")
    if source == "example":
        df = example_diary()
        profile, context = example_profile(EXAMPLE_ZIP.stat().st_mtime_ns, df)
        handle = "Atazeon"
        feedback_key = "example"
    elif source == "saved":
        if store is None:
            raise ValueError("Saved profiles are unavailable right now.")
        username = selection[1]
        handle = username.lower()
        feedback_key = "profile-" + handle
        try:
            saved = load_profile(store, username, get=lookup)
        except PrivateProfile:
            reset_views()
            st.stop()
        if saved is None:
            raise ValueError("No saved profile for that username.")
        profile, updated = saved
        version = (username.strip().lower(), updated)
        if previous_version and previous_version != version:
            for key in PROFILE_RESULTS:
                st.session_state.pop(key, None)
        st.session_state["saved_version"] = version
        context = f"saved-{username.lower()}-{updated.isoformat()}"
        diary = profile.get("diary")
        if diary is not None:
            df = saved_diary(context, diary)
        elif username.lower() == "atazeon":
            df = example_diary()
            st.caption("Showing Atazeon’s example diary alongside the saved profile.")
        else:
            st.info("This older profile has recommendations. Upload a fresh ZIP and save it to add diary charts.")
        with settings:
            manage_profile(store, username, updated, profile.get("_private", False), coverage)
    else:
        content, filename = selection[1:]
        if not filename.lower().endswith(".zip"):
            raise ValueError("Upload the ZIP downloaded from Letterboxd.")
        context = hashlib.sha256(content).hexdigest()
        if "parsed_export" not in st.session_state:
            with loading_films("Reading your export…"):
                df = read_export(content, filename, allow_empty=True)
                st.session_state["parsed_export"] = df, read_profile(content, filename, df), export_identity(content)
        df, profile, identity = st.session_state["parsed_export"]
        st.session_state["export_location"] = identity.location
        handle = identity.username or None
        feedback_key = "profile-" + handle if handle else "upload-" + context
        with settings:
            offer_save_profile(store, identity, profile, df, context, filename, get=lookup)
except (ValueError, psycopg.Error) as error:
    message = str(error) if isinstance(error, ValueError) else "Could not load the saved profile. Try again shortly."
    if source == "saved":
        clear_profile_link()
        st.session_state["profile_error"] = message
        if selection[1].lower() == st.session_state.get("last_profile"):
            clear_last_profile()
        st.session_state.pop("diary_source", None)
        st.rerun()
    st.error(message)
    st.stop()

account_name = "Atazeon · Example" if source == "example" else f"@{handle}" if handle else "Uploaded diary"
account_slot.html(f"""
<div class="sidebar-account">
    <span aria-hidden="true">{escape((handle or "U")[0].upper())}</span>
    <div><strong>{escape(account_name)}</strong>
    <small>{len(profile["watched"]):,} films · {len(profile["rated"]):,} rated</small></div>
</div>
""")

if df is None:
    df = normalize_diary(pd.DataFrame(columns=["Name", "Year", "Rating", "Watched Date"]), allow_empty=True)
elif df.empty and not profile["watched"] and st.session_state.get("page", "Dashboard") == "Dashboard":
    st.info("Log a film on Letterboxd and upload your updated ZIP to start your dashboard.")

for key in list(st.session_state):
    if key in VIEW_KEYS or key.startswith(PROFILE_WIDGETS):
        st.session_state[key] = st.session_state[key]

matches = profile.get("matches", {}).copy()
if source == "upload":
    matches.update(st.session_state.get("match_edits", {}))
    profile["matches"] = {key: value for key, value in matches.items() if value}
    matches = profile["matches"]
    apply_matches(profile, matches)
if matches:
    context += hashlib.sha256(str(sorted(matches.items())).encode()).hexdigest()[:12]
profile_ready = perf_counter()
routes = {name.lower().replace(" ", "-"): name for group in PAGES.values() for name in group}
resume = st.session_state.pop("resume_page", None)
if source == "saved" and "profile" in st.query_params:
    resume = routes.get(st.query_params.get("page"))
page = st.session_state.get("page", resume)
if page not in routes.values():
    page = "Dashboard"
st.session_state["page"] = page
if source != "example" and api_key:
    settings.button("Edit film match", key="edit_film", type="tertiary", on_click=open_match_editor)
if page != "Dashboard":
    st.session_state.pop("edit_match", None)
if page != "Recommendations" and page not in PAGES["Movie Night"]:
    sync_streaming_preferences()
if source == "saved" and "profile" not in st.query_params:
    st.session_state["last_profile"] = handle
    profile_memory(data={"action": "save", "username": handle, "page": page}, key="profile_load")
if source == "saved" and not profile.get("_private") and page != "Dashboard":
    with settings.popover("Share page", icon=":material/link:"):
        query = urlencode({"profile": handle, "page": page.lower().replace(" ", "-")})
        st.code(f"https://letterboxdanalytics.streamlit.app/?{query}", language=None, wrap_lines=True)
with navigation:
    for group, links in PAGES.items():
        st.html(f'<div class="nav-group">{group}</div>')
        for label, icon in links.items():
            st.button(label, icon=f":material/{icon}:", key=f"nav_{icon}", width="stretch",
                      type="primary" if page == label else "tertiary", on_click=navigate, args=(label,))

st.html("""
<script>
if (!window.letterboxdNavigation) {
    window.letterboxdNavigation = true;
    document.addEventListener("click", event => {
        if (!event.target.closest(".st-key-navigation button, .st-key-edit_film button")) return;
        document.querySelector('[data-testid="stMain"]')?.scrollTo(0, 0);
        if (matchMedia("(max-width: 760px)").matches) {
            document.querySelector('[data-testid="stSidebarCollapseButton"] button')?.click();
        }
    });
}
</script>
""", unsafe_allow_javascript=True)
if page == "Watchlist":
    st.title(f"Watchlist ({len(profile['watchlist']):,})", anchor=False,
             help="Ranked by predicted rating. Ranges indicate fewer than five related ratings. Unscored films appear last.")
else:
    st.title("Your cinema personality" if page == "Personality" else page, anchor=False)
long_page = page in {"Dashboard", "Evolution", "People", "Cinema blind spots"}
if long_page:
    st.html('<nav class="page-links" aria-label="Jump to section"></nav>')
if page == "Dashboard" and source == "saved":
    render_profile_summary(username, profile, updated, dashboard=True)

saved = (username, updated) if source == "saved" else None

if page in PAGES["Overview"]:
    render_overview(page, df, profile, matches, context, api_key, source, handle, store, saved, accent)
elif page in PAGES["Your taste"]:
    render_taste_page(page, df, profile, matches, context, api_key, feedback_key, handle)
elif page in PAGES["Discover"] or page in PAGES["Your library"]:
    render_discover(page, df, profile, context, api_key, feedback_key)
else:
    render_pairing(api_key, username if saved and not profile.get("_private") else None)

if coverage:
    state = st.session_state.get("diary_metadata", {})
    if state.get("fingerprint") == context and state["ready"] and not state["films"].empty:
        films = state["films"]
        matched = films.TMDB_ID.notna()
        missing = films[["Runtime", "Genres", "Poster_URL"]].isna().any(axis=1)
        coverage[0].caption(f"{matched.sum():,} of {len(films):,} films matched · "
                            f"{(matched & missing).sum():,} missing runtime, genre or poster.")

if long_page:
    st.html("""
    <button class="back-top" hidden>Back to top</button>
    <script>
    (() => {
        const main = document.querySelector('[data-testid="stMain"]');
        const nav = main.querySelector('.page-links');
        const back = main.querySelector('.back-top');
        if (nav && back) {
            nav.replaceChildren();
            const headings = main.querySelectorAll('[data-testid="stHeadingWithActionElements"] h3:not(.st-key-person_detail h3)');
            back.hidden = headings.length < 3;
            back.onclick = () => main.scrollTo(0, 0);
            if (!back.hidden) for (const heading of headings) {
                const button = document.createElement('button');
                button.textContent = heading.innerText.trim();
                button.onclick = () => heading.scrollIntoView({block: 'start'});
                nav.append(button);
            }
        }
    })();
    </script>
    """, unsafe_allow_javascript=True)
flush_movies()
st.divider()
st.caption(TMDB_NOTICE)

if setting("PERFORMANCE_LOG") == "1":
    end = perf_counter()
    print(f"{page} | profile {(profile_ready-started)*1000:.0f} ms | "
          f"page {(end-profile_ready)*1000:.0f} ms", flush=True)
