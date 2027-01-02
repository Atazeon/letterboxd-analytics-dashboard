from dataclasses import asdict, dataclass
from datetime import date
from html import escape
from statistics import mean

import pandas as pd
import streamlit as st

from core.movie_metadata import CANDIDATE_FIELDS, MetadataError, film_key, parallel_lookup, rated_movie, tmdb_get
from ui.match_review import open_match_editor
from ui.presentation import loading_films, film_url, poster_grid, poster_html, poster_tile, summary_cards
from ui.saved_profile_ui import require_current_profile, saved_result
from ui.recommendation_feedback import read_feedback, save_item as record_feedback
from ui.recommendation_ui import watch_options
from core.recommendations import based_on_tv, predict_rating, rating_history


OPTIONAL = {384018: "Hobbs & Shaw", 786892: "Furiosa", 49040: "The Bourne Legacy"}
SORTS = ["Recommended", "Almost finished", "Recently watched", "Highest rated", "Alphabetical"]


@dataclass
class Series:
    id: int
    name: str
    parts: list
    total: int
    remaining: int
    average: float | None
    recent: str
    upcoming: dict | None
    gap: bool
    prediction: float | None = None


def build_series(collection, seen, today):
    parts = []
    included = set()
    for movie in sorted(collection.get("parts", []), key=lambda m: m.get("release_date") or "9999"):
        mid = movie.get("id")
        if not mid or mid in included or not movie.get("title") or movie.get("adult"):
            continue
        included.add(mid)
        released = bool(movie.get("release_date") and movie["release_date"] <= today)
        optional = mid in OPTIONAL or (movie.get("overview") or "").lower().startswith(
            ("a spin-off", "spin-off", "a spinoff", "a spin off")
        )
        parts.append({**movie, "seen": mid in seen, "rating": seen.get(mid, (None, ""))[0],
                      "released": released, "optional": optional})
    main = [p for p in parts if p["released"] and not p["optional"]]
    watched = [p for p in main if p["seen"]]
    if not watched or len(main) < 2:
        return None
    remaining = [p for p in main if not p["seen"]]
    ratings = [p["rating"] for p in watched if p["rating"] is not None]
    latest = max(seen[p["id"]][1] for p in watched)
    next_part = remaining[0] if remaining else None
    gap = bool(next_part and next_part["release_date"] < watched[-1]["release_date"])
    return Series(collection["id"], collection["name"].removesuffix(" Collection"), parts,
                  len(main), len(remaining), mean(ratings) if ratings else None, latest, next_part, gap)


def franchise_progress(profile, get, today, dates, known=None):
    ratings = {film_key(f["title"], f["year"]): f["rating"] for f in profile["rated"]}

    def resolve(film):
        try:
            key = film_key(film["title"], film["year"])
            mid = film.get("tmdb_id")
            if known and key in known and (not mid or mid == known[key][0]):
                mid, collection = known[key]
                if key not in ratings:
                    return {"id": mid, "belongs_to_collection": {"id": collection} if collection else None}
            return rated_movie(film["title"], film["year"], get, mid)
        except MetadataError:
            return {}

    def lookup(path, **params):
        try:
            return get(path, **params)
        except MetadataError:
            return None

    watched = profile["watched"]
    seen, history, collections = {}, {}, set()
    missing = 0
    for film, movie in zip(watched, parallel_lookup(resolve, watched)):
        if movie.get("id") is None:
            missing += 1
            continue
        mid = movie["id"]
        key = film_key(film["title"], film["year"])
        score = ratings.get(key)
        seen[mid] = (score, dates.get(key, ""))
        if score is not None:
            history.update(rating_history([(movie, score)]))
        if movie.get("belongs_to_collection"):
            collections.add(movie["belongs_to_collection"]["id"])

    rows = []
    for data in parallel_lookup(lambda key: lookup(f"collection/{key}"), sorted(collections)):
        if not data:
            missing += 1
        elif row := build_series(data, seen, today):
            rows.append(row)

    active = [row for row in rows if row.upcoming]

    def details(row):
        return lookup(f"movie/{row.upcoming['id']}", append_to_response=CANDIDATE_FIELDS)

    for row, movie in zip(active, parallel_lookup(details, active)):
        if not movie:
            row.upcoming = None
            missing += 1
        elif based_on_tv(movie):
            row.upcoming = None
        elif history:
            row.prediction = predict_rating(movie, history).stars
    return rows, missing


def load_franchises(profile, context, api_key, diary):
    if not api_key or not profile["watched"]:
        st.caption("A watched film and TMDB access are needed to find series.")
        return []
    today = date.today().isoformat()
    cached = st.session_state.get("franchise_progress")
    if not cached or cached[:2] != (context, today):
        stored = saved_result("franchises")
        if stored is not None:
            rows, missing = [Series(**row) for row in stored], 0
        else:
            dates = {}
            for title, year, day in diary[["Name", "Year", "Watched Date"]].dropna().itertuples(index=False, name=None):
                key = film_key(title, int(year))
                dates[key] = max(dates.get(key, ""), day.date().isoformat())
            state = st.session_state.get("diary_metadata", {})
            known = {}
            if state.get("fingerprint") == context:
                for row in state["films"].dropna(subset=["Year", "TMDB_ID"]).itertuples():
                    known[film_key(row.Name, row.Year)] = (int(row.TMDB_ID), int(row.Collection) if pd.notna(row.Collection) else None)
            with loading_films("Finding your franchises…"):
                rows, missing = franchise_progress(profile, lambda path, **kw: tmdb_get(path, api_key, **kw), today, dates, known)
            if not missing:
                saved_result("franchises", [asdict(row) for row in rows])
        cached = st.session_state["franchise_progress"] = (context, today, rows, missing)
    _, _, rows, missing = cached
    if missing:
        st.caption("Some films couldn’t be matched. Progress may be incomplete.")
        with st.container(horizontal=True):
            if (st.session_state.get("diary_source") or ["example"])[0] != "example":
                st.button("Edit film match", key="franchise_edit_match", on_click=open_match_editor)
            st.button("Retry franchise lookup", on_click=st.session_state.pop, args=("franchise_progress", None))
    if not rows:
        st.info("Franchises appear here once you’ve watched a film in a series with at least two releases.")
    return rows


def sort_series(rows, order):
    def value(row):
        average = row.average or 0
        if order == "Almost finished":
            return -row.remaining
        if order == "Recently watched":
            return row.recent
        if order == "Highest rated":
            return average
        if order == "Recommended":
            scores = [s for s in (row.average, row.prediction) if s is not None]
            return mean(scores) if scores else 0
        return 0

    return sorted(sorted(rows, key=lambda r: r.name.casefold()), key=value, reverse=True)


@st.dialog("All films", width="large")
def series_dialog(row):
    require_current_profile()
    st.subheader(row.name, anchor=False)
    cards = []
    for film in row.parts:
        release = film.get("release_date")
        if film["seen"]:
            status = "Watched"
        elif not film["released"]:
            status = f"Upcoming · {release}" if release else "Release date unknown"
        else:
            status = "Unwatched"
        if film["optional"]:
            status += " · Optional spin-off"
        rating = f'<b>{film["rating"]:g} ★</b>' if film["rating"] is not None else ""
        year = f" ({release[:4]})" if film["released"] else ""
        cards.append(poster_tile(film["title"] + year, film.get("poster_path"),
                                 f'<div class="poster-stats">{escape(status)}{rating}</div>', film_url(film['id'])))
    st.html(poster_grid(cards))


def series_card(row, show_next, region, api_key):
    count = row.total - row.remaining
    movie = row.upcoming if show_next else None
    cover = movie or next(p for p in row.parts if p["seen"] and not p["optional"])
    poster = cover.get("poster_path")
    image = poster_html(f"https://image.tmdb.org/t/p/w342{poster}" if poster else None,
                        cover["title"], film_url(cover["id"]), "movie-poster")
    text = f'<h3>{escape(row.name)}</h3><span>{count} of {row.total} watched · {count/row.total:.0%}</span>'
    text += f'<progress value="{count}" max="{row.total}" aria-label="Franchise progress"></progress>'
    if row.average is not None:
        text += f'<span>Your average · <b>{row.average:.2f} ★</b></span>'
    options = ""
    if movie:
        title = f'{escape(movie["title"])} ({movie["release_date"][:4]})'
        text += f'<strong>{"Earlier film missed" if row.gap else "Up next"}</strong><span>{title}</span>'
        if row.prediction is not None:
            text += f'<span>Predicted rating · <b>{row.prediction:.1f} ★</b></span>'
        if region:
            options = watch_options(movie["id"], region, api_key, title=title)
    return f'<article class="movie-card series-card"><div class="movie-header">{image}<div>{text}</div></div>{options}</article>'


def render_franchises(profile, context, api_key, profile_key, diary):
    rows = load_franchises(profile, context, api_key, diary)
    if not rows:
        return
    key = "series-" + profile_key
    hidden = read_feedback(key)
    dismissed = read_feedback(profile_key)
    groups = {"In progress": [], "Completed": [], "Hidden": []}
    for row in rows:
        category = "Hidden" if row.id in hidden else "In progress" if row.remaining else "Completed"
        groups[category].append(row)
    active = groups["In progress"]
    summary = {"In progress": len(active), "Completed": len(groups["Completed"]),
               "Films remaining": sum(row.remaining for row in active)}
    st.html(summary_cards([f"<section>{label}<strong>{count}</strong></section>" for label, count in summary.items()],
                          "world-highlights"))
    status_key = f"series_{context}"
    st.session_state.setdefault(status_key, next(name for name in groups if groups[name]))
    status = st.segmented_control("Series status", list(groups),
                                  format_func=lambda name: f"Hidden ({len(groups[name])})" if name == "Hidden" else name,
                                  required=True,
                                  label_visibility="collapsed", width="stretch", key=status_key)
    if not groups[status]:
        st.caption("No franchises here yet. Choose another status to see your series.")
        return
    sorts = SORTS if status == "In progress" else SORTS[2:]
    order = st.selectbox("Sort by", sorts, key=f"series_sort_{context}_{status}", width=240)
    ordered = sort_series(groups[status], order)
    region = st.session_state.get("recommendation_watch_region") or st.session_state.get("preferred_streaming", {}).get("region")
    limit_key = f"series_limit_{context}_{status}"
    limit = st.session_state.get(limit_key, 6)
    for i in range(0, min(limit, len(ordered)), 2):
        with st.container(key=f"feedback_row_series_{i}"):
            for column, row in zip(st.columns(2), ordered[i:i+2]):
                with column:
                    show = status == "In progress" and row.upcoming and row.upcoming["id"] not in dismissed
                    st.html(series_card(row, show, region, api_key))
                    view, toggle = st.columns(2)
                    if view.button("View all films", key=f"view_films_{row.id}", width="stretch"):
                        series_dialog(row)
                    toggle.button("Unhide" if status == "Hidden" else "Hide franchise", key=f"status_{row.id}",
                                  width="stretch", on_click=record_feedback,
                                  args=(key, row.id, None if status == "Hidden" else "hidden"))
    if limit < len(ordered):
        if st.button("Show more franchises", width="stretch"):
            st.session_state[limit_key] = limit + 6
            st.rerun()
