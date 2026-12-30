import hashlib
from time import perf_counter, monotonic
from pathlib import Path
from zipfile import ZipFile

import pandas as pd
import psycopg
import streamlit as st
from dotenv import load_dotenv

from app_settings import setting
from diary_data import diary_films, METADATA_COLUMNS, add_known_metadata, film_library, normalize_diary, read_export
from diary_insights import cached_breakdown, viewing_chart, render_movie_records, render_calendar, render_top_weekday, render_posters, render_cinema_personality, render_taste, render_evolution
from export_profile import read_profile
from franchise_tracker import render_franchises
from recommendation_feedback import read_feedback
from film_wrapped import render_film_wrapped
from world_cinema import render_world_cinema, render_people
from viewing_milestones import render_challenges, render_viewing_milestones
from movie_metadata import MATCHER_VERSION, MetadataError, apply_matches, fetch_movie_metadata, film_key, flush_movies, parallel_lookup, tmdb_get
from match_review import review_matches
from movie_search import comparison_controls, render_movie_search
from presentation import loading_films, PALETTES, remember_theme, sync_theme
from pairing_ui import render_pairing
from recommendation_ui import render_recommendations, render_watchlist
from saved_profiles import export_identity
from streaming_preferences import sync_streaming_preferences
from saved_profile_ui import show_changes, clear_last_profile, forget_device, profile_memory, sync_profile_memory, manage_profile, offer_save_profile, profile_store, render_profile_summary

started = perf_counter()
load_dotenv(Path(__file__).with_name(".env"))

TMDB_NOTICE = "This product uses the TMDB API but is not endorsed or certified by TMDB."

st.set_page_config(page_title="Letterboxd Analytics", layout="wide")
st.html(Path(__file__).with_name("dashboard.css"))


PAGES = {
    "Overview": {"Dashboard": "dashboard", "Achievements": "emoji_events", "Diary": "calendar_month"},
    "Your taste": {"Personality": "fingerprint", "Preferences": "tune", "World Cinema": "public",
                   "People": "groups", "Evolution": "timeline"},
    "Discover": {"Recommendations": "auto_awesome", "Film search": "search",
                 "Watchlist": "bookmark", "Franchises": "collections"},
    "Movie Night": {"Find a film": "theaters", "Compatibility": "group"},
}


def navigate(page):
    if page == "Film search" and st.session_state.get("page") != page:
        st.session_state["search_origin"] = st.session_state.get("page", "Dashboard")
    st.session_state["page"] = page


def similar_picks(seed):
    st.session_state["similar_seed"] = seed
    navigate("Recommendations")


PROFILE_WIDGETS = ("filter_", "pair_use_loaded_", "watchlist_filter_", "recommendation_mood_", "pair_mood_",
                   "result_", "search_title_", "overview_", "series_", "world_", "wrapped_period_",
                   "wrapped_dates_", "taste_", "pair_input_")
VIEW_KEYS = ("search_kind",)
PROFILE_RESULTS = ("shared_tastes", "world_cache", "recommendation_cache", "parsed_export", "favorite_details", "diary_metadata", "prediction_history", "watchlist_ranking",
                   "movie_pair", "recommendations", "random_pick", "search_queries", "franchise_progress", "world_picks",
                   "compare_films", "similar_seed", "similar_results", "search_origin", "match_results")


def reset_views():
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
        st.divider()
    settings = st.sidebar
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

sync_streaming_preferences()

example_path = Path(__file__).with_name("final_enriched_diary.csv")


@st.cache_data(show_spinner=False, max_entries=2)
def example_table(path, modified):
    return pd.read_csv(path, dtype={"Countries": "string"}, keep_default_na=False, na_values=[""])


@st.cache_data(max_entries=1, show_spinner=False)
def example_diary(path, modified):
    return normalize_diary(example_table(path, modified))


@st.cache_data(show_spinner=False)
def example_links(archive, modified):
    with ZipFile(archive) as export:
        links = pd.read_csv(export.open("watched.csv"), usecols=["Name", "Year", "Letterboxd URI"])
    return links.rename(columns={"Letterboxd URI": "Film_URL"}).drop_duplicates(["Name", "Year"])


@st.cache_data(max_entries=1, show_spinner=False)
def example_profile(archive, modified, _df):
    content = archive.read_bytes()
    return read_profile(content, archive.name, _df), "example-" + hashlib.sha256(content).hexdigest()


@st.cache_data(scope="session", max_entries=1, show_spinner=False)
def saved_diary(context, _entries):
    columns = ["Name", "Year", "Rating", "Watched Date"]
    return normalize_diary(pd.DataFrame(_entries, columns=columns), allow_empty=True)


FIELDS = {
    "Achievements": ["Runtime", "Directors", "Countries", "Genres"],
    "Preferences": ["Genres", "Runtime", "Language", "Poster_URL"],
    "Personality": ["Genres", "Runtime", "Poster_URL", "TMDB_Rating", "Countries", "Directors", "Keywords"],
    "World Cinema": ["Countries", "Poster_URL"],
    "Evolution": ["Poster_URL", "TMDB_Rating", "Genres", "Directors"],
}


def enrich_upload(frame, state, matches, api_key, required):
    metadata = state["movies"]
    needed = frame[required].isna().any(axis=1) & frame.Year.notna()
    pending = [(name, int(year)) for name, year in frame.loc[needed, ["Name", "Year"]].itertuples(index=False)
               if (name, int(year)) not in metadata]
    if api_key and pending and not state["error"]:
        progress = st.progress(0, text=f"Loading film details · 0 of {len(pending):,}")
        def lookup(key):
            movie_id = matches.get(film_key(*key))
            try:
                if movie_id:
                    return fetch_movie_metadata(*key, api_key, movie_id)
                return fetch_movie_metadata(*key, api_key)
            except MetadataError as error:
                return error

        try:
            results = parallel_lookup(lookup, pending)
            for index, (key, details) in enumerate(zip(pending, results), 1):
                if isinstance(details, MetadataError):
                    state["error"] = str(details)
                else:
                    metadata[key] = details or {"Review": "No match"}
                if index % 10 == 0 or index == len(pending):
                    progress.progress(index / len(pending), text=f"Loading film details · {index:,} of {len(pending):,}")
        finally:
            progress.empty()
    if state["error"]:
        st.warning(state["error"])
        st.button("Retry film details", on_click=state.update, kwargs={"error": ""})
    elif pending and not api_key:
        st.warning("Film details aren't configured on this app yet. Diary entries, ratings, and viewing trends are still available.")
    if not pending or not metadata:
        return frame
    details = pd.DataFrame.from_records([{"Name": name, "Year": year, **data}
                                         for (name, year), data in metadata.items()])
    result = add_known_metadata(frame, details)
    result["Review"] = [metadata.get((name, year), {}).get("Review", "")
                        for name, year in frame[["Name", "Year"]].itertuples(index=False)]
    return result


@st.cache_data(scope="session", max_entries=3, show_spinner=False)
def render_charts(dates, ratings, films, accent):
    charts = st.columns(1 if dates.empty else 2)
    if not dates.empty:
        with charts[0].container(border=True):
            st.markdown("**Entries by month**")
            months = dates.dt.to_period("M").value_counts().sort_index()
            months = months.reindex(pd.period_range(months.index.min(), months.index.max(), freq="M"), fill_value=0)
            months.index = months.index.strftime("%b %y" if months.index[0].year != months.index[-1].year else "%b")
            viewing_chart(months, "Month", accent=accent)
    with charts[-1].container(border=True):
        st.markdown("**Films by star rating**")
        if ratings.empty:
            st.info("Rate a film on Letterboxd to start your rating chart.")
        else:
            counts = ratings.value_counts().reindex([i / 2 for i in range(1, 11)], fill_value=0)
            counts.index = [f"{value:g}" for value in counts.index]
            viewing_chart(counts, "Rating", accent=accent)
    if films["Genres"].notna().any():
        with st.container(border=True):
            st.markdown("**Most watched genres**")
            genres = films.assign(Genre=films["Genres"].str.split(", ")).explode("Genre")
            counts = genres.groupby("Genre")["Views"].sum().nlargest(10)
            viewing_chart(counts, "Genre", accent=accent, horizontal=True)


def base_library(df, profile, matches):
    example = example_diary(example_path, example_path.stat().st_mtime_ns)
    extra = example_path.with_name("example-watched.csv")
    supplement = example_table(extra, extra.stat().st_mtime_ns)
    known = pd.concat([example.reindex(columns=["Name", "Year", *METADATA_COLUMNS]), supplement], ignore_index=True)
    known = known.drop(columns="Film_URL").merge(example_links(archive, archive.stat().st_mtime_ns), on=["Name", "Year"], how="left")
    films = add_known_metadata(film_library(df, profile), known)
    if source != "example" and matches and not films.empty:
        corrected = [film_key(row.Name, row.Year) in matches for row in films.itertuples()]
        films.loc[corrected, METADATA_COLUMNS] = pd.NA
        if not df.empty:
            mask = [film_key(row.Name, row.Year) in matches for row in df.itertuples()]
            df = df.copy()
            df.loc[mask, METADATA_COLUMNS] = pd.NA
    films["Review"] = ""
    return films, df


picker = st.sidebar.expander("Switch profile") if opened else st.container()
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
    st.query_params.pop("profile", None)
    if selection != st.session_state.get("diary_source"):
        reset_views()
        st.session_state.pop("match_edits", None)
        st.session_state.pop("challenge", None)
    st.session_state["diary_source"] = selection
    st.rerun()

st.session_state.pop("export_location", None)
selection = st.session_state.get("diary_source")
if st.session_state.get("last_profile") or (selection and selection[0] == "saved"):
    (st.sidebar if opened else st).button("Forget this device", type="tertiary", on_click=forget_device,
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

archive = example_path.with_name("example-export.zip")
df = None
store = None
try:
    if source in ("upload", "saved"):
        try:
            store = profile_store()
        except psycopg.Error:
            st.info("Saved profiles are temporarily unavailable.")
    if source == "example":
        df = example_diary(example_path, example_path.stat().st_mtime_ns)
        profile, context = example_profile(archive, archive.stat().st_mtime_ns, df)
        feedback_key = "example"
        account_slot.caption("Atazeon · Example")
    elif source == "saved":
        if store is None:
            raise ValueError("Saved profiles are unavailable right now.")
        username = selection[1]
        feedback_key = "profile-" + username.lower()
        saved = store.load(username, get=lookup)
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
            df = example_diary(example_path, example_path.stat().st_mtime_ns)
            st.caption("Showing Atazeon’s example diary alongside the saved profile.")
        else:
            st.info("This older profile has recommendations. Upload a fresh ZIP and save it to add diary charts.")
        if "profile" not in st.query_params and username.lower() != st.session_state.get("last_profile"):
            st.session_state["last_profile"] = username.lower()
            profile_memory(data={"action": "save", "username": username.lower()}, key="profile_load")
        account_slot.caption(f"@{username}")
        with st.sidebar:
            manage_profile(store, username, updated)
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
        feedback_key = "profile-" + identity.username if identity.username else "upload-" + context
        account_slot.text(f"@{identity.username}" if identity.username else "Uploaded diary")
        with st.sidebar:
            offer_save_profile(store, identity, profile, df, context, filename, get=lookup)
except (ValueError, psycopg.Error) as error:
    message = str(error) if isinstance(error, ValueError) else "Could not load the saved profile. Try again shortly."
    if source == "saved":
        st.query_params.pop("profile", None)
        st.session_state["profile_error"] = message
        if selection[1].lower() == st.session_state.get("last_profile"):
            clear_last_profile()
        st.session_state.pop("diary_source", None)
        st.rerun()
    st.error(message)
    st.stop()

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
page = st.session_state.setdefault("page", "Dashboard")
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
        if (!event.target.closest(".st-key-navigation button")) return;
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
if page == "Dashboard" and source == "saved":
    render_profile_summary(username, profile, updated)

METRICS = ["Total viewings", "Average rating", "5-star films", "Hours watched", "Unique films"]
SECTIONS = ["Watching habits", "On this day", "Five-star favorites", "Most watched", "Film Wrapped"]


def customize_dashboard():
    defaults = METRICS + SECTIONS
    layout = st.session_state.get("preferred_dashboard", defaults)
    with st.popover("Customize dashboard", icon=":material/tune:"):
        with st.form("dashboard_layout"):
            metrics = st.multiselect("Statistics", METRICS, [m for m in METRICS if m in layout])
            sections = st.multiselect("Sections", SECTIONS, [s for s in SECTIONS if s in layout])
            save = st.form_submit_button("Save layout", type="primary")
            reset = st.form_submit_button("Restore defaults")
        if reset or save:
            if reset or metrics or sections:
                st.session_state["preferred_dashboard"] = defaults if reset else metrics + sections
                st.rerun()
            st.warning("Choose at least one statistic or section.")
    return layout


overview = page in PAGES["Overview"]
taste = page in PAGES["Your taste"]
original_diary = df
year = "All time"
if overview:
    years = sorted(df["Watched Date"].dropna().dt.year.unique(), reverse=True)
    with st.container(horizontal=True, vertical_alignment="bottom"):
        if years:
            year = st.selectbox("Overview period", ["All time", *map(str, years)], key=f"overview_year_{context}", width=190)
        if page == "Dashboard":
            layout = customize_dashboard()
            if source == "saved" and st.button("Since last export"):
                show_changes(store, username, updated, profile)
    if year != "All time":
        df = df[df["Watched Date"].dt.year.eq(int(year))]

if (overview and page != "Diary") or taste:
    handle = "Atazeon" if source == "example" else None
    if feedback_key.startswith("profile-"):
        handle = feedback_key.removeprefix("profile-")
    state = st.session_state.get("diary_metadata")
    if not state or state["fingerprint"] != context or monotonic() >= state.get("expires", 0):
        films, entries = base_library(original_diary, profile, matches)
        state = {"fingerprint": context, "movies": {}, "error": "", "ready": set(),
                 "films": films, "diary": entries, "expires": monotonic() + 3600}
        st.session_state["diary_metadata"] = state
    films = state["films"]
    if page == "Dashboard":
        visible = films if year == "All time" else diary_films(df)
        ratings = visible["Rating"].dropna()
        values = {
            "Total viewings": int(visible["Views"].sum()),
            "Average rating": f"{ratings.mean():.2f} / 5" if not ratings.empty else "Not rated",
            "5-star films": int(ratings.eq(5).sum()),
            "Unique films": len(visible),
        }
        enabled = [label for label in METRICS if label in layout]
        hours = None
        if enabled:
            with st.container(key="overview_metrics"):
                for label, column in zip(enabled, st.columns(len(enabled), gap="small")):
                    if label == "Hours watched":
                        hours = column.empty()
                        if not state["ready"] and source != "example" and api_key:
                            hours.metric(label, "…", border=True)
                    else:
                        column.metric(label, values[label], border=True)

    if page == "People":
        role = st.selectbox("Credits", ["Directors", "Actors"], key="taste_role", width=160)
        required = [role]
    elif page == "Dashboard":
        required = []
        if "Watching habits" in layout:
            required.append("Genres")
        if "Hours watched" in layout:
            required.append("Runtime")
        if any(section in layout for section in ("On this day", "Five-star favorites", "Most watched", "Film Wrapped")):
            required.append("Poster_URL")
    else:
        required = FIELDS[page]
    if "entries" not in state or not state["ready"].issuperset(required):
        if required and (source != "example" or (taste and api_key)):
            films = enrich_upload(films, state, matches, api_key, required)
        state["films"] = films
        state["entries"] = add_known_metadata(state["diary"], films)
        if not state["error"] and (api_key or source == "example"):
            state["ready"].update(required)
    if page in ("Preferences", "Personality"):
        preferences = cached_breakdown(films[["Rating", "Genres", "Year", "Runtime", "Language"]])

page_ready = perf_counter()
if overview:
    if page != "Diary":
        full_diary = state["entries"]
        library = films
        df = full_diary if year == "All time" else full_diary[full_diary["Watched Date"].dt.year.eq(int(year))]
        if year != "All time":
            films = diary_films(df)
        minutes = (films["Runtime"] * films["Views"]).sum(min_count=1)
    if page == "Dashboard":
        if hours is not None:
            hours.metric("Hours watched", f"{minutes / 60:.1f}" if pd.notna(minutes) else "Unavailable", border=True)

        if "Watching habits" in layout and not films.empty:
            with st.container(key="diary_charts"):
                st.subheader("Watching habits", anchor=False)
                dates = df["Watched Date"].dropna()
                render_charts(dates, ratings, films[["Genres", "Views"]], accent)
                if not dates.empty:
                    render_top_weekday(df)
                    render_calendar(df)

        if not films.empty:
            render_posters(films, df, layout)
        if "Film Wrapped" in layout:
            render_film_wrapped(full_diary, context, handle, filtered=year != "All time")
        if source != "example" and api_key:
            review_matches(library, profile, api_key, context, store,
                           (username, updated) if source == "saved" else None)

    elif page == "Achievements":
        if films.empty:
            st.info("Watch a film to start tracking achievements.")
        else:
            st.subheader("Milestones", anchor=False)
            render_viewing_milestones(df, films, minutes, year)
            st.subheader("Records", anchor=False)
            render_movie_records(films, df)
            if years:
                render_challenges(full_diary, year)
    else:
        if not df.empty:
            st.subheader(f"All diary entries ({len(df):,})", anchor=False)
            display = df[["Name", "Year", "Rating", "Watched Date"]].copy()
            display["Year"] = display["Year"].astype("string")
            display["Rating"] = display["Rating"].map(lambda value: f"{value:g} ★", na_action="ignore")
            display["Watched Date"] = display["Watched Date"].dt.strftime("%Y-%m-%d")
            display["Film"] = display["Name"] + (" (" + display["Year"] + ")").fillna("")
            table = display[["Film", "Rating", "Watched Date"]].rename(columns={"Watched Date": "Watched"}).fillna("—").to_html(
                index=False, border=0, classes=["film-table", "diary-entries"])
            st.html(f'<div class="diary-table" tabindex="0" role="region" aria-label="All diary entries">{table}</div>')

        else:
            st.info("Log a viewing with a date on Letterboxd and upload a new export to see it here.")

elif page == "Personality":
    render_cinema_personality(films, profile, api_key, feedback_key, handle, preferences)
elif page == "Preferences":
    render_taste(films, preferences)
elif page == "World Cinema":
    render_world_cinema(films, profile, context, api_key, feedback_key)
elif page == "People":
    render_people(films, profile, api_key, role)
elif page == "Evolution":
    render_evolution(diary=state["entries"], films=films, profile=profile, context=context, api_key=api_key)
elif page == "Film search":
    st.button("Back", icon=":material/arrow_back:", on_click=navigate,
              args=(st.session_state.get("search_origin", "Dashboard"),))
    seed = render_movie_search(profile, context, api_key)
    comparison_controls(seed, profile, context, api_key, similar_picks)
elif page == "Franchises":
    render_franchises(profile, context, api_key, feedback_key, df)
elif page == "Watchlist":
    if not profile["watchlist"]:
        st.info("Add films to your Letterboxd watchlist and upload a new export to see them ranked here.")
    elif not api_key:
        st.info("Watchlist rankings are temporarily unavailable. Try again later.")
    else:
        render_watchlist(profile, context, api_key, read_feedback(feedback_key))
elif page == "Recommendations":
    similar = st.session_state.get("similar_seed")
    if similar:
        st.button("Back to regular picks", on_click=similar_picks, args=(None,))
    render_recommendations(profile, context, api_key, feedback_key, read_feedback(feedback_key), similar)
else:
    render_pairing(api_key, username if source == "saved" else None)

flush_movies()
st.divider()
st.caption(TMDB_NOTICE)

if setting("PERFORMANCE_LOG") == "1":
    end = perf_counter()
    print(f"{page} | profile {(profile_ready-started)*1000:.0f} ms | "
          f"library and navigation {(page_ready-profile_ready)*1000:.0f} ms | "
          f"render {(end-page_ready)*1000:.0f} ms", flush=True)
