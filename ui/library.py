import hashlib
from time import monotonic
from zipfile import ZipFile

import pandas as pd
import streamlit as st

from core import movie_metadata
from core.app_settings import DATA_DIR
from core.diary_data import (
    METADATA_COLUMNS,
    add_known_metadata,
    film_library,
    normalize_diary,
)
from core.export_profile import read_profile
from ui.saved_profile_ui import saved_result
from core.movie_metadata import MetadataError, film_key, parallel_lookup

EXAMPLE_DIARY = DATA_DIR / "final_enriched_diary.csv"
EXAMPLE_ZIP = DATA_DIR / "example-export.zip"


@st.cache_data(show_spinner=False, max_entries=2)
def example_table(path, modified):
    return pd.read_csv(path, dtype={"Countries": "string"}, keep_default_na=False, na_values=[""])


def example_diary():
    return normalized_example(EXAMPLE_DIARY.stat().st_mtime_ns)


@st.cache_data(max_entries=1, show_spinner=False)
def normalized_example(modified):
    return normalize_diary(example_table(EXAMPLE_DIARY, modified))


@st.cache_data(show_spinner=False)
def example_links(archive, modified):
    with ZipFile(archive) as export:
        links = pd.read_csv(export.open("watched.csv"), usecols=["Name", "Year", "Letterboxd URI"])
    return links.rename(columns={"Letterboxd URI": "Film_URL"}).drop_duplicates(["Name", "Year"])


@st.cache_data(max_entries=1, show_spinner=False)
def example_profile(modified, _df):
    content = EXAMPLE_ZIP.read_bytes()
    return read_profile(content, EXAMPLE_ZIP.name, _df), "example-" + hashlib.sha256(content).hexdigest()


@st.cache_data(scope="session", max_entries=1, show_spinner=False)
def saved_diary(context, _entries):
    columns = ["Name", "Year", "Rating", "Watched Date"]
    return normalize_diary(pd.DataFrame(_entries, columns=columns), allow_empty=True)


def enrich_upload(frame, state, matches, api_key, required):
    metadata = state["movies"]
    needed = frame[required].isna().any(axis=1) & frame.Year.notna()
    pending = [(name, int(year)) for name, year in frame.loc[needed, ["Name", "Year"]].itertuples(index=False)
               if (name, int(year)) not in metadata]
    pending = list(dict.fromkeys(pending))
    previous_count = len(metadata)
    if api_key and pending and not state["error"]:
        ids = state.get("matched_ids", {})
        progress = st.progress(0, text=f"Loading film details · 0 of {len(pending):,}")
        def lookup(key):
            name = film_key(*key)
            movie_id = matches.get(name) or ids.get(name)
            try:
                if movie_id:
                    details = movie_metadata.fetch_movie_metadata(*key, api_key, movie_id)
                    if details or name in matches:
                        return details
                return movie_metadata.fetch_movie_metadata(*key, api_key)
            except MetadataError as error:
                return error

        learned = ids.copy()
        try:
            results = parallel_lookup(lookup, pending)
            for index, (key, details) in enumerate(zip(pending, results), 1):
                if isinstance(details, MetadataError):
                    state["error"] = str(details)
                else:
                    metadata[key] = details or {"Review": "No match"}
                    name = film_key(*key)
                    if name not in matches:
                        if details and details.get("TMDB_ID") and not details.get("Review"):
                            learned[name] = details["TMDB_ID"]
                        else:
                            learned.pop(name, None)
                if index % 10 == 0 or index == len(pending):
                    progress.progress(index / len(pending), text=f"Loading film details · {index:,} of {len(pending):,}")
        finally:
            progress.empty()
        if learned != ids:
            state["matched_ids"] = learned
            saved_result("matched_ids", learned)
    if state["error"]:
        st.warning(state["error"])
        st.button("Retry film details", on_click=state.update, kwargs={"error": ""})
    elif pending and not api_key:
        st.warning("Film details aren't configured on this app yet. Diary entries, ratings, and viewing trends are still available.")
    if len(metadata) == previous_count:
        return frame
    details = pd.DataFrame.from_records([{"Name": name, "Year": year, **data}
                                         for (name, year), data in metadata.items()])
    result = add_known_metadata(frame, details)
    result["Review"] = [metadata.get((name, year), {}).get("Review", "")
                        for name, year in frame[["Name", "Year"]].itertuples(index=False)]
    return result


def base_library(df, profile, matches):
    example = example_diary()
    extra = DATA_DIR / "example-watched.csv"
    supplement = example_table(extra, extra.stat().st_mtime_ns)
    known = pd.concat([example.reindex(columns=["Name", "Year", *METADATA_COLUMNS]), supplement], ignore_index=True)
    known = known.drop(columns="Film_URL").merge(example_links(EXAMPLE_ZIP, EXAMPLE_ZIP.stat().st_mtime_ns), on=["Name", "Year"], how="left")
    films = add_known_metadata(film_library(df, profile), known)
    if matches and not films.empty:
        corrected = [film_key(row.Name, row.Year) in matches for row in films.itertuples()]
        films.loc[corrected, METADATA_COLUMNS] = pd.NA
        if not df.empty:
            mask = [film_key(row.Name, row.Year) in matches for row in df.itertuples()]
            df = df.copy()
            df.loc[mask, METADATA_COLUMNS] = pd.NA
    films["Review"] = ""
    return films, df


def library_state(df, profile, matches, context):
    state = st.session_state.get("diary_metadata")
    if not state or state["fingerprint"] != context or monotonic() >= state.get("expires", 0):
        films, entries = base_library(df, profile, matches)
        state = {"fingerprint": context, "movies": {}, "error": "", "ready": set(),
                 "matched_ids": profile.get("_matched_ids", {}),
                 "films": films, "diary": entries, "expires": monotonic() + 3600}
        st.session_state["diary_metadata"] = state
    return state


def load_details(state, matches, api_key, required, example=False):
    films = state["films"]
    if "entries" not in state or not state["ready"].issuperset(required):
        if required and not example:
            films = enrich_upload(films, state, matches, api_key, required)
        if "entries" not in state or films is not state["films"]:
            state["entries"] = add_known_metadata(state["diary"], films)
            state["films"] = films
        if not state["error"] and (api_key or example):
            state["ready"].update(required)
    return state["films"]
