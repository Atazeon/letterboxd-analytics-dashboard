from collections import defaultdict
from html import escape

import pandas as pd
import psycopg
import streamlit as st

from core.movie_metadata import (
    RATED_FIELDS,
    MetadataError,
    find_movie,
    parallel_lookup,
    rated_movie,
    tmdb_get,
)
from core.pairing import (
    compare_ratings,
    recommend_pair,
    shared_unwatched,
)
from storage.saved_profiles import username_key
from ui.wrapped_story import FORMATS, share_button
from ui.compatibility_card import compatibility_card, sample_label
from ui.library import example_diary
from ui.presentation import (
    film_url,
    loading_films,
    poster_grid,
    poster_limit,
    poster_tile,
    selected_palette,
)
from ui.recommendation_feedback import browser_items, save_item
from ui.recommendation_ui import (
    discovery_filters,
    lookup_button,
    lookup_failed,
    pool_cache,
    progress_reporter,
    render_movie_batches,
    streaming_blocked,
    shortlist_controls,
)
from ui.saved_profile_ui import profile_store, render_profile_summary, require_current_profile
from ui.streaming_preferences import sync_streaming_preferences


def render_compatibility(profiles, names):
    comparison, favorites, differences = compare_ratings(profiles)
    if comparison is None:
        st.info("Both profiles need to rate at least one film in common to see compatibility.")
        return

    score, count = comparison
    films = "film" if count == 1 else "films"

    def panel(title, rows, empty):
        content = f"<strong>{title}</strong>"
        if rows:
            content += f"<div class='diary-table' tabindex='0' role='region' aria-label='{title}'><table class='film-table'><thead><tr><th>Film</th><th>{escape(names[0])}</th><th>{escape(names[1])}</th></tr></thead><tbody>"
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
                You both rated {count} {films} · {sample_label(count)}</span>
            </div>
            <div class="match-lists">
                {panel("Shared favorites", favorites, "No films you both rated 4 stars or higher yet.")}
                {panel("Biggest rating differences", differences, "No rating differences outside your shared favorites.")}
            </div>
        </section>
    """)
    if share_button("Create compatibility card"):
        preview_compatibility(names, score, count, favorites, differences)


def pair_current(pair):
    versions = {name: record[1] for name, record in zip(pair["names"], pair["records"])}
    try:
        store = profile_store()
        if store is None:
            st.warning("Saved profiles are temporarily unavailable.")
            return False
        if store.versions_current(versions):
            return True
    except psycopg.Error:
        st.warning("Couldn’t refresh the profiles. Try again shortly.")
        return False
    st.session_state.pop("movie_pair", None)
    st.info("A profile changed. Load the profiles again for updated picks.")
    return False


@st.dialog("Movie Night card", width="large")
def preview_compatibility(names, score, count, favorites, differences=()):
    pair = st.session_state.get("movie_pair")
    if not pair or pair["names"] != names or not pair_current(pair):
        return
    controls, preview = st.columns([3, 2])
    with controls:
        shape = st.segmented_control("Format", list(FORMATS), default="Story", required=True)
        handles = names if st.checkbox("Show usernames", key="card_names_" + "-".join(names)) else ()
        titles = st.checkbox("Show film titles", True)
        ratings = st.checkbox("Show ratings", True)
        split = max([*differences, *favorites], key=lambda r: abs(r[1]-r[2]), default=None)
        if split and split[1] == split[2]:
            split = None
        options = [row for row in favorites if row != split]
        selected = st.multiselect("Shared favorites", options, default=options[:3], max_selections=3,
                                  format_func=lambda row: row[0]) if options else []
        png = compatibility_card(handles, score, count, selected, story=shape == "Story", palette=selected_palette(),
                                 portrait=shape == "Portrait", split=split, titles=titles, ratings=ratings)
        st.download_button("Download PNG", png, file_name="movie-night.png", mime="image/png", on_click="ignore")
    preview.image(png, width="stretch")


def genre_averages(rated, lookup):
    ratings = defaultdict(list)
    for film in rated:
        genres = lookup(film["title"], film["year"], film["tmdb_id"]) if film.get("tmdb_id") else lookup(film["title"], film["year"])
        if genres:
            for genre in set(genres):
                ratings[genre].append(film["rating"])
    return {genre: (sum(values) / len(values), len(values)) for genre, values in ratings.items()}


def render_genres(profiles, names, api_key, known):
    if not all(p["rated"] for p in profiles):
        st.caption("Both profiles need ratings to compare genres.")
        return

    def get(path, **params):
        return tmdb_get(path, api_key, **params)

    if not known:
        example = example_diary()[["Name", "Year", "Genres"]]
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

    left, right = [genre_averages(p["rated"], lookup) for p in profiles]
    common = left.keys() & right.keys()
    if not common:
        st.caption("No rated genres in common yet.")
        return
    rows = ""
    ranked = sorted(common, key=lambda g: (-min(left[g][0], right[g][0]), g))
    if len(ranked) > 5 and not st.toggle(f"Show all {len(ranked)} genres"):
        ranked = ranked[:5]
    for genre in ranked:
        x, y = left[genre][0], right[genre][0]
        label = "Both enjoy" if min(x, y) >= 4 else "Different tastes" if abs(x - y) >= 1 else "Similar ratings"
        rows += f"<tr><td>{escape(genre)}<br><small>{label}</small></td>"
        for average, count in (left[genre], right[genre]):
            rows += f"<td>{average:.1f} ★ <small>({count})</small></td>"
        rows += "</tr>"
    st.html(f"""<div class="diary-table genre-table" tabindex="0" role="region" aria-label="Genre preferences"><table class="film-table">
        <thead><tr><th>Genre</th><th>{escape(names[0])}</th><th>{escape(names[1])}</th></tr></thead>
        <tbody>{rows}</tbody></table></div>""")


@st.fragment(parallel=True)
def shared_posters(films, api_key):
    def get(path, **params):
        return tmdb_get(path, api_key, **params)

    def tile(film):
        try:
            details = rated_movie(film["title"], film["year"], get, film.get("tmdb_id"))
        except MetadataError:
            details = {}
        return poster_tile(f"{film['title']} ({film['year']})", details.get("poster_path"), link=film_url(details.get("id")))

    st.html(poster_grid(list(parallel_lookup(tile, films))))


@st.fragment
def render_pairing(api_key, loaded_username=None):
    require_current_profile()
    sync_streaming_preferences()
    view = st.session_state.get("page") if "diary_source" in st.session_state else None
    comparing = view == "Compatibility"
    if view is None:
        st.subheader("Who’s watching?", anchor=False)
    use_loaded = False
    if loaded_username:
        key = f"pair_use_loaded_{loaded_username.lower()}"
        st.session_state.setdefault(key, True)
        use_loaded = st.checkbox("Use my loaded profile", key=key)
    recent_key = "recent-" + (loaded_username.lower() if loaded_username else "guest")
    recent = browser_items(recent_key).get("groups", [])
    if not isinstance(recent, list):
        recent = []
    groups = [group for group in recent if isinstance(group, str) and (not comparing or group.count(",") == 1)
              and (not use_loaded or group.split(",")[0] == loaded_username.lower())]
    selected = None
    if groups:
        with st.popover("Recent groups", icon=":material/history:"):
            for group in groups:
                if st.button(group.replace(",", ", "), key=f"recent_{group}"):
                    selected = group.split(",")
            st.button("Clear recent groups", on_click=save_item, args=(recent_key, "groups", None))
    if selected:
        if not use_loaded:
            st.session_state["pair_input_1"] = selected[0]
        target = "pair_input_friend" if comparing else "pair_input_0" if use_loaded else "pair_input_2"
        st.session_state[target] = ", ".join(selected[1:])
    with st.form("pair_profiles"):
        if use_loaded:
            first_name = loaded_username
            others = st
        else:
            first, others = st.columns(2)
            first_name = first.text_input("First saved username", key="pair_input_1")
        if comparing:
            friends = others.text_input("Friend’s saved username" if use_loaded else "Second saved username",
                                        key="pair_input_friend", placeholder="sam")
        else:
            friends = others.text_input("Friends’ saved usernames", key="pair_input_0" if use_loaded else "pair_input_2",
                                        placeholder="sam, alex", help="Separate saved usernames with commas for a group.")
        loaded = st.form_submit_button("Load profiles", type="primary", width="stretch")
    if loaded or selected:
        if comparing and ("," in friends or "," in first_name):
            st.error("Enter one username per person. For group picks, open Find a film.")
            return
        st.session_state.pop("night_view", None)
        previous = st.session_state.pop("movie_pair", None)
        try:
            names = tuple(username_key(name) for name in [first_name, *friends.split(",")])
            if len(set(names)) != len(names):
                st.error("Enter each username only once.")
                return
            store = profile_store()
            if store is None:
                st.info("Saved profiles are temporarily unavailable. Try Movie Night again later.")
                return
            lookup = (lambda path, **params: tmdb_get(path, api_key, **params)) if api_key else None
            records = tuple(parallel_lookup(lambda name: store.load(name, get=lookup), names))
            missing = [name for name, record in zip(names, records) if record is None]
            if missing:
                st.info("No saved profile for " + ", ".join(missing) + ". Save a Letterboxd ZIP first.")
                return
            group = ",".join(names)
            if previous and previous["names"] == names and previous["records"] == records:
                st.session_state["movie_pair"] = previous
            else:
                st.session_state["movie_pair"] = {"names": names, "records": records}
            if recent[:1] != [group]:
                save_item(recent_key, "groups", [group, *[g for g in recent if g != group][:3]])
                st.rerun()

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
    if not pair_current(pair):
        return
    profiles = [record[0] for record in records]
    if len(names) == 2:
        with st.container(key="pair_summaries"):
            for column, name, record in zip(st.columns(2), names, records):
                with column:
                    render_profile_summary(name, *record, share=False)
        if view is None:
            st.session_state.setdefault("night_view", "Compatibility")
            view = st.segmented_control("Movie Night view", ["Compatibility", "Find a film"],
                                    required=True, key="night_view", label_visibility="collapsed", width="stretch")
        if view == "Compatibility":
            render_compatibility(profiles, names)
            st.subheader("Genre preferences", anchor=False)
            render_genres(profiles, names, api_key, pair.setdefault("genres", {}))
            return
    elif comparing:
        st.info("Compatibility compares two people. Load two usernames above or return to Find a film for group picks.")
        return
    else:
        st.caption(f"{len(names)} viewers · " + " · ".join(names))

    context = "-".join(names)
    with st.container(border=True, key=f"pair_options_{context}"):
        filters, options = discovery_filters(context, api_key, group=True)
        rating, mood, region, services, include_free = filters
        if streaming_blocked(services):
            return
        _, rewatch, excluded, display, variety = options
        settings = (excluded, rating, mood, rewatch, region, services, include_free)
        cache = pool_cache(pair, "cache")
        submitted = lookup_button("Find movie-night picks", cache, settings)
    if submitted:
        if not api_key:
            st.warning("The film service is unavailable right now.")
            return
        progress = st.progress(0, text="Preparing Movie Night…")
        try:
            with loading_films("Selecting films…", count=4):
                result = recommend_pair(
                    names, profiles,
                    lambda path, **params: tmdb_get(path, api_key, **params),
                    max_age_rating=None if rating == "Any rating" else rating,
                    allow_rewatch=rewatch, progress=progress_reporter(progress, group=True), cache=cache,
                    streaming_region=region if services or include_free else None, mood=mood, excluded=excluded,
                )
        except MetadataError as error:
            lookup_failed(cache, settings, error)
        finally:
            progress.empty()
        cache.pop("failed", None)
        pair["picks"] = {"result": result, "settings": settings, "services": services, "include_free": include_free}
    shortlist = pair.setdefault("shortlist", {})
    shortlist_controls(shortlist, display)
    picks = pair.get("picks")
    if picks and picks.get("settings") == settings:
        render_movie_batches(picks, None, api_key, f"pair-{context}", region=region, display=display, variety=variety, shortlist=shortlist)

    shared_films = shared_unwatched(profiles)
    if shared_films:
        st.subheader(f"Shared watchlist · {len(shared_films)} unwatched", anchor=False)
        if api_key:
            limit = poster_limit("shared_columns")
            shared_posters(shared_films[:limit], api_key)
            shared_films = shared_films[limit:]
        if shared_films:
            st.dataframe(pd.DataFrame([(film["title"], film["year"]) for film in shared_films],
                                      columns=["Film", "Year"]), hide_index=True, width="stretch")
    else:
        st.caption("No unseen films on everyone’s watchlist yet.")
