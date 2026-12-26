from datetime import date
from html import escape

import streamlit as st

from movie_metadata import MetadataError, parallel_lookup, rated_movie, tmdb_get
from movie_search import predicted_card
from recommendation_feedback import read_feedback, record_feedback


def franchise_progress(watched, get, today):
    def resolve(film):
        try:
            movie = rated_movie(film["title"], film["year"], get, film.get("tmdb_id"))
            return movie.get("id"), movie.get("belongs_to_collection")
        except MetadataError:
            return None, None

    seen, collections = set(), set()
    missing = 0
    for movie_id, collection in parallel_lookup(resolve, watched):
        if movie_id:
            seen.add(movie_id)
        else:
            missing += 1
        if collection:
            collections.add(collection["id"])

    def lookup(key):
        try:
            return get(f"collection/{key}")
        except MetadataError:
            return None

    results = []
    for collection in parallel_lookup(lookup, sorted(collections)):
        if not collection:
            missing += 1
            continue
        parts = sorted((m for m in collection["parts"] if m.get("release_date") and m["release_date"] <= today),
                       key=lambda m: m["release_date"])
        if len(parts) < 2:
            continue
        remaining = [m["id"] for m in parts if m["id"] not in seen]
        if len(remaining) < len(parts):
            results.append((collection["id"], collection["name"].removesuffix(" Collection"), len(parts), remaining))
    return sorted(results, key=lambda row: row[1]), missing


def load_franchises(profile, context, api_key):
    if not api_key or not profile["watched"]:
        st.caption("A watched film and TMDB access are needed to find series.")
        return []
    cached = st.session_state.get("franchise_progress")
    if not cached or cached[0] != context:
        if not st.button("Find my franchises", key=f"track_{context}"):
            return []
        with st.spinner("Checking watched films and series…", show_time=True):
            rows, missing = franchise_progress(profile["watched"], lambda path, **kw: tmdb_get(path, api_key, **kw),
                                                date.today().isoformat())
            st.session_state["franchise_progress"] = (context, rows, missing)
    _, rows, missing = st.session_state["franchise_progress"]
    if missing:
        st.caption(f"Missing film or series details for {missing} lookups. Progress may be incomplete.")
        if st.button("Retry franchise lookup"):
            del st.session_state["franchise_progress"]
            st.rerun()
    if not rows:
        st.info("No series with multiple released films found.")
        return []
    return rows


def render_franchises(profile, context, api_key, profile_key):
    st.subheader("Franchise tracker", anchor=False)
    st.caption("Released films in TMDB collections across your full watched library. Abandoned series are saved in this browser.")
    rows = load_franchises(profile, context, api_key)
    if not rows:
        return
    key = "series-" + profile_key
    abandoned = read_feedback(key)
    groups = {"Started": [], "Completed": [], "Abandoned": []}
    for row in rows:
        category = "Completed" if not row[3] else "Abandoned" if row[0] in abandoned else "Started"
        groups[category].append(row)
    category = st.segmented_control("Series status", list(groups), format_func=lambda name: f"{name} · {len(groups[name])}",
                                    default=next(name for name in groups if groups[name]), required=True, key=f"series_{context}")
    if not groups[category]:
        st.caption("No series in this group.")
    for identifier, name, count, remaining in groups[category]:
        with st.container(border=True):
            info, action = st.columns([3, 1])
            info.html(f"<strong>{escape(name)}</strong> · {count - len(remaining)} of {count}")
            if remaining:
                info.progress((count - len(remaining)) / count)
                restore = identifier in abandoned
                action.button("Resume" if restore else "Abandon", key=f"status_{identifier}",
                              on_click=record_feedback, args=(key, identifier, None if restore else "abandoned"))


def render_continue_watching(profile, context, api_key, profile_key, dismissed):
    st.subheader("Continue watching", anchor=False)
    st.caption("The next unwatched release in each series. Manage series in Your taste.")
    rows = load_franchises(profile, context, api_key)
    if not rows:
        return
    abandoned = read_feedback("series-" + profile_key)
    picks = [(name, remaining[0]) for identifier, name, _, remaining in rows
             if remaining and identifier not in abandoned and remaining[0] not in dismissed]
    if not picks:
        st.caption("No unfinished series with a new pick right now.")
        return

    def get(path, **params):
        return tmdb_get(path, api_key, **params)

    limit_key = f"series_limit_{context}"
    limit = st.session_state.get(limit_key, 4)
    cards = []
    for name, movie_id in picks[:limit]:
        try:
            card, _ = predicted_card(movie_id, profile, context, api_key, get, series=name)
            cards.append(card)
        except MetadataError:
            st.caption(f"Couldn’t load the next film in {name}.")
    if cards:
        st.html('<div class="movie-card-grid">' + "".join(cards) + "</div>")
    if limit < len(picks) and st.button("Show more series", width="stretch"):
        st.session_state[limit_key] = limit + 4
        st.rerun()
