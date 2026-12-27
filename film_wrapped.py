from datetime import date

import pandas as pd
import streamlit as st

from diary_data import diary_films


def wrapped_summary(diary, start, end):
    entries = diary.loc[diary["Watched Date"].between(pd.Timestamp(start), pd.Timestamp(end))].copy()
    distinct = diary_films(entries)
    favorites = distinct[distinct["Rating"].ge(4)].sort_values("Rating", ascending=False, kind="stable")
    rewatches = distinct[distinct["Views"].gt(1)].rename(columns={"Views": "Viewings"})
    return {
        "unique": len(distinct),
        "viewings": len(entries),
        "minutes": entries["Runtime"].sum(min_count=1),
        "known_runtimes": int(entries["Runtime"].notna().sum()),
        "favorites": favorites,
        "rewatches": rewatches.sort_values("Viewings", ascending=False, kind="stable"),
    }


def render_film_wrapped(diary, context, username=None, filtered=False):
    if not diary["Watched Date"].notna().any():
        return
    st.subheader("Film Wrapped", anchor=False)
    if filtered:
        st.caption("Choose a separate date range for your recap.")
    dates = diary["Watched Date"].dropna()
    today = date.today()
    years = sorted(dates.dt.year.unique(), reverse=True)
    period_key = f"wrapped_period_{context}"
    st.session_state.setdefault(period_key, "Year to date" if today.year in years else "Full year")
    mode = st.segmented_control("Wrapped period", ["Year to date", "Full year", "Custom dates"],
                                required=True, key=period_key, label_visibility="collapsed")
    if mode == "Custom dates":
        selected = st.date_input("Viewing dates", (dates.min().date(), dates.max().date()),
                                 min_value=dates.min().date(), max_value=max(today, dates.max().date()),
                                 key=f"wrapped_dates_{context}")
        if len(selected) != 2:
            st.caption("Choose both a start and end date.")
            return
        start, end = selected
    elif mode == "Year to date":
        start, end = date(today.year, 1, 1), today
    else:
        year = int(st.number_input("Year", min_value=int(min(years)), max_value=int(max(years)), value=int(max(years)), width=150))
        start, end = date(year, 1, 1), date(year, 12, 31)

    summary = wrapped_summary(diary, start, end)
    if not summary["viewings"]:
        st.info("No diary entries in this period.")
        return
    minutes = summary["minutes"]
    hours = f"{minutes / 60:,.1f}" if pd.notna(minutes) else "—"
    st.html(f"""<div class="wrapped-banner">
        <small>{start:%b %d, %Y} – {end:%b %d, %Y}</small>
        <section><span><b>{summary['unique']:,}</b>Unique films</span>
        <span><b>{summary['viewings']:,}</b>Viewings</span>
        <span><b>{hours}</b>Hours watched</span></section></div>""")
    if summary["known_runtimes"] < summary["viewings"] and pd.notna(minutes):
        st.caption(f"Hours cover {summary['known_runtimes']} of {summary['viewings']} viewings with known runtimes.")

    favorites = len(summary["favorites"])
    repeats = len(summary["rewatches"])
    st.caption(f"Rated 4 stars or higher · {favorites}  |  Watched more than once · {repeats}")
    if st.button("Create a Story", key=f"story_{context}"):
        from wrapped_story import story_preview
        entries = diary[diary["Watched Date"].between(pd.Timestamp(start), pd.Timestamp(end))]
        story_preview(entries, summary, f"{start:%b %d, %Y} – {end:%b %d, %Y}", username)
