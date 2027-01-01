import csv
from collections import Counter
from datetime import date
from html import escape

import streamlit as st

from core.app_settings import DATA_DIR
from core.movie_metadata import (
    CANDIDATE_FIELDS,
    MetadataError,
    parallel_lookup,
    tmdb_get,
)
from core.recommendations import based_on_tv, watched_index, watched_movie
from ui.movie_search import movie_label
from ui.presentation import (
    film_url,
    loading_films,
    poster_grid,
    poster_tile,
    summary_cards,
)
from ui.recommendation_feedback import read_feedback

GENRES = {
    "Action": 28, "Adventure": 12, "Animation": 16, "Comedy": 35, "Crime": 80,
    "Documentary": 99, "Drama": 18, "Family": 10751, "Fantasy": 14, "History": 36,
    "Horror": 27, "Music": 10402, "Mystery": 9648, "Romance": 10749, "Science Fiction": 878,
    "Thriller": 53, "War": 10752, "Western": 37,
}
with (DATA_DIR / "essentials.csv").open(encoding="utf-8") as source:
    ESSENTIALS = [dict(row, id=int(row["id"])) for row in csv.DictReader(source)]


def searches(genres, decades, turn):
    today = date.today()
    available = {"primary_release_date.lte": today.isoformat(), "with_runtime.gte": 60}
    ranked = {**available, "sort_by": "vote_average.desc", "vote_count.gte": 500}

    def gap(options, counts):
        least = sorted(options, key=lambda option: (counts[option], option))
        return least[turn % min(4, len(least))]

    def history(count, period):
        if not count:
            return f"You haven’t watched any films {period} yet."
        noun = "film" if count == 1 else "films"
        return f"You’ve watched {count:,} {noun} {period}."

    genre = gap(GENRES, genres)
    decade = gap(range(1930, today.year - 9, 10), decades)
    yield genre, history(genres[genre], "in this genre"), {
        **ranked, "with_genres": GENRES[genre],
    }
    yield f"The {decade}s", history(decades[decade], "from this decade"), {
        **ranked, "primary_release_date.gte": f"{decade}-01-01", "primary_release_date.lte": f"{decade+9}-12-31",
    }
    yield "Classics you’ve missed", "Highly rated films released at least 20 years ago.", {
        **ranked, "vote_count.gte": 3000, "primary_release_date.lte": f"{today.year-20}-12-31",
    }
    yield "Popular films you’ve missed", "Among the most frequently rated films on TMDB.", {
        **available, "sort_by": "vote_count.desc", "vote_average.gte": 6,
    }


def blind_spots(get, seen, genres, decades, turn):
    rows = list(searches(genres, decades, turn))

    def lookup(path, **params):
        try:
            return get(path, **params)
        except MetadataError:
            return {}

    def candidates(params):
        first = lookup("discover/movie", page=1, **params)
        pages = min(500, first.get("total_pages", 1))
        stride = 8 if params.get("sort_by") == "vote_count.desc" else 2
        for step in range(min(8, pages)):
            page = (turn * stride + step) % pages + 1
            data = first if page == 1 else lookup("discover/movie", page=page, **params)
            results = data.get("results", [])
            offset = turn * 5 % max(1, len(results))
            for m in results[offset:] + results[:offset]:
                release = m.get("release_date") or ""
                if not m.get("id") or not release[:4].isdigit() or release > date.today().isoformat() or watched_movie(m, seen):
                    continue
                yield m["id"]

    def details(mid):
        return lookup(f"movie/{mid}", append_to_response=CANDIDATE_FIELDS)

    pools = [candidates(params) for _, _, params in rows]
    picks = [[] for row in rows]
    used = set(seen)
    for _ in range(8):
        batch = {}
        for pool, selected in zip(pools, picks):
            for _ in range(5 - len(selected)):
                mid = next((mid for mid in pool if mid not in used), None)
                if not mid:
                    break
                used.add(mid)
                batch[mid] = selected
        if not batch:
            break
        for movie in parallel_lookup(details, list(batch)):
            if not movie or movie.get("id") not in batch or watched_movie(movie, seen) or based_on_tv(movie):
                continue
            if movie.get("belongs_to_collection") or (movie.get("runtime") or 0) < 60:
                continue
            batch[movie["id"]].append(movie)
    return [(title, subtitle, movies) for (title, subtitle, _), movies in zip(rows, picks) if movies]


def show_blind_spots(films, profile, api_key, feedback_key):
    seen = watched_index(profile["watched"]) | set(films.TMDB_ID.dropna().astype(int))
    remaining = [m for m in ESSENTIALS if not watched_movie(m, seen)]
    completed = len(ESSENTIALS) - len(remaining)
    dismissed = read_feedback(feedback_key)
    genres = Counter(films.Genres.dropna().astype(str).str.split(", ").explode())
    decades = Counter(films.Year.dropna().astype(int) // 10 * 10)
    countries = set(films.Countries.dropna().astype(str).str.split(",").explode()) - {""}
    stats = [("Genres", len(genres.keys() & GENRES.keys())), ("Decades", len(decades)),
             ("Countries", len(countries)), ("Essential films", f"{completed} / 100")]
    st.html(summary_cards([f"<section><strong>{label}</strong><b>{value}</b></section>" for label, value in stats],
                          "pref-highlights"))
    key = f"blind_turn_{feedback_key}"
    if st.button("Refresh picks", icon=":material/refresh:"):
        st.session_state[key] = st.session_state.get(key, 0) + 1
    with loading_films("Finding films outside your usual picks…"):
        rows = blind_spots(lambda path, **kw: tmdb_get(path, api_key, **kw), seen | dismissed,
                           genres, decades, st.session_state.get(key, 0))
    if not rows:
        st.info("No new picks available right now. Try refreshing.")
    shown = set()
    for title, subtitle, movies in rows:
        st.subheader(title, anchor=False)
        st.caption(subtitle)
        tiles = []
        for m in movies:
            shown.add(m["id"])
            directors = ", ".join(p["name"] for p in m["credits"]["crew"] if p["job"] == "Director")
            details = f'<div class="poster-stats"><b>TMDB {m["vote_average"]:.1f}/10</b>{escape(directors)}</div>'
            tiles.append(poster_tile(movie_label(m), m.get("poster_path"), details, film_url(m["id"])))
        st.html(poster_grid(tiles))

    st.subheader("Essential 100", anchor=False)
    st.progress(completed, text=f"{completed} of 100 watched")
    if not remaining:
        st.success("You’ve watched all 100 essentials.")
        return
    others = [m for m in remaining if m["id"] not in shown | dismissed]
    hidden = sum(m["id"] in dismissed for m in remaining)
    above = len(remaining) - len(others) - hidden
    if hidden or above:
        st.caption(f"{len(remaining)} left · {above} featured above · {hidden} hidden")
    if len(others) > 10 and not st.toggle(f"Show all {len(others)} films"):
        others = others[:10]
    if others:
        st.html(poster_grid([poster_tile(movie_label(m), m["poster_path"], link=film_url(m["id"])) for m in others],
                            compact=True))
