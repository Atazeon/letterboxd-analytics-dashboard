import pandas as pd
import psycopg
import streamlit as st

from storage.email_verification import code_form, device_token, send_code
from core.movie_metadata import MetadataError, RATED_FIELDS, film_key, tmdb_get
from ui.movie_search import movie_label
from ui.presentation import film_url, poster_html


def open_match_editor():
    st.session_state.update(page="Dashboard", edit_match=True)


def review_matches(films, profile, api_key, context, store, saved):
    choices = {(row.Name, int(row.Year)): row.Review for row in films.itertuples() if pd.notna(row.Year)}
    for film in profile["watchlist"]:
        choices.setdefault((film["title"], film["year"]), "")
    with st.container(horizontal=True, vertical_alignment="center"):
        st.markdown("**Edit film match**", width="stretch")
        st.button("Done", on_click=st.session_state.pop, args=("edit_match", None))
    if not choices:
        st.info("No films available to edit.")
        return
    with st.container(border=True):
        try:
            if saved:
                username, version = saved
                challenge = st.session_state.get("challenge")
                if challenge and challenge.action[:3] == ("match", username, version):
                    st.caption("Verify the change to your saved film match.")
                    if code_form(store, challenge, "Verify and save match")[0]:
                        save_match(store, saved, challenge.email, challenge.action[3])
                    return

            def display(key):
                reason = choices[key] or ("Corrected" if film_key(*key) in profile.get("matches", {}) else "")
                return f"{key[0]} ({key[1]})" + (f" · {reason}" if reason else "")

            options = sorted(choices, key=lambda k: (not choices[k], k[0].casefold(), k[1]))
            selected = st.selectbox("Film in your export", options, index=None, format_func=display,
                                    placeholder="Search your films", key=f"review_{context}")
            if not selected:
                return
            key = film_key(*selected)
            current = profile.get("matches", {}).get(key)
            if current and st.button("Restore automatic match"):
                change_match(store, saved, profile, key, None)
            with st.form(f"lookup_{context}_{key}"):
                query = st.text_input("TMDB title", selected[0])
                search = st.form_submit_button("Search TMDB")
            if search and query.strip():
                results = tmdb_get("search/movie", api_key, query=query.strip()).get("results", [])
                st.session_state["match_results"] = (context, key, results)
            result = st.session_state.get("match_results")
            if not result or result[:2] != (context, key):
                return
            options = {m["id"]: f"{movie_label(m)} · TMDB {m['id']}" for m in result[2] if m.get("title")}
            if not options:
                st.info("No results. Try the original title.")
                return
            choice = st.selectbox("TMDB film", list(options), format_func=options.get)
            movie = tmdb_get(f"movie/{choice}", api_key, append_to_response=RATED_FIELDS)
            poster, info = st.columns([1, 4])
            if movie.get("poster_path"):
                poster.html(poster_html("https://image.tmdb.org/t/p/w185" + movie["poster_path"],
                                        movie_label(movie), film_url(choice), "movie-poster"), width=115)
            directors = [p["name"] for p in movie.get("credits", {}).get("crew", []) if p.get("job") == "Director"]
            info.write(movie_label(movie))
            info.caption("Directed by " + ", ".join(directors) if directors else "Director unavailable")
            if info.button("Use this match", disabled=current == choice):
                change_match(store, saved, profile, key, choice)
        except (ValueError, MetadataError) as error:
            st.warning(str(error))
        except psycopg.Error:
            st.warning("Could not save this match. Please try again.")


def change_match(store, saved, profile, key, movie_id):
    if not saved:
        st.session_state.pop("undo_profile_save", None)
        st.session_state.setdefault("match_edits", {})[key] = movie_id
        st.session_state["profile_notice"] = "Match updated. Save this profile to keep your changes."
        st.rerun()
    username, version = saved
    owner = store.owner(username)
    if not owner:
        raise ValueError("Upload and verify your export before editing this saved profile.")
    matches = profile.get("matches", {}).copy()
    if movie_id:
        matches[key] = movie_id
    else:
        matches.pop(key, None)
    if store.trusted(username, device_token(username)):
        save_match(store, saved, owner, matches)
    else:
        send_code(store, ("match", username, version, matches), owner)


def save_match(store, saved, owner, matches):
    store.save_matches(*saved, owner, matches)
    st.session_state.pop("movie_pair", None)
    st.session_state["profile_notice"] = "Film match updated."
    st.rerun()
