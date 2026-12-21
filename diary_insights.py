from calendar import Calendar, month_name
from collections import Counter, defaultdict
from html import escape

import pandas as pd
import streamlit as st

from movie_metadata import MetadataError, parallel_lookup, rated_movie, tmdb_get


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


def taste_summary(favorites):
    groups = {"Genres": Counter(), "Directors": Counter(), "Decades": Counter()}
    for film in favorites:
        groups["Genres"].update(film["genres"])
        groups["Directors"].update(film["directors"])
        groups["Decades"][f"{film['year'] // 10 * 10}s"] += 1
    return groups


def hidden_gems(favorites):
    return sorted(
        (film for film in favorites if 0 < film["votes"] < 5000),
        key=lambda film: (-film["rating"], film["votes"], film["title"]),
    )


def favorite_details(rated, api_key):
    def lookup(film):
        return rated_movie(film["title"], film["year"], lambda path, **params: tmdb_get(path, api_key, **params))

    favorites = [film for film in rated if film["rating"] >= 4]
    results = []
    for film, data in zip(favorites, parallel_lookup(lookup, favorites)):
        results.append({
            **film,
            "genres": {g["name"] for g in data.get("genres", [])},
            "directors": {p["name"] for p in data.get("credits", {}).get("crew", []) if p["job"] == "Director"},
            "votes": data.get("vote_count") or 0,
        })
    return results


def render_taste(favorites, diary):
    st.caption("Your most frequent picks among films you rated 4 stars or higher. Each film counts once.")
    cards = []
    for label, counts in taste_summary(favorites).items():
        lines = "".join(
            f"<div><span>{escape(name)}</span><b>{count}</b></div>"
            for name, count in sorted(counts.items(), key=lambda pair: (-pair[1], pair[0]))[:3]
        )
        cards.append(f"<section><strong>{label}</strong>{lines or 'No matches yet'}</section>")
    st.html('<div class="taste-summary">' + "".join(cards) + '</div>')
    if diary is not None:
        days = diary["Watched Date"].dropna().dt.day_name().value_counts()
        if not days.empty:
            top = days[days == days.max()]
            if len(top) == 1:
                st.caption(f"You watch most often on {top.index[0]}s ({top.iloc[0]} of {days.sum()} dated entries).")
            elif len(top) < 7:
                st.caption(f"Most active days · {', '.join(top.index)} ({top.iloc[0]} each)")


def render_gems(favorites):
    st.caption("Films you rated 4 stars or higher with fewer than 5,000 votes on TMDB.")
    gems = hidden_gems(favorites)
    if not gems:
        st.caption("No films with a known vote count meet both criteria yet.")
        return
    rows = "".join(
        f"<tr><td>{escape(f['title'])} ({f['year']})</td><td>{f['rating']:g} ★</td><td>{f['votes']:,}</td></tr>"
        for f in gems
    )
    st.html(f"""<div class="diary-table gaps"><table class="film-table">
        <thead><tr><th>Film</th><th>You</th><th>TMDB votes</th></tr></thead>
        <tbody>{rows}</tbody></table></div>""")


def render_profile_insights(profile, diary, context, api_key):
    taste = st.expander("Taste profile", on_change="rerun")
    gems = st.expander("Hidden gems", on_change="rerun")
    if not (taste.open or gems.open):
        return
    panels = [panel for panel in (taste, gems) if panel.open]
    if not api_key:
        for panel in panels:
            panel.info("Movie details are unavailable right now.")
        return
    saved = st.session_state.get("favorite_details")
    if not saved or saved[0] != context:
        try:
            with st.spinner("Looking up your highest-rated films…"):
                saved = (context, favorite_details(profile["rated"], api_key))
                st.session_state["favorite_details"] = saved
        except MetadataError as error:
            for panel in panels:
                panel.warning(str(error))
            return
    if not saved[1]:
        for panel in panels:
            panel.caption("Rate a film at least 4 stars to see it here.")
        return
    if taste.open:
        with taste:
            render_taste(saved[1], diary)
    if gems.open:
        with gems:
            render_gems(saved[1])
