from collections import defaultdict
from html import escape
from pathlib import Path

import pandas as pd
import psycopg
import streamlit as st

from movie_metadata import MetadataError, find_movie, parallel_lookup
from pairing import compare_ratings, recommend_pair, shared_unwatched
from recommendation_ui import mood_filter, prepare_movie_batches, public_movie_data, render_movie_batches, streaming_filters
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
            content += f"<table class='film-table'><thead><tr><th>Film</th><th>{escape(names[0])}</th><th>{escape(names[1])}</th></tr></thead><tbody>"
            for film, first, second in rows:
                content += f"<tr><td>{escape(film)}</td><td>{first:g} ★</td><td>{second:g} ★</td></tr>"
            content += "</tbody></table>"
        else:
            content += f"<div>{empty}</div>"
        return f"<section>{content}</section>"

    st.html(f"""
        <details class="compatibility">
            <summary>
                <span class="match-score" style="--score:{score}%"><b>{score}%</b></span>
                <span><strong>Movie Night compatibility</strong><br>
                You both rated {count} {films}{estimate}</span>
            </summary>
            <div class="match-lists">
                {panel("Shared favorites", favorites, "No films you both rated 4 stars or higher yet.")}
                {panel("Biggest rating differences", differences, "No rating differences outside your shared favorites.")}
            </div>
            <small>Shared favorites earned at least 4 stars from both of you. Compatibility uses your average rating gap, from 100% for identical ratings to 0% for a 4½-star gap.</small>
        </details>
    """)


def genre_averages(rated, lookup):
    ratings = defaultdict(list)
    matched = 0
    for film in rated:
        genres = lookup(film["title"], film["year"])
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
        return public_movie_data(path, tuple(sorted(params.items())), api_key)

    if not known:
        example = pd.read_csv(Path(__file__).with_name("final_enriched_diary.csv"), usecols=["Name", "Year", "Genres"])
        known.update({(row.Name, row.Year): row.Genres.split(", ") for row in example.dropna().itertuples()})

    films = {(f["title"], f["year"]) for profile in profiles for f in profile["rated"]}
    pending = sorted(films - known.keys())
    if pending and api_key:
        progress = st.progress(0, text="Finding genres…")
        try:
            labels = {g["id"]: g["name"] for g in get("genre/movie/list").get("genres", [])}
            matches = parallel_lookup(lambda key: find_movie(*key, get), pending)
            for index, (key, movie) in enumerate(zip(pending, matches), 1):
                known[key] = [labels[i] for i in movie.get("genre_ids", []) if i in labels] if movie else []
                if index % 10 == 0:
                    progress.progress(index / len(pending), text=f"Finding genres · {index} of {len(pending)}")
        except MetadataError as error:
            st.warning(str(error))
            st.button("Retry genre lookup")
        finally:
            progress.empty()

    def lookup(title, year):
        return known.get((title, year))

    (left, a), (right, b) = [genre_averages(p["rated"], lookup) for p in profiles]
    st.caption(
        f"Rated films with genres · {names[0]} {a}/{len(profiles[0]['rated'])} · "
        f"{names[1]} {b}/{len(profiles[1]['rated'])}. Counts appear in parentheses."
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
    with st.expander("Movie night · Pair two profiles"):
        st.markdown(
            "Find a movie that suits both of you.\n\n"
            "1. **Save both profiles.** Each person opens their Letterboxd ZIP in the diary above "
            "and selects **Save profile**. Already saved? Use your Letterboxd username.\n"
            "2. **Load the pair.** Use your loaded profile or enter both usernames. Check the **Last updated** dates and film counts "
            "to make sure you have the right profiles.\n"
            "3. **Find movie-night picks.** Choose an age limit if you want one, then generate picks. "
            "Each card explains why it fits each person and flags films on both watchlists."
        )
        use_loaded = bool(loaded_username) and st.checkbox(
            "Use my loaded profile", value=True, key=f"pair_use_loaded_{loaded_username.lower()}",
        )
        with st.form("pair_profiles"):
            if use_loaded:
                first_name = loaded_username
                st.caption(f"Pairing with your loaded profile: {loaded_username}")
                second_name = st.text_input("Friend’s saved username")
            else:
                first, second = st.columns(2)
                with first:
                    first_name = st.text_input("First saved username")
                with second:
                    second_name = st.text_input("Second saved username")
            loaded = st.form_submit_button("Load both profiles", width="stretch")
        if loaded:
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
                records = tuple(store.load(name) for name in names)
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
        render_compatibility(profiles, names)
        with st.expander("Genre preferences", on_change="rerun") as genres:
            if genres.open:
                render_genres(profiles, names, api_key, pair.setdefault("genres", {}))
        shared_films = shared_unwatched(profiles)
        with st.expander(f"Shared watchlist · {len(shared_films)} unwatched"):
            if shared_films:
                st.caption("These films are on both watchlists and neither person has logged them as watched. Eligible shared films get priority in Movie Night picks.")
                st.dataframe(
                    pd.DataFrame([(film["title"], film["year"]) for film in shared_films], columns=["Film", "Year"]),
                    hide_index=True,
                )
            else:
                st.caption("You don’t have any unwatched films on both watchlists yet.")
        context = "-".join(names)
        with st.container(border=True, key=f"pair_options_{context}"):
            rating = st.selectbox("Maximum age rating for movie night", ["Any rating", *AGE_RATINGS])
            mood = mood_filter(f"pair_mood_{context}")
            region, services, include_free = streaming_filters(api_key, "pair_watch_region")
            rewatch = st.checkbox("Allow a rewatch for one person")
            st.caption("Picks start with films neither of you has watched. Turn on rewatches to include films one of you has seen. Use More recommendations for another set when available.")
            submitted = st.button("Find movie-night picks", type="primary", width="stretch")
        settings = (rating, mood, rewatch, region, services, include_free)
        if submitted:
            pair.pop("picks", None)
            if not api_key:
                st.warning("The movie service is unavailable right now.")
                return
            progress = st.empty()
            try:
                result = recommend_pair(
                    names, profiles,
                    lambda path, **params: public_movie_data(path, tuple(sorted(params.items())), api_key),
                    max_age_rating=None if rating == "Any rating" else rating,
                    allow_rewatch=rewatch, progress=progress.info,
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
            filtered = prepare_movie_batches(picks, f"pair-{context}")
            if filtered is not None:
                render_movie_batches(filtered, picks["batches"], None, api_key, f"pair-{context}", region=region)
                st.caption("This product uses the TMDB API but is not endorsed or certified by TMDB.")
