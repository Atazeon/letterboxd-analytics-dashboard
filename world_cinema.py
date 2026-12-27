import json
from pathlib import Path

import pandas as pd
import pycountry
import streamlit as st

from movie_metadata import MetadataError, tmdb_get
from recommendation_feedback import read_feedback
from recommendation_ui import lookup_button, lookup_failed, progress_reporter, render_movie_batches
from recommendations import recommend


COUNTRIES = {c.alpha_2: getattr(c, "common_name", c.name) for c in pycountry.countries}
COUNTRIES.update(GB="United Kingdom", US="United States", KR="South Korea", TW="Taiwan", RU="Russia", XK="Kosovo")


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
    st.dataframe(ranked.rename(columns={"Name": label}), hide_index=True, width="stretch",
                 column_config={"Average": st.column_config.NumberColumn(format="%.2f ★")})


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


def render_world_cinema(films, profile, context, api_key, feedback_key):
    if films.empty:
        return
    st.markdown("**World cinema**")
    countries = rankings(films, "Countries")
    if not countries.empty:
        country_map(countries)
    st.markdown("**Leaderboards**")
    order, credits = st.columns(2)
    st.session_state.setdefault("taste_sort", "Films watched")
    st.session_state.setdefault("taste_role", "Directors")
    sort = order.segmented_control("Rank by", ["Films watched", "Average rating"], key="taste_sort", required=True)
    role = credits.segmented_control("Credits", ["Directors", "Actors"], key="taste_role", required=True)
    favorites = st.checkbox("Favorites only · 4 stars and up", key="taste_favorites")
    selected = films[films["Rating"].ge(4)] if favorites else films
    if sort == "Average rating":
        st.caption("At least three rated films per country, director or actor in this selection.")
    country_table, people_table = st.columns(2)
    with country_table:
        leaderboard(rankings(selected, "Countries") if favorites else countries, "Country", sort == "Average rating")
    with people_table:
        leaderboard(rankings(selected, role), role[:-1], sort == "Average rating")
    if not api_key or countries.empty or not profile["rated"]:
        return
    options = sorted(COUNTRIES.keys() - set(countries.index), key=COUNTRIES.get)
    if not options:
        return
    country = st.selectbox("Discover films from a new country", options, index=None,
                           format_func=COUNTRIES.get, placeholder="Search countries", key=f"world_{context}")
    if not country:
        return
    key = f"world_{context}_{country}"
    dismissed = read_feedback(feedback_key)
    cache = st.session_state.setdefault("world_cache", {})
    if lookup_button(f"Find films from {COUNTRIES[country]}", cache, key):
        progress = st.progress(0, text="Finding films…")
        try:
            result = recommend(profile, lambda path, **kw: tmdb_get(path, api_key, **kw),
                               cache=cache, candidate_pool=True, country=country, dismissed_ids=dismissed,
                               progress=progress_reporter(progress))
            cache.pop("failed", None)
            st.session_state["world_picks"] = {"key": key, "result": result}
        except MetadataError as error:
            lookup_failed(cache, key, error)
        finally:
            progress.empty()
    saved = st.session_state.get("world_picks", {})
    if saved.get("key") == key:
        render_movie_batches(saved, profile["watched"], api_key, key, feedback_key, dismissed=dismissed)
