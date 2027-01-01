import streamlit as st

from ui.diary_insights import (
    cached_breakdown,
    render_cinema_personality,
    render_evolution,
    render_taste,
)
from ui.library import library_state, load_details
from ui.people import render_people
from ui.world_cinema import render_world_cinema

FIELDS = {
    "Preferences": ["Genres", "Runtime", "Language", "Poster_URL"],
    "Personality": ["Genres", "Runtime", "Poster_URL", "TMDB_Rating", "Countries", "Directors", "Keywords", "Votes", "Collection", "Language"],
    "World Cinema": ["Countries", "Poster_URL", "Directors", "Genres"],
    "Evolution": ["Poster_URL", "TMDB_Rating", "Genres", "Directors"],
}


def render_taste_page(page, df, profile, matches, context, api_key, feedback_key, handle):
    state = library_state(df, profile, matches, context)
    if page == "People":
        st.session_state.setdefault("taste_role", "Directors")
        role = st.segmented_control("Credits", ["Directors", "Actors"], required=True,
                                    key="taste_role", label_visibility="collapsed", width="stretch")
        required = ["Directors", "Actors", "Poster_URL"]
    else:
        required = FIELDS[page]
    films = load_details(state, matches, api_key, required)
    if page in ("Preferences", "Personality"):
        preferences = cached_breakdown(films[["Rating", "Genres", "Year", "Runtime", "Language"]])
    if page == "Personality":
        render_cinema_personality(films, handle, preferences)
    elif page == "Preferences":
        render_taste(films, preferences)
    elif page == "World Cinema":
        render_world_cinema(films, profile, context, api_key, feedback_key, handle)
    elif page == "People":
        render_people(films, profile, api_key, role, context, handle, feedback_key)
    elif page == "Evolution":
        render_evolution(diary=state["entries"], films=films, profile=profile, context=context, api_key=api_key)
