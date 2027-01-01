import streamlit as st

from ui.franchise_tracker import render_franchises
from ui.library import library_state, load_details
from ui.blind_spots import show_blind_spots
from ui.list_progress import render_list_progress
from ui.movie_search import comparison_controls, render_movie_search
from ui.recommendation_feedback import film_feedback, read_feedback
from ui.saved_profile_ui import require_current_profile
from ui.streaming_preferences import sync_streaming_preferences
from ui.recommendation_ui import render_recommendations, render_watchlist


def navigate(page):
    if page == "Film search" and st.session_state.get("page") != page:
        st.session_state["search_origin"] = st.session_state.get("page", "Dashboard")
    st.session_state["page"] = page


def similar_picks(seed):
    st.session_state["similar_seed"] = seed
    navigate("Recommendations")


def render_discover(page, df, profile, context, api_key, feedback_key):
    if page == "Film search":
        st.button("Back", icon=":material/arrow_back:", on_click=navigate,
                  args=(st.session_state.get("search_origin", "Dashboard"),))
        seed = render_movie_search(profile, context, api_key, df)
        comparison_controls(seed, profile, context, api_key, similar_picks)
    elif page == "Cinema blind spots":
        if not api_key:
            st.info("Film details are temporarily unavailable.")
            return
        matches = profile.get("matches", {})
        state = library_state(df, profile, matches, context)
        films = load_details(state, matches, api_key, ["Genres", "Countries", "TMDB_ID"])
        show_blind_spots(films, profile, api_key, feedback_key)
    elif page == "List progress":
        render_list_progress(profile, context, api_key)
    elif page == "Franchises":
        render_franchises(profile, context, api_key, feedback_key, df)
    elif page == "Watchlist":
        if not profile["watchlist"]:
            st.info("Add films to your Letterboxd watchlist and upload a new export to see them ranked here.")
        elif not api_key:
            st.info("Watchlist rankings are temporarily unavailable. Try again later.")
        else:
            render_watchlist(profile, context, api_key, read_feedback(feedback_key), df, feedback_key)
    elif page == "Recommendations":
        recommendation_panel(profile, context, api_key, feedback_key)


@st.fragment
def recommendation_panel(profile, context, api_key, feedback_key):
    require_current_profile()
    sync_streaming_preferences()
    similar = st.session_state.get("similar_seed")
    if similar:
        st.button("Back to regular picks", on_click=similar_picks, args=(None,))
    render_recommendations(profile, context, api_key, feedback_key, film_feedback(feedback_key), similar)
