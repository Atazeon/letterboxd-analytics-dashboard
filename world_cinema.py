import json
from html import escape
from random import choice
from pathlib import Path

import pandas as pd
import pycountry
import streamlit as st

from movie_metadata import MetadataError, tmdb_get
from presentation import summary_cards
from recommendation_feedback import read_feedback
from recommendation_ui import lookup_button, lookup_failed, progress_reporter, render_movie_batches
from recommendations import recommend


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
        return
    order = ["Average", "Rated", "Name"] if by_rating else ["Films", "Rated", "Name"]
    ranked = ranked.sort_values(order, ascending=[False, False, True])
    metric = "Average" if by_rating else "Films"
    bar = st.column_config.ProgressColumn(min_value=0, max_value=5 if by_rating else int(ranked.Films.max()),
                                          format="%.2f ★" if by_rating else "%d")
    st.dataframe(ranked.rename(columns={"Name": label}), hide_index=True, width="stretch",
                 column_config={label: st.column_config.TextColumn(width="small"),
                                "Average": st.column_config.NumberColumn(format="%.2f ★"), metric: bar})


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
        st.caption("Countries marked New are outside your watched library. Picks start with your taste, then popular and highly rated films.")
        country = st.selectbox("Country", options, index=options.index(fresh[0] if fresh else "JP"),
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
    leaderboard(stats, "Country" if role == "Countries" else role[:-1], sort == "Average rating")
