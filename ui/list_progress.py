from hashlib import sha256
from io import BytesIO
from pathlib import PurePosixPath
from zipfile import BadZipFile, ZipFile

import streamlit as st

from core.diary_data import MAX_BYTES
from core.export_profile import MAX_FILMS
from core.list_progress import compare_lists, list_files, list_progress, read_list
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
    extras = []
    chooser = st.container()
    compare = st.popover("Compare lists")
    if name.lower().endswith(".zip"):
        with ZipFile(BytesIO(data)) as archive:
            files = list_files(archive)
            if not files:
                raise ValueError("No lists found in this ZIP. Upload an individual list CSV.")
            name = chooser.selectbox("List", files, format_func=lambda f: PurePosixPath(f).stem)
            more = []
            if len(files) > 1:
                more = compare.multiselect("Lists in this ZIP", [f for f in files if f != name],
                                           format_func=lambda f: PurePosixPath(f).stem, max_selections=9)
            if sum(archive.getinfo(f).file_size for f in [name, *more]) > MAX_BYTES:
                raise ValueError("Choose lists totaling at most 20 MB.")
            extras = [(PurePosixPath(f).stem, archive.read(f)) for f in more]
            data = archive.read(name)
    uploads = compare.file_uploader("Additional CSV files", type="csv", accept_multiple_files=True)
    if len(uploads) + len(extras) > 9 or len(data) + sum(len(d) for _, d in extras) + sum(u.size for u in uploads) > MAX_BYTES:
        raise ValueError("Compare up to 10 lists totaling at most 20 MB.")
    extras.extend((PurePosixPath(u.name).stem, u.getvalue()) for u in uploads)
    return PurePosixPath(name).stem, data, extras


def render_list_progress(profile, context, api_key):
    try:
        selected = select_list()
        if not selected:
            st.caption("[Export your Letterboxd data](https://letterboxd.com/settings/data/) and upload the ZIP or a CSV from its lists folder.")
            return
        filename, data, extras = selected
        name, url, films = read_list(data)
        remaining, rows = list_progress(films, profile)
        total = len(rows)
        watched = total - len(remaining)
        with st.container(horizontal=True, vertical_alignment="center"):
            st.subheader(name or filename, anchor=False)
            if url:
                st.link_button("Open on Letterboxd", url)
        st.progress(watched / total, text=f"{watched:,} of {total:,} watched · {watched / total:.1%} · {len(remaining):,} left")
        if extras:
            lists = [((name or filename)[:100], films)]
            for label, content in extras:
                title, _, entries = read_list(content)
                if sum(len(items) for _, items in lists) + len(entries) > MAX_FILMS:
                    raise ValueError(f"Compare at most {MAX_FILMS:,} list entries in total.")
                lists.append(((title or label)[:100], entries))
            comparison = compare_lists([(f"{i}. {label}", entries) for i, (label, entries) in enumerate(lists, 1)], profile)
            common = sum(r["Lists"] == len(lists) for r in comparison)
            st.subheader(f"{common:,} in common · {len(comparison) - common:,} differences")
            view = st.selectbox("Show", ["Most appearances", "On every list", "Missing from some", "Only on one list"])
            if view != "Most appearances":
                comparison = [r for r in comparison if {"On every list": r["Lists"] == len(lists),
                              "Missing from some": r["Lists"] < len(lists), "Only on one list": r["Lists"] == 1}[view]]
            if st.checkbox("Unwatched only"):
                comparison = [r for r in comparison if r["Status"] == "Unwatched"]
            if comparison:
                st.dataframe(comparison, hide_index=True, width="stretch")
            else:
                st.info("No films match this comparison.")
            return
    except ValueError as error:
        st.error(str(error))
        return
    except (BadZipFile, RuntimeError, OSError, NotImplementedError):
        st.error("Couldn’t read the ZIP. Try the list CSV instead.")
        return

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
                if not getattr(history, "incomplete", False) and not any(row.get("retry") for row in ranked):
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
