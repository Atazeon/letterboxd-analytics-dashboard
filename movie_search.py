import re

import streamlit as st

from movie_metadata import MetadataError, matching_movies, tmdb_get
from recommendation_ui import movie_card, prediction_history
from recommendations import predict_rating, movie_age_rating, watched_index, watched_movie


def search_movies(query, get):
    match = re.fullmatch(r"(.+?)\s*\((\d{4})\)", query)
    title = match[1] if match else query
    results = [m for m in get("search/movie", query=title).get("results", []) if m.get("title") and m.get("id")]
    if match:
        matches = matching_movies(title, int(match[2]), results, get)
        if matches:
            return matches
        return [m for m in get("search/movie", query=title, primary_release_year=match[2]).get("results", [])
                if m.get("title") and m.get("id")]
    return results


def movie_label(movie):
    year = (movie.get("release_date") or "")[:4]
    label = f"{movie['title']} ({year})" if year else movie["title"]
    return f"{label} · {movie['runtime']} min" if movie.get("runtime") else label


def predicted_card(movie_id, profile, context, api_key, get, series=None):
    movie = get(f"movie/{movie_id}", append_to_response="credits,alternative_titles,keywords,release_dates")
    history = prediction_history(profile, context, get)
    prediction = predict_rating(movie, history)
    reasons = prediction.reasons
    if series:
        reasons = [f"Next in {series}."]
    elif movie_id not in history:
        if watched_movie(movie, watched_index(profile["watched"])):
            reasons.insert(0, "Already watched.")
        elif watched_movie(movie, watched_index(profile["watchlist"])):
            reasons.insert(0, "On your watchlist.")
    movie = {**movie, "age_rating": movie_age_rating(movie)[1], "reasons": reasons}
    region = st.session_state.get("recommendation_watch_region") or st.session_state.get("preferred_streaming", {}).get("region")
    return movie_card(movie, None, api_key, region, prediction=prediction), prediction.stars


@st.fragment
def render_movie_search(profile, context, api_key):
    def get(path, **params):
        return tmdb_get(path, api_key, **params)

    with st.form(f"movie_search_{context}"):
        st.markdown("**Search for a movie**")
        field, button = st.columns([4, 1], vertical_alignment="bottom")
        query = field.text_input("Movie title", key=f"search_title_{context}", placeholder="Try Dune or Dune (1984)", label_visibility="collapsed").strip()
        submitted = button.form_submit_button("Search", width="stretch")
        st.caption("See what you might rate a film based on your past ratings.")
    if submitted:
        st.session_state["movie_query"] = (context, query)
    saved = st.session_state.get("movie_query")
    if not saved or saved[0] != context:
        return
    query = saved[1]
    if not query:
        st.info("Enter a movie title to search.")
        return
    if not api_key:
        st.warning("Movie search needs a TMDB connection.")
        return
    try:
        results = search_movies(query, get)
        if not results:
            st.info("No films found. Check the spelling or try a different title.")
            return
        options = {m["id"]: movie_label(m) for m in results}
        movie_id = next(iter(options))
        if len(options) > 1:
            movie_id = st.selectbox("Search results", list(options), format_func=options.get, key=f"result_{context}_{query}")
        card, prediction = predicted_card(movie_id, profile, context, api_key, get)
        st.html(f'<div class="search-result">{card}</div>')
        if prediction is not None:
            st.caption("Your ratings for films with similar themes help refine the estimate based on directors, cast and genres.")
    except MetadataError as error:
        st.warning(str(error))
