import re

import streamlit as st

from movie_metadata import MetadataError, matching_movies, parallel_lookup, rated_movie, tmdb_get
from recommendation_ui import movie_card
from recommendations import confidence, features, movie_age_rating, watched_index, watched_movie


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


def traits(movie):
    return {group: dict(values) for group, values in features(movie).items()
            if group in ("directors", "cast", "genres")}


def community_rating(movie):
    score = movie.get("vote_average")
    if (movie.get("vote_count") or 0) >= 50 and score and 0 < score <= 10:
        return score / 2
    return None


def match_history(ratings, get):
    def lookup(film):
        return rated_movie(film["title"], film["year"], get)

    history = {}
    for film, movie in zip(ratings, parallel_lookup(lookup, ratings)):
        if movie:
            history.setdefault(movie["id"], (film["title"], film["rating"], traits(movie), community_rating(movie)))
    return history


def predict_rating(movie, history):
    target = traits(movie)
    total = weighted_ratings = 0
    count = 0
    ratings = []
    differences = []
    closest = None
    reasons = []
    for identifier, (title, rating, other, community) in history.items():
        if identifier == movie["id"]:
            reasons.append(f"You rated this film {rating:g} ★. That rating is excluded from the prediction.")
            continue
        ratings.append(rating)
        if community is not None:
            differences.append(rating - community)
        shared = {group: values.keys() & other[group].keys() for group, values in target.items()}
        if not any(shared.values()):
            continue
        genres = target["genres"].keys() | other["genres"].keys()
        weight = (len(shared["genres"]) / max(1, len(genres))) ** 2
        weight += 3 * bool(shared["directors"]) + 1.5 * len(shared["cast"])
        count += 1
        total += weight
        weighted_ratings += weight * rating
        if closest is None or weight > closest[0]:
            group = next(key for key in ("directors", "cast", "genres") if shared[key])
            names = ", ".join(sorted(target[group][key] for key in shared[group]))
            link = {"directors": "Directed by", "cast": "Featuring", "genres": "Shared genres"}[group]
            closest = weight, f"{link} {names} · You rated {title} {rating:g} ★."
    if not count:
        if not history:
            return None, ["No ratings matched TMDB yet. A prediction needs ratings for other films."]
        return None, reasons + ["No other rated films share a director, lead cast member or genre with this film yet."]
    average = sum(ratings) / len(ratings)
    estimate = (weighted_ratings + 2 * average) / (total + 2)
    community = community_rating(movie)
    if community is not None and len(differences) >= 5:
        adjusted = community + sum(differences) / len(differences)
        estimate = 0.2 * estimate + 0.8 * min(5, max(0.5, adjusted))
        reasons.append("Uses TMDB’s average adjusted for how you usually rate films.")
    prediction = int(estimate * 2 + 0.5) / 2
    noun = "film" if count == 1 else "films"
    reasons.append(closest[1])
    reasons.append(f"{confidence(count)} confidence based on {count} related {noun}.")
    return prediction, reasons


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
        movie = get(f"movie/{movie_id}", append_to_response="credits,alternative_titles,keywords,release_dates")
        cached = st.session_state.get("prediction_history")
        if not cached or cached[0] != context:
            with st.spinner("Comparing your ratings…"):
                cached = (context, match_history(profile["rated"], get))
                st.session_state["prediction_history"] = cached
        prediction, reasons = predict_rating(movie, cached[1])
        if movie_id not in cached[1]:
            if watched_movie(movie, watched_index(profile["watched"])):
                reasons.insert(0, "Already watched.")
            elif watched_movie(movie, watched_index(profile["watchlist"])):
                reasons.insert(0, "On your watchlist.")
        movie = {**movie, "age_rating": movie_age_rating(movie)[1], "reasons": reasons}
        region = st.session_state.get("preferred_streaming", {}).get("region")
        card = movie_card(movie, None, api_key, region, prediction=prediction)
        st.html(f'<div class="search-result">{card}</div>')
        if prediction is not None:
            st.caption("Similar films are weighted by director, cast and genre. When available, the adjusted TMDB score accounts for 80% of the prediction.")
    except MetadataError as error:
        st.warning(str(error))
