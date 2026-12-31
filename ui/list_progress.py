from hashlib import sha256
from io import BytesIO
from pathlib import PurePosixPath
from zipfile import BadZipFile, ZipFile

import streamlit as st

from core.diary_data import MAX_BYTES
from core.list_progress import list_files, list_progress, read_list
from core.movie_metadata import MetadataError, tmdb_get
from core.recommendations import rank_watchlist
from ui.presentation import loading_films, poster_grid, poster_limit
from ui.recommendation_ui import prediction_history, prediction_label, prediction_tile


def select_list():
    upload = st.file_uploader("Letterboxd list CSV or export ZIP", type=["csv", "zip"],
                              key="list_upload", on_change=st.session_state.pop, args=("list_source", None))
    if upload:
        st.session_state["list_source"] = upload.name, upload.getvalue()
    source = st.session_state.get("list_source")
    if not source:
        selection = st.session_state.get("diary_source")
        if not selection or selection[0] != "upload":
            return
        source = selection[2], selection[1]
    name, data = source
    if len(data) > MAX_BYTES:
        raise ValueError("Choose a file smaller than 20 MB.")
    if name.lower().endswith(".zip"):
        with ZipFile(BytesIO(data)) as archive:
            files = list_files(archive)
            if not files:
                raise ValueError("No lists found in this ZIP. Upload an individual list CSV.")
            name = st.selectbox("List", files, format_func=lambda f: PurePosixPath(f).stem)
            with archive.open(name) as stream:
                data = stream.read(MAX_BYTES + 1)
    return PurePosixPath(name).stem, data


def render_list_progress(profile, context, api_key):
    try:
        selected = select_list()
        if not selected:
            st.caption("[Export your Letterboxd data](https://letterboxd.com/user/exportdata/) and upload the ZIP or a CSV from its lists folder.")
            return
        filename, data = selected
        name, url, films = read_list(data)
        remaining, rows = list_progress(films, profile)
    except ValueError as error:
        st.error(str(error))
        return
    except (BadZipFile, RuntimeError, OSError, NotImplementedError):
        st.error("Couldn’t read the ZIP. Try the list CSV instead.")
        return

    total = len(rows)
    watched = total - len(remaining)
    with st.container(horizontal=True, vertical_alignment="center"):
        st.subheader(name or filename, anchor=False)
        if url:
            st.link_button("Open on Letterboxd", url)
    st.progress(watched / total, text=f"{watched:,} of {total:,} watched · {watched / total:.1%} · {len(remaining):,} left")
    if not remaining:
        st.success("You’ve watched every film on this list.")
    else:
        ranked = next_films(remaining, profile, context, api_key, sha256(data).hexdigest())
        if ranked:
            rows = [{"Film": r["Film"], "Status": "Unwatched",
                     "Rating": f"Predicted {prediction_label(r)}" if r["Predicted rating"] else "—"}
                    for r in ranked] + [r for r in rows if r["Status"] == "Watched"]

    if watched and remaining:
        view = st.selectbox("Films", ["All films", "Unwatched", "Watched"], width=180)
        if view != "All films":
            rows = [r for r in rows if r["Status"] == view]
    st.dataframe(rows, hide_index=True, width="stretch")


def next_films(remaining, profile, context, api_key, digest):
    st.subheader("Up next", anchor=False)
    limit = poster_limit("list_columns")
    if not api_key:
        for film in remaining[:limit]:
            st.text(f"{film['title']} ({film['year']})")
        return

    def get(path, **params):
        return tmdb_get(path, api_key, **params)

    ranked = None
    key = context, digest
    if profile["rated"] and st.toggle("Rank unwatched films by predicted rating", key=f"rank_list_{digest}"):
        saved = st.session_state.get("list_ranking")
        if saved and saved[0] == key:
            ranked = saved[1]
        else:
            try:
                history = prediction_history(profile, context, get)
                with loading_films(f"Ranking {len(remaining):,} films…"):
                    ranked = rank_watchlist(remaining, history, get)
                st.session_state["list_ranking"] = key, ranked
            except MetadataError:
                st.warning("Couldn’t load your ratings. Showing list order.")
        if ranked and not any(row["Predicted rating"] for row in ranked):
            st.caption("No predictions available. Showing list order.")

    picks = ranked[:limit] if ranked else rank_watchlist(remaining[:limit], {}, get)
    if any(row.get("retry") for row in ranked or picks) and st.button("Retry missing film details"):
        st.session_state.pop("list_ranking", None)
        st.rerun()
    st.html(poster_grid([prediction_tile(row) for row in picks]))
    return ranked
