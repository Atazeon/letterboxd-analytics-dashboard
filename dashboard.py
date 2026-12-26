import hashlib
import os
from pathlib import Path

import pandas as pd
import psycopg
import streamlit as st
from dotenv import load_dotenv

from diary_data import diary_films, METADATA_COLUMNS, add_known_metadata, film_library, normalize_diary, read_export
from diary_insights import render_calendar, render_posters, render_profile_insights
from export_profile import read_profile
from franchise_tracker import render_continue_watching, render_franchises
from recommendation_feedback import read_feedback
from film_wrapped import render_film_wrapped
from world_cinema import render_world_cinema
from viewing_milestones import render_viewing_milestones
from movie_metadata import MetadataError, apply_matches, fetch_movie_metadata, film_key, flush_movies, parallel_lookup, tmdb_get
from match_review import review_matches
from movie_search import render_movie_search
from pairing_ui import render_pairing
from recommendation_ui import render_recommendations, render_watchlist_ranking
from saved_profiles import export_account
from streaming_preferences import sync_streaming_preferences
from saved_profile_ui import manage_profile, offer_save_profile, profile_store, render_profile_summary

load_dotenv(Path(__file__).with_name(".env"))

st.set_page_config(page_title="Letterboxd Analytics", layout="wide")
st.html(Path(__file__).with_name("dashboard.css"))
st.title("Letterboxd Analytics")
if notice := st.session_state.pop("profile_notice", None):
    st.success(notice)
if st.session_state.get("matcher_version") != 4:
    for key in ("favorite_details", "diary_metadata", "prediction_history", "watchlist_ranking", "movie_pair", "recommendations", "random_pick"):
        st.session_state.pop(key, None)
    st.session_state["matcher_version"] = 4

opened = "diary_source" in st.session_state
if not opened:
    st.caption("Explore your film diary and find your next watch.")
sync_streaming_preferences()

example_path = Path(__file__).with_name("final_enriched_diary.csv")


def get_api_key():
    key = os.getenv("TMDB_API_KEY", "")
    if not key:
        try:
            key = st.secrets.get("TMDB_API_KEY", "")
        except (FileNotFoundError, st.errors.StreamlitSecretNotFoundError):
            pass
    return str(key).strip()


def enrich_upload(frame, fingerprint, matches):
    state = st.session_state.get("diary_metadata")
    if state is None or state["fingerprint"] != fingerprint:
        state = {"fingerprint": fingerprint, "movies": {}, "error": "", "started": False}
        st.session_state["diary_metadata"] = state
    api_key = get_api_key()
    metadata = state["movies"]
    pending = list(dict.fromkeys(
        (row["Name"], int(row["Year"])) for _, row in frame.iterrows()
        if pd.notna(row["Year"])
        and (pd.isna(row["Directors"]) or pd.isna(row["Countries"]) or pd.isna(row["Poster_URL"]) or pd.isna(row["Runtime"]) or pd.isna(row["Genres"]) or pd.isna(row["TMDB_Rating"]))
        and (row["Name"], int(row["Year"])) not in metadata
    ))
    if api_key and pending and not state["started"]:
        state["started"] = True
        state["error"] = ""
        progress = st.progress(0, text="Finding movie details…")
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
                    progress.progress(index / len(pending), text=f"Finding movie details: {index} of {len(pending)}")
        finally:
            progress.empty()
    if state["error"]:
        st.warning(state["error"])
        st.button("Retry movie details", on_click=state.update, kwargs={"started": False})
    elif pending and not api_key:
        st.warning("Movie details aren't configured on this app yet. Diary entries, ratings, and viewing trends are still available.")
    result = frame.copy()
    result["Review"] = ""
    for index, row in result.iterrows():
        if pd.isna(row["Year"]):
            continue
        details = metadata.get((row["Name"], int(row["Year"])), {})
        for column, value in details.items():
            if column == "Review" or (pd.isna(row[column]) and value is not None):
                result.at[index, column] = value
    return result


picker = st.expander("Switch profile") if opened else st.container()
with picker, st.form("diary_input", clear_on_submit=True, border=not opened):
    if not opened:
        st.subheader("Open your diary", anchor=False)
    upload_column, username_column = st.columns(2)
    with upload_column:
        upload = st.file_uploader("Letterboxd export ZIP", type=["zip"], help="Download your ZIP from Letterboxd under Settings → Data → Export your data. Limit 20 MB.")
        st.caption("[Export your data on Letterboxd](https://letterboxd.com/settings/data/)")
    with username_column:
        username = st.text_input("Saved Letterboxd username")
    open_column, example_column = st.columns(2)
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
    if selection != st.session_state.get("diary_source"):
        st.session_state.pop("movie_pair", None)
        st.session_state.pop("dashboard_tabs", None)
        st.session_state.pop("parsed_export", None)
        st.session_state.pop("match_edits", None)
        st.session_state.pop("challenge", None)
    st.session_state["diary_source"] = selection
    st.session_state.pop("recommendations", None)
    if not opened:
        st.rerun()

st.session_state.pop("export_location", None)
selection = st.session_state.get("diary_source")
if selection is None:
    with st.expander("Movie Night · Pair two profiles"):
        render_pairing(get_api_key())
        flush_movies()
        st.caption("This product uses the TMDB API but is not endorsed or certified by TMDB.")
    st.stop()

source = selection[0]
api_key = get_api_key()
lookup = (lambda path, **params: tmdb_get(path, api_key, **params)) if api_key else None
example = normalize_diary(pd.read_csv(example_path, dtype={"Countries": "string"}, keep_default_na=False, na_values=[""]))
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
        content = archive.read_bytes()
        df = example
        profile = read_profile(content, archive.name, df)
        context = "example-" + hashlib.sha256(content).hexdigest()
        feedback_key = "example"
        st.caption("Example diary from Atazeon")
    elif source == "saved":
        if store is None:
            st.error("Saved profiles are unavailable right now.")
            st.stop()
        username = selection[1]
        feedback_key = "profile-" + username.lower()
        saved = store.load(username, get=lookup)
        if saved is None:
            st.info("No saved profile for that username.")
            st.stop()
        profile, updated = saved
        context = f"saved-{username.lower()}-{updated.isoformat()}"
        diary = profile.get("diary")
        if diary is not None:
            df = normalize_diary(pd.DataFrame(diary, columns=["Name", "Year", "Rating", "Watched Date"]), allow_empty=True)
        elif username.lower() == "atazeon":
            df = example
            st.caption("Showing Atazeon’s example diary alongside the saved profile.")
        else:
            st.info("This older profile has recommendations. Upload a fresh ZIP and save it to add diary charts.")
        render_profile_summary(username, profile, updated)
        manage_profile(store, username, updated)
    else:
        content, filename = selection[1:]
        if not filename.lower().endswith(".zip"):
            raise ValueError("Upload the ZIP downloaded from Letterboxd.")
        context = hashlib.sha256(content).hexdigest()
        if "parsed_export" not in st.session_state:
            with st.spinner("Reading your export…", show_time=True):
                df = read_export(content, filename, allow_empty=True)
                st.session_state["parsed_export"] = df, read_profile(content, filename, df)
        df, profile = st.session_state["parsed_export"]
        try:
            export_name, location = export_account(content)
            st.session_state["export_location"] = location
            feedback_key = "profile-" + export_name
        except ValueError:
            feedback_key = "upload-" + context
        offer_save_profile(store, content, profile, df, context, filename, get=lookup)
except ValueError as error:
    st.error(str(error))
    st.stop()
except psycopg.Error:
    st.error("Could not load the saved profile. Try again shortly.")
    st.stop()

if df is None:
    df = normalize_diary(pd.DataFrame(columns=["Name", "Year", "Rating", "Watched Date"]), allow_empty=True)
elif df.empty:
    st.info("This export has no diary entries yet.")

for key in list(st.session_state):
    if key.startswith(("filter_", "pair_use_loaded_", "watchlist_filter_", "recommendation_mood_", "pair_mood_", "result_", "search_title_", "overview_")):
        st.session_state[key] = st.session_state[key]

matches = profile.get("matches", {}).copy()
if source == "upload":
    matches.update(st.session_state.get("match_edits", {}))
    profile["matches"] = {key: value for key, value in matches.items() if value}
    matches = profile["matches"]
    apply_matches(profile, matches)
if matches:
    context += hashlib.sha256(str(sorted(matches.items())).encode()).hexdigest()[:12]
overview, taste, discover, night = st.tabs(
    ["Overview", "Your taste", "Discover", "Movie Night"], key="dashboard_tabs", on_change="rerun"
)
if overview.open or taste.open:
    supplement = pd.read_csv(example_path.with_name("example-watched.csv"), dtype={"Countries": "string"}, keep_default_na=False, na_values=[""])
    known = pd.concat([example[["Name", "Year", *METADATA_COLUMNS]], supplement], ignore_index=True)
    films = add_known_metadata(film_library(df, profile), known)
    if source != "example":
        if matches and not films.empty:
            corrected = [film_key(row.Name, row.Year) in matches for row in films.itertuples()]
            films.loc[corrected, METADATA_COLUMNS] = pd.NA
            if not df.empty:
                mask = [film_key(row.Name, row.Year) in matches for row in df.itertuples()]
                df = df.copy()
                df.loc[mask, METADATA_COLUMNS] = pd.NA
        films = enrich_upload(films, context, matches)
    df = add_known_metadata(df, films)

if overview.open:
    with overview:
        wrapped_diary = df
        library = films
        years = sorted(df["Watched Date"].dropna().dt.year.unique(), reverse=True)
        if years:
            year = st.selectbox("Overview period", ["All time", *map(str, years)], key=f"overview_year_{context}", width=190)
            if year != "All time":
                df = df[df["Watched Date"].dt.year.eq(int(year))]
                films = diary_films(df)
                st.caption("Only diary entries from this year are included. Each film uses its last logged rating of the year.")
        ratings = films["Rating"].dropna()
        minutes = (films["Runtime"] * films["Views"]).sum(min_count=1)
        with st.container(key="overview_metrics"):
            col1, col2, col3, col4, col5 = st.columns(5, gap="small")
            col1.metric("Total viewings", int(films["Views"].sum()), border=True,
                        help="Includes rewatches. All time counts watched or rated films without diary entries once.")
            col2.metric("Average rating", f"{ratings.mean():.2f} / 5" if not ratings.empty else "Not rated", border=True)
            col3.metric("Films rated 5 stars", int(ratings.eq(5).sum()), border=True)
            col4.metric("Hours watched", f"{minutes / 60:.1f}" if pd.notna(minutes) else "Unavailable", border=True,
                        help="One viewing per watched film plus additional diary viewings, where runtime is available.")

            col5.metric("Unique films", len(films), border=True)

        with st.container(key="diary_charts"):
            st.subheader("Watching habits", anchor=False)
            charts = st.columns(1 if df.empty else 2)
            if not df.empty:
                with charts[0].container(border=True):
                    st.markdown("**Entries by month**")
                    dates = df["Watched Date"].dropna()
                    if dates.empty:
                        st.info("No valid watched dates in this diary.")
                    else:
                        months = dates.dt.to_period("M").value_counts().sort_index()
                        months = months.reindex(pd.period_range(months.index.min(), months.index.max(), freq="M"), fill_value=0)
                        months.index = months.index.astype(str)
                        st.bar_chart(months.rename("Entries"), height=240)
                    missing_dates = int(df["Watched Date"].isna().sum())
                    if missing_dates:
                        st.caption(f"{missing_dates} entries without valid watched dates are excluded from the monthly chart.")
            with charts[-1].container(border=True):
                st.markdown("**Rating distribution**")
                if ratings.empty:
                    st.info("No rated films yet.")
                else:
                    st.bar_chart(ratings.value_counts().sort_index().rename("Films"), height=240)

            if films["Genres"].notna().any():
                with st.container(border=True):
                    st.markdown("**Top 10 genres**")
                    genres = films.assign(Genre=films["Genres"].str.split(", ")).explode("Genre")
                    counts = genres.groupby("Genre")["Views"].sum().nlargest(10)
                    st.bar_chart(counts.rename("Viewings"), horizontal=True, sort=False, height=290)
            if not df.empty:
                st.subheader("Viewing calendar", anchor=False)
                render_calendar(df)

        render_posters(films, df)
        render_viewing_milestones(df, films, minutes)
        handle = "Atazeon" if source == "example" else None
        if feedback_key.startswith("profile-"):
            handle = feedback_key.removeprefix("profile-")
        render_film_wrapped(wrapped_diary, context, handle)
        if not df.empty:
            st.subheader("All diary entries", anchor=False)
            st.caption("1 diary entry" if len(df) == 1 else f"{len(df):,} diary entries")
            entries = df[["Name", "Year", "Rating", "Watched Date"]]
            if st.toggle("Interactive view", key="overview_interactive", help="Search, sort, download or open the diary in full screen."):
                st.dataframe(entries, hide_index=True, width="stretch")
            else:
                display = entries.copy()
                display["Year"] = entries["Year"].astype("string")
                display["Rating"] = entries["Rating"].map(lambda value: f"{value:g} ★", na_action="ignore")
                display["Watched Date"] = entries["Watched Date"].dt.strftime("%Y-%m-%d")
                table = display.fillna("—").to_html(index=False, border=0, classes="film-table")
                st.html(f'<div class="diary-table">{table}</div>')

        if source != "example" and api_key:
            review_matches(library, profile, api_key, context, store,
                           (username, updated) if source == "saved" else None)

if taste.open:
    with taste:
        render_profile_insights(profile, df, films, context, api_key)
        render_world_cinema(films, profile, context, api_key, feedback_key)
        render_franchises(profile, context, api_key, feedback_key)

if discover.open:
    with discover:
        render_movie_search(profile, context, api_key)
        dismissed = read_feedback(feedback_key)
        render_recommendations(profile, context, api_key, feedback_key, dismissed)
        render_watchlist_ranking(profile, context, api_key)
        render_continue_watching(profile, context, api_key, feedback_key, dismissed)

if night.open:
    with night:
        render_pairing(api_key, username if source == "saved" else None)

flush_movies()
st.divider()
st.caption("This product uses the TMDB API but is not endorsed or certified by TMDB.")
st.link_button("Movie information from TMDB", "https://www.themoviedb.org/")
