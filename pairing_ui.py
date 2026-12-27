from collections import defaultdict
from html import escape
from pathlib import Path

import pandas as pd
import psycopg
import streamlit as st

from compatibility_card import compatibility_card
from movie_metadata import tmdb_get, MetadataError, RATED_FIELDS, find_movie, parallel_lookup
from pairing import compare_ratings, recommend_pair, shared_unwatched
from recommendation_ui import mood_filter, progress_reporter, render_movie_batches, streaming_filters
from recommendations import AGE_RATINGS
from saved_profile_ui import profile_store, render_profile_summary
from saved_profiles import username_key


def render_compatibility(profiles, names):
    comparison, favorites, differences = compare_ratings(profiles)
    if comparison is None:
        st.caption("Rate a film in common to see your Movie Night compatibility.")
        return

    score, count = comparison
    films = "film" if count == 1 else "films"
    estimate = " · Early estimate" if count < 5 else ""

    def panel(title, rows, empty):
        content = f"<strong>{title}</strong>"
        if rows:
            content += f"<div class='diary-table'><table class='film-table'><thead><tr><th>Film</th><th>{escape(names[0])}</th><th>{escape(names[1])}</th></tr></thead><tbody>"
            for film, first, second in rows:
                content += f"<tr><td>{escape(film)}</td><td>{first:g} ★</td><td>{second:g} ★</td></tr>"
            content += "</tbody></table></div>"
        else:
            content += f"<div>{empty}</div>"
        return f"<section>{content}</section>"

    st.html(f"""
        <section class="compatibility">
            <div class="compatibility-heading">
                <span class="match-score" style="--score:{score}%"><b>{score}%</b></span>
                <span><strong>Movie Night compatibility</strong><br>
                You both rated {count} {films}{estimate}</span>
            </div>
            <div class="match-lists">
                {panel("Shared favorites", favorites, "No films you both rated 4 stars or higher yet.")}
                {panel("Biggest rating differences", differences, "No rating differences outside your shared favorites.")}
            </div>
        </section>
    """)


    st.download_button("Download compatibility card", compatibility_card(names, score, count, favorites),
                       file_name="movie-night.png", mime="image/png", on_click="ignore")

def genre_averages(rated, lookup):
    ratings = defaultdict(list)
    matched = 0
    for film in rated:
        genres = lookup(film["title"], film["year"], film["tmdb_id"]) if film.get("tmdb_id") else lookup(film["title"], film["year"])
        if genres:
            matched += 1
            for genre in set(genres):
                ratings[genre].append(film["rating"])
    return {genre: (sum(values) / len(values), len(values)) for genre, values in ratings.items()}, matched


def render_genres(profiles, names, api_key, known):
    if not all(p["rated"] for p in profiles):
        st.caption("Both profiles need ratings to compare genres.")
        return

    def get(path, **params):
        return tmdb_get(path, api_key, **params)

    if not known:
        example = pd.read_csv(Path(__file__).with_name("final_enriched_diary.csv"), usecols=["Name", "Year", "Genres"])
        known.update({(row.Name, row.Year): row.Genres.split(", ") for row in example.dropna().itertuples()})

    films = {(f["title"], f["year"], f["tmdb_id"]) if f.get("tmdb_id") else (f["title"], f["year"])
             for profile in profiles for f in profile["rated"]}
    pending = sorted(films - known.keys())
    if pending and api_key:
        progress = st.progress(0, text="Finding genres…")
        try:
            labels = {g["id"]: g["name"] for g in get("genre/movie/list").get("genres", [])}
            def lookup_genres(key):
                if len(key) == 3:
                    return [g["name"] for g in get(f"movie/{key[2]}", append_to_response=RATED_FIELDS).get("genres", [])]
                movie = find_movie(*key, get)
                return [labels[i] for i in movie.get("genre_ids", []) if i in labels] if movie else []

            matches = parallel_lookup(lookup_genres, pending)
            for index, (key, genres) in enumerate(zip(pending, matches), 1):
                known[key] = genres
                if index % 10 == 0:
                    progress.progress(index / len(pending), text=f"Finding genres · {index} of {len(pending)}")
        except MetadataError as error:
            st.warning(str(error))
            st.button("Retry genre lookup")
        finally:
            progress.empty()

    def lookup(*key):
        return known.get(key)

    (left, a), (right, b) = [genre_averages(p["rated"], lookup) for p in profiles]
    st.caption(
        f"Films compared · {names[0]} {a}/{len(profiles[0]['rated'])} · "
        f"{names[1]} {b}/{len(profiles[1]['rated'])}"
    )
    common = left.keys() & right.keys()
    if not common:
        st.caption("No rated genres in common yet.")
        return
    rows = ""
    for genre in sorted(common, key=lambda g: (-min(left[g][0], right[g][0]), g)):
        x, y = left[genre][0], right[genre][0]
        label = "Both enjoy" if min(x, y) >= 4 else "Different tastes" if abs(x - y) >= 1 else "Similar ratings"
        rows += f"<tr><td>{escape(genre)}<br><small>{label}</small></td>"
        for average, count in (left[genre], right[genre]):
            rows += f"<td>{average:.1f} ★ <small>({count})</small></td>"
        rows += "</tr>"
    st.html(f"""<div class="diary-table genre-table"><table class="film-table">
        <thead><tr><th>Genre</th><th>{escape(names[0])}</th><th>{escape(names[1])}</th></tr></thead>
        <tbody>{rows}</tbody></table></div>""")


def render_pairing(api_key, loaded_username=None):
    st.subheader("Pair two profiles", anchor=False)
    st.caption("Both people need a saved profile. To create one, upload your ZIP and select Save this profile.")
    use_loaded = False
    if loaded_username:
        key = f"pair_use_loaded_{loaded_username.lower()}"
        st.session_state.setdefault(key, True)
        use_loaded = st.checkbox("Use my loaded profile", key=key)
    with st.form("pair_profiles"):
        if use_loaded:
            first_name = loaded_username
            st.caption(f"Pairing as {loaded_username}")
            second_name = st.text_input("Friend’s saved username", key="pair_input_0")
        else:
            first, second = st.columns(2)
            with first:
                first_name = st.text_input("First saved username", key="pair_input_1")
            with second:
                second_name = st.text_input("Second saved username", key="pair_input_2")
        loaded = st.form_submit_button("Load both profiles", width="stretch")
    if loaded:
        st.session_state.pop("night_view", None)
        st.session_state.pop("movie_pair", None)
        try:
            names = (username_key(first_name), username_key(second_name))
            if names[0] == names[1]:
                st.error("Enter two different saved usernames.")
                return
            store = profile_store()
            if store is None:
                st.info("Movie night needs saved profiles, which are unavailable right now.")
                return
            lookup = (lambda path, **params: tmdb_get(path, api_key, **params)) if api_key else None
            records = tuple(store.load(name, get=lookup) for name in names)
            missing = [name for name, record in zip(names, records) if record is None]
            if missing:
                st.info("No saved profile for " + ", ".join(missing) + ". Save a Letterboxd ZIP first.")
                return
            st.session_state["movie_pair"] = {"names": names, "records": records}
        except ValueError as error:
            st.error(str(error))
            return
        except psycopg.Error:
            st.error("Could not load saved profiles. Try again shortly.")
            return

    pair = st.session_state.get("movie_pair")
    if pair is None:
        return
    names, records = pair["names"], pair["records"]
    with st.container(key="pair_summaries"):
        for column, name, record in zip(st.columns(2), names, records):
            with column:
                render_profile_summary(name, *record)
    profiles = [record[0] for record in records]
    view = st.segmented_control("Movie Night view", ["Compatibility", "Find a movie"],
                                default="Compatibility", required=True, key="night_view",
                                label_visibility="collapsed", width="stretch")
    if view == "Compatibility":
        render_compatibility(profiles, names)
        st.markdown("**Genre preferences**")
        render_genres(profiles, names, api_key, pair.setdefault("genres", {}))
        return

    shared_films = shared_unwatched(profiles)
    if shared_films:
        st.markdown(f"**Shared watchlist · {len(shared_films)} unwatched**")
        st.dataframe(pd.DataFrame([(film["title"], film["year"]) for film in shared_films],
                                  columns=["Film", "Year"]), hide_index=True, width="stretch")
    else:
        st.caption("No unwatched films on both watchlists yet.")

    context = "-".join(names)
    with st.container(border=True, key=f"pair_options_{context}"):
        rating = st.selectbox("Maximum age rating for movie night", ["Any rating", *AGE_RATINGS], key=f"filter_pair_age_{context}")
        mood = mood_filter(f"pair_mood_{context}")
        region, services, include_free = streaming_filters(api_key, "pair_watch_region")
        rewatch = st.checkbox("Allow a rewatch for one person", key=f"filter_pair_rewatch_{context}")
        submitted = st.button("Find movie-night picks", type="primary", width="stretch")
    settings = (rating, mood, rewatch, region, services, include_free)
    if submitted:
        pair.pop("picks", None)
        if not api_key:
            st.warning("The movie service is unavailable right now.")
            return
        progress = st.progress(0, text="Preparing Movie Night…")
        try:
            result = recommend_pair(
                names, profiles,
                lambda path, **params: tmdb_get(path, api_key, **params),
                max_age_rating=None if rating == "Any rating" else rating,
                allow_rewatch=rewatch, progress=progress_reporter(progress),
                streaming_region=region if services or include_free else None, mood=mood,
            )
        except MetadataError as error:
            st.warning(str(error))
            return
        finally:
            progress.empty()
        pair["picks"] = {"result": result, "settings": settings, "services": services, "include_free": include_free}
    picks = pair.get("picks")
    if picks and picks.get("settings") == settings:
        render_movie_batches(picks, None, api_key, f"pair-{context}", region=region)
