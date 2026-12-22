from datetime import date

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


def render_film_wrapped(diary, context):
    panel = st.expander("Film Wrapped", on_change="rerun", key=f"wrapped_{context}")
    if not panel.open:
        return
    with panel:
        dates = diary["Watched Date"].dropna()
        if dates.empty:
            st.caption("Log a film with a viewing date to see your Film Wrapped.")
            return
        today = date.today()
        years = sorted(dates.dt.year.unique(), reverse=True)
        period = st.selectbox("Wrapped period", ["Year to date", *map(str, years), "Custom dates"],
                              index=0 if today.year in years else 1, key=f"wrapped_period_{context}")
        if period == "Custom dates":
            selected = st.date_input("Viewing dates", (dates.min().date(), dates.max().date()),
                                     min_value=dates.min().date(), max_value=max(today, dates.max().date()),
                                     key=f"wrapped_dates_{context}")
            if len(selected) != 2:
                st.caption("Choose both a start and end date.")
                return
            start, end = selected
        elif period == "Year to date":
            start, end = date(today.year, 1, 1), today
        else:
            year = int(period)
            start, end = date(year, 1, 1), date(year, 12, 31)

        summary = wrapped_summary(diary, start, end)
        if not summary["viewings"]:
            st.info("No diary entries in this period.")
            return
        unique, viewings, hours = st.columns(3)
        unique.metric("Unique films", summary["unique"])
        viewings.metric("Viewings", summary["viewings"])
        minutes = summary["minutes"]
        hours.metric("Hours watched", f"{minutes / 60:,.1f}" if pd.notna(minutes) else "Unavailable")
        if summary["known_runtimes"] < summary["viewings"] and pd.notna(minutes):
            st.caption(f"Hours cover {summary['known_runtimes']} of {summary['viewings']} viewings with known runtimes.")

        for heading, rows, column, label in [
            ("Favorites", summary["favorites"], "Rating", "Stars"),
            ("Rewatched films", summary["rewatches"], "Viewings", "Viewings"),
        ]:
            st.markdown(f"**{heading}**")
            if rows.empty:
                st.caption("No films in this category for this period.")
            else:
                table = rows[["Name", "Year", column]].rename(columns={"Name": "Film", column: label})
                st.dataframe(table, hide_index=True)
