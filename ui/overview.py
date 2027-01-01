import pandas as pd
import streamlit as st

from core.diary_data import diary_films
from ui.diary_insights import (
    load_favorites,
    render_gems,
    render_calendar,
    render_movie_records,
    render_posters,
    render_top_weekday,
    viewing_chart,
)
from ui.film_wrapped import render_film_wrapped
from ui.library import library_state, load_details
from ui.match_review import review_matches
from ui.saved_profile_ui import require_current_profile, show_changes
from ui.presentation import share_highlights
from ui.viewing_milestones import render_challenges, render_viewing_milestones


@st.cache_data(scope="session", max_entries=3, show_spinner=False)
def render_charts(dates, ratings, accent):
    charts = st.columns(1 if dates.empty else 2)
    if not dates.empty:
        with charts[0].container(border=True):
            st.markdown("**Entries by month**")
            months = dates.dt.to_period("M").value_counts().sort_index()
            months = months.reindex(pd.period_range(months.index.min(), months.index.max(), freq="M"), fill_value=0)
            months.index = months.index.strftime("%b %y" if months.index[0].year != months.index[-1].year else "%b")
            viewing_chart(months, "Month", accent=accent)
    with charts[-1].container(border=True):
        st.markdown("**Films by star rating**")
        if ratings.empty:
            st.info("Rate a film on Letterboxd to start your rating chart.")
        else:
            counts = ratings.value_counts().reindex([i / 2 for i in range(1, 11)], fill_value=0)
            counts.index = [f"{value:g}" for value in counts.index]
            viewing_chart(counts, "Rating", accent=accent)


@st.cache_data(scope="session", max_entries=3, show_spinner=False)
def render_genres(films, accent):
    if films["Genres"].notna().any():
        with st.container(border=True):
            st.markdown("**Most watched genres**")
            genres = films.assign(Genre=films["Genres"].str.split(", ")).explode("Genre")
            counts = genres.groupby("Genre")["Views"].sum().nlargest(10)
            viewing_chart(counts, "Genre", accent=accent, horizontal=True)


@st.fragment(parallel=True)
def early_charts(dates, ratings, accent):
    render_charts(dates, ratings, accent)


METRICS = ["Total viewings", "Average rating", "5-star films", "Hours watched", "Unique films"]
SECTIONS = ["Watching habits", "On this day", "Five-star favorites", "Most watched", "Hidden gems", "Film Wrapped"]


def customize_dashboard():
    defaults = METRICS + SECTIONS
    layout = st.session_state.get("preferred_dashboard", defaults)
    with st.popover("Customize dashboard", icon=":material/tune:"):
        with st.form("dashboard_layout"):
            metrics = st.multiselect("Statistics", METRICS, [m for m in METRICS if m in layout])
            sections = st.multiselect("Sections", SECTIONS, [s for s in SECTIONS if s in layout])
            save = st.form_submit_button("Save layout", type="primary")
            reset = st.form_submit_button("Restore defaults")
        if reset or save:
            if reset or metrics or sections:
                st.session_state["preferred_dashboard"] = defaults if reset else metrics + sections
                st.rerun()
            st.warning("Choose at least one statistic or section.")
    return layout


@st.dialog("Diary entries", width="large")
def render_diary(df, year):
    if not df.empty:
        st.caption(f"{year} · {len(df):,} {'viewing' if len(df) == 1 else 'viewings'}")
        display = df[["Name", "Year", "Rating", "Watched Date"]].copy()
        display["Year"] = display["Year"].astype("string")
        display["Rating"] = display["Rating"].map(lambda value: f"{value:g} ★", na_action="ignore")
        display["Watched Date"] = display["Watched Date"].dt.strftime("%Y-%m-%d")
        display["Film"] = display["Name"] + (" (" + display["Year"] + ")").fillna("")
        table = display[["Film", "Rating", "Watched Date"]].rename(columns={"Watched Date": "Watched"}).fillna("—").to_html(
            index=False, border=0, classes=["film-table", "diary-entries"])
        st.html(f'<div class="diary-table" tabindex="0" role="region" aria-label="All diary entries">{table}</div>')

    else:
        st.info("Log a viewing with a date on Letterboxd and upload a new export to see it here.")


def render_achievements(df, films, minutes, year, full_diary, years):
    if films.empty:
        st.info("Watch a film to start tracking achievements.")
    else:
        with st.container(horizontal=True, vertical_alignment="center"):
            st.subheader("Milestones", anchor=False, width="stretch")
            share = st.container(width="content")
        milestones = render_viewing_milestones(df, films, minutes, year)
        st.subheader(f"Personal records · {year}", anchor=False)
        render_movie_records(films, df)
        if years:
            challenges = render_challenges(full_diary, year, years)
            with share.popover("Share achievements"):
                if st.button("Milestones"):
                    share_highlights(*milestones)
                if st.button("Annual challenges"):
                    share_highlights(*challenges)
        elif share.button("Share achievements"):
            share_highlights(*milestones)


def render_overview(page, df, profile, matches, context, api_key, source, handle, store, saved, accent):
    year = "All time"

    def selected_period(entries):
        if year == "All time":
            return entries
        return entries[entries["Watched Date"].dt.year.eq(int(year))]

    years = sorted(df["Watched Date"].dropna().dt.year.unique(), reverse=True)
    with st.container(horizontal=True, vertical_alignment="bottom"):
        if years:
            label = "Milestones and records" if page == "Achievements" else "Overview period"
            year = st.selectbox(label, ["All time", *map(str, years)], key=f"overview_year_{context}", width=190)
        if page == "Dashboard":
            layout = customize_dashboard()
            if not df.empty and st.button("View diary entries"):
                render_diary(selected_period(df), year)
            if source == "saved" and st.button("Since last export"):
                show_changes(store, *saved, profile)

    show_review = page == "Dashboard" and source != "example" and api_key
    review = st.container() if show_review and st.session_state.get("edit_match") else None
    state = library_state(df, profile, matches, context)
    films = state["films"]
    if page == "Dashboard":
        visible = films if year == "All time" else diary_films(selected_period(df))
        ratings = visible["Rating"].dropna()
        values = {
            "Total viewings": int(visible["Views"].sum()),
            "Average rating": f"{ratings.mean():.2f} / 5" if not ratings.empty else "Not rated",
            "5-star films": int(ratings.eq(5).sum()),
            "Unique films": len(visible),
        }
        enabled = [label for label in METRICS if label in layout]
        hours = None
        if enabled:
            with st.container(key="overview_metrics"):
                for label, column in zip(enabled, st.columns(len(enabled), gap="small")):
                    if label == "Hours watched":
                        hours = column.empty()
                        if not state["ready"] and source != "example" and api_key:
                            hours.metric(label, "…", border=True)
                    else:
                        column.metric(label, values[label], border=True)
        required = []
        if "Watching habits" in layout and not visible.empty:
            dates = selected_period(df)["Watched Date"].dropna()
            charts = st.container(key="diary_charts")
            with charts:
                st.subheader("Watching habits", anchor=False)
                early_charts(dates, ratings, accent)
            required.append("Genres")
        if "Hours watched" in layout:
            required.append("Runtime")
        if any(section in layout for section in ("On this day", "Five-star favorites", "Most watched", "Hidden gems", "Film Wrapped")):
            required.append("Poster_URL")
    else:
        required = ["Runtime", "Directors", "Countries", "Genres", "Language", "Poster_URL"]
    films = load_details(state, matches, api_key, required, example=source == "example")
    full_diary = state["entries"]
    if review is not None:
        with review:
            review_matches(films, profile, api_key, context, store, saved)
    df = selected_period(full_diary)
    if year != "All time":
        films = diary_films(df)
    minutes = (films["Runtime"] * films["Views"]).sum(min_count=1)
    if page == "Dashboard":
        if hours is not None:
            hours.metric("Hours watched", f"{minutes / 60:.1f}" if pd.notna(minutes) else "Unavailable", border=True)

        if "Watching habits" in layout and not films.empty:
            with charts:
                render_genres(films[["Genres", "Views"]], accent)
                if not dates.empty:
                    render_top_weekday(df)
                    render_calendar(df)

        if "Film Wrapped" in layout:
            render_film_wrapped(full_diary, context, handle, filtered=year != "All time")
        if not films.empty:
            render_posters(films, df, layout)
        if "Hidden gems" in layout and api_key and not films.empty:
            dashboard_gems(films, context, year, api_key)

    else:
        render_achievements(df, films, minutes, year, full_diary, years)


_gem_marker = st.components.v2.component(
    "gem_marker", html="<div></div>", js="""
    export default function ({parentElement, setStateValue}) {
        const observer = new IntersectionObserver(([entry]) => {
            if (entry.isIntersecting) {
                observer.disconnect();
                setStateValue("visible", true);
            }
        }, {rootMargin: "400px"});
        observer.observe(parentElement.querySelector("div"));
        return () => observer.disconnect();
    }
    """,
)


@st.fragment
def dashboard_gems(films, context, year, api_key):
    require_current_profile()
    st.subheader("Hidden gems", anchor=False)
    marker = _gem_marker(key="gem_marker", default={"visible": False}, on_visible_change=lambda: None)
    if marker.visible:
        rated = [{"title": r.Name, "year": int(r.Year), "rating": r.Rating,
                  "tmdb_id": int(r.TMDB_ID) if pd.notna(getattr(r, "TMDB_ID", None)) else None}
                 for r in films[films.Rating.ge(4) & films.Year.notna()].itertuples()]
        favorites = load_favorites(rated, (context, year), api_key, films)
        if favorites:
            render_gems(favorites, api_key)
