from datetime import date
import json
from html import escape
from random import choice
from pathlib import Path

import pandas as pd
import pycountry
import streamlit as st

from movie_metadata import CANDIDATE_FIELDS, MetadataError, parallel_lookup, tmdb_get
from movie_search import filmography, movie_label
from presentation import film_url, poster_grid, poster_limit, poster_tile, share_highlights, summary_cards
from recommendation_feedback import read_feedback
from recommendation_ui import lookup_button, lookup_failed, progress_reporter, render_movie_batches
from recommendations import based_on_tv, recommend, watched_index, watched_movie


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


def leaderboard(stats, label, by_rating):
    ranked = stats[stats.Rated >= 3] if by_rating else stats
    if ranked.empty:
        st.caption("No qualifying credits yet.")
        return ranked
    order = ["Average", "Rated", "Name"] if by_rating else ["Films", "Rated", "Name"]
    ranked = ranked.sort_values(order, ascending=[False, False, True])
    metric = "Average" if by_rating else "Films"
    bar = st.column_config.ProgressColumn(min_value=0, max_value=5 if by_rating else int(ranked.Films.max()),
                                          format="%.2f ★" if by_rating else "%d")
    st.dataframe(ranked.rename(columns={"Name": label}), hide_index=True, width="stretch",
                 column_config={label: st.column_config.TextColumn(width="small"),
                                "Average": st.column_config.NumberColumn(format="%.2f ★"), metric: bar})
    return ranked


@st.cache_data
def boundaries():
    return json.loads(Path(__file__).with_name("data").joinpath("countries-110m.json").read_text())


def country_map(stats):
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
                                        "scale": {"type": "sqrt", "range": ["#287772", "#87f8c8"]},
                                        "legend": {"orient": "bottom"}}, "value": "#364553"},
                "strokeWidth": {"condition": {"param": "hover", "empty": False, "value": 2}, "value": 0.5},
                "tooltip": [{"field": "properties.name", "type": "nominal", "title": "Country"}] +
                           [{"field": k, "type": "quantitative"} for k in ("Films", "Rated", "Average")],
            },
        }],
    }, width="stretch")


def country_picker(countries, profile, context, api_key, feedback_key):
    options = sorted(COUNTRIES, key=COUNTRIES.get)
    fresh = [code for code in STARTERS if code not in countries.index]
    picker = f"world_country_{context}"

    def surprise():
        choices = [code for code in fresh if code != st.session_state.get(picker)]
        st.session_state[picker] = choice(choices)
        st.session_state["world_search"] = True

    def label(code):
        return COUNTRIES[code] if code in countries.index else f"{COUNTRIES[code]} · New"

    with st.container(border=True):
        st.markdown("**Explore a country**")
        country = st.selectbox("Country", options, help="New means no watched films from that country.", index=options.index(fresh[0] if fresh else "JP"),
                               format_func=label, key=picker, label_visibility="collapsed")
        key = f"world_{context}_{country}"
        cache = st.session_state.setdefault("world_cache", {})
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
        return
    st.subheader("World cinema", anchor=False)
    countries = rankings(films, "Countries")
    if not countries.empty:
        most = countries.sort_values(["Films", "Rated"], ascending=False).iloc[0]
        highlights = [f"<section>Countries explored<strong>{len(countries)}</strong></section>",
                      f"<section>Most watched<strong>{escape(most.Name)}</strong>{int(most.Films)} films</section>"]
        eligible = countries[countries.Rated >= 3]
        if not eligible.empty:
            best = eligible.sort_values(["Average", "Rated"], ascending=False).iloc[0]
            highlights.append(f"<section>Highest rated<strong>{escape(best.Name)}</strong>{best.Average:.2f} ★ · {int(best.Rated)} rated</section>")
        st.html(summary_cards(highlights, "world-highlights"))
        country_map(countries)
    if api_key:
        country_picker(countries, profile, context, api_key, feedback_key)

    st.subheader("Your rankings", anchor=False)
    st.session_state.setdefault("taste_sort", "Films watched")
    st.session_state.setdefault("taste_role", "Countries")
    role = st.segmented_control("Rankings", ["Countries", "Directors", "Actors"], key="taste_role",
                                label_visibility="collapsed", width="stretch", required=True)
    order, filter_col = st.columns(2, vertical_alignment="center")
    sort = order.segmented_control("Rank by", ["Films watched", "Average rating"], key="taste_sort",
                                   label_visibility="collapsed", required=True)
    favorites = filter_col.checkbox("Favorites only · 4 stars and up", key="taste_favorites")
    selected = films[films["Rating"].ge(4)] if favorites else films
    stats = countries if role == "Countries" and not favorites else rankings(selected, role)
    if sort == "Average rating":
        st.caption("Includes only entries with at least three rated films.")
    ranked = leaderboard(stats, "Country" if role == "Countries" else role[:-1], sort == "Average rating")
    if role == "Directors":
        if not ranked.empty and st.button("Share director rankings"):
            rows = [(f"{i}. {r.Name}", f"{r.Films} {'film' if r.Films == 1 else 'films'}" + (f" · {r.Average:.2f} ★" if r.Rated else ""))
                    for i, r in enumerate(ranked.head(5).itertuples(), 1)]
            share_highlights("Favorite directors" if favorites else "Director rankings", rows, "directors.png")
        if api_key:
            director_tracker(rankings(films, role) if favorites else stats, profile, api_key)


def director_progress(credits, watched, today):
    seen = watched_index(watched)
    released = [m for m in filmography(credits) if "Director" in m["roles"] and
                m.get("release_date") and m["release_date"] <= today]
    return [(movie, watched_movie(movie, seen)) for movie in released]


def director_tracker(stats, profile, api_key):
    if stats.empty:
        return
    st.subheader("Director completion", anchor=False)
    directors = stats.sort_values(["Films", "Name"], ascending=[False, True])
    person = st.selectbox("Director", list(directors.index), index=None, format_func=directors.Name.get,
                          placeholder="Choose a director", key="taste_director")
    if person is None:
        return
    try:
        credits = tmdb_get(f"person/{person}/movie_credits", api_key)
    except MetadataError as error:
        st.warning(str(error))
        return
    films = director_progress(credits, profile["watched"], date.today().isoformat())
    if not films:
        st.caption("No released directing credits found.")
        return
    count = sum(seen for _, seen in films)
    st.progress(count / len(films), text=f"{count} of {len(films)} released films watched · {count/len(films):.0%}")
    show = st.radio("Directing credits", ["Unwatched", "Watched"], index=int(count == len(films)),
                    horizontal=True, label_visibility="collapsed", key=f"director_view_{person}")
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


def show_blind_spots(films, profile, api_key, feedback_key):
    dismissed = read_feedback(feedback_key)
    genres = films["Genres"].dropna().astype(str).str.split(", ").explode()
    try:
        with st.spinner("Checking classic films…"):
            picks = blind_spots(lambda path, **kw: tmdb_get(path, api_key, **kw), profile["watched"],
                                set(rankings(films, "Directors").index), dismissed, genres)
    except MetadataError:
        st.caption("Cinema blind spots are temporarily unavailable.")
        return
    if picks:
        st.subheader("Cinema blind spots", anchor=False,
                     help="Classics with at least 3,000 TMDB votes by directors outside your matched library.")
        st.html(poster_grid([poster_tile(movie_label(m), m.get("poster_path"),
                                         f'<div class="poster-stats"><b>TMDB {m["vote_average"]:.1f}/10</b>{escape(reason)}</div>',
                                         film_url(m["id"])) for m, reason in picks]))
