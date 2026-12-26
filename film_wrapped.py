from datetime import date
from html import escape

import pandas as pd
import streamlit as st

from movie_metadata import title_key


def wrapped_summary(diary, start, end):
    entries = diary.loc[diary["Watched Date"].between(pd.Timestamp(start), pd.Timestamp(end))].copy()
    entries = entries.sort_values("Watched Date", ascending=False, kind="stable")
    entries["_title"] = entries["Name"].map(title_key)
    groups = entries.groupby(["_title", "Year"], dropna=False, sort=False)
    counts = groups["Name"].transform("size")
    distinct = entries.drop_duplicates(["_title", "Year"])
    favorites = (entries.dropna(subset=["Rating"]).drop_duplicates(["_title", "Year"])
                 .loc[lambda films: films["Rating"].ge(4)]
                 .sort_values("Rating", ascending=False, kind="stable"))
    rewatches = entries.assign(Viewings=counts).loc[counts.gt(1)].drop_duplicates(["_title", "Year"])
    return {
        "unique": len(distinct),
        "viewings": len(entries),
        "minutes": entries["Runtime"].sum(min_count=1),
        "known_runtimes": int(entries["Runtime"].notna().sum()),
        "favorites": favorites,
        "rewatches": rewatches.sort_values("Viewings", ascending=False, kind="stable"),
    }


def render_film_wrapped(diary, context, username=None):
    if not diary["Watched Date"].notna().any():
        return
    st.subheader("Film Wrapped", anchor=False)
    dates = diary["Watched Date"].dropna()
    today = date.today()
    years = sorted(dates.dt.year.unique(), reverse=True)
    mode = st.segmented_control("Wrapped period", ["Year to date", "Full year", "Custom dates"],
                                default="Year to date" if today.year in years else "Full year",
                                required=True, key=f"wrapped_period_{context}", label_visibility="collapsed")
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

    cards = []
    for heading, group, column, suffix in [
        ("Favorites", "favorites", "Rating", " ★"),
        ("Rewatched films", "rewatches", "Viewings", "×"),
    ]:
        rows = summary[group]
        lines = []
        for name, year, value in rows[["Name", "Year", column]].itertuples(index=False, name=None):
            title = escape(name) + (f" ({year})" if pd.notna(year) else "")
            lines.append(f"<div><span>{title}</span><b>{value:g}{suffix}</b></div>")
        body = "".join(lines) or "None this period"
        cards.append(f"<section><strong>{heading}</strong><article>{body}</article></section>")
    st.html('<div class="taste-summary wrapped-lists">' + "".join(cards) + '</div>')
    st.caption("Favorites use your latest rating in this period, starting at 4 stars. Rewatches count repeat viewings within these dates.")
    if st.button("Create a Story", key=f"story_{context}"):
        from wrapped_story import story_preview
        entries = diary[diary["Watched Date"].between(pd.Timestamp(start), pd.Timestamp(end))]
        story_preview(entries, summary, f"{start:%b %d, %Y} – {end:%b %d, %Y}", username)
