import json
from datetime import date
from functools import partial
from html import escape
from random import choice

import pandas as pd
import pycountry
import streamlit as st

from ui.saved_profile_ui import require_current_profile
from ui.wrapped_story import optional_handle, poster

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
    draw_line,
    png_bytes,
    story_canvas,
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
    atlas = json.loads((DATA_DIR / "countries-110m.json").read_text())
    for shape in atlas["objects"]["countries"]["geometries"]:
        if "id" not in shape:
            shape["id"] = {"Kosovo": "XK", "Somaliland": "706", "N. Cyprus": "196"}[shape["properties"]["name"]]
    return atlas


CONTINENTS = {
    "Africa": "DZ AO BJ BW BF BI CV CM CF TD KM CG CD CI DJ EG GQ ER SZ ET GA GM GH GN GW KE LS LR LY MG MW ML MR MU YT MA MZ NA NE NG RE RW SH ST SN SC SL SO ZA SS SD TZ TG TN UG EH ZM ZW IO",
    "Asia": "AF AM AZ BH BD BT BN KH CN CY GE HK IN ID IR IQ IL JP JO KZ KW KG LA LB MO MY MV MN MM NP KP OM PK PS PH QA SA SG KR LK SY TW TJ TH TL TR TM AE UZ VN YE",
    "Europe": "AL AD AT AX BY BE BA BG HR CZ DK EE FO FI FR DE GI GR GG VA HU IS IE IM IT JE XK LV LI LT LU MT MD MC ME NL MK NO PL PT RO RU SM RS SK SI ES SJ SE CH UA GB",
    "North America": "AI AG AW BS BB BZ BM BQ VG CA KY CR CU CW DM DO SV GL GD GP GT HT HN JM MQ MX MS NI PA PR BL KN LC MF PM VC SX TT TC US VI",
    "South America": "AR BO BR CL CO EC FK GF GY PY PE SR UY VE",
    "Oceania": "AS AU CX CC CK FJ PF GU KI MH FM NR NC NZ NU NF MP PW PG PN WS SB TK TO TV UM VU WF",
    "Antarctica": "AQ BV TF HM GS",
}
ATLAS_CODES = {c.alpha_2: c.numeric for c in pycountry.countries}
ATLAS_CODES["XK"] = "XK"
MAP_COUNTRIES = {value: code for code, value in ATLAS_CODES.items()}


def choose_country(picker, code, search=False):
    st.session_state[picker] = code
    if search:
        st.session_state["world_search"] = picker


def country_map(stats, palette, picker):
    with st.container(horizontal=True, vertical_alignment="center"):
        mode = st.selectbox("Map shading", ["Most watched", "Highest rated", "Unexplored"], width=200,
                            label_visibility="collapsed")
        st.caption("Select a country on the map to explore it.")
    selected = st.session_state.get(picker, stats.Films.idxmax())
    key = f"map_{picker}_{selected}"

    def map_click():
        points = st.session_state[key].selection.place
        if points:
            code = MAP_COUNTRIES.get(points[0]["id"])
            if code:
                choose_country(picker, code)

    values = [{"id": ATLAS_CODES[code], "Films": int(row.Films), "Rated": int(row.Rated),
               "Average": round(row.Average, 2) if row.Rated else None}
              for code, row in stats.iterrows() if code in ATLAS_CODES]
    if mode == "Unexplored":
        condition = {"test": "datum.Films === 0 && datum.id != null", "value": palette.accent}
    else:
        ratings = mode == "Highest rated"
        condition = {"test": "datum.Rated >= 3" if ratings else "datum.Films > 0",
                     "field": "Average" if ratings else "Films", "type": "quantitative",
                     "scale": {"type": "linear" if ratings else "sqrt",
                               "domain": [0, 5 if ratings else int(stats.Films.max())],
                               "range": [palette.line, palette.accent]},
                     "legend": {"orient": "bottom", "format": ".1f" if ratings else "d"}}
        if ratings:
            st.caption("Countries with at least 3 ratings" if stats.Rated.ge(3).any() else "No countries have 3 ratings yet.")
    st.vega_lite_chart(spec={
        "height": 410, "projection": {"type": "equalEarth"},
        "data": {"values": boundaries(), "format": {"type": "topojson", "feature": "countries"}},
        "transform": [{"lookup": "id", "from": {"data": {"values": values}, "key": "id",
                                                "fields": ["Films", "Rated", "Average"]}},
                      {"calculate": "datum.Films || 0", "as": "Films"}],
        "mark": {"type": "geoshape", "invalid": None, "stroke": palette.background, "cursor": "pointer"},
        "params": [{"name": "place", "select": {"type": "point", "fields": ["id"], "toggle": False}}],
        "encoding": {
            "color": {"condition": condition, "value": palette.panel},
            "strokeWidth": {"condition": {"test": {"field": "id", "equal": ATLAS_CODES.get(selected)}, "value": 2}, "value": 0.5},
            "tooltip": [{"field": "properties.name", "type": "nominal", "title": "Country"}] +
                       [{"field": k, "type": "quantitative"} for k in ("Films", "Rated", "Average")],
        },
    }, width="stretch", key=key, on_select=map_click, selection_mode="place")


def world_png(countries, films, handle, palette):
    image, draw = story_canvas(palette)
    line = partial(draw_line, draw)
    line(75, 330, "World Cinema", 104, 930, "#eef3f7")
    line(80, 435, f"{len(countries)} countries explored", 46, 650, palette.accent)
    if handle:
        line(1000, 435, handle, 34, 285, "#eef3f7", "rm")
    atlas = boundaries()
    arcs = []
    for arc in atlas["arcs"]:
        x = y = 0
        points = []
        for dx, dy in arc:
            x += dx
            y += dy
            lon, lat = (v * scale + offset for v, scale, offset in
                        zip((x, y), atlas["transform"]["scale"], atlas["transform"]["translate"]))
            points.append((540 + lon * 2.8, 780 - lat * 2.8))
        arcs.append(points)
    for shape in atlas["objects"]["countries"]["geometries"]:
        code = MAP_COUNTRIES.get(shape["id"])
        color = palette.accent if code in countries.index else palette.line
        polygons = shape["arcs"] if shape["type"] == "MultiPolygon" else [shape["arcs"]]
        for polygon in polygons:
            points = [p for i in polygon[0] for p in (arcs[i] if i >= 0 else reversed(arcs[~i]))]
            if code != "AQ" and max(x for x, _ in points) - min(x for x, _ in points) > 600:
                east = sum(x for x, _ in points) / len(points) > 540
                points = [(x + 1008 if east and x < 100 else x - 1008 if not east and x > 980 else x, y)
                          for x, y in points]
            draw.polygon(points, fill=color, outline=palette.background)
    ranked = countries[countries.Rated >= 3].sort_values(["Average", "Rated"], ascending=False)
    by_rating = not ranked.empty
    line(80, 1090, "HIGHEST RATED" if by_rating else "MOST WATCHED", 32, 910, palette.accent)
    if not by_rating:
        ranked = countries.sort_values("Films", ascending=False)
    for i, row in enumerate(ranked.head(3).itertuples()):
        line(80, 1160 + i * 60, row.Name, 40, 690, "#eef3f7")
        value = f"{row.Average:.2f} / 5" if by_rating else f"{row.Films} films"
        line(1000, 1160 + i * 60, value, 38, 200, palette.accent, "rm")
    for i, row in enumerate(films.itertuples()):
        x = 540 + (2 * i - len(films) + 1) * 155
        art = poster(row.Poster_URL)
        if art:
            image.paste(art.resize((216, 324)), (x - 108, 1340))
        line(x, 1700 if art else 1510, row.Name, 27, 290, "#eef3f7", "mm")
    return png_bytes(image)


@st.dialog("Share World Cinema")
def share_world(countries, films, username):
    require_current_profile()
    handle = optional_handle(username, f"world_username_{username}")
    picks = films.dropna(subset=["Countries", "Poster_URL"]).sort_values("Rating", ascending=False).head(3)
    png = world_png(countries, picks, handle, selected_palette())
    st.image(png, width=340)
    st.download_button("Download PNG", png, file_name="world-cinema.png", mime="image/png", on_click="ignore")


def world_rankings(films, countries, picker):
    left, right = st.columns(2)
    with left, st.container(key="world_ranks"):
        st.subheader("Country rankings")
        with st.container(horizontal=True, vertical_alignment="center"):
            by_rating = st.selectbox("Rank by", ["Films watched", "Average rating"], width=175,
                                     label_visibility="collapsed") == "Average rating"
            favorites = st.checkbox("Favorites only · 4 stars and up", key="taste_country_favorites")
        pool = films[films.Rating >= 4] if favorites else films
        stats = cached_rankings(pool, "Countries") if favorites else countries
        if by_rating:
            stats = stats[stats.Rated >= 3]
        stats = stats.sort_values(["Average" if by_rating else "Films", "Rated"], ascending=False)
        if stats.empty:
            st.caption("Average rating requires three ratings per country." if by_rating else "No favorites yet.")
        show_all = len(stats) > 8 and st.toggle("Show all", key="world_all")
        for code, row in (stats if show_all else stats.head(8)).iterrows():
            if code not in COUNTRIES:
                continue
            flag = "".join(chr(127397 + ord(c)) for c in code)
            score = f"{row.Average:.2f} ★" if row.Rated else "Unrated"
            share = f"{row.Films / len(pool):.0%}" if row.Films * 100 >= len(pool) else "<1%"
            label = f"{flag} **{row.Name}** · {row.Films} {'film' if row.Films == 1 else 'films'} · {share} · {score}"
            st.button(label, key=f"rank_{code}", width="stretch", on_click=choose_country, args=(picker, code))
    with right:
        st.subheader("Continental coverage")
        for name, codes in CONTINENTS.items():
            members = codes.split()
            count = len(countries.index.intersection(members))
            if name != "Antarctica" or count:
                st.progress(count / len(members), text=f"{name} · {count} of {len(members)}")


def discovery_options(films, countries, selected):
    options = {}
    favorites = films[films.Rating >= 4]
    pairs = favorites[["Countries", "Genres"]].dropna().copy()
    if not pairs.empty:
        pairs["Genres"] = pairs.Genres.str.split(", ")
        pairs["Countries"] = pairs.Countries.str.split(",")
        counts = pairs.explode("Countries").explode("Genres").value_counts()
        for (code, genre), count in counts.items():
            if count >= 2 and code in COUNTRIES and code != selected:
                options[code] = f"{count} {genre.lower()} favorites from here"
                break
    rare = countries[(countries.Films <= 5) & (countries.Average >= 4)].sort_values("Average", ascending=False)
    for code, row in rare.iterrows():
        if code in COUNTRIES and code != selected and code not in options:
            options[code] = f"Revisit · {row.Average:.2f} ★ across {row.Rated} rated"
            break
    for code in STARTERS:
        if len(options) == 3:
            break
        if code not in countries.index and code != selected and code not in options:
            options[code] = "New to you · Explore acclaimed films"
    return options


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
    initial = countries.Films.idxmax() if "Films" in countries and not countries.empty else "JP"
    if st.session_state.get(picker) not in COUNTRIES:
        st.session_state[picker] = initial if initial in COUNTRIES else "JP"

    def surprise():
        choices = [code for code in fresh if code != st.session_state.get(picker)]
        choose_country(picker, choice(choices), True)

    def label(code):
        return COUNTRIES[code] if code in countries.index else f"{COUNTRIES[code]} · New"

    with st.container(border=True):
        st.subheader("Country spotlight")
        country = st.selectbox("Country", options, help="New means no watched films from that country.",
                               format_func=label, key=picker, label_visibility="collapsed")
        if films is not None and country in countries.index:
            subset = films[films.Countries.fillna("").str.split(",").map(lambda codes: country in codes)]
            row = countries.loc[country]
            avg = f"{row.Average:.2f} ★" if row.Rated else "Unrated"
            metrics = [("Films watched", len(subset)), ("Average rating", avg),
                       ("Favorites", int((subset.Rating >= 4).sum())),
                       ("Directors discovered", len(cached_rankings(subset, "Directors")))]
            st.html(summary_cards([f"<section>{label}<strong>{value}</strong></section>"
                                   for label, value in metrics], "world-spotlight"))
            top = subset.dropna(subset=["Rating"]).sort_values("Rating", ascending=False).head(6)
            if not top.empty:
                st.html(poster_grid([rated_tile(row) for row in top.itertuples()], ranked=True))
        if not api_key:
            return
        key = f"world_{context}_{country}"
        cache = pool_cache(st.session_state, "world_cache")
        find, random_pick = st.columns(2) if any(c != country for c in fresh) else (st.container(), None)
        with find:
            submitted = lookup_button(f"Find films from {COUNTRIES[country]}", cache, key)
        if random_pick:
            random_pick.button("Surprise me with a new country", on_click=surprise, width="stretch")
    dismissed = read_feedback(feedback_key)
    if st.session_state.pop("world_search", None) == picker or submitted:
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


def render_world_cinema(films, profile, context, api_key, feedback_key, handle=None):
    if films.empty:
        st.info("Add watched films to your export to see the countries you’ve explored.")
        return
    countries = cached_rankings(films, "Countries")
    picker = f"world_country_{context}"
    if not countries.empty:
        most = countries.sort_values(["Films", "Rated"], ascending=False).iloc[0]
        highlights = [f"<section>Countries explored<strong>{len(countries)}</strong></section>",
                      f"<section>Most watched<strong>{escape(most.Name)}</strong>{int(most.Films)} films</section>"]
        eligible = countries[countries.Rated >= 3]
        if not eligible.empty:
            best = eligible.sort_values(["Average", "Rated"], ascending=False).iloc[0]
            highlights.append(f"<section>Highest rated<strong>{escape(best.Name)}</strong>{best.Average:.2f} ★ · {int(best.Rated)} rated</section>")
        st.html(summary_cards(highlights, "world-highlights"))
        if st.button("Share World Cinema"):
            share_world(countries, films, handle)
        country_map(countries, selected_palette(), picker)
    country_picker(countries, profile, context, api_key, feedback_key, films)
    if not countries.empty:
        world_rankings(films, countries, picker)
    if api_key:
        options = discovery_options(films, countries, st.session_state[picker])
        if options:
            st.subheader("Where to explore next")
            for col, (code, reason) in zip(st.columns(len(options)), options.items()):
                col.button(f"**{COUNTRIES[code]}**  \n{reason}", key=f"explore_{code}", width="stretch",
                           on_click=choose_country, args=(picker, code, True))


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
    with st.container(horizontal=True, vertical_alignment="center"):
        sort = st.selectbox("Rank by", ["Films watched", "Average rating"], key="taste_sort",
                            label_visibility="collapsed", width=175)
        favorites = st.checkbox("Favorites only · 4 stars and up", key="taste_favorites")
    stats = cached_rankings(films[films.Rating >= 4], role) if favorites else all_stats
    return leaderboard(stats, role[:-1], sort == "Average rating",
                       people_key=f"taste_{role[:-1].lower()}", api_key=api_key)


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
