import json
from datetime import date
from functools import partial
from html import escape
from random import choice

import pandas as pd
import streamlit as st

from core.movie_metadata import CANDIDATE_FIELDS, MetadataError, parallel_lookup, tmdb_get
from core.diary_data import rating_minimum
from core.recommendations import discovery_eligible, predict_rating, recommend, watched_index, watched_movie
from ui.movie_search import filmography, movie_label
from ui.presentation import (draw_line, film_url, loading_films, png_bytes, poster_grid, poster_limit,
                             poster_tile, selected_palette, story_canvas, summary_cards)
from ui.recommendation_feedback import read_feedback
from ui.recommendation_ui import pool_cache, prediction_history
from ui.saved_profile_ui import require_current_profile
from ui.world_cinema import cached_rankings, rankings, rated_tile
from ui.wrapped_story import optional_handle, poster


SORTS = {"Most watched": "Films", "Highest rated": "Average", "Most favorites": "Favorites"}


def ranked_people(stats, metric):
    if metric == "Average":
        stats = stats[stats.Rated >= rating_minimum(stats)]
    elif metric == "Favorites":
        stats = stats[stats.Favorites > 0]
    return stats.sort_values([metric, "Rated", "Name"], ascending=[False, False, True])


def highlights(stats, role):
    cards = [f"<section>{role} discovered<strong>{len(stats):,}</strong></section>"]
    for title, metric in SORTS.items():
        ranked = ranked_people(stats, metric)
        if not ranked.empty:
            row = ranked.iloc[0]
            value = f"{row.Average:.2f} ★" if metric == "Average" else f"{int(row[metric])} {metric.lower()}"
            cards.append(f"<section>{title}<strong>{escape(row.Name)}</strong>{value}</section>")
    st.html(summary_cards(cards, "world-spotlight"))


def portrait(person, api_key):
    if api_key:
        try:
            path = tmdb_get(f"person/{person}", api_key).get("profile_path")
            if path:
                return f"https://image.tmdb.org/t/p/w185{path}"
        except MetadataError:
            return None


def person_films(films, role, person):
    return films[films[role].fillna("{}").map(lambda raw: person in json.loads(raw))]


def gallery(ranked, role, picker, api_key):
    limit = 9 if poster_limit("people_columns") <= 3 else 10
    pages = f"taste_pages_{role}"
    rows = ranked.head(limit * st.session_state.get(pages, 1))
    photos = dict(zip(rows.index, parallel_lookup(lambda p: portrait(p, api_key), rows.index.tolist())))
    with st.container(key="people_grid"):
        for row in rows.itertuples():
            selected = st.session_state.get(picker) == row.Index
            with st.container(key=f"portrait_{row.Index}"):
                if photos[row.Index]:
                    st.image(photos[row.Index], width="stretch")
                else:
                    st.html(f'<div class="person-initial">{escape(row.Name[:1])}</div>')
                st.button(row.Name, key=f"person_{row.Index}", width="stretch", type="tertiary",
                          on_click=st.session_state.update, args=({picker: row.Index},))
                score = f" · {row.Average:.2f} ★" if row.Rated else ""
                count = f"{row.Films} {'film' if row.Films == 1 else 'films'}"
                if st.session_state.taste_sort == "Most favorites":
                    count += f" · {row.Favorites} favorites"
                st.html(f'<div class="person-score{" picked" if selected else ""}">{count}{score}</div>')
    if len(rows) < len(ranked):
        st.button("Show more", width="stretch", on_click=st.session_state.update,
                  args=({pages: st.session_state.get(pages, 1) + 1},))
    return photos


def credit_progress(credits, watched, today, role):
    seen = watched_index(watched)
    released = [m for m in filmography(credits) if role in m["roles"] and
                m.get("release_date") and m["release_date"] <= today]
    return [(movie, watched_movie(movie, seen)) for movie in released]


def next_films(unseen, person, name, role, history, watchlist):
    saved = watched_index(watchlist)
    group = "crew" if role == "Directors" else "cast"
    credits = {group: [{"id": int(person), "name": name, "job": role[:-1]}]}
    rows = []
    for movie in unseen:
        genres = [{"id": g, "name": str(g)} for g in movie.get("genre_ids", [])]
        prediction = predict_rating({**movie, "genres": genres, "credits": credits}, history) if history else None
        stars = prediction.stars if prediction else None
        score = (prediction.estimated_range or f"{stars:.1f} ★") if stars else ""
        rows.append((movie, stars or 0, watched_movie(movie, saved), score))
    return sorted(rows, key=lambda r: (r[1], r[2], r[0].get("vote_count") or 0), reverse=True)


def show_credits(progress, profile, person, name, role, context, api_key, dismissed):
    seen = sum(flag for _, flag in progress)
    st.progress(seen / len(progress), text=f"{seen} of {len(progress)} released films watched · {seen/len(progress):.0%}")
    unseen = [m for m, watched in progress if not watched and m["id"] not in dismissed]
    if unseen:
        history = {}
        if profile.get("rated"):
            try:
                history = prediction_history(profile, context, lambda path, **kw: tmdb_get(path, api_key, **kw))
            except MetadataError:
                st.caption("Predictions are temporarily unavailable.")
        rows = next_films(unseen, person, name, role, history, profile.get("watchlist", []))
        limit = poster_limit("people_next")

        def eligible(row):
            try:
                movie = tmdb_get(f"movie/{row[0]['id']}", api_key, append_to_response=CANDIDATE_FIELDS)
            except MetadataError:
                return False
            return bool(movie and movie.get("runtime") and discovery_eligible(movie))

        picks = []
        for offset in range(0, min(len(rows), limit * 3), limit):
            batch = rows[offset:offset + limit]
            picks.extend(row for row, ok in zip(batch, parallel_lookup(eligible, batch)) if ok)
            if len(picks) >= limit:
                break
        if picks:
            st.markdown("**What to watch next**")
        if any(row[1] for row in picks):
            st.caption("Predicted ratings · Ranges indicate less certain picks")
        tiles = []
        for movie, _, saved, score in picks[:limit]:
            rating = f"<b>{score}</b>" if score else ""
            details = f'<div class="poster-stats">{rating}{"Watchlist" if saved else ""}</div>'
            tiles.append(poster_tile(movie_label(movie), movie.get("poster_path"), details, film_url(movie["id"])))
        if tiles:
            st.html(poster_grid(tiles))
    if st.toggle("Full filmography", key=f"credits_{role}_{person}"):
        st.dataframe([{"Film": movie_label(m), "Status": "Watched" if watched else "Unwatched",
                       "Letterboxd": film_url(m["id"])} for m, watched in progress],
                     column_config={"Letterboxd": st.column_config.LinkColumn(display_text="Letterboxd ↗")},
                     hide_index=True, width="stretch")


def collaborations(subset, person, role):
    results = []
    for group in (("Directors", "Actors") if role == "Actors" else ("Actors",)):
        if group not in subset:
            continue
        ranked = rankings(subset, group).drop(person, errors="ignore")
        ranked = ranked_people(ranked[ranked.Films >= 3], "Films")
        for row in ranked.head(3).itertuples():
            results.append((group, row))
    return results


def spotlight(films, profile, role, person, name, photo, context, api_key, dismissed):
    subset = person_films(films, role, person)
    average = subset.Rating.mean()
    with st.container(border=True, key="person_detail"):
        left, right = st.columns([1, 5])
        with left:
            if photo:
                st.image(photo, width=125)
            else:
                st.html(f'<div class="person-initial" style="max-width:7rem">{escape(name[:1])}</div>')
        with right:
            st.subheader(name)
            score = f"{average:.2f} ★" if pd.notna(average) else "Unrated"
            cards = [("Films watched", len(subset)), ("Average rating", score), ("Favorites", int((subset.Rating >= 4).sum()))]
            st.html(summary_cards([f"<section>{label}<strong>{value}</strong></section>" for label, value in cards],
                                  "world-spotlight"))
        top = subset.dropna(subset=["Rating"]).sort_values("Rating", ascending=False).head(poster_limit("people_top"))
        if not top.empty:
            st.markdown("**Your highest rated**")
            st.html(poster_grid([rated_tile(r) for r in top.itertuples()]))
        if api_key:
            try:
                credits = tmdb_get(f"person/{person}/movie_credits", api_key)
                progress = credit_progress(credits, profile["watched"], date.today().isoformat(), role[:-1])
                if progress:
                    show_credits(progress, profile, person, name, role, context, api_key, dismissed)
                else:
                    st.caption("No released films found.")
            except MetadataError:
                st.caption("Filmography is temporarily unavailable.")
    pairs = collaborations(subset, person, role)
    if pairs:
        st.subheader("Favorite collaborations")
        for group, row in pairs:
            score = f" · {row.Average:.2f} ★" if row.Rated else ""
            with st.expander(f"{name} & {row.Name} · {group[:-1]} · {row.Films} films{score}"):
                shared = person_films(subset, group, row.Index).sort_values("Rating", ascending=False)
                st.html(poster_grid([rated_tile(r) for r in shared.itertuples()], compact=True))


def discoveries(stats, role, profile, api_key, dismissed):
    picks = {}
    rare = stats[(stats.Films <= 2) & (stats.Average >= 4)].sort_values("Average", ascending=False)
    if not rare.empty:
        row = rare.iloc[0]
        picks[row.name] = (row.Name, f"Worth revisiting · {row.Average:.2f} ★")
    if role == "Directors":
        def completion(person):
            try:
                credits = tmdb_get(f"person/{person}/movie_credits", api_key)
            except MetadataError:
                return None
            films = credit_progress(credits, profile["watched"], date.today().isoformat(), "Director")
            left = sum(not watched for _, watched in films)
            if 0 < left <= len(films) / 3:
                return left, person

        top = stats[stats.Films >= 3].nlargest(6, "Films").index.tolist()
        closest = min(filter(None, parallel_lookup(completion, top)), default=None)
        if closest:
            left, person = closest
            picks[person] = (stats.at[person, "Name"], f"{left} {'film' if left == 1 else 'films'} left")
    if profile.get("rated"):
        result = recommend(profile, lambda path, **kw: tmdb_get(path, api_key, **kw),
                           cache=pool_cache(st.session_state, "recommendation_cache"),
                           candidate_pool=True, dismissed_ids=dismissed)
        for movie in result["movies"]:
            for identifier, name in movie["features"]["directors" if role == "Directors" else "cast"]:
                person = str(identifier)
                if person not in stats.index and person not in picks:
                    picks[person] = (name, f"Try {movie['title']}")
                    if len(picks) == 3:
                        return picks
                    break
    return picks


def people_png(role, order, rows, handle, palette):
    image, draw = story_canvas(palette)
    line = partial(draw_line, draw)
    line(75, 330, f"My top {role.lower()}", 88, 930, "#eef3f7")
    line(80, 425, order, 40, 520, palette.accent)
    if handle:
        line(1000, 425, handle, 33, 390, "#eef3f7", "rm")
    for i, (row, photo, favorite) in enumerate(rows):
        y = 495 + i * 240
        draw.rounded_rectangle((75, y, 1005, y + 222), 22, fill=palette.panel)
        art = poster(photo) if photo else None
        if art:
            image.paste(art.resize((128, 192)), (92, y + 15))
        else:
            line(156, y + 111, row.Name[:1], 82, 120, palette.accent, "mm")
        line(250, y + 54, f"{i + 1}. {row.Name}", 45, 580, "#eef3f7")
        score = f"   {row.Average:.2f} / 5" if row.Rated else ""
        volume = f"{row.Films} {'film' if row.Films == 1 else 'films'}"
        liked = f"{row.Favorites} {'favorite' if row.Favorites == 1 else 'favorites'}"
        line(250, y + 114, f"{volume}   {liked}{score}", 32, 575, palette.accent)
        if favorite is not None:
            line(250, y + 170, favorite.Name, 32, 570, "#b8c6d4")
            art = poster(favorite.Poster_URL) if pd.notna(favorite.Poster_URL) else None
            if art:
                image.paste(art.resize((128, 192)), (860, y + 15))
    return png_bytes(image)


@st.dialog("Share People Story")
def share_people(role, order, ranked, photos, films, username):
    require_current_profile()
    handle = optional_handle(username, f"people_username_{username}")
    rows = []
    for row in ranked.head(5).itertuples():
        subset = person_films(films, role, row.Index)
        favorites = subset[subset.Rating >= 4].sort_values("Rating", ascending=False)
        rows.append((row, photos.get(row.Index), None if favorites.empty else favorites.iloc[0]))
    png = people_png(role, order, rows, handle, selected_palette())
    st.image(png, width=340)
    st.download_button("Download PNG", png, file_name=f"{role.lower()}.png", mime="image/png", on_click="ignore")


@st.fragment
def render_people(films, profile, api_key, role, context="", handle=None, feedback_key=None):
    require_current_profile()
    stats = cached_rankings(films, role)
    if stats.empty:
        st.info(f"No {role.lower()} found for your films yet.")
        return
    highlights(stats, role)
    label = role[:-1]
    picker = f"taste_{label.lower()}"

    def reset_gallery():
        st.session_state.pop(f"taste_pages_{role}", None)
        st.session_state.pop(picker, None)

    with st.container(horizontal=True, vertical_alignment="center"):
        st.subheader(f"Your top {role.lower()}", width="stretch")
        order = st.selectbox("Rank by", list(SORTS), key="taste_sort", label_visibility="collapsed",
                             width=170, on_change=reset_gallery)
    favorites = st.checkbox("Favorites only · 4 stars and up", key="taste_favorites", on_change=reset_gallery)
    pool = cached_rankings(films[films.Rating >= 4], role) if favorites else stats
    ranked = ranked_people(pool, SORTS[order])
    dismissed = read_feedback(feedback_key) if feedback_key and api_key else set()
    key = (context, role)
    picks = st.session_state.get("people_suggestions", {}).get(key, {})
    names = stats.sort_values(["Films", "Name"], ascending=[False, True]).Name.to_dict()
    names.update({identifier: name for identifier, (name, _) in picks.items()})
    if st.session_state.get(picker) not in names:
        st.session_state[picker] = next(iter(ranked.index), stats.index[0])
    photos = {}
    if ranked.empty:
        st.caption("Ranking by rating requires three rated films." if order == "Highest rated" else "No favorites yet.")
    else:
        photos = gallery(ranked, role, picker, api_key)
    st.subheader(f"{label} spotlight")
    person = st.selectbox(label, list(names), format_func=names.get, key=picker, label_visibility="collapsed")
    photo = photos[person] if person in photos else portrait(person, api_key)
    spotlight(films, profile, role, person, names[person], photo, context, api_key, dismissed)
    if api_key or len(names) > 1:
        st.subheader(f"Discover {role.lower()}")
    with st.container(horizontal=True):
        if api_key and st.button(f"Find {role.lower()} to explore"):
            try:
                with loading_films("Finding people to explore…"):
                    picks = discoveries(stats, role, profile, api_key, dismissed)
                    st.session_state["people_suggestions"] = {key: picks}
            except MetadataError:
                st.warning("Suggestions are temporarily unavailable.")
            if not picks:
                st.caption("No new matches yet.")
        choices = [p for p in picks if p != person] or [p for p in names if p != person]
        if choices:
            def surprise():
                st.session_state[picker] = choice(choices)
            st.button("Surprise me", on_click=surprise)
    if picks:
        for col, (identifier, (name, reason)) in zip(st.columns(len(picks)), picks.items()):
            col.button(f"**{name}**  \n{reason}", key=f"suggest_{identifier}", width="stretch",
                       on_click=st.session_state.update, args=({picker: identifier},))
    if not ranked.empty and st.button("Share People Story", width="stretch"):
        share_people(role, order + (" · Favorites only" if favorites else ""), ranked, photos, films, handle)
