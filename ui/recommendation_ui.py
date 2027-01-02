from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from html import escape
from random import randrange
from time import time
import re

from cachetools import TTLCache
import requests
import streamlit as st

from core.movie_metadata import MetadataError, parallel_lookup, title_key, tmdb_get
from ui.recommendation_feedback import clear_feedback, save_item as record_feedback
from core.recommendations import rating_label, upcoming_releases, AGE_RATINGS, MOODS, confidence, matched_films, predict_rating, rank_watchlist, rating_history, matches_mood, movie_age_rating, random_watchlist_pick, franchise_note, recommend, recommendation_batch, watched_index
from ui.presentation import loading_films, film_url, poster_grid, poster_limit, poster_html, poster_tile
from core.recommendations import excluded_content, EXCLUSIONS
from ui.pick_filters import pick_filters, WATCHLIST, DISPLAY
from ui.watchlist_tools import watchlist_tools
from ui.streaming_preferences import remember_streaming
from ui.saved_profile_ui import require_current_profile, saved_result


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


@st.cache_data(ttl=3600, max_entries=150, show_spinner=False)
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
    "primevideo": "Amazon Prime Video",
    "primevideowithads": "Amazon Prime Video",
    "max": "HBO Max",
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
        if not name or (subscription_plans is not None and not provider.get("provider_id")):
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
    if default_region:
        names.setdefault(default_region, default_region)
    st.session_state[key] = default_region if default_region in names else None
    with st.container(key=f"{key}_filters"):
        country_column, service_column = st.columns(2)
    region = country_column.selectbox(
        "Country",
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

    placeholder = "Any service"
    if not region:
        placeholder = "Select a country first"
    elif not services:
        placeholder = "Streaming services unavailable"
    saved_services = preferences.get("services", [])
    saved_names = {service_key(service_name(name)) for name in saved_services}
    if region and not services:
        services = {name: set() for name in saved_services}
    main, channels = service_menus(services)
    main_key = f"{key}_services"
    channels_key = f"{key}_channels"
    st.session_state[main_key] = [name for name in main if service_key(name) in saved_names]
    st.session_state[channels_key] = [name for name in channels if service_key(name) in saved_names]
    selected = service_column.multiselect(
        "Services",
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
        "Include free films, with or without ads",
        key=free_key,
        disabled=not region,
        on_change=remember_streaming,
        args=(key,),
    )
    if any(not services[name] for name in selected):
        return region, None, include_free
    return region, sorted({provider_id for name in selected for provider_id in services[name]}), include_free


def streaming_blocked(services):
    if services is not None:
        return False
    st.warning("Your saved streaming services couldn’t load. Retry or remove those services to continue.")
    st.button("Retry streaming services")
    return True


def watch_options(movie_id, region, api_key, availability=None, title=""):
    summary = f'<summary aria-label="Where to watch {title}">Where to watch' if title else "<summary>Where to watch"
    if availability is None:
        try:
            regions = tmdb_get(f"movie/{movie_id}/watch/providers", api_key).get("results", {})
        except MetadataError:
            return f"<details>{summary}</summary><p>Streaming listings are temporarily unavailable.</p></details>"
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
                brand = re.sub(r"\s*\(?(?:(?:amazon|apple tv|roku|prime video) channels?|store)\)?$", "",
                               provider["provider_name"], flags=re.I)
                name = service_name(brand or provider["provider_name"])
                if path not in logos.values():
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
    return f"<details>{summary} {icons}</summary>" + "".join(options) + "</details>"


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


def pool_cache(state, key):
    cache = state.setdefault(key, {})
    if "shared" not in cache:
        cache["shared"] = st.session_state.setdefault("shared_tastes", TTLCache(maxsize=6, ttl=3600))
    return cache


def lookup_button(label, cache, settings):
    if cache.get("failed") == settings:
        st.warning(cache["error"])
        label = "Retry failed lookups"
    return st.button(label, type="primary", width="stretch")


def lookup_failed(cache, settings, error):
    cache.update(failed=settings, error=str(error))
    st.rerun()


def progress_reporter(slot, group=False):
    def report(stage, done=0, total=0):
        if total:
            fraction = done / total
            if group:
                start, weight = {"Comparing profiles": (0, 45), "Comparing possible picks": (45, 40),
                                 "Ranking films for everyone": (85, 15)}[stage]
                fraction = (start + weight * fraction) / 100
            slot.progress(fraction, text=f"{stage} · {done} of {total}")
        else:
            slot.info(stage)
    return report


def match_history(ratings, get):
    failures = []
    history = rating_history((movie, film["rating"]) for film, movie in matched_films(ratings, get, failures))
    if failures and not history:
        raise failures[0]
    history.incomplete = bool(failures)
    return history


def prediction_history(profile, context, get):
    cached = st.session_state.get("prediction_history")
    if not cached or cached[0] != context:
        with loading_films(f"Comparing {len(profile['rated']):,} ratings…"):
            cached = (context, match_history(profile["rated"], get))
            if not getattr(cached[1], "incomplete", False):
                st.session_state["prediction_history"] = cached
    return cached[1]


def watchlist_availability(rows, watched, region, services, free, get, cache=None):
    def lookup(mid):
        try:
            return get(f"movie/{mid}/watch/providers").get("results", {}).get(region, {})
        except MetadataError:
            return None

    ids = list(dict.fromkeys(r["id"] for r in rows if r.get("id")))
    listings = {}
    if cache is not None:
        key = (region, int(time() // 3600))
        if key not in cache:
            cache.clear()
        listings = cache.setdefault(key, {})
    missing = [mid for mid in ids if mid not in listings]
    errors = 0
    for mid, offers in zip(missing, parallel_lookup(lookup, missing)):
        if offers is None:
            errors += 1
        else:
            listings[mid] = offers
    seen = watched_index(watched)
    subscriptions = Counter()
    counted = set()
    visible = []
    for row in rows:
        mid = row.get("id")
        offers = listings.get(mid) or {}
        providers = group_services(offers.get("flatrate", []))
        if mid and mid not in counted and mid not in seen and row.get("key") not in seen:
            subscriptions.update(providers.keys())
            counted.add(mid)
        if services or free:
            if not matches_streaming({"streaming": offers}, services, False, free):
                continue
            providers = {name: ids for name, ids in providers.items() if ids.intersection(services)}
        labels = list(providers)
        if (free or not services) and (offers.get("free") or offers.get("ads")):
            labels.append("Free" if offers.get("free") else "Free with ads")
        visible.append({**row, "Streaming": ", ".join(labels) or "—"})
    return visible, subscriptions, errors


def prediction_label(row):
    return rating_label(row["Predicted rating"], row["Estimated range"]) or "—"


def prediction_tile(row, days=None):
    details = ""
    if row["Predicted rating"] is not None:
        details = f'<div class="poster-stats"><span>Predicted rating</span><b>{escape(prediction_label(row))}</b></div>'
    if days is not None:
        details += f"<small>{days:,} days on list</small>"
    if "Streaming" in row:
        details += f'<small>{escape(row["Streaming"])}</small>'
    return poster_tile(row["Film"], row.get("poster"), details, film_url(row.get("id")))


def render_watchlist_ranking(profile, context, api_key, streaming=(None, (), False), diary=None, owner="example"):
    watchlist = profile["watchlist"]
    if not watchlist or not api_key:
        return

    def get(path, **params):
        return tmdb_get(path, api_key, **params)

    key = (context, date.today())
    saved = st.session_state.get("watchlist_ranking")
    if not saved or saved[0] != key:
        try:
            history = None
            rows = saved_result("watchlist")
            if rows is None:
                history = prediction_history(profile, context, get)
                with loading_films(f"Ranking {len(watchlist):,} watchlist films…"):
                    rows = rank_watchlist(watchlist, history, get)
                if not getattr(history, "incomplete", False) and not any(row.get("retry") for row in rows):
                    saved_result("watchlist", rows)
            else:
                for row in rows:
                    row["key"] = tuple(row["key"])
            saved = (key, rows)
            if not getattr(history, "incomplete", False):
                st.session_state["watchlist_ranking"] = saved
        except MetadataError:
            st.warning("Couldn’t load your ratings. Try again in a moment.")
            st.button("Retry watchlist lookup")
            return
    rows = saved[1]
    failed = [row["retry"] for row in rows if row.get("retry")]
    if failed and st.button("Retry watchlist lookup"):
        history = prediction_history(profile, context, get)
        rows = rank_watchlist(failed, history, get, rows)
        if getattr(history, "incomplete", False):
            st.session_state.pop("watchlist_ranking", None)
            st.rerun()
        st.session_state["watchlist_ranking"] = (key, rows)
        if not any(row.get("retry") for row in rows):
            saved_result("watchlist", rows)
        st.rerun()
    ages, unseen = watchlist_tools(rows, profile, diary, owner)
    region, services, free = streaming
    compare = region and st.toggle("Compare subscriptions")
    if region and (services or free) and st.checkbox("Show full watchlist", help="Ignore streaming filters in the ranking only."):
        services, free = [], False
    if region and (services or free or compare):
        with loading_films("Checking streaming availability…"):
            rows, counts, errors = watchlist_availability(
                rows, profile.get("watched", []), region, services, free, get,
                st.session_state.setdefault("watchlist_offers", {}),
            )
        if compare and counts:
            st.caption("Unwatched films included with each subscription · JustWatch")
            main, channels = service_menus(counts)
            for label, names in (("Subscription", main), ("Add-on channel", channels)):
                if names:
                    st.dataframe([{label: name, "Films": counts[name]}
                                  for name in sorted(names, key=counts.get, reverse=True)],
                                 hide_index=True, width="stretch")
        elif compare and not errors:
            st.info("No subscriptions cover your unwatched films in this country.")
        if errors:
            st.warning(f"Streaming lookups failed for {errors} films.")
            st.button("Retry availability")
        if services or free:
            matched = sum(row["Film"] in unseen for row in rows)
            st.caption(f"{matched:,} of {len(unseen):,} unwatched films match · [JustWatch](https://www.justwatch.com/)")
        else:
            st.caption("Streaming by [JustWatch](https://www.justwatch.com/)")
        if not rows:
            st.info("No matching films. Clear the streaming filters to see your full watchlist.")
            return
    limit = poster_limit("watchlist_columns")
    cards = []
    table = []
    for row in rows:
        if row["Predicted rating"] is not None and len(cards) < limit:
            cards.append(prediction_tile(row, ages.get(row["Film"])))
        else:
            table.append({"Film": row["Film"], "Predicted rating": prediction_label(row)})
            if ages:
                table[-1]["Days on list"] = ages.get(row["Film"])
            if "Streaming" in row:
                table[-1]["Streaming"] = row["Streaming"]
    if cards:
        st.html(poster_grid(cards))
    if table:
        columns = {"Predicted rating": st.column_config.TextColumn("Prediction", width=104)} if limit == 2 else {}
        st.dataframe(table, hide_index=True, width="stretch", column_config=columns)


def age_and_mood(context, group=False):
    scope = "pair" if group else "recommendation"
    age, tone = st.columns(2)
    with age:
        age_rating = st.selectbox(
            "Maximum age rating", ["Any rating", *AGE_RATINGS],
            key=f"filter_pair_age_{context}" if group else f"filter_age_{context}", help="Uses U.S. film and TV ratings first, then approximate equivalents from the UK, Canada, and Australia. R and NC-17 share the highest option. Films without a supported rating are skipped when you set a limit.",
        )
    with tone:
        mood = mood_filter(f"{scope}_mood_{context}")
    return age_rating, mood


def discovery_filters(context, api_key, *, group=False, similar=False, has_watchlist=False, feedback_key=None, choices=None):
    key = "pair_watch_region" if group else "recommendation_watch_region"
    age, mood = age_and_mood(context, group)
    streaming, options = st.columns(2)
    with streaming.popover("Where to watch", icon=":material/live_tv:", width="stretch"):
        region, services, free = streaming_filters(api_key, key)
    with options.popover("More filters", icon=":material/tune:", width="stretch"):
        if choices and st.button(f"Hidden films ({len(choices)})", icon=":material/visibility_off:"):
            hidden_films(feedback_key, api_key, choices)
        watchlist, rewatch, excluded, display, variety = pick_filters(context, group, similar, has_watchlist)

    active = [] if variety == "Balanced" else [variety]
    if region:
        active.extend([f"Region · {region}", *st.session_state[key + "_services"], *st.session_state[key + "_channels"]])
    if free:
        active.append("Free with or without ads")
    if watchlist != WATCHLIST[0]:
        active.append(watchlist)
    if rewatch:
        active.append("One rewatch allowed" if group else "Rewatches allowed")
    if excluded:
        active.append("Excluding " + ", ".join(excluded))
    if display != DISPLAY[0]:
        active.append(display)
    if active:
        st.caption(" · ".join(active))
    return (age, mood, region, services, free), (watchlist, rewatch, excluded, display, variety)


def render_watchlist(profile, context, api_key, dismissed, diary=None, owner="example"):
    if not profile["watchlist"]:
        st.info("Add films to your Letterboxd watchlist and upload a new export to see them ranked here.")
        random_pick_controls(profile, context, api_key, dismissed, (None, [], False))
        return
    streaming = streaming_filters(api_key, "recommendation_watch_region")
    if streaming_blocked(streaming[1]):
        return
    random_pick_controls(profile, context, api_key, dismissed, streaming)
    render_watchlist_ranking(profile, context, api_key, streaming, diary, owner)


@st.fragment
def random_pick_controls(profile, context, api_key, dismissed, streaming):
    require_current_profile()
    region, services, free = streaming
    with st.container(horizontal=True):
        submitted = bool(profile["watchlist"]) and st.button(
            "Random pick", type="primary", help="Choose an unseen film using your pick and streaming filters.")
        upcoming = st.button("Upcoming releases", icon=":material/calendar_month:")
        options = st.popover("Pick filters")
    with options:
        age, mood = age_and_mood(context)
        excluded = st.multiselect("Exclude", EXCLUSIONS, key=f"filter_exclude_{context}")
        display = st.selectbox("Blind recommendations", DISPLAY, key=f"filter_display_{context}")
    if upcoming:
        show_upcoming(profile, context, api_key, dismissed, age, excluded, display)
    if not profile["watchlist"]:
        return
    settings = (context, age, mood, region, services, free, excluded)

    def eligible(movie):
        tier, label = movie_age_rating(movie)
        if age != "Any rating" and (tier is None or tier > AGE_RATINGS.index(age)):
            return False
        movie["age_rating"] = label
        movie["streaming"] = movie.get("watch/providers", {}).get("results", {}).get(region, {})
        return not excluded_content(movie, excluded) and matches_mood(movie, mood) and (not (services or free) or matches_streaming(movie, services, False, free))

    saved, pick = st.session_state.get("random_pick", (None, None))
    if saved != settings or (pick and pick["id"] in dismissed):
        pick = None
    if submitted:
        try:
            with loading_films("Finding an unwatched film…"):
                pick = random_watchlist_pick(profile, lambda path, **params: tmdb_get(path, api_key, **params),
                                             eligible, dismissed, pick["id"] if pick else None)
            st.session_state["random_pick"] = (settings, pick)
            if not pick:
                st.info("No unwatched watchlist films matched. Try broadening your filters.")
        except MetadataError as error:
            st.warning(str(error))
    if pick:
        try:
            history = prediction_history(profile, context, lambda path, **params: tmdb_get(path, api_key, **params))
        except MetadataError:
            history = {}
        card = movie_card({**pick, "reasons": []}, None, api_key, region, histories={"Predicted rating": history}, display=display)
        st.html(f'<div class="search-result">{card}</div>')


@st.dialog("Upcoming releases", width="large")
def show_upcoming(profile, context, api_key, dismissed, age_rating, excluded, display):
    require_current_profile()
    today = date.today()
    st.caption("Popular films opening worldwide in the next 180 days, ranked by predicted rating. Local dates may vary.")

    def get(path, **params):
        return tmdb_get(path, api_key, **params)

    try:
        history = prediction_history(profile, context, get)
        with loading_films("Checking release dates…"):
            picks = upcoming_releases(get, history, profile["watched"], dismissed, today,
                                      None if age_rating == "Any rating" else age_rating, excluded)
    except MetadataError:
        st.warning("Couldn’t load upcoming releases. Try again later.")
        return
    if not picks:
        st.info("No matching releases yet. Many upcoming films have no age rating.")
        return
    cards = []
    for movie, prediction in picks:
        release = date.fromisoformat(movie["release_date"])
        days = (release - today).days
        countdown = "Tomorrow" if days == 1 else f"In {days} days"
        stars = prediction.label or "Unranked"
        if display != DISPLAY[0]:
            stars = f"<details><summary>Rating</summary>{stars}</details>"
        details = f'<div class="poster-stats"><span>{release:%b %d} · {countdown}</span><b>{stars}</b></div>'
        cards.append(poster_tile(movie["title"], movie.get("poster_path"), details, film_url(movie["id"])))
    st.html(poster_grid(cards, ranked=True))


@st.dialog("Hidden films")
def hidden_films(key, api_key, choices):
    require_current_profile()
    for mid, value in choices.items():
        if isinstance(value, dict):
            title, reason = value.get("title", f"Film {mid}"), value.get("reason", "Hidden")
        else:
            reason = value
            try:
                title = tmdb_get(f"movie/{mid}", api_key)["title"]
            except (MetadataError, KeyError):
                title = f"Film {mid}"
        with st.container(horizontal=True, vertical_alignment="center"):
            st.text(f"{title} · {reason}")
            if st.button("Restore", key=f"restore_{mid}"):
                record_feedback(key, mid, None)
                st.rerun()
    if st.button("Restore all films"):
        clear_feedback(key)
        st.rerun()


def closest_agreement(movies, histories):
    candidates = []
    for movie in movies:
        predictions = movie.get("predictions", {})
        stars = [predictions[name].stars for name in histories if name in predictions]
        if len(stars) == len(histories) and len(stars) >= 2 and None not in stars:
            candidates.append((max(stars) - min(stars), -min(stars), movie["title"]))
    return min(candidates) if candidates else None


def toggle_pick(shortlist, movie):
    mid = movie["id"]
    if mid in shortlist:
        del shortlist[mid]
    else:
        shortlist[mid] = movie


def shortlist_controls(shortlist, display):
    if not shortlist:
        return
    with st.container(border=True):
        st.markdown("**Shortlist**")
        tiles = []
        for movie in shortlist.values():
            details = []
            if movie.get("runtime"):
                details.append(f'{movie["runtime"]} min')
            if display == DISPLAY[0]:
                for name, prediction in movie.get("predictions", {}).items():
                    if prediction.stars is not None:
                        details.append(f"{escape(name)} · {prediction.stars:.1f} ★")
            tiles.append(poster_tile(movie["title"], movie.get("poster_path"),
                                     '<div class="poster-stats">' + "<br>".join(details) + "</div>", film_url(movie["id"])))
        st.html(poster_grid(tiles))
        with st.popover("Edit shortlist"):
            for mid, movie in shortlist.items():
                st.button(f"Remove {movie['title']}", key=f"remove_short_{mid}", on_click=shortlist.pop, args=(mid,))
            st.button("Clear shortlist", on_click=shortlist.clear)


def render_recommendations(profile, context, api_key, feedback_key, choices, similar=None):
    dismissed = set(choices)
    if similar:
        st.subheader(f"Films like {similar[1]}", anchor=False)
    shortlist = st.session_state.setdefault("shortlists", {})
    for mid in dismissed:
        shortlist.pop(mid, None)
    with st.container(border=True, key=f"recommendation_options_{context}"):
        filters, options = discovery_filters(
            context, api_key, similar=bool(similar), has_watchlist=bool(profile["watchlist"]),
            feedback_key=feedback_key, choices=choices,
        )
        age_rating, mood, region, services, include_free = filters
        if streaming_blocked(services):
            return
        watchlist_filter, allow_rewatches, excluded, display, variety = options
        watchlist_only = watchlist_filter == "Watchlist only"
        exclude_watchlist = watchlist_filter == "Exclude watchlist films"
        settings = (context, excluded, age_rating, mood, watchlist_filter, allow_rewatches, region, services, include_free, similar)
        cache = pool_cache(st.session_state, "recommendation_cache")
        submitted = lookup_button("Show similar films" if similar else "Find recommendations", cache, settings)
    shortlist_controls(shortlist, display)
    result_key = "similar_results" if similar else "recommendations"
    if submitted:
        if not api_key:
            st.warning("Recommendations are temporarily unavailable. Your diary is still available.")
            return
        progress = st.progress(0, text="Preparing recommendations…")
        try:
            with loading_films("Selecting films…", count=4):
                result = recommend(
                    profile,
                    lambda path, **params: tmdb_get(path, api_key, **params),
                    max_age_rating=None if age_rating == "Any rating" else age_rating, watchlist_only=watchlist_only, allow_rewatches=allow_rewatches,
                    cache=cache,
                    progress=progress_reporter(progress), exclude_watchlist=exclude_watchlist, candidate_pool=True, dismissed_ids=dismissed,
                    streaming_region=region if services or include_free else None, mood=mood, similar=similar, explore=True, excluded=excluded,
                )
        except MetadataError as error:
            lookup_failed(cache, settings, error)
        finally:
            progress.empty()
        cache.pop("failed", None)
        history = result.get("histories", {}).get("Predicted rating")
        if history and not getattr(history, "incomplete", False):
            st.session_state["prediction_history"] = (context, history)
        st.session_state[result_key] = {
            "explore_slot": randrange(3), "settings": settings, "result": result, "similar": similar, "services": services, "include_free": include_free,
        }
    saved = st.session_state.get(result_key, {})
    if saved.get("settings") != settings:
        return
    render_movie_batches(saved, profile["watched"], api_key, context, feedback_key, region, dismissed, display, variety, shortlist)


@st.cache_resource
def card_workers():
    return ThreadPoolExecutor(max_workers=4, thread_name_prefix="next-picks")


def render_movie_batches(saved, watched_films, api_key, context, feedback_key=None, region=None, dismissed=(), display=DISPLAY[0], variety="Balanced", shortlist=None):
    result = saved["result"]
    if not result["movies"]:
        st.info(result["notes"][-1] if result["notes"] else "No matches. Try changing your filters.")
        return
    movies = [movie for movie in result["movies"] if movie["id"] not in dismissed]
    if not movies:
        st.caption("You’ve hidden all of these picks. Find recommendations again for more.")
        return

    services = set(saved.get("services", ()))
    rentals = saved.get("include_rentals", False)
    free = saved.get("include_free", False)
    if services or free:
        movies = [movie for movie in movies if matches_streaming(movie, services, rentals, free)]

    def next_picks(shown):
        return recommendation_batch(movies, shown, ranked=bool(saved.get("similar")),
                                    allow_partial=bool(saved.get("country")),
                                    variety_mode=variety,
                                    explore=variety == "Adventurous" or (
                                        variety == "Balanced" and len(shown) // 4 % 3 == saved.get("explore_slot")))

    filters = (frozenset(dismissed), rentals, variety)
    if saved.get("batch_filters") != filters:
        shown = []
        batches = []
        for _ in range(max(1, len(saved.get("batches", [])))):
            batch = next_picks(shown)
            if not batch:
                break
            batches.append(batch)
            shown.extend(batch)
        saved.update(batches=batches, batch_filters=filters, cards={}, pending_cards={})

    batches = saved["batches"]
    if not batches:
        st.info("Fewer than four distinct films match these settings. Try broadening your filters.")
        if (services or free) and not rentals and st.button("Include rentals", key=f"include_rentals_{context}"):
            saved["include_rentals"] = True
            st.rerun()
        return
    if rentals:
        st.caption("Rental options are included in these picks.")
    shown = [movie for batch in batches for movie in batch]
    next_batch = next_picks(shown)

    watched = watched_index(watched_films) if watched_films is not None else None
    histories = result.get("histories", {})

    def card(movie):
        return movie_card(movie, watched, api_key, region, histories=histories, display=display)

    if saved.get("card_view") != (display, region):
        saved.update(card_view=(display, region), cards={}, pending_cards={})
    cards = saved["cards"]
    pending = saved["pending_cards"]
    uncached = []
    for movie in shown:
        mid = movie["id"]
        if mid in pending:
            prepared, task = pending.pop(mid)
            cards[mid] = task.result()
            movie["predictions"] = prepared["predictions"]
        elif mid not in cards:
            uncached.append(movie)
    if uncached:
        cards.update((movie["id"], html) for movie, html in zip(uncached, parallel_lookup(card, uncached)))
    if watched is None and display == DISPLAY[0]:
        agreement = closest_agreement(shown, histories)
        if agreement:
            gap, _, title = agreement
            st.info(f"Closest agreement · {escape(title)} · {gap:g} ★ between the highest and lowest predictions")
    for batch in batches:
        for offset in range(0, len(batch), 2):
            with st.container(key=f"feedback_row_{batch[offset]['id']}"):
                for column, movie in zip(st.columns(min(2, len(batch) - offset)), batch[offset:offset + 2]):
                    with column:
                        mid = movie["id"]
                        st.html(cards[mid])
                        if shortlist is not None:
                            added = mid in shortlist
                            st.button("Shortlisted" if added else "Shortlist", key=f"short_{context}_{mid}",
                                      icon=":material/bookmark:" if added else ":material/bookmark_add:",
                                      width="stretch", on_click=toggle_pick, args=(shortlist, movie))
                        if feedback_key:
                            for action, label in zip(st.columns(2), ("Not interested", "Seen it")):
                                action.button(label, key=f"feedback_{context}_{mid}_{label}", width="stretch",
                                              on_click=record_feedback, args=(feedback_key, mid, {
                                                  "title": movie["title"], "reason": label,
                                              }))

    if next_batch:
        st.button("More recommendations", key=f"more_{context}", width="stretch",
                  on_click=batches.append, args=(next_batch,))
        if shortlist is not None and not pending:
            workers = card_workers()
            for movie in next_batch:
                prepared = {**movie, "predictions": movie.get("predictions", {}).copy()}
                pending[movie["id"]] = (prepared, workers.submit(card, prepared))



def movie_card(movie, watched, api_key, region=None, prediction=None, histories=None, display=DISPLAY[0]):
    movie_id = int(movie["id"])
    year = (movie.get("release_date") or "")[:4]
    title = escape(movie["title"]) + (f" ({escape(year)})" if year else "")
    if movie.get("country_fallback"):
        histories = None
    predictions = movie.setdefault("predictions", {}) if histories else {}
    for name, history in (histories or {}).items():
        if name not in predictions:
            predictions[name] = predict_rating(movie, history)
    if prediction is not None and prediction.stars is not None:
        predictions["Predicted rating"] = prediction
    group = len(predictions) > 1
    match = "<strong>Predicted ratings</strong>" if group else ""
    for name, value in predictions.items():
        if movie.get("explore_genre") and value.stars is None:
            continue
        label = escape(name) if group else "Predicted rating"
        stars = f"{value.stars:.1f} / 5 ★" if value.stars is not None else "Not enough data"
        if group and value.estimated_range:
            stars += f' <small>({value.estimated_range})</small>'
        match += f'<div class="predicted-rating"><strong>{label}</strong><b>{stars}</b></div>'
        if value.estimated_range and not group:
            match += f'<p class="movie-meta">Estimated range · {value.estimated_range}</p>'
    poster = movie.get("poster_path")
    image = poster_html(f"https://image.tmdb.org/t/p/w500{poster}" if poster else None,
                        movie["title"], film_url(movie_id), "movie-poster")
    metadata = [movie.get("age_rating")]
    if movie.get("runtime"):
        metadata.append(f"{movie['runtime']} min")
    if movie.get("vote_count") and movie.get("vote_average") is not None:
        score = f"TMDB {movie['vote_average']:.1f}/10"
        if display == DISPLAY[0]:
            metadata.append(score)
        else:
            match = f"<p>{score}</p>" + match
    meta = escape(" · ".join(filter(None, metadata)))
    reasons = list(movie["reasons"])
    count = movie.get("support_count")
    if count is not None and not (movie.get("country_fallback") or movie.get("explore_genre")):
        noun = "film" if count == 1 else "films"
        qualifier = "at least " if watched is None else ""
        suffix = " each" if watched is None else ""
        strength = min((p.strong for p in predictions.values()), default=None)
        match += f'<p class="movie-meta">{confidence(count, strength)} confidence · {qualifier}{count} related {noun}{suffix}</p>'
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
    if genre := movie.get("explore_genre"):
        explanation = f'<strong class="explore-genre">Try something different · {escape(genre)}</strong>' + explanation
    plot = f'<details><summary aria-label="Synopsis for {title}">Synopsis</summary><p>{synopsis}</p></details>'
    if display != DISPLAY[0]:
        reveal = "Reveal ratings"
        if display == DISPLAY[2]:
            reveal += " and synopsis"
            explanation += f"<p>{synopsis}</p>"
            plot = ""
        explanation = f"<details><summary>{reveal}</summary>{match}{explanation}</details>"
        match = ""
    availability = watch_options(movie_id, region, api_key, movie.get("streaming"), title) if region and api_key else ""
    return f"""
        <article class="movie-card" aria-label="{title}">
            <div class="movie-header">
                {image}
                <div><h3>{title}</h3><p class="movie-meta">{meta}</p>{match}</div>
            </div>
            {explanation}
            <div class="movie-card-actions">
                {plot}
                {availability}
            </div>
        </article>
    """
