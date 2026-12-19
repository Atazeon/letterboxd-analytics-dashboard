import hashlib
import os
from pathlib import Path

import pandas as pd
import streamlit as st
from dotenv import load_dotenv

from movie_metadata import MetadataError, fetch_movie_metadata

from export_profile import read_profile
from recommendation_ui import render_recommendations
from saved_profile_ui import render_saved_profiles

from diary_data import add_known_metadata, normalize_diary, read_export

load_dotenv(Path(__file__).with_name(".env"))

st.set_page_config(page_title="Letterboxd Analytics", layout="wide")
st.title("Letterboxd Analytics")
st.write("A closer look at what you've been watching.")

example_path = Path(__file__).with_name("final_enriched_diary.csv")


@st.cache_data(ttl=86400, max_entries=10000, show_spinner=False)
def movie_metadata(title, year, _api_key):
    return fetch_movie_metadata(title, year, _api_key)


def get_api_key():
    key = os.getenv("TMDB_API_KEY", "")
    if not key:
        try:
            key = st.secrets.get("TMDB_API_KEY", "")
        except (FileNotFoundError, st.errors.StreamlitSecretNotFoundError):
            pass
    return str(key).strip()


def enrich_upload(frame, fingerprint):
    if st.session_state.get("upload_fingerprint") != fingerprint:
        st.session_state["upload_fingerprint"] = fingerprint
        st.session_state["upload_metadata"] = {}
        st.session_state["metadata_error"] = ""
        st.session_state["metadata_started"] = False
    api_key = get_api_key()
    metadata = st.session_state["upload_metadata"]
    pending = list(dict.fromkeys(
        (row["Name"], int(row["Year"])) for _, row in frame.iterrows()
        if pd.notna(row["Year"])
        and (pd.isna(row["Poster_URL"]) or pd.isna(row["Runtime"]) or pd.isna(row["Genres"]))
        and (row["Name"], int(row["Year"])) not in metadata
    ))
    retry = False
    if st.session_state["metadata_error"]:
        st.warning(st.session_state["metadata_error"])
        retry = st.button("Retry movie details")
    elif pending and st.session_state["metadata_started"] and api_key:
        retry = st.button(f"Load details for {min(len(pending), 100)} more films")
    if api_key and pending and (not st.session_state["metadata_started"] or retry):
        st.session_state["metadata_started"] = True
        st.session_state["metadata_error"] = ""
        batch = pending[:100]
        progress = st.progress(0, text="Finding movie details…")
        for index, (title, year) in enumerate(batch):
            try:
                metadata[title, year] = movie_metadata(title, year, api_key)
            except MetadataError as error:
                st.session_state["metadata_error"] = str(error)
                st.warning(str(error))
                break
            progress.progress((index + 1) / len(batch), text=f"Finding movie details: {index + 1} of {len(batch)}")
        progress.empty()
        remaining = sum(key not in metadata for key in pending)
        if remaining and not st.session_state["metadata_error"]:
            st.info(f"{remaining} films still need a lookup. Select Load more movie details to continue.")
            if st.button("Load more movie details"):
                st.session_state["metadata_started"] = False
                st.rerun()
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


def show_example():
    st.session_state["source"] = "example"


def show_upload():
    st.session_state["source"] = "upload"


source = st.session_state.get("source", "upload")
upload_column, example_column = st.columns(2)
with upload_column:
    st.button("Use my export", on_click=show_upload, width="stretch", type="primary" if source == "upload" else "secondary")
with example_column:
    st.button("See an example", on_click=show_example, width="stretch", type="primary" if source == "example" else "secondary")

view = st.radio("Explore", ["Diary", "Recommendations", "Saved profiles"], horizontal=True)

if view == "Saved profiles":
    render_saved_profiles(get_api_key())
    st.stop()

if source == "example":
    st.caption("Example diary: Atazeon on Letterboxd. Upload your own export to explore your viewing history.")
    df = normalize_diary(pd.read_csv(example_path))
else:
    with st.expander("How to get your Letterboxd export"):
        st.write("Open Letterboxd → Settings → Import & Export → Export your data. Download the ZIP, then upload it here.")
        st.link_button("Open Letterboxd settings", "https://letterboxd.com/settings/data/")
    upload = st.file_uploader("Upload your Letterboxd export", type=["zip"], help="Upload the Letterboxd export ZIP, up to 20 MB.", key="diary_upload")
    st.caption("Your upload is processed in this browser session on the server. It isn't saved to the repository or shared with other visitors. Diary charts use diary.csv. Recommendations also read ratings.csv, watched.csv, and watchlist.csv when present. Other files, including reviews, are ignored. Movie titles and release years are sent to TMDB to find posters and details; ratings, watched dates, and reviews aren't sent.")
    if upload is None:
        st.info("Upload your export to get started, or select See an example to explore Atazeon's diary.")
        st.stop()
    if not upload.name.lower().endswith(".zip"):
        st.error("Upload the ZIP downloaded from Letterboxd.")
        st.stop()
    try:
        df = read_export(upload.getvalue(), upload.name, allow_empty=view == "Recommendations")
        df = add_known_metadata(df, normalize_diary(pd.read_csv(example_path)))
    except ValueError as error:
        st.error(str(error))
        st.stop()
    if view == "Diary":
        df = enrich_upload(df, hashlib.sha256(upload.getvalue()).hexdigest())
    st.caption("Showing your uploaded diary. Rewatches count as separate entries.")

if view == "Recommendations":
    try:
        if source == "example":
            archive = example_path.with_name("example-export.zip")
            content = archive.read_bytes()
            profile = read_profile(content, archive.name, df)
            context = "example-" + hashlib.sha256(content).hexdigest()
            full_export = True
        else:
            profile = read_profile(upload.getvalue(), upload.name, df)
            context = hashlib.sha256(upload.getvalue()).hexdigest()
            full_export = upload.name.lower().endswith(".zip")
        render_recommendations(profile, context, get_api_key(), full_export)
    except ValueError as error:
        st.error(str(error))
    st.caption("This product uses the TMDB API but is not endorsed or certified by TMDB.")
    st.stop()

st.divider()
st.subheader("Quick stats")
ratings = df["Rating"].dropna()
col1, col2, col3, col4 = st.columns(4)
col1.metric("Diary entries", len(df))
col2.metric("Average rating", f"{ratings.mean():.2f} / 5" if not ratings.empty else "Not rated")
col3.metric("Films rated 5 stars", int(df["Rating"].eq(5).sum()))
col4.metric("Hours watched", f"{df['Runtime'].sum() / 60:.1f}" if df["Runtime"].notna().any() else "Unavailable")

runtime_count = int(df["Runtime"].notna().sum())
genre_count = int(df["Genres"].notna().sum())
if runtime_count < len(df) or genre_count < len(df):
    st.caption(f"Runtime available for {runtime_count} of {len(df)} entries; genres for {genre_count}. Some films couldn't be matched or have missing TMDB details. Hours and genre counts include only entries with that metadata. All entries count toward diary and rating statistics.")

st.subheader("Watching habits")
chart_col1, chart_col2 = st.columns(2)
with chart_col1:
    st.markdown("**Entries by month**")
    dates = df["Watched Date"].dropna()
    if dates.empty:
        st.info("No valid watched dates in this diary.")
    else:
        months = dates.dt.to_period("M").value_counts().sort_index()
        months = months.reindex(pd.period_range(months.index.min(), months.index.max(), freq="M"), fill_value=0)
        months.index = months.index.astype(str)
        st.bar_chart(months.rename("Entries"))
    missing_dates = int(df["Watched Date"].isna().sum())
    if missing_dates:
        st.caption(f"{missing_dates} entries without valid watched dates are excluded from the monthly chart.")
with chart_col2:
    st.markdown("**Rating distribution**")
    if ratings.empty:
        st.info("No rated entries yet.")
    else:
        st.bar_chart(ratings.value_counts().sort_index().rename("Entries"))

if genre_count:
    st.markdown("**Top 10 genres**")
    genres = df["Genres"].dropna().str.split(", ").explode().value_counts().head(10)
    st.bar_chart(genres.rename("Entries"))

st.divider()
st.subheader("Five-star favorites")
favorites = df[df["Rating"].eq(5)].head(5)
if favorites.empty:
    st.info("No five-star entries yet.")
else:
    for column, (_, row) in zip(st.columns(len(favorites)), favorites.iterrows()):
        title = row["Name"]
        if pd.notna(row["Year"]):
            title += f" ({int(row['Year'])})"
        with column:
            if pd.notna(row["Poster_URL"]):
                st.image(row["Poster_URL"], caption=title)
            else:
                st.write(title)

with st.expander("All diary entries"):
    st.dataframe(df[["Name", "Year", "Rating", "Watched Date"]], hide_index=True, width="stretch")

st.caption("This product uses the TMDB API but is not endorsed or certified by TMDB.")
st.link_button("Movie information from TMDB", "https://www.themoviedb.org/")
