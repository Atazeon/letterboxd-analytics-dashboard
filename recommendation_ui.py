import hashlib
import re

import streamlit as st

from movie_metadata import MetadataError, tmdb_get, title_key
from recommendations import AGE_RATINGS, franchise_note, recommend, recommendation_batch, watched_index


@st.cache_data(ttl=86400, max_entries=2000, show_spinner=False)
def public_movie_data(path, params, _api_key):
    return tmdb_get(path, _api_key, **dict(params))


def render_recommendations(profile, context, api_key, full_export=False):
    st.subheader("Find your next movie")
    st.write("Picks based on films you liked, with a reason for each recommendation.")
    st.caption(f"Rated films: {len(profile['rated'])} · Watched films: {len(profile['watched'])} · Watchlist: {len(profile['watchlist'])}")
    if not full_export:
        st.info("This profile uses diary entries only. A full Letterboxd ZIP also includes ratings, watched films without diary entries, and your watchlist.")
    if len(profile["rated"]) < 5:
        st.info("A few more favorites will help. With a small history, picks lean more on films similar to your favorites.")
    with st.form(f"recommendation_options_{context}"):
        age_rating = st.selectbox(
            "Maximum age rating", ["Any rating", *AGE_RATINGS],
            help="Uses U.S. film and TV ratings first, then approximate equivalents from the UK, Canada, and Australia. R and NC-17 share the highest option. Movies without a supported rating are skipped when you set a limit.",
        )
        watchlist_filter = st.selectbox(
            "Watchlist", ["Include watchlist films", "Watchlist only", "Exclude watchlist films"],
            disabled=not profile["watchlist"], key=f"watchlist_filter_{context}",
        )
        watchlist_only = bool(profile["watchlist"]) and watchlist_filter == "Watchlist only"
        exclude_watchlist = bool(profile["watchlist"]) and watchlist_filter == "Exclude watchlist films"
        allow_rewatches = st.checkbox("Allow rewatches")
        favorites = st.text_area("Add favorite films (optional)", placeholder="Arrival (2016)\nSpirited Away (2001)", help="Up to three films, one per line, with the release year in parentheses. These are treated as favorites and excluded from unseen picks.")
        submitted = st.form_submit_button("Find recommendations", type="primary")
    fingerprint = hashlib.sha256(repr((context, age_rating, watchlist_only, exclude_watchlist, allow_rewatches, favorites)).encode()).hexdigest()
    if submitted:
        st.session_state.pop("recommendations", None)
        if not api_key:
            st.warning("Recommendations aren't available right now because the app's movie service isn't configured. Your diary is still available.")
            return
        manual = []
        lines = [line.strip() for line in favorites.splitlines() if line.strip()]
        if len(lines) > 3:
            st.error("Add up to three favorite films.")
            return
        for line in lines:
            match = re.fullmatch(r"(.+?)\s*\((\d{4})\)", line)
            if not match or not 1800 <= int(match[2]) <= 2200:
                st.error("Use Title (Year) for each favorite, for example Arrival (2016).")
                return
            manual.append({"title":match[1].strip(), "year":int(match[2]), "rating":5.0, "date":""})
        existing = {(title_key(film["title"]), film["year"]) for film in manual}
        active_profile = {
            "rated": [film for film in profile["rated"] if (title_key(film["title"]), film["year"]) not in existing] + manual,
            "watched": profile["watched"] + manual,
            "watchlist": profile["watchlist"],
        }
        progress = st.empty()
        try:
            result = recommend(
                active_profile,
                lambda path, **params: public_movie_data(path, tuple(sorted(params.items())), api_key),
                max_age_rating=None if age_rating == "Any rating" else age_rating, watchlist_only=watchlist_only, allow_rewatches=allow_rewatches,
                progress=lambda text: progress.info(text), exclude_watchlist=exclude_watchlist, candidate_pool=True,
            )
        except MetadataError as error:
            st.warning(str(error))
            st.info("Your upload is unchanged. Try Find recommendations again in a moment.")
            return
        finally:
            progress.empty()
        st.session_state["recommendations"] = {"fingerprint": fingerprint, "result": result,
                                               "batches": [recommendation_batch(result["movies"], [])]}
    saved = st.session_state.get("recommendations", {})
    if saved.get("fingerprint") != fingerprint:
        st.caption("Choose your settings, then find recommendations. Your ratings stay in this session; TMDB receives only movie lookup requests.")
        return
    result = saved["result"]
    for note in result["notes"]:
        st.caption(note)
    if not result["movies"]:
        return
    st.caption("These are taste-based suggestions, not predicted ratings. Community scores below come from TMDB.")
    batches = saved["batches"]
    shown = [movie for batch in batches for movie in batch]
    next_batch = recommendation_batch(result["movies"], shown)

    st.html("""
        <style>
            @media (max-width: 680px) {
                .st-key-recommendation_cards [data-testid="stHorizontalBlock"] {
                    flex-direction: column;
                }
                .st-key-recommendation_cards [data-testid="stColumn"] {
                    width: 100% !important;
                    flex: auto !important;
                }
            }
        </style>
    """)
    watched = watched_index(profile["watched"])
    with st.container(key="recommendation_cards"):
        for batch in batches:
            for start in range(0, len(batch), 2):
                for column, movie in zip(st.columns(2), batch[start:start + 2]):
                    with column:
                        with st.container(border=True):
                            poster = movie.get("poster_path")
                            if poster:
                                st.image("https://image.tmdb.org/t/p/w500" + poster, width=220)
                            st.subheader(f"{movie['title']} ({movie['release_date'][:4]})", anchor=False)
                            runtime = movie.get("runtime")
                            runtime_text = f"{runtime} min" if runtime else "Runtime unavailable"
                            score = f"TMDB {movie['vote_average']:.1f}/10" if movie.get("vote_count", 0) > 0 else "No TMDB rating yet"
                            rating = movie.get("age_rating") or "Age rating unavailable"
                            st.caption(f"{rating} · {runtime_text} · {score}")
                            collection = movie.get("belongs_to_collection") or {}
                            if collection.get("id"):
                                try:
                                    series = public_movie_data(f"collection/{collection['id']}", (), api_key)
                                    note = franchise_note(movie, series.get("parts", []), watched)
                                    if note:
                                        st.write(note)
                                except MetadataError:
                                    pass
                            for reason in movie["reasons"]:
                                st.write(reason)
                            overview = movie.get("overview") or "No synopsis available."
                            with st.expander("Synopsis"):
                                st.write(overview)
                            movie_id = int(movie["id"])
                            st.html(f"""
                                <style>
                                    .movie-site-links {{
                                        display: flex;
                                        flex-wrap: wrap;
                                        gap: .5rem;
                                    }}
                                    .movie-site-links a {{
                                        display: inline-block;
                                        max-width: 100%;
                                        padding: .35rem .65rem;
                                        border: 1px solid currentColor;
                                        border-radius: .5rem;
                                        overflow-wrap: anywhere;
                                    }}
                                </style>
                                <div class="movie-site-links">
                                    <a href="https://letterboxd.com/tmdb/{movie_id}" target="_blank"
                                       rel="noopener noreferrer">Letterboxd <span aria-hidden="true">↗</span></a>
                                    <a href="https://www.themoviedb.org/movie/{movie_id}" target="_blank"
                                       rel="noopener noreferrer">TMDB <span aria-hidden="true">↗</span></a>
                                </div>
                            """)

    if next_batch:
        if st.button("More recommendations", key=f"more_{context}", width="stretch"):
            batches.append(next_batch)
            st.rerun()
    else:
        st.caption("No more varied picks with these settings.")
