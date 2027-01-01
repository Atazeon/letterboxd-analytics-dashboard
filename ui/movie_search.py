import re

import pandas as pd
import streamlit as st

from ui.saved_profile_ui import require_current_profile

from core.movie_metadata import MetadataError, film_key, movie_names, title_key, matching_movies, tmdb_get
from ui.recommendation_ui import movie_card, prediction_history
from core.recommendations import predict_rating, movie_age_rating, watched_index, watched_movie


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


def viewing_history(movie, profile, diary):
    release = (movie.get("release_date") or "")[:4]
    names = movie_names(movie)
    matches = {**profile.get("_matched_ids", {}), **profile.get("matches", {})}
    for entry in profile.get("rated", []) + profile.get("watched", []):
        if entry.get("tmdb_id"):
            matches.setdefault(film_key(entry["title"], entry["year"]), entry["tmdb_id"])

    def same(name, year):
        if pd.isna(year):
            return False
        mid = matches.get(film_key(name, int(year)))
        return mid == movie["id"] if mid else release.isdigit() and int(year) == int(release) and title_key(name) in names

    entries = []
    if diary is not None and not diary.empty:
        dated = diary.dropna(subset=["Watched Date"]).sort_values("Watched Date", ascending=False, kind="stable")
        for name, year, day, rating in dated[["Name", "Year", "Watched Date", "Rating"]].itertuples(index=False, name=None):
            if same(name, year):
                entries.append(f"{day:%b %d, %Y}" + (f" · {rating:g} ★" if pd.notna(rating) else ""))
    rating = next((film.get("rating") for film in profile.get("rated", [])
                   if same(film["title"], film["year"])), None)
    return rating, entries


def predicted_card(movie_id, profile, context, api_key, get, diary=None):
    movie = get(f"movie/{movie_id}", append_to_response="credits,alternative_titles,keywords,release_dates")
    history = prediction_history(profile, context, get)
    prediction = predict_rating(movie, history)
    reasons = prediction.reasons
    rating, viewings = viewing_history(movie, profile, diary)
    if movie_id not in history and rating is not None:
        reasons.insert(0, f"You rated this film {rating:g} ★.")
    if viewings:
        reasons.insert(0, "Last watched " + viewings[0])
        if len(viewings) > 1:
            reasons.insert(1, "Earlier viewings · " + " → ".join(reversed(viewings[1:])))
    if movie_id not in history and not viewings and rating is None:
        if watched_movie(movie, watched_index(profile["watched"])):
            reasons.insert(0, "Already watched.")
        elif watched_movie(movie, watched_index(profile["watchlist"])):
            reasons.insert(0, "On your watchlist.")
    movie = {**movie, "age_rating": movie_age_rating(movie)[1], "reasons": reasons}
    region = st.session_state.get("recommendation_watch_region") or st.session_state.get("preferred_streaming", {}).get("region")
    return movie_card(movie, None, api_key, region, prediction=prediction), prediction.stars


def filmography(credits):
    films = {}
    for group, role in (("cast", "Actor"), ("crew", "Director")):
        for film in credits.get(group, []):
            if group == "crew" and film.get("job") != "Director":
                continue
            if not film.get("id") or not film.get("title") or film.get("adult"):
                continue
            entry = films.setdefault(film["id"], {**film, "roles": set()})
            entry["roles"].add(role)
    return sorted(films.values(), key=lambda film: film.get("release_date") or "", reverse=True)


def person_films(query, get, key):
    people = {}
    for person in get("search/person", query=query).get("results", []):
        if not person.get("id") or not person.get("name") or person.get("adult"):
            continue
        known = next((item["title"] for item in person.get("known_for", []) if item.get("title")), None)
        detail = known or person.get("known_for_department")
        people[person["id"]] = person["name"] + (f" · {detail}" if detail else "")
    if not people:
        st.info("No people found. Try another name.")
        return
    person_id = st.selectbox("People", list(people), format_func=people.get, key=f"result_person_{key}")
    films = filmography(get(f"person/{person_id}/movie_credits"))
    st.link_button("View profile on TMDB", f"https://www.themoviedb.org/person/{person_id}")
    if not films:
        st.info("No acting or directing credits found for this person.")
        return
    options = {film["id"]: movie_label(film) for film in films}
    labels = {film["id"]: f"{options[film['id']]} · {' & '.join(sorted(film['roles']))}" for film in films}
    film_id = st.selectbox(f"Filmography ({len(films)})", list(options), index=None, placeholder="Choose a film",
                           format_func=labels.get, key=f"result_credit_{key}_{person_id}")
    if film_id is not None:
        return film_id, options[film_id]


def render_movie_search(profile, context, api_key, diary=None):
    def get(path, **params):
        return tmdb_get(path, api_key, **params)

    st.session_state.setdefault("search_kind", "Films")
    kind = st.segmented_control("Search for", ["Films", "Actors and directors"], required=True,
                                key="search_kind", label_visibility="collapsed")
    people = kind != "Films"
    key = f"{context}_{kind}"
    with st.form(f"movie_search_{key}"):
        field, button = st.columns([4, 1], vertical_alignment="bottom")
        query = field.text_input("Name" if people else "Film title", key=f"search_title_{key}",
                                 placeholder="Actor or director name" if people else "Try Dune or Dune (1984)",
                                 label_visibility="collapsed").strip()
        submitted = button.form_submit_button("Search", type="primary", width="stretch")
    queries = st.session_state.setdefault("search_queries", {})
    if submitted:
        queries[key] = query
    if key not in queries:
        return
    query = queries[key]
    if not query:
        st.info("Enter a name to search." if people else "Enter a film title to search.")
        return
    if not api_key:
        st.warning("Search needs a TMDB connection.")
        return
    try:
        if people:
            selected = person_films(query, get, f"{context}_{query}")
            if not selected:
                return
            movie_id, label = selected
        else:
            results = search_movies(query, get)
            if not results:
                st.info("No films found. Check the spelling or try a different title.")
                return
            options = {m["id"]: movie_label(m) for m in results}
            movie_id = next(iter(options))
            if len(options) > 1:
                movie_id = st.selectbox("Search results", list(options), format_func=options.get, key=f"result_{context}_{query}")
            label = options[movie_id]
        card, _ = predicted_card(movie_id, profile, context, api_key, get, diary)
        st.html(f'<div class="search-result">{card}</div>')
        return movie_id, re.sub(r" · \d+ min$", "", label)
    except MetadataError as error:
        st.warning(str(error))


@st.dialog("Compare films", width="large")
def compare_dialog(selected, profile, context, api_key):
    require_current_profile()
    def get(path, **params):
        return tmdb_get(path, api_key, **params)

    if not st.session_state.get("preferred_streaming", {}).get("region"):
        st.caption("Choose a country in Recommendations to see streaming options.")
    with st.container(key="feedback_row_comparison"):
        for column, mid in zip(st.columns(len(selected)), selected):
            with column:
                try:
                    card, _ = predicted_card(mid, profile, context, api_key, get)
                    st.html(card)
                except MetadataError as error:
                    st.warning(str(error))
                if st.button("Remove", key=f"remove_compare_{mid}", width="stretch"):
                    del selected[mid]
                    st.rerun()


def comparison_controls(seed, profile, context, api_key, similar_picks):
    selected = st.session_state.setdefault("compare_films", {})
    if seed:
        mid, label = seed
        added = mid in selected
        with st.container(horizontal=True, key="search_actions"):
            if added or len(selected) < 3:
                if st.button("Remove from comparison" if added else "Add to comparison", width="stretch"):
                    if added:
                        del selected[mid]
                    else:
                        selected[mid] = label
                    st.rerun()
            st.button("Find similar films", on_click=similar_picks, args=(seed,), width="stretch")
    if selected:
        with st.container(horizontal=True, vertical_alignment="center"):
            if len(selected) == 1:
                st.caption(f"Search for another film to compare with {next(iter(selected.values()))}.")
            elif st.button("Compare films", type="primary", help=" · ".join(selected.values())):
                compare_dialog(selected, profile, context, api_key)
            if len(selected) > 1 or not seed or seed[0] not in selected:
                st.button("Clear", on_click=selected.clear, type="tertiary")
