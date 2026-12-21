import hashlib
from html import escape

import streamlit as st

from movie_metadata import MetadataError, tmdb_get
from recommendation_feedback import clear_feedback, read_feedback, record_feedback
from recommendations import AGE_RATINGS, franchise_note, recommend, recommendation_batch, watched_index


@st.cache_data(ttl=86400, max_entries=2000, show_spinner=False)
def public_movie_data(path, params, _api_key):
    return tmdb_get(path, _api_key, **dict(params))


def region_from_location(location, names):
    location = location.strip().casefold()
    country = location.rsplit(",", 1)[-1].strip()
    aliases = {"usa": "US", "u.s.a.": "US", "u.s.": "US", "uk": "GB", "u.k.": "GB"}
    match = aliases.get(country)
    if match in names:
        return match
    if len(location) == 2 and location.upper() in names:
        return location.upper()
    return next((code for code, name in names.items() if country == name.casefold()), None)


def remember_watch_region(key, default):
    if key in st.session_state and st.session_state[key] != default:
        st.session_state["preferred_watch_region"] = st.session_state[key]


def watch_region_picker(api_key, key):
    regions = []
    if api_key:
        try:
            regions = public_movie_data("watch/providers/regions", (), api_key).get("results", [])
        except MetadataError:
            pass
    names = {region["iso_3166_1"]: region["english_name"] for region in regions}
    default = st.session_state.get(
        "preferred_watch_region",
        region_from_location(st.session_state.get("export_location", ""), names),
    )
    if default not in names:
        default = None
    st.session_state[key] = default
    region = st.selectbox(
        "Country for streaming availability",
        sorted(names, key=names.get),
        index=None,
        format_func=names.get,
        placeholder="Select a country" if names else "Streaming countries unavailable",
        disabled=not names,
        key=key,
        help="Optional. Shows local streaming, rental, and purchase options on the picks.",
    )
    return region, default


def watch_options(movie_id, region, api_key):
    try:
        regions = public_movie_data(f"movie/{movie_id}/watch/providers", (), api_key).get("results", {})
    except MetadataError:
        return "<details><summary>Where to watch</summary><p>Streaming listings are temporarily unavailable.</p></details>"

    availability = regions.get(region, {})
    groups = (
        ("flatrate", "Subscription"),
        ("free", "Free"),
        ("ads", "Free with ads"),
        ("rent", "Rent"),
        ("buy", "Buy"),
    )
    options = []
    for key, label in groups:
        providers = dict.fromkeys(item["provider_name"] for item in availability.get(key, []))
        if providers:
            options.append(f"<p><strong>{label}</strong> · {escape(', '.join(providers))}</p>")
    if not options:
        options.append("<p>No streaming, rental, or purchase listings for this country.</p>")
    link = availability.get("link", "")
    if link.startswith("https://www.themoviedb.org/"):
        options.append(f'<p><a href="{escape(link, quote=True)}" target="_blank" rel="noopener noreferrer">View watch options ↗</a></p>')
    options.append('<p class="movie-meta">Availability by <a href="https://www.justwatch.com/" target="_blank" rel="noopener noreferrer">JustWatch</a>.</p>')
    return "<details><summary>Where to watch</summary>" + "".join(options) + "</details>"


def render_recommendations(profile, context, api_key, feedback_key):
    st.subheader("Find your next movie", anchor=False)
    st.caption(f"Rated films: {len(profile['rated'])} · Watched films: {len(profile['watched'])} · Watchlist: {len(profile['watchlist'])}")
    dismissed = read_feedback(feedback_key)
    if dismissed:
        st.button(
            "Clear hidden picks", key=f"clear_feedback_{feedback_key}",
            help="Remove Not interested and Seen it feedback saved for this diary in this browser.",
            on_click=clear_feedback, args=(feedback_key,),
        )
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
        region, default_region = watch_region_picker(api_key, "recommendation_watch_region")
        allow_rewatches = st.checkbox("Allow rewatches")
        submitted = st.form_submit_button(
            "Find recommendations", type="primary", width="stretch",
            on_click=remember_watch_region, args=("recommendation_watch_region", default_region),
        )
    fingerprint = hashlib.sha256(repr(("even-batches", context, age_rating, watchlist_only, exclude_watchlist, allow_rewatches)).encode()).hexdigest()
    if submitted:
        st.session_state.pop("recommendations", None)
        if not api_key:
            st.warning("Recommendations aren't available right now because the app's movie service isn't configured. Your diary is still available.")
            return
        progress = st.empty()
        try:
            result = recommend(
                profile,
                lambda path, **params: public_movie_data(path, tuple(sorted(params.items())), api_key),
                max_age_rating=None if age_rating == "Any rating" else age_rating, watchlist_only=watchlist_only, allow_rewatches=allow_rewatches,
                progress=lambda text: progress.info(text), exclude_watchlist=exclude_watchlist, candidate_pool=True, dismissed_ids=dismissed,
            )
        except MetadataError as error:
            st.warning(str(error))
            st.info("Your upload is unchanged. Try Find recommendations again in a moment.")
            return
        finally:
            progress.empty()
        st.session_state["recommendations"] = {"fingerprint": fingerprint, "result": result,
                                               "batches": [recommendation_batch(result["movies"], [])], "dismissed": dismissed}
    saved = st.session_state.get("recommendations", {})
    if saved.get("fingerprint") != fingerprint:
        st.caption("Choose your settings, then find recommendations. Your ratings stay in this session; TMDB receives only movie lookup requests.")
        return
    result = saved["result"]
    filtered = {**result, "movies": [movie for movie in result["movies"] if movie["id"] not in dismissed]}
    if saved["dismissed"] != dismissed:
        shown = []
        batches = []
        for _ in saved["batches"]:
            batch = recommendation_batch(filtered["movies"], shown)
            if not batch:
                break
            batches.append(batch)
            shown.extend(batch)
        saved["batches"] = batches
        saved["dismissed"] = dismissed
    if result["movies"] and not filtered["movies"]:
        st.caption("You’ve hidden all of these picks. Find recommendations again for more.")
    render_movie_batches(filtered, saved["batches"], profile["watched"], api_key, context, feedback_key, region=region)



def render_movie_batches(result, batches, watched_films, api_key, context, feedback_key=None, region=None):
    for note in result["notes"]:
        st.caption(note)
    if not result["movies"]:
        return
    st.caption("These are taste-based suggestions, not predicted ratings. Community scores below come from TMDB.")
    shown = [movie for batch in batches for movie in batch]
    if not shown:
        st.caption("Fewer than two varied picks match these settings. Try broadening your filters.")
        return
    next_batch = recommendation_batch(result["movies"], shown)

    watched = watched_index(watched_films) if watched_films is not None else None
    for batch in batches:
        if feedback_key is None:
            cards = [movie_card(movie, watched, api_key, region) for movie in batch]
            st.html('<div class="movie-card-grid">' + "".join(cards) + "</div>")
        else:
            for offset in range(0, len(batch), 2):
                with st.container(key=f"feedback_row_{batch[offset]['id']}"):
                    for column, movie in zip(st.columns(2), batch[offset:offset + 2]):
                        with column:
                            st.html(movie_card(movie, watched, api_key, region))
                            actions = st.columns(2)
                            for action, label in zip(actions, ("Not interested", "Seen it")):
                                action.button(
                                    label, key=f"feedback_{context}_{movie['id']}_{label}", width="stretch",
                                    on_click=record_feedback, args=(feedback_key, movie["id"], label),
                                )

    if next_batch:
        if st.button("More recommendations", key=f"more_{context}", width="stretch"):
            batches.append(next_batch)
            st.rerun()
    else:
        st.caption("No more varied picks with these settings.")



def movie_card(movie, watched, api_key, region=None):
    movie_id = int(movie["id"])
    title = escape(f"{movie['title']} ({movie['release_date'][:4]})")
    poster = movie.get("poster_path")
    image = (
        f'<img class="movie-poster" src="https://image.tmdb.org/t/p/w500{escape(poster, quote=True)}" alt="">'
        if poster else '<div class="movie-poster movie-poster-placeholder">No poster available</div>'
    )
    runtime = f"{movie['runtime']} min" if movie.get("runtime") else "Runtime unavailable"
    score = f"TMDB {movie['vote_average']:.1f}/10" if movie.get("vote_count", 0) > 0 else "No TMDB rating yet"
    rating = movie.get("age_rating") or "Age rating unavailable"
    reasons = list(movie["reasons"])
    collection = movie.get("belongs_to_collection") or {}
    if watched is not None and collection.get("id"):
        try:
            series = public_movie_data(f"collection/{collection['id']}", (), api_key)
            note = franchise_note(movie, series.get("parts", []), watched)
            if note:
                reasons.insert(0, note)
        except MetadataError:
            pass
    explanation = "".join(f"<p>{escape(reason)}</p>" for reason in reasons)
    synopsis = escape(movie.get("overview") or "No synopsis available.")
    availability = watch_options(movie_id, region, api_key) if region and api_key else ""
    return f"""
        <article class="movie-card">
            {image}
            <h3>{title}</h3>
            <p class="movie-meta">{escape(f'{rating} · {runtime} · {score}')}</p>
            {explanation}
            <div class="movie-card-actions">
                <details><summary>Synopsis</summary><p>{synopsis}</p></details>
                {availability}
                <div class="movie-site-links">
                    <a href="https://letterboxd.com/tmdb/{movie_id}" target="_blank"
                       rel="noopener noreferrer">Letterboxd <span aria-hidden="true">↗</span></a>
                    <a href="https://www.themoviedb.org/movie/{movie_id}" target="_blank"
                       rel="noopener noreferrer">TMDB <span aria-hidden="true">↗</span></a>
                </div>
            </div>
        </article>
    """
