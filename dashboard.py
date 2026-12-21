import hashlib
import os
from html import escape
from pathlib import Path

import pandas as pd
import psycopg
import streamlit as st
from dotenv import load_dotenv

from movie_search import render_movie_search
from movie_metadata import MetadataError, fetch_movie_metadata, parallel_lookup

from export_profile import read_profile
from pairing_ui import render_pairing
from recommendation_ui import render_recommendations
from saved_profiles import export_account
from streaming_preferences import sync_streaming_preferences
from saved_profile_ui import manage_profile, offer_save_profile, profile_store, render_profile_summary

from diary_insights import render_calendar, render_gaps, render_profile_insights
from diary_data import METADATA_COLUMNS, add_known_metadata, film_library, normalize_diary, read_export

load_dotenv(Path(__file__).with_name(".env"))

st.set_page_config(page_title="Letterboxd Analytics", layout="wide")
st.html(Path(__file__).with_name("dashboard.css").read_text())
st.title("Letterboxd Analytics")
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


def enrich_upload(frame, fingerprint):
    state = st.session_state.get("diary_metadata")
    if state is None or state["fingerprint"] != fingerprint:
        state = {"fingerprint": fingerprint, "movies": {}, "error": "", "started": False}
        st.session_state["diary_metadata"] = state
    api_key = get_api_key()
    metadata = state["movies"]
    pending = list(dict.fromkeys(
        (row["Name"], int(row["Year"])) for _, row in frame.iterrows()
        if pd.notna(row["Year"])
        and (pd.isna(row["Poster_URL"]) or pd.isna(row["Runtime"]) or pd.isna(row["Genres"]) or pd.isna(row["TMDB_Rating"]))
        and (row["Name"], int(row["Year"])) not in metadata
    ))
    if api_key and pending and not state["started"]:
        state["started"] = True
        state["error"] = ""
        progress = st.progress(0, text="Finding movie details…")
        try:
            results = parallel_lookup(lambda key: fetch_movie_metadata(*key, api_key), pending)
            for index, (key, details) in enumerate(zip(pending, results), 1):
                metadata[key] = details
                if index % 10 == 0:
                    progress.progress(index / len(pending), text=f"Finding movie details: {index} of {len(pending)}")
        except MetadataError as error:
            state["error"] = str(error)
        finally:
            progress.empty()
    if state["error"]:
        st.warning(state["error"])
        st.button("Retry movie details", on_click=state.update, kwargs={"started": False})
    elif pending and not api_key:
        st.warning("Movie details aren't configured on this app yet. Diary entries, ratings, and viewing trends are still available.")
    result = frame.copy()
    for index, row in result.iterrows():
        if pd.isna(row["Year"]):
            continue
        details = metadata.get((row["Name"], int(row["Year"])), {})
        for column, value in details.items():
            if pd.isna(row[column]) and value is not None:
                result.at[index, column] = value
    return result


with st.form("diary_input"):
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
    st.session_state["diary_source"] = selection
    st.session_state.pop("recommendations", None)

st.session_state.pop("export_location", None)
selection = st.session_state.get("diary_source")
if selection is None:
    render_pairing(get_api_key())
    st.stop()

source = selection[0]
example = normalize_diary(pd.read_csv(example_path))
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
        saved = store.load(username)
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
        manage_profile(store, username, context, updated)
    else:
        content, filename = selection[1:]
        if not filename.lower().endswith(".zip"):
            raise ValueError("Upload the ZIP downloaded from Letterboxd.")
        df = read_export(content, filename, allow_empty=True)
        profile = read_profile(content, filename, df)
        context = hashlib.sha256(content).hexdigest()
        try:
            export_name, location = export_account(content)
            st.session_state["export_location"] = location
            feedback_key = "profile-" + export_name
        except ValueError:
            feedback_key = "upload-" + context
        offer_save_profile(store, content, profile, df, context, filename)
except ValueError as error:
    st.error(str(error))
    st.stop()
except psycopg.Error:
    st.error("Could not load the saved profile. Try again shortly.")
    st.stop()

render_pairing(get_api_key(), username if source == "saved" else None)

if df is None:
    df = normalize_diary(pd.DataFrame(columns=["Name", "Year", "Rating", "Watched Date"]), allow_empty=True)
elif df.empty:
    st.info("This export has no diary entries yet.")

supplement = pd.read_csv(example_path.with_name("example-watched.csv"))
known = pd.concat([example[["Name", "Year", *METADATA_COLUMNS]], supplement], ignore_index=True)
films = add_known_metadata(film_library(df, profile), known)
if source != "example":
    films = enrich_upload(films, context)
df = add_known_metadata(df, films)

st.divider()
st.subheader("Viewing overview", anchor=False)
ratings = films["Rating"].dropna()
favorites = films[films["Rating"].eq(5)]
minutes = (films["Runtime"] * films["Views"]).sum(min_count=1)
col1, col2, col3, col4 = st.columns(4, gap="small")
col1.metric("Diary entries", len(df), border=True)
col2.metric("Average rating", f"{ratings.mean():.2f} / 5" if not ratings.empty else "Not rated", border=True)
col3.metric("Films rated 5 stars", len(favorites), border=True)
col4.metric("Hours watched", f"{minutes / 60:.1f}" if pd.notna(minutes) else "Unavailable", border=True,
            help="One viewing per watched film plus additional diary viewings, where runtime is available.")

render_movie_search(profile, context, get_api_key())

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

    render_profile_insights(profile, df, context, get_api_key())
    if not df.empty:
        with st.expander("Viewing calendar", on_change="rerun") as calendar:
            if calendar.open:
                render_calendar(df)
    with st.expander("Biggest rating differences with TMDB"):
        render_gaps(films)
    if films["Genres"].notna().any():
        with st.expander("Top 10 genres"):
            genres = films.assign(Genre=films["Genres"].str.split(", ")).explode("Genre")
            counts = genres.groupby("Genre")["Views"].sum().nlargest(10)
            st.bar_chart(counts.rename("Viewings"))

st.divider()
st.subheader("Five-star favorites", anchor=False)
if favorites.empty:
    st.info("No five-star films yet.")
else:
    for start in range(0, len(favorites), 5):
        for column, (_, row) in zip(st.columns(5), favorites.iloc[start:start + 5].iterrows()):
            title = row["Name"]
            if pd.notna(row["Year"]):
                title += f" ({int(row['Year'])})"
            with column:
                if pd.notna(row["Poster_URL"]):
                    st.image(row["Poster_URL"], caption=title)
                else:
                    st.write(title)

if not df.empty:
    st.subheader("Most watched", anchor=False)
    rewatches = []
    for (name, year), entries in df.groupby(["Name", "Year"], dropna=False, sort=False):
        if len(entries) < 2:
            continue
        dated_ratings = entries.dropna(subset=["Watched Date", "Rating"]).iloc[::-1]
        history = []
        if dated_ratings["Rating"].nunique() > 1:
            history = [
                (f"{rating:g}★", f"{watched_date:%b %d, %Y}")
                for rating, watched_date in dated_ratings[["Rating", "Watched Date"]].itertuples(index=False, name=None)
            ]
        title = f"{name} ({year})" if pd.notna(year) else name
        poster = next(iter(entries["Poster_URL"].dropna()), None)
        rewatches.append((title, len(entries), poster, history))

    if rewatches:
        most_watches = max(row[1] for row in rewatches)
        rewatches = sorted(
            (row for row in rewatches if row[1] == most_watches),
            key=lambda row: row[0].casefold(),
        )
        for start in range(0, len(rewatches), 5):
            for column, (title, count, poster, history) in zip(st.columns(5), rewatches[start:start + 5]):
                with column:
                    if poster:
                        st.image(poster, width="stretch")
                    else:
                        st.html('<div class="rewatch-poster-placeholder">No poster available</div>')
                    safe_title = escape(title)
                    rating_line = ""
                    if history:
                        ratings = " → ".join(rating for rating, _ in history)
                        details = escape("Rating history: " + " → ".join(f"{rating} ({day})" for rating, day in history))
                        rating_line = f'<div class="rewatch-ratings" title="{details}" aria-label="{details}">{ratings}</div>'
                    st.html(f"""
                        <div class="rewatch-details">
                            <div class="rewatch-title" title="{safe_title}">{safe_title}</div>
                            <div class="rewatch-count">Watched {count} times</div>
                            {rating_line}
                        </div>
                    """)
    else:
        st.caption("Films you’ve logged at least twice will appear here.")

    with st.expander("All diary entries"):
        entries = df[["Name", "Year", "Rating", "Watched Date"]]
        if st.toggle("Interactive view", help="Search, sort, download or open the diary in full screen."):
            st.dataframe(entries, hide_index=True, width="stretch")
        else:
            display = entries.copy()
            display["Year"] = entries["Year"].astype("string")
            display["Rating"] = entries["Rating"].map(lambda value: f"{value:g} ★", na_action="ignore")
            display["Watched Date"] = entries["Watched Date"].dt.strftime("%Y-%m-%d")
            table = display.fillna("—").to_html(index=False, border=0, classes="film-table")
            st.html(f'<div class="diary-table">{table}</div>')

st.divider()
render_recommendations(profile, context, get_api_key(), feedback_key)

st.caption("This product uses the TMDB API but is not endorsed or certified by TMDB.")
st.link_button("Movie information from TMDB", "https://www.themoviedb.org/")
