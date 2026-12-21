from calendar import Calendar, month_name
from collections import defaultdict
from html import escape

import pandas as pd
import streamlit as st


def rating_gaps(frame):
    films = frame.dropna(subset=["Rating"]).sort_values("Watched Date", ascending=False, kind="stable")
    films = films.drop_duplicates(["Name", "Year"]).copy()
    average = pd.to_numeric(films["TMDB_Rating"], errors="coerce")
    films["Average"] = (average / 2).round(2)
    films["Gap"] = (films["Rating"] - films["Average"]).round(2)
    return films[average.between(0, 10, inclusive="right") & films["Gap"].ne(0)].sort_values(
        "Gap", key=abs, ascending=False
    ).head(10)


def render_gaps(frame):
    films = rating_gaps(frame)
    if films.empty:
        st.caption("No rating differences to show yet.")
        return
    st.caption("Your latest diary rating for each film compared with the TMDB average, both out of 5.")
    rows = ""
    for name, year, rating, average, gap in films[["Name", "Year", "Rating", "Average", "Gap"]].itertuples(index=False, name=None):
        title = escape(name) + (f" ({year})" if pd.notna(year) else "")
        rows += f"<tr><td>{title}</td><td>{rating:g} ★</td><td>{average:g}</td><td>{gap:+g}</td></tr>"
    st.html(f"""<div class="diary-table gaps"><table class="film-table">
        <thead><tr><th>Film</th><th>You</th><th>TMDB</th><th>Gap</th></tr></thead>
        <tbody>{rows}</tbody></table></div>""")


def calendar_html(frame, year):
    days = defaultdict(list)
    for date, name in frame.loc[frame["Watched Date"].dt.year == year, ["Watched Date", "Name"]].itertuples(index=False):
        days[date.month, date.day].append(name)
    months = []
    for month in range(1, 13):
        cells = "".join(f"<span>{letter}</span>" for letter in "MTWTFSS")
        for day in Calendar().itermonthdays(year, month):
            if not day:
                cells += "<span></span>"
                continue
            titles = days.get((month, day), [])
            label = f"{month_name[month]} {day}" + (" · " + escape(", ".join(titles)) if titles else "")
            cells += f'<span data-count="{min(len(titles), 3)}" title="{label}" aria-label="{label}">{day}</span>'
        months.append(f"<section><b>{month_name[month]}</b><div>{cells}</div></section>")
    total = sum(map(len, days.values()))
    summary = f"{total} {'entry' if total == 1 else 'entries'} over {len(days)} {'day' if len(days) == 1 else 'days'}"
    return f'<strong>{summary}</strong><div class="viewing-calendar">{"".join(months)}</div>'


def render_calendar(frame):
    years = sorted(frame["Watched Date"].dropna().dt.year.unique(), reverse=True)
    if not years:
        st.caption("Add watched dates to see your viewing calendar.")
        return
    year = st.selectbox("Year", years, width=160) if len(years) > 1 else years[0]
    st.caption(f"{year} · Darker to brighter green shows 1, 2 or 3+ viewings. Hover over a date for titles.")
    st.html(calendar_html(frame, int(year)))
