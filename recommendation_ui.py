from html import escape

import requests
import streamlit as st

from movie_metadata import MetadataError, parallel_lookup, rated_movie, title_key, tmdb_get
from recommendation_feedback import clear_feedback, record_feedback
from recommendations import AGE_RATINGS, MOODS, confidence, predict_rating, rank_watchlist, rating_history, matches_mood, movie_age_rating, random_watchlist_pick, franchise_note, recommend, recommendation_batch, watched_index
from presentation import poster_html
from streaming_preferences import remember_streaming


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


FREE_ONLY_SERVICES = {
    "5", "arte", "bbc iplayer", "channel 4", "crackle", "filmzie", "freeform",
    "freevee", "hoopla", "itv hub", "kanopy", "knowledge network", "nfb", "pbs", "pbskids",
    "plex", "plex channel", "pluto tv", "public domain movies", "runtime", "sbs on demand",
    "stv player", "the cw", "the roku channel", "tubi", "tubi tv", "tvo", "w4free", "xumo play",
}


@st.cache_data(ttl=86400, max_entries=150, show_spinner=False)
def provider_plans(region):
    try:
        response = requests.get(
            f"https://apis.justwatch.com/content/providers/locale/en_{region}",
            headers={"User-Agent": "LetterboxdAnalytics/1.0", "Accept": "application/json"},
            timeout=(2, 4),
        )
        response.raise_for_status()
        providers = response.json()
    except (requests.RequestException, ValueError):
        return {}
    if not isinstance(providers, list):
        return {}
    return {
        provider["id"]: provider["monetization_types"]
        for provider in providers
        if isinstance(provider, dict) and "id" in provider and isinstance(provider.get("monetization_types"), list)
    }


def is_free_service(name):
    name = name.strip().casefold()
    return name in FREE_ONLY_SERVICES or "free" in name.split()


SERVICE_NAMES = {
    "amazonprimevideowithads": "Amazon Prime Video",
    "appletv": "Apple TV",
    "appletvplus": "Apple TV",
    "discoveryplus": "Discovery+",
    "disneyplus": "Disney+",
    "hbomax": "HBO Max",
    "mgmplus": "MGM+",
    "netflixkids": "Netflix",
    "netflixstandardwithads": "Netflix",
    "paramountplus": "Paramount+",
    "paramountplusbasicwithads": "Paramount+",
    "paramountplusessential": "Paramount+",
    "paramountpluspremium": "Paramount+",
    "peacockpremium": "Peacock",
    "peacockpremiumplus": "Peacock",
    "peacockpremiumplusamazonchannel": "Peacock (Amazon Channel)",
}


RENTAL_STORES = {
    "Amazon Video", "Apple TV Store", "Fandango At Home", "Google Play Movies",
    "JustWatch TV Store", "Sky Store", "YouTube",
}


def service_key(name):
    return title_key(name.replace("+", " plus "))


def service_name(name):
    return SERVICE_NAMES.get(service_key(name), " ".join(name.split()))


def group_services(providers, subscription_plans=None):
    groups = {}
    labels = {}
    for provider in providers:
        name = provider.get("provider_name")
        if not name:
            continue
        name = " ".join(name.split())
        if subscription_plans is not None:
            plans = subscription_plans.get(provider.get("provider_id"))
            if plans and "flatrate" not in plans:
                continue
            if plans != ["flatrate"] and (is_free_service(name) or name in RENTAL_STORES):
                continue
        label = service_name(name)
        key = service_key(label)
        label = labels.setdefault(key, label)
        groups.setdefault(label, set()).add(provider.get("provider_id"))
    return groups


MAIN_STREAMING_SERVICES = (
    "Netflix", "Amazon Prime Video", "Disney+", "Hulu", "HBO Max", "Apple TV",
    "Paramount+", "Peacock", "Discovery+", "MGM+", "Crave", "Now TV", "Stan", "Binge",
)


def service_menus(services):
    priority = {service_key(name): index for index, name in enumerate(MAIN_STREAMING_SERVICES)}
    main = []
    channels = []
    for name in services:
        label = name.casefold()
        if any(platform in label for platform in ("amazon channel", "amzon channel", "apple tv channel", "roku premium channel")):
            channels.append(name)
        else:
            main.append(name)
    main.sort(key=lambda name: (priority.get(service_key(name), len(priority)), name.casefold()))
    return main, sorted(channels, key=str.casefold)


def streaming_filters(api_key, key):
    regions = []
    if api_key:
        try:
            regions = tmdb_get("watch/providers/regions", api_key).get("results", [])
        except MetadataError:
            pass
    names = {region["iso_3166_1"]: region["english_name"] for region in regions}
    preferences = st.session_state.get("preferred_streaming", {})
    default_region = preferences.get(
        "region", region_from_location(st.session_state.get("export_location", ""), names),
    )
    st.session_state[key] = default_region if default_region in names else None
    with st.container(key=f"{key}_filters"):
        country_column, service_column = st.columns(2)
    region = country_column.selectbox(
        "Country for streaming availability",
        sorted(names, key=names.get),
        index=None,
        format_func=names.get,
        placeholder="Select a country" if names else "Streaming countries unavailable",
        disabled=not names,
        key=key,
        help="Optional. Shows local streaming, rental, and purchase options on the picks.",
        on_change=remember_streaming,
        args=(key,),
    )
    services = {}
    if region:
        try:
            providers = tmdb_get("watch/providers/movie", api_key, watch_region=region)
            services = group_services(providers.get("results", []), subscription_plans=provider_plans(region))
        except MetadataError:
            pass

    placeholder = "Choose services to filter picks"
    if not region:
        placeholder = "Select a country first"
    elif not services:
        placeholder = "Streaming services unavailable"
    saved_names = {service_key(service_name(name)) for name in preferences.get("services", [])}
    main, channels = service_menus(services)
    main_key = f"{key}_services"
    channels_key = f"{key}_channels"
    st.session_state[main_key] = [name for name in main if service_key(name) in saved_names]
    st.session_state[channels_key] = [name for name in channels if service_key(name) in saved_names]
    selected = service_column.multiselect(
        "My streaming services",
        main,
        placeholder=placeholder,
        disabled=not main,
        key=main_key,
        help="Limit picks to films included on your selected services.",
        on_change=remember_streaming,
        args=(key,),
    )
    if channels:
        with st.expander("More services", key=f"{key}_more_services"):
            selected_channels = st.multiselect(
                "Add-on channels",
                channels,
                placeholder="Choose add-on channels",
                key=channels_key,
                on_change=remember_streaming,
                args=(key,),
            )
        selected = selected + selected_channels
    free_key = f"{key}_free"
    st.session_state[free_key] = bool(preferences.get("include_free")) and bool(region)
    include_free = st.checkbox(
        "Show free and free with ads movies",
        key=free_key,
        disabled=not region,
        on_change=remember_streaming,
        args=(key,),
    )
    return region, sorted({provider_id for name in selected for provider_id in services[name]}), include_free


def watch_options(movie_id, region, api_key, availability=None):
    if availability is None:
        try:
            regions = tmdb_get(f"movie/{movie_id}/watch/providers", api_key).get("results", {})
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
    logos = {}
    for key, label in groups:
        providers = group_services(availability.get(key, []))
        for provider in availability.get(key, []):
            path = provider.get("logo_path")
            if path and path.startswith("/") and provider.get("provider_name"):
                name = service_name(provider["provider_name"])
                logos.setdefault(name, path)
        if providers:
            options.append(f"<p><strong>{label}</strong> · {escape(', '.join(providers))}</p>")
    if not options:
        options.append("<p>No streaming, rental, or purchase listings for this country.</p>")
    link = availability.get("link", "")
    if link.startswith("https://www.themoviedb.org/"):
        options.append(f'<p><a href="{escape(link, quote=True)}" target="_blank" rel="noopener noreferrer">View watch options ↗</a></p>')
    options.append('<p class="movie-meta">Availability by <a href="https://www.justwatch.com/" target="_blank" rel="noopener noreferrer">JustWatch</a>.</p>')
    icons = "".join(
        f'<img width="26" height="26" loading="lazy" src="https://image.tmdb.org/t/p/w92{escape(path)}" '
        f'alt="{escape(name)}" title="{escape(name)}">'
        for name, path in list(logos.items())[:4]
    )
    if icons:
        icons = f'<span class="provider-logos">{icons}</span>'
    return f"<details><summary>Where to watch {icons}</summary>" + "".join(options) + "</details>"


def prepare_movie_batches(saved, context, dismissed=()):
    result = saved["result"]
    movies = [movie for movie in result["movies"] if movie["id"] not in dismissed]
    services = set(saved.get("services", ()))
    rentals = saved.get("include_rentals", False)
    include_free = saved.get("include_free", False)
    if services or include_free:
        movies = [movie for movie in movies if matches_streaming(movie, services, rentals, include_free)]
        if result["movies"] and not recommendation_batch(movies, []):
            if not rentals:
                st.info("Fewer than four distinct films match your streaming filters.")
                if st.button("Include rentals", key=f"include_rentals_{context}"):
                    saved["include_rentals"] = True
                    st.rerun()
            else:
                st.info("Fewer than four distinct films are available with rentals included. Try changing your filters.")
            return None
        if rentals:
            st.caption("Rental options are included in these picks.")
    elif result["movies"] and not movies:
        st.caption("You’ve hidden all of these picks. Find recommendations again for more.")

    filters = (frozenset(dismissed), rentals, 4)
    if saved.get("batch_filters") != filters:
        shown = []
        batches = []
        for _ in range(max(1, len(saved.get("batches", [])))):
            batch = recommendation_batch(movies, shown)
            if not batch:
                break
            batches.append(batch)
            shown.extend(batch)
        saved["batches"] = batches
        saved["batch_filters"] = filters
    return {**result, "movies": movies}


def matches_streaming(movie, services, rentals, include_free=False):
    availability = movie.get("streaming", {})
    return (
        (rentals and bool(availability.get("rent")))
        or (include_free and bool(availability.get("free") or availability.get("ads")))
        or any(provider.get("provider_id") in services for provider in availability.get("flatrate", []))
    )


def mood_filter(key):
    choice = st.selectbox(
        "Mood", ["Any mood", *MOODS], key=key,
        help="Uses TMDB genres and keywords to estimate the tone of a film.",
    )
    return None if choice == "Any mood" else choice


def progress_reporter(slot):
    def report(stage, done=0, total=0):
        if total:
            slot.progress(done / total, text=f"{stage} · {done} of {total}")
        else:
            slot.info(stage)
    return report


def match_history(ratings, get):
    def lookup(film):
        return rated_movie(film["title"], film["year"], get, film.get("tmdb_id"))

    movies = parallel_lookup(lookup, ratings)
    return rating_history((movie, film["rating"]) for film, movie in zip(ratings, movies))


def prediction_history(profile, context, get):
    cached = st.session_state.get("prediction_history")
    if not cached or cached[0] != context:
        with st.spinner("Comparing your ratings…"):
            cached = (context, match_history(profile["rated"], get))
            st.session_state["prediction_history"] = cached
    return cached[1]


def render_watchlist_ranking(profile, context, api_key):
    watchlist = profile["watchlist"]
    if not watchlist or not api_key:
        return
    if not st.toggle(f"Rank my full watchlist ({len(watchlist):,})", key=f"rank_{context}",
                     help="Includes every watchlist film, regardless of recommendation filters."):
        return

    def get(path, **params):
        return tmdb_get(path, api_key, **params)

    saved = st.session_state.get("watchlist_ranking")
    if not saved or saved[0] != context:
        try:
            history = prediction_history(profile, context, get)
            with st.spinner("Ranking your watchlist…", show_time=True):
                saved = (context, rank_watchlist(watchlist, history, get))
                st.session_state["watchlist_ranking"] = saved
        except MetadataError:
            st.warning("Couldn’t load your ratings. Try again in a moment.")
            return
    rows = saved[1]
    table = []
    for row in rows:
        stars = row["Predicted rating"]
        rating = row["Estimated range"] or (f"{stars:g} ★" if stars is not None else "—")
        table.append({"Film": row["Film"], "Predicted rating": rating})
    st.dataframe(table, hide_index=True, width="stretch")
    if any(row["Estimated range"] for row in rows):
        st.caption("Ranges are rough estimates for films with fewer than five related ratings.")
    if rows[-1]["Predicted rating"] is None:
        st.caption("Films without a match or enough related ratings appear last.")
        if st.button("Retry watchlist lookup"):
            del st.session_state["watchlist_ranking"]
            st.rerun()


def watchlist_picker(profile, api_key, settings, dismissed):
    _, age, mood, _, _, region, services, free = settings

    def eligible(movie):
        tier, label = movie_age_rating(movie)
        if age != "Any rating" and (tier is None or tier > AGE_RATINGS.index(age)):
            return False
        movie["age_rating"] = label
        movie["streaming"] = movie.get("watch/providers", {}).get("results", {}).get(region, {})
        return matches_mood(movie, mood) and (not (services or free) or matches_streaming(movie, services, False, free))

    saved, pick = st.session_state.get("random_pick", (None, None))
    if saved != settings or (pick and pick["id"] in dismissed):
        pick = None
    if st.button("Random unwatched watchlist pick", width="stretch",
                 help="Uses your age, mood and streaming filters. Always picks an unseen watchlist film."):
        if not api_key:
            st.warning("Watchlist picks need a TMDB connection.")
            return
        try:
            with st.spinner("Finding an unwatched film…", show_time=True):
                pick = random_watchlist_pick(profile, lambda path, **params: tmdb_get(path, api_key, **params),
                                             eligible, dismissed, pick["id"] if pick else None)
            st.session_state["random_pick"] = (settings, pick)
            if not pick:
                st.info("No unwatched watchlist films matched. Try broadening your filters.")
        except MetadataError as error:
            st.warning(str(error))
    if pick:
        st.subheader("From your watchlist", anchor=False)
        try:
            history = prediction_history(profile, settings[0], lambda path, **params: tmdb_get(path, api_key, **params))
        except MetadataError:
            history = {}
        card = movie_card({**pick, "reasons": []}, None, api_key, region, histories={"Predicted rating": history})
        st.html(f'<div class="search-result">{card}</div>')


def render_recommendations(profile, context, api_key, feedback_key, dismissed):
    st.subheader("Find your next movie", anchor=False)
    st.caption(f"Rated films: {len(profile['rated'])} · Watched films: {len(profile['watched'])} · Watchlist: {len(profile['watchlist'])}")
    if dismissed:
        st.button(
            "Clear hidden picks", key=f"clear_feedback_{feedback_key}",
            help="Remove Not interested and Seen it feedback saved for this diary in this browser.",
            on_click=clear_feedback, args=(feedback_key,),
        )
    with st.container(border=True, key=f"recommendation_options_{context}"):
        age_rating = st.selectbox(
            "Maximum age rating", ["Any rating", *AGE_RATINGS],
            key=f"filter_age_{context}", help="Uses U.S. film and TV ratings first, then approximate equivalents from the UK, Canada, and Australia. R and NC-17 share the highest option. Movies without a supported rating are skipped when you set a limit.",
        )
        watchlist_filter = st.selectbox(
            "Watchlist", ["Include watchlist films", "Watchlist only", "Exclude watchlist films"],
            disabled=not profile["watchlist"], key=f"watchlist_filter_{context}",
        )
        mood = mood_filter(f"recommendation_mood_{context}")
        watchlist_only = bool(profile["watchlist"]) and watchlist_filter == "Watchlist only"
        exclude_watchlist = bool(profile["watchlist"]) and watchlist_filter == "Exclude watchlist films"
        region, services, include_free = streaming_filters(api_key, "recommendation_watch_region")
        allow_rewatches = st.checkbox("Allow rewatches", key=f"filter_rewatch_{context}")
        submitted = st.button("Find recommendations", type="primary", width="stretch")
    settings = (context, age_rating, mood, watchlist_filter, allow_rewatches, region, services, include_free)
    if profile["watchlist"] and not exclude_watchlist:
        watchlist_picker(profile, api_key, settings, dismissed)
    if submitted:
        st.session_state.pop("recommendations", None)
        if not api_key:
            st.warning("Recommendations aren't available right now because the app's movie service isn't configured. Your diary is still available.")
            return
        progress = st.progress(0, text="Preparing recommendations…")
        try:
            result = recommend(
                profile,
                lambda path, **params: tmdb_get(path, api_key, **params),
                max_age_rating=None if age_rating == "Any rating" else age_rating, watchlist_only=watchlist_only, allow_rewatches=allow_rewatches,
                progress=progress_reporter(progress), exclude_watchlist=exclude_watchlist, candidate_pool=True, dismissed_ids=dismissed,
                streaming_region=region if services or include_free else None, mood=mood,
            )
        except MetadataError as error:
            st.warning(str(error))
            st.info("Your upload is unchanged. Try Find recommendations again in a moment.")
            return
        finally:
            progress.empty()
        st.session_state["recommendations"] = {
            "settings": settings, "result": result, "services": services, "include_free": include_free,
        }
    saved = st.session_state.get("recommendations", {})
    if saved.get("settings") != settings:
        st.caption("Choose your settings, then find recommendations. Your ratings stay in this session; TMDB receives only movie lookup requests.")
        return
    filtered = prepare_movie_batches(saved, context, dismissed)
    if filtered is not None:
        render_movie_batches(
            filtered, saved["batches"], profile["watched"], api_key, context, feedback_key,
            region=region,
        )


def render_movie_batches(result, batches, watched_films, api_key, context, feedback_key=None, region=None):
    for note in result["notes"]:
        st.caption(note)
    if not result["movies"]:
        return
    st.caption("Confidence counts rated films with a shared genre, director or cast member. Limited · under 5, moderate · 5–19, high · 20+.")
    shown = [movie for batch in batches for movie in batch]
    if not shown:
        st.caption("Fewer than four distinct films match these settings. Try broadening your filters.")
        return
    next_batch = recommendation_batch(result["movies"], shown)

    watched = watched_index(watched_films) if watched_films is not None else None
    histories = result.get("histories", {})
    for batch in batches:
        if feedback_key is None:
            cards = [movie_card(movie, watched, api_key, region, histories=histories) for movie in batch]
            st.html('<div class="movie-card-grid">' + "".join(cards) + "</div>")
        else:
            for offset in range(0, len(batch), 2):
                with st.container(key=f"feedback_row_{batch[offset]['id']}"):
                    for column, movie in zip(st.columns(2), batch[offset:offset + 2]):
                        with column:
                            st.html(movie_card(movie, watched, api_key, region, histories=histories))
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
        st.caption("No more groups of four match these settings.")



def movie_card(movie, watched, api_key, region=None, prediction=None, histories=None):
    movie_id = int(movie["id"])
    year = (movie.get("release_date") or "")[:4]
    title = escape(movie["title"]) + (f" ({escape(year)})" if year else "")
    predictions = {name: predict_rating(movie, history) for name, history in (histories or {}).items()}
    if prediction is not None and prediction.stars is not None:
        predictions["Predicted rating"] = prediction
    match = ""
    for name, value in predictions.items():
        label = f"{name} · Predicted rating" if len(predictions) > 1 else "Predicted rating"
        stars = f"{value.stars:g} / 5 ★" if value.stars is not None else "Not enough data"
        match += f'<div class="predicted-rating"><strong>{escape(label)}</strong><b>{stars}</b></div>'
        if value.estimated_range:
            match += f'<p class="movie-meta">Estimated range · {value.estimated_range}</p>'
    poster = movie.get("poster_path")
    image = poster_html(f"https://image.tmdb.org/t/p/w500{poster}" if poster else None, "movie-poster")
    runtime = f"{movie['runtime']} min" if movie.get("runtime") else "Runtime unavailable"
    score = f"TMDB {movie['vote_average']:.1f}/10" if movie.get("vote_count", 0) > 0 else "No TMDB rating yet"
    rating = movie.get("age_rating") or "Age rating unavailable"
    reasons = list(movie["reasons"])
    count = movie.get("support_count")
    if count is not None:
        noun = "film" if count == 1 else "films"
        qualifier = "at least " if watched is None else ""
        suffix = " each" if watched is None else ""
        match += f'<p class="movie-meta">{confidence(count)} confidence · {qualifier}{count} related {noun}{suffix}</p>'
    collection = movie.get("belongs_to_collection") or {}
    if watched is not None and collection.get("id"):
        try:
            series = tmdb_get(f"collection/{collection['id']}", api_key)
            note = franchise_note(movie, series.get("parts", []), watched)
            if note:
                reasons.insert(0, note)
        except MetadataError:
            pass
    explanation = "".join(f"<p>{escape(reason)}</p>" for reason in reasons)
    synopsis = escape(movie.get("overview") or "No synopsis available.")
    availability = watch_options(movie_id, region, api_key, movie.get("streaming")) if region and api_key else ""
    return f"""
        <article class="movie-card">
            {image}
            <h3>{title}</h3>
            <p class="movie-meta">{escape(f'{rating} · {runtime} · {score}')}</p>
            {match}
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
