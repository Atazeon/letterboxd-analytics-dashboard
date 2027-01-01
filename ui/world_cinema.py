import json
from datetime import date
from html import escape
from random import choice

import pandas as pd
import pycountry
import streamlit as st

from ui.saved_profile_ui import require_current_profile

from core.app_settings import DATA_DIR
from core.movie_metadata import (
    CANDIDATE_FIELDS,
    MetadataError,
    parallel_lookup,
    tmdb_get,
)
from core.recommendations import based_on_tv, recommend, watched_index, watched_movie
from ui.movie_search import filmography, movie_label
from ui.presentation import (
    film_url,
    loading_films,
    poster_grid,
    poster_limit,
    poster_tile,
    selected_palette,
    share_highlights,
    summary_cards,
)
from ui.recommendation_feedback import read_feedback
from ui.recommendation_ui import (
    lookup_button,
    lookup_failed,
    pool_cache,
    progress_reporter,
    render_movie_batches,
)

COUNTRIES = {c.alpha_2: getattr(c, "common_name", c.name) for c in pycountry.countries}
COUNTRIES.update(GB="United Kingdom", US="United States", KR="South Korea", TW="Taiwan", RU="Russia", XK="Kosovo")


STARTERS = "JP KR FR IT IN BR MX ES HK IR SE DK DE AR TW PL TH TR AU NZ EG ZA ID PH NO FI NL CL PT BE IE RO AT HU GR CZ CN CA GB US NG MA VN CO IS IL PE PK BD CH UA RS SN KE MY CU".split()


def rankings(films, column):
    records = []
    for value, rating in films[[column, "Rating"]].dropna(subset=[column]).itertuples(index=False, name=None):
        if column == "Countries":
            credits = {code: COUNTRIES.get(code, code) for code in value.split(",") if code}
        else:
            credits = json.loads(value)
        records.extend((key, name, rating) for key, name in credits.items())
    frame = pd.DataFrame(records, columns=["ID", "Name", "Rating"])
    return frame.groupby("ID").agg(Name=("Name", "first"), Films=("Name", "size"),
                                   Rated=("Rating", "count"), Average=("Rating", "mean"))


credit_counts = st.cache_data(scope="session", max_entries=6, show_spinner=False)(rankings)


def cached_rankings(films, column):
    return credit_counts(films[[column, "Rating"]], column)


def leaderboard(stats, label, by_rating, *, people_key=None, api_key=None):
    ranked = stats[stats.Rated >= 3] if by_rating else stats
    if ranked.empty:
        st.info("Average rating requires three ratings per entry. Try Films watched." if by_rating else "No matching films for this selection.")
        return ranked
    order = ["Average", "Rated", "Name"] if by_rating else ["Films", "Rated", "Name"]
    ranked = ranked.sort_values(order, ascending=[False, False, True])
    table = ranked
    if people_key:
        limit = 6 if poster_limit("people_columns") <= 3 else 5
        people_cards(ranked.head(limit), people_key, api_key)
        table = ranked.iloc[limit:]
        if table.empty:
            return ranked
    metric = "Average" if by_rating else "Films"
    bar = st.column_config.ProgressColumn(min_value=0, max_value=5 if by_rating else int(ranked.Films.max()),
                                          format="%.2f ★" if by_rating else "%d")

    def select_person():
        rows = st.session_state[table_key].selection.rows
        if rows:
            st.session_state[people_key] = table.index[rows[0]]

    table_key = f"credits_{label}"
    st.dataframe(table.rename(columns={"Name": label}), hide_index=True, width="stretch",
                 key=table_key, on_select=select_person if people_key else "ignore", selection_mode="single-row",
                 column_config={label: st.column_config.TextColumn(width="small"),
                                "Average": st.column_config.NumberColumn(format="%.2f ★"), metric: bar})
    return ranked


@st.cache_data
def boundaries():
    return json.loads((DATA_DIR / "countries-110m.json").read_text())


@st.cache_data(scope="session", max_entries=2, show_spinner=False)
def country_map(stats, palette):
    values = []
    for code, row in stats.iterrows():
        country = pycountry.countries.get(alpha_2=code)
        if country:
            values.append({"id": country.numeric, "Films": int(row.Films), "Rated": int(row.Rated),
                           "Average": round(row.Average, 2) if row.Rated else None})
    st.vega_lite_chart(spec={
        "height": 320, "projection": {"type": "equalEarth"},
        "layer": [{
            "data": {"values": boundaries(), "format": {"type": "topojson", "feature": "countries"}},
            "transform": [{"lookup": "id", "from": {"data": {"values": values}, "key": "id",
                                                    "fields": ["Films", "Rated", "Average"]}}, {"calculate": "datum.Films || 0", "as": "Films"}],
            "mark": {"type": "geoshape", "invalid": None, "stroke": "#101820", "strokeWidth": 0.5},
            "params": [{"name": "hover", "select": {"type": "point", "on": "pointerover",
                                                     "clear": "pointerout", "fields": ["id"]}}],
            "encoding": {
                "color": {"condition": {"test": "datum.Films > 0", "field": "Films", "type": "quantitative",
                                        "scale": {"type": "sqrt", "range": [palette.line, palette.accent]},
                                        "legend": {"orient": "bottom"}}, "value": "#364553"},
                "strokeWidth": {"condition": {"param": "hover", "empty": False, "value": 2}, "value": 0.5},
                "tooltip": [{"field": "properties.name", "type": "nominal", "title": "Country"}] +
                           [{"field": k, "type": "quantitative"} for k in ("Films", "Rated", "Average")],
            },
        }],
    }, width="stretch")


def rated_tile(row, reason=""):
    title = row.Name + (f" ({int(row.Year)})" if pd.notna(row.Year) else "")
    score = f"{row.Rating:g} ★" if pd.notna(row.Rating) else "Unrated"
    details = f'<div class="poster-stats"><b>{score}</b>{escape(reason)}</div>'
    return poster_tile(title, row.Poster_URL if pd.notna(row.Poster_URL) else None, details, getattr(row, "Film_URL", None))


def favorite_posters(films):
    favorites = films[films.Rating >= 4].sort_values(["Rating", "Name"], ascending=[False, True])
    if not favorites.empty:
        st.html(poster_grid([rated_tile(row) for row in favorites.head(6).itertuples()], ranked=True))


def country_picker(countries, profile, context, api_key, feedback_key, films=None):
    options = sorted(COUNTRIES, key=COUNTRIES.get)
    fresh = [code for code in STARTERS if code not in countries.index]
    picker = f"world_country_{context}"
    st.session_state.setdefault(picker, fresh[0] if fresh else "JP")

    def surprise():
        choices = [code for code in fresh if code != st.session_state.get(picker)]
        st.session_state[picker] = choice(choices)
        st.session_state["world_search"] = True

    def label(code):
        return COUNTRIES[code] if code in countries.index else f"{COUNTRIES[code]} · New"

    with st.container(border=True):
        st.markdown("**Explore a country**")
        country = st.selectbox("Country", options, help="New means no watched films from that country.",
                               format_func=label, key=picker, label_visibility="collapsed")
        if films is not None and country in countries.index:
            favorite_posters(films[films.Countries.fillna("").str.split(",").map(lambda codes: country in codes)])
        if not api_key:
            return
        key = f"world_{context}_{country}"
        cache = pool_cache(st.session_state, "world_cache")
        find, random_pick = st.columns(2) if len(fresh) > 1 else (st.container(), None)
        with find:
            submitted = lookup_button(f"Find films from {COUNTRIES[country]}", cache, key)
        if random_pick:
            random_pick.button("Surprise me with a new country", on_click=surprise, width="stretch")
    dismissed = read_feedback(feedback_key)
    if st.session_state.pop("world_search", False) or submitted:
        progress = st.progress(0, text="Finding films…")
        try:
            result = recommend(profile, lambda path, **kw: tmdb_get(path, api_key, **kw),
                               cache=cache, candidate_pool=True, country=country, dismissed_ids=dismissed,
                               progress=progress_reporter(progress))
            cache.pop("failed", None)
            st.session_state["world_picks"] = {"key": key, "country": country, "result": result}
        except MetadataError as error:
            lookup_failed(cache, key, error)
        finally:
            progress.empty()
    saved = st.session_state.get("world_picks", {})
    if saved.get("key") == key and cache.get("failed") != key:
        st.subheader(f"Films from {COUNTRIES[country]}", anchor=False)
        render_movie_batches(saved, profile["watched"], api_key, key, feedback_key, dismissed=dismissed)


def render_world_cinema(films, profile, context, api_key, feedback_key):
    if films.empty:
        st.info("Add watched films to your export to see the countries you’ve explored.")
        return
    countries = cached_rankings(films, "Countries")
    if not countries.empty:
        most = countries.sort_values(["Films", "Rated"], ascending=False).iloc[0]
        highlights = [f"<section>Countries explored<strong>{len(countries)}</strong></section>",
                      f"<section>Most watched<strong>{escape(most.Name)}</strong>{int(most.Films)} films</section>"]
        eligible = countries[countries.Rated >= 3]
        if not eligible.empty:
            best = eligible.sort_values(["Average", "Rated"], ascending=False).iloc[0]
            highlights.append(f"<section>Highest rated<strong>{escape(best.Name)}</strong>{best.Average:.2f} ★ · {int(best.Rated)} rated</section>")
        st.html(summary_cards(highlights, "world-highlights"))
        country_map(countries, selected_palette())
        render_rankings(films, countries, "Countries", api_key)
    country_picker(countries, profile, context, api_key, feedback_key, films)


@st.cache_data(max_entries=128, ttl=86400, show_spinner=False)
def portraits(people, _api_key):
    def photo(person):
        try:
            return tmdb_get(f"person/{person}", _api_key).get("profile_path")
        except MetadataError:
            return None
    return list(parallel_lookup(photo, people))


def people_cards(rows, key, api_key):
    photos = portraits(rows.index.tolist(), api_key) if api_key else [None] * len(rows)
    with st.container(key="people_grid"):
        for row, path in zip(rows.itertuples(), photos):
            with st.container(key=f"portrait_{row.Index}"):
                if path:
                    st.image(f"https://image.tmdb.org/t/p/w185{path}", width="stretch")
                else:
                    st.html(f'<div class="person-initial">{escape(row.Name[:1])}</div>')
                if st.button(row.Name, key=f"person_{row.Index}", width="stretch", type="tertiary"):
                    st.session_state[key] = row.Index
                average = f" · {row.Average:.2f} ★" if row.Rated else ""
                st.html(f'<div class="person-score">{row.Films} {"film" if row.Films == 1 else "films"}{average}</div>')


def render_rankings(films, all_stats, role, api_key):
    country = role == "Countries"
    prefix = "taste_country" if country else "taste"
    with st.container(horizontal=True, vertical_alignment="center"):
        sort = st.selectbox("Rank by", ["Films watched", "Average rating"], key=f"{prefix}_sort",
                            label_visibility="collapsed", width=175)
        favorites = st.checkbox("Favorites only · 4 stars and up", key=f"{prefix}_favorites")
    stats = cached_rankings(films[films.Rating >= 4], role) if favorites else all_stats
    return leaderboard(stats, "Country" if country else role[:-1], sort == "Average rating",
                       people_key=None if country else f"taste_{role[:-1].lower()}", api_key=api_key)


@st.fragment
def render_people(films, profile, api_key, role):
    require_current_profile()
    stats = cached_rankings(films, role)
    ranked = render_rankings(films, stats, role, api_key)
    if stats.empty:
        return
    if role == "Directors" and not ranked.empty and st.button("Share director rankings"):
        rows = [(f"{i}. {r.Name}", f"{r.Films} {'film' if r.Films == 1 else 'films'}" + (f" · {r.Average:.2f} ★" if r.Rated else ""))
                for i, r in enumerate(ranked.head(5).itertuples(), 1)]
        share_highlights("Favorite directors" if st.session_state.taste_favorites else "Director rankings", rows, "directors.png")
    label = role[:-1]
    st.subheader("Director completion" if label == "Director" else "Actor filmography", anchor=False)
    people = stats.sort_values(["Films", "Name"], ascending=[False, True])
    person = st.selectbox(label, list(people.index), index=None, format_func=people.Name.get,
                          placeholder=f"Choose {'an actor' if label == 'Actor' else 'a director'}", key=f"taste_{label.lower()}")
    if person is None:
        return
    if not api_key:
        favorite_posters(films[films[role].fillna("{}").map(lambda value: person in json.loads(value))])
        return
    try:
        credits = tmdb_get(f"person/{person}/movie_credits", api_key)
    except MetadataError as error:
        st.warning(str(error))
        return
    films = credit_progress(credits, profile["watched"], date.today().isoformat(), label)
    if not films:
        st.caption("No released films found.")
        return
    count = sum(seen for _, seen in films)
    st.progress(count / len(films), text=f"{count} of {len(films)} released films watched · {count/len(films):.0%}")
    view_key = f"taste_{label}_view_{person}"
    st.session_state.setdefault(view_key, "Watched" if count == len(films) else "Unwatched")
    show = st.radio(f"{label} credits", ["Unwatched", "Watched"], horizontal=True,
                    label_visibility="collapsed", key=view_key)
    selected = [m for m, seen in films if seen == (show == "Watched")]
    if not selected:
        st.caption("No films in this group.")
        return
    limit = poster_limit("director_columns")
    st.html(poster_grid([poster_tile(movie_label(m), m.get("poster_path"), link=film_url(m["id"]))
                         for m in selected[:limit]]))
    if len(selected) > limit:
        st.dataframe([{"Film": movie_label(m), "Letterboxd": film_url(m["id"])} for m in selected[limit:]],
                     column_config={"Letterboxd": st.column_config.LinkColumn(display_text="Letterboxd ↗")},
                     hide_index=True, width="stretch")


def credit_progress(credits, watched, today, role):
    seen = watched_index(watched)
    released = [m for m in filmography(credits) if role in m["roles"] and
                m.get("release_date") and m["release_date"] <= today]
    return [(movie, watched_movie(movie, seen)) for movie in released]


def blind_spots(get, watched, directors, dismissed, genres=()):
    seen = watched_index(watched) | dismissed
    results = []
    genres = set(genres)
    for page in range(1, 4):
        data = get("discover/movie", page=page, sort_by="vote_average.desc", **{
            "vote_count.gte": 3000, "with_runtime.gte": 60,
            "primary_release_date.lte": f"{date.today().year - 20}-12-31",
        })
        candidates = [m for m in data.get("results", []) if m.get("id") and not watched_movie(m, seen)]
        for movie in parallel_lookup(lambda m: get(f"movie/{m['id']}", append_to_response=CANDIDATE_FIELDS), candidates):
            if not movie or watched_movie(movie, seen) or based_on_tv(movie) or movie.get("belongs_to_collection"):
                continue
            crew = [p for p in movie.get("credits", {}).get("crew", []) if p.get("job") == "Director"]
            ids = {str(p["id"]) for p in crew}
            new = [g["name"] for g in movie.get("genres", []) if g["name"] not in genres]
            if not ids or ids & directors:
                continue
            results.append((movie, ", ".join(p["name"] for p in crew), ids, new))
        if len(results) >= 8 or page >= data.get("total_pages", 1):
            break
    picks = []
    for movie, names, ids, new in sorted(results, key=lambda item: not item[3]):
        if ids & directors:
            continue
        directors = directors | ids
        genre = next((g for g in new if g not in genres), None)
        if genre:
            genres.add(genre)
        reason = f"Explore {genre.lower()} with {names}" if genre else f"Discover director {names}"
        picks.append((movie, reason))
        if len(picks) == 5:
            break
    return picks


@st.cache_data(scope="session", max_entries=2, ttl=3600, show_spinner=False)
def classic_picks(watched, directors, dismissed, genres, _api_key):
    return blind_spots(lambda path, **kw: tmdb_get(path, _api_key, **kw), watched, directors, dismissed, genres)


def show_blind_spots(films, profile, api_key, feedback_key):
    dismissed = read_feedback(feedback_key)
    genres = films["Genres"].dropna().astype(str).str.split(", ").explode()
    try:
        with loading_films("Checking classic films…"):
            picks = classic_picks(profile["watched"], set(cached_rankings(films, "Directors").index),
                                  dismissed, set(genres), api_key)
    except MetadataError:
        st.caption("Cinema blind spots are temporarily unavailable.")
        return
    if picks:
        st.caption("Unseen classics from directors you haven’t explored.")
        st.html(poster_grid([poster_tile(movie_label(m), m.get("poster_path"),
                                         f'<div class="poster-stats"><b>TMDB {m["vote_average"]:.1f}/10</b>{escape(reason)}</div>',
                                         film_url(m["id"])) for m, reason in picks]))
    else:
        st.info("No unseen classics matched this profile.")
