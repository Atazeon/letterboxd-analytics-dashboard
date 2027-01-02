from calendar import day_name, month_name, monthrange
from collections import defaultdict
from datetime import date
from html import escape

import pandas as pd
import streamlit as st

from core.movie_metadata import (
    MetadataError,
    film_key,
    parallel_lookup,
    rated_movie,
    title_key,
    tmdb_get,
)
from ui.presentation import (
    film_url,
    loading_films,
    poster_grid,
    poster_html,
    poster_tile,
    summary_cards,
)
from ui.saved_profile_ui import require_current_profile


def viewing_chart(counts, label, horizontal=False, *, accent="#68d7b0"):
    values = [{"label": str(key), "count": int(value)} for key, value in counts.items()]
    category = {
        "field": "label", "type": "ordinal", "sort": None,
        "axis": {"labelAngle": -45 if label == "Month" and len(values) > 5 else 0,
                 "labelOverlap": "greedy", "labelLimit": 128},
    }
    amount = {"field": "count", "type": "quantitative",
              "scale": {"domain": [0, max(counts.max() * 1.2, 1)]},
              "axis": {"tickMinStep": 1, "tickCount": 4, "grid": True}}
    position = {"x": amount, "y": category} if horizontal else {"x": category, "y": amount}
    text = {"dx": 6, "align": "left"} if horizontal else {"dy": -10}
    layers = [{"mark": {"type": "bar", "cornerRadiusEnd": 4, "color": accent}}]
    if not horizontal and len(values) <= 4:
        layers[0]["mark"]["size"] = 36
    if horizontal or (len(values) <= 12 and counts.max() < 1000):
        layers.append({
            "mark": {"type": "text", "color": "#eef3f7", "fontSize": 12, **text},
            "encoding": {"text": {"field": "count", "type": "quantitative"}},
        })
    st.vega_lite_chart(spec={
        "data": {"values": values},
        "height": max(80, 30 * len(values)) if horizontal else 182,
        "config": {"axis": {"title": None, "domain": False, "ticks": False, "labelPadding": 7,
                            "labelFontSize": 12, "labelColor": "#c9d6e0", "gridColor": "#344454"},
                   "view": {"stroke": None}},
        "encoding": {**position, "tooltip": [{"field": "label", "type": "nominal", "title": label},
                                               {"field": "count", "type": "quantitative",
                                                "title": "Films" if label == "Rating" else "Viewings"}]},
        "layer": layers,
    }, width="stretch")


def calendar_html(frame, year):
    days = defaultdict(list)
    for row in frame[frame["Watched Date"].dt.year == year].to_dict("records"):
        watched = row["Watched Date"]
        rating = row.get("Rating")
        days[watched.month, watched.day].append(row["Name"] + (f" {rating:g} ★" if pd.notna(rating) else ""))
    months = []
    for month in range(1, 13):
        cells = []
        for day in range(1, monthrange(year, month)[1] + 1):
            titles = days.get((month, day), [])
            if titles:
                label = f"{month_name[month]} {day} · " + escape(", ".join(titles))
                cells.append(f'<details name="calendar-day" data-count="{min(len(titles), 3)}" title="{label}">'
                             f'<summary aria-label="{label}">{day}</summary><div>{label}</div></details>')
            else:
                cells.append('<span data-count="0"></span>')
        months.append(f'<section><b>{month_name[month][:3]}</b>{"".join(cells)}</section>')
    total = sum(map(len, days.values()))
    summary = f"{total} {'entry' if total == 1 else 'entries'} over {len(days)} {'day' if len(days) == 1 else 'days'}"
    return f'<strong>{summary}</strong><div class="viewing-calendar" tabindex="0" role="region" aria-label="Viewing calendar for {year}">{"".join(months)}</div>'


def poster_card(name, year, poster, entries=None, link=None):
    title = f"{name} ({year})" if pd.notna(year) else name
    details = ""
    if entries is not None:
        details += f'<div class="rewatch-count">Watched {len(entries)} times</div>'
        history = entries.dropna(subset=["Rating", "Watched Date"]).iloc[::-1]
        if len(history) > 1:
            steps = " → ".join(
                f'<details name="viewing-date"><summary title="{date:%b %d, %Y}" aria-label="{rating:g} stars on {date:%b %d, %Y}">{rating:g} ★</summary>'
                f'<small>{date:%b %d, %Y}</small></details>'
                for rating, date in history[["Rating", "Watched Date"]].itertuples(index=False, name=None)
            )
            details += f'<div class="rewatch-ratings" aria-label="Rating history">{steps}</div>'
    return poster_tile(title, poster if pd.notna(poster) else None, details, link)


def anniversaries(diary, today):
    dates = diary["Watched Date"].dt
    return diary[(dates.year < today.year) & (dates.month == today.month) & (dates.day == today.day)]


def render_posters(films, diary, layout):
    if "On this day" in layout:
        today = date.today()
        matches = anniversaries(diary, today)
        if not matches.empty:
            st.subheader(f"On this day · {today:%B %d}", anchor=False)
            cards = []
            for (_, year), entries in matches.groupby([matches["Name"].map(title_key), "Year"], dropna=False, sort=False):
                row = entries.iloc[0]
                years = sorted(set(entries["Watched Date"].dt.year), reverse=True)
                title = row.Name + (f" ({year})" if pd.notna(year) else "")
                cards.append(poster_tile(title, next(iter(entries.Poster_URL.dropna()), None),
                                         f'<small>Watched {", ".join(map(str, years))}</small>', row.Film_URL))
            st.html(poster_grid(cards))
    if "Five-star favorites" in layout:
        render_favorites(films)
    if "Most watched" in layout and not diary.empty:
        render_most_watched(diary)


def render_favorites(films):
    st.subheader("Five-star favorites", anchor=False)
    favorites = films[films["Rating"].eq(5)]
    if favorites.empty:
        st.info("Films you rate five stars will appear here.")
    else:
        cards = [poster_card(row.Name, row.Year, row.Poster_URL, link=row.Film_URL) for row in favorites.itertuples()]
        st.html(poster_grid(cards, adaptive=True))


def render_most_watched(diary):
    st.subheader("Most watched", anchor=False)
    grouped = diary.groupby([diary["Name"].map(title_key), "Year"], dropna=False)
    most = grouped.size().max()
    if most < 2:
        st.info("Log a film twice to see your most watched films and rating history.")
        return
    cards = []
    for (_, year), entries in grouped:
        if len(entries) == most:
            poster = next(iter(entries["Poster_URL"].dropna()), None)
            cards.append(poster_card(entries["Name"].iloc[0], year, poster, entries, entries["Film_URL"].iloc[0]))
    st.html(poster_grid(cards, adaptive=True))


def movie_records(films, diary):
    records = []
    dated = diary.dropna(subset=["Watched Date"]).copy()
    dated["Watched Date"] = dated["Watched Date"].dt.normalize()
    for column, label, suffix in (("Runtime", "Longest film", " min"), ("Year", "Oldest film", "")):
        values = films[column].dropna()
        if values.empty:
            continue
        best = values.max() if column == "Runtime" else values.min()
        holders = films[films[column].eq(best)]
        titles = [f"{r.Name} ({r.Year})" if suffix and pd.notna(r.Year) else r.Name
                  for r in holders.itertuples()]
        note = ""
        matches = dated[dated[column].eq(best)]
        keys = ["Name", "Year"]
        matches = matches[pd.MultiIndex.from_frame(matches[keys]).isin(pd.MultiIndex.from_frame(holders[keys]))]
        if not matches.empty:
            day = matches["Watched Date"].min()
            note = f"First logged {day:%b %d, %Y}"
            earlier = dated.loc[dated["Watched Date"] < day, column].dropna()
            if not earlier.empty:
                previous = earlier.max() if suffix else earlier.min()
                if suffix and previous < best:
                    note += f" · {best - previous:g} min longer than your previous best ({previous:g} min)"
                elif not suffix and previous > best:
                    years = previous - best
                    note += f" · {years:g} year{'s' if years != 1 else ''} older than the previous record ({previous:g})"
        records.append((label, f"{best:g}{suffix}", titles, note))
    days = dated.groupby("Watched Date").size()
    if not days.empty:
        peak = days.max()
        dates = days[days == peak].index
        prior = days.loc[days.index < dates[0]].max()
        note = f"Previous best · {prior} viewing{'s' if prior != 1 else ''}" if pd.notna(prior) else ""
        records.append(("Busiest day", f"{peak} viewing{'s' if peak != 1 else ''}", dates.strftime("%b %d, %Y").tolist(), note))
        dates = days.index.to_series()
        runs = dates.diff().dt.days.ne(1).cumsum()
        spans = dates.groupby(runs).agg(["first", "last", "size"])
        longest = spans["size"].max()
        ranges = [(r.first, r.last) for r in spans[spans["size"].eq(longest)].itertuples()]
        prior = spans.loc[spans["last"] < ranges[0][0], "size"].max()
        note = ""
        if pd.notna(prior):
            gain = longest - prior
            note = f"{gain} day{'s' if gain != 1 else ''} longer than your previous best of {prior}"
        records.append(("Longest streak", f"{longest} day{'s' if longest != 1 else ''}", ranges, note))
    return records


def record_poster(row):
    url = row.get("Poster_URL")
    link = row.get("Film_URL")
    if pd.isna(url) and pd.notna(row["Year"]) and row["Year"] == 1878 and title_key(row["Name"]) == "salliegardneratagallop":
        url = ("https://a.ltrbxd.com/resized/film-poster/1/3/9/4/7/7/"
               "139477-sallie-gardner-at-a-gallop-0-600-0-900-crop.jpg?v=b8a3704299")
        link = "https://boxd.it/5QQi"
    return poster_html(url, row["Name"], link) if pd.notna(url) else ""


def busiest_days(diary, dates):
    days = diary["Watched Date"].dt.strftime("%b %d, %Y")
    groups = diary[days.isin(dates)].groupby(diary["Watched Date"].dt.normalize(), sort=True)
    sections = []
    for day, entries in groups:
        titles = []
        for _, row in entries.iterrows():
            year = f" ({row['Year']})" if pd.notna(row["Year"]) else ""
            titles.append(f'<li>{record_poster(row)}<span>{escape(row["Name"])}{year}</span></li>')
        sections.append(f'<article><header>{day:%b %d, %Y}</header><ul>{"".join(titles)}</ul></article>')
    return '<aside class="record-days">' + "".join(sections) + "</aside>"


def streak_timelines(diary, ranges):
    dated = diary.set_index(diary["Watched Date"].dt.normalize()).sort_index()
    timelines = []
    for start, end in ranges:
        entries = dated.loc[start:end]
        days = pd.date_range(start, end)
        dates = f"{start:%b %d, %Y}"
        if start != end:
            dates += f" – {end:%b %d, %Y}"
        if len(days) > 6:
            days = [*days[:3], None, *days[-3:]]
        tiles = []
        for day in days:
            if day is None:
                skipped = (end - start).days - 5
                tiles.append(f'<li class="streak-gap">+{skipped} <br>{"day" if skipped == 1 else "days"}</li>')
                continue
            films = entries.loc[[day]]
            posters = films.dropna(subset=["Poster_URL"])
            row = posters.iloc[0] if not posters.empty else films.iloc[0]
            poster = record_poster(row) or f'<span class="streak-title">{escape(row["Name"])}</span>'
            badge = f'<sup>+{len(films) - 1}</sup>' if len(films) > 1 else ""
            titles = escape(" · ".join(films["Name"]))
            tiles.append(f'<li title="{titles}">{poster}{badge}<time>{day:%b} {day.day}</time></li>')
        total = f"{len(entries)} film" + ("s" if len(entries) != 1 else "")
        minutes = entries["Runtime"].dropna()
        if not minutes.empty:
            hours, rest = divmod(int(minutes.sum()), 60)
            total += f" · {hours}h {rest:02d}m" if hours else f" · {rest} min"
            if len(minutes) < len(entries):
                total += " (known runtimes)"
        timelines.append(f'<aside class="streak"><header>{dates}</header>'
                         f'<ol>{"".join(tiles)}</ol><span>{total}</span></aside>')
    return "".join(timelines)


def render_movie_records(films, diary):
    records = cached_movie_records(films, diary)
    cards = []
    for label, value, ties, note in records:
        image = ""
        if label in ("Longest film", "Oldest film"):
            index = films["Runtime"].idxmax() if label == "Longest film" else films["Year"].idxmin()
            image = record_poster(films.loc[index])
            details = "<div>" + "<br>".join(map(escape, ties)) + "</div>"
        elif label == "Longest streak":
            details = streak_timelines(diary, ties)
            if value != "1 day":
                value = value.replace(" days", " consecutive days")
        elif label == "Busiest day":
            details = busiest_days(diary, ties)
            if len(ties) > 1:
                label = "Busiest days"
                value += " each"
        if note:
            details += f"<small>{note}</small>"
        cards.append(f'<section>{image}<article><strong>{label}</strong><b>{value}</b>'
                     f'{details}</article></section>')
    if cards:
        st.html(summary_cards(cards, "movie-records"))


@st.fragment
def render_calendar(frame):
    require_current_profile()
    years = sorted(frame["Watched Date"].dropna().dt.year.unique(), reverse=True)
    with st.container(horizontal=True, vertical_alignment="center"):
        st.markdown("**Viewing calendar**", width="content")
        year = st.selectbox("Calendar year", years, width=120, key="overview_calendar",
                            label_visibility="collapsed") if len(years) > 1 else years[0]
        if len(years) == 1:
            st.caption(str(year))
    st.html(cached_calendar_html(frame[["Watched Date", "Name", "Rating"]], int(year)))


def hidden_gems(favorites, trending=(), today=None):
    today = today or date.today()
    cutoff = (pd.Timestamp(today) - pd.DateOffset(months=6)).date().isoformat()

    return sorted(
        (film for film in favorites
         if film["rating"] >= 4 and 25 <= film["votes"] < 1000
         and film.get("release_date") and film["release_date"] <= cutoff
         and film.get("popularity") is not None and film["popularity"] < 10
         and film.get("id") and film["id"] not in trending),
        key=lambda film: (-film["rating"], film["votes"], film["title"]),
    )


def favorite_details(rated, api_key, films=None):
    known = {}
    if films is not None and "TMDB_ID" in films:
        for row in films.dropna(subset=["TMDB_ID", "Year", "Release", "Popularity", "Votes"]).itertuples():
            known[film_key(row.Name, row.Year)] = dict(id=int(row.TMDB_ID), release_date=row.Release,
                popularity=row.Popularity, vote_count=row.Votes, poster_path=row.Poster_URL if pd.notna(row.Poster_URL) else None)

    def lookup(film):
        found = known.get(film_key(film["title"], film["year"]))
        if found and (not film.get("tmdb_id") or film["tmdb_id"] == found["id"]):
            return found
        try:
            return rated_movie(film["title"], film["year"], lambda path, **params: tmdb_get(path, api_key, **params), film.get("tmdb_id"))
        except MetadataError:
            return None

    favorites = [film for film in rated if film["rating"] >= 4]
    results = []
    for film, data in zip(favorites, parallel_lookup(lookup, favorites)):
        if data is None:
            results.append(None)
            continue
        results.append({
            **film,
            "id": data.get("id"),
            "release_date": data.get("release_date"),
            "popularity": data.get("popularity"),
            "votes": data.get("vote_count") or 0,
            "poster": data.get("poster_path"),
        })
    return results


def render_top_weekday(diary):
    if diary is None or diary.empty:
        return
    days = diary["Watched Date"].dt.weekday.value_counts().sort_index()
    top = days[days == days.max()]
    if top.empty or len(top) == 7:
        return
    names = [f"{day_name[int(day)]}s" for day in top.index]
    label = " and ".join(names) if len(names) <= 2 else ", ".join(names[:-1]) + " and " + names[-1]
    total = days.sum()
    peak = top.iloc[0]
    each = " on each day" if len(top) > 1 else ""
    count = f"<b>{peak / total:.1%}</b> of your viewings{each} · {peak} of {total}"
    st.html(summary_cards([
        f"<section><strong>You watch most often on <b>{label}</b></strong>{count}</section>"
    ], "top-weekday"))


def render_gems(favorites, api_key):
    try:
        trending = {m["id"] for period in ("day", "week")
                    for m in tmdb_get(f"trending/movie/{period}", api_key)["results"]}
    except MetadataError:
        st.caption("Trending films are unavailable. Check back later for hidden gems.")
        return
    gems = hidden_gems(favorites, trending)
    if not gems:
        st.info("No lesser-known films among your highly rated picks yet.")
        return
    cards = []
    for film in gems:
        votes = int(film["votes"])
        details = (f'<div class="poster-stats"><b>{film["rating"]:g} ★</b>'
                   f'<span>{votes:,} TMDB votes</span></div>')
        cards.append(poster_tile(f"{film['title']} ({film['year']})", film.get("poster"), details, film_url(film.get("id"))))
    st.html(poster_grid(cards, adaptive=True, mobile_limit=True))


def load_favorites(rated, context, api_key, films):
    if not api_key:
        st.info("Film details are unavailable right now.")
        return
    saved = st.session_state.get("favorite_details")
    if not saved or saved[0] != context:
        try:
            with loading_films("Looking up your highest-rated films…"):
                saved = (context, favorite_details(rated, api_key, films))
                if None in saved[1]:
                    st.button("Retry missing favorites")
                    return [item for item in saved[1] if item is not None]
                st.session_state["favorite_details"] = saved
        except MetadataError as error:
            st.warning(str(error))
            return
    if not saved[1]:
        st.caption("Rate a film at least 4 stars to see hidden gems.")
        return
    return saved[1]


cache_analysis = st.cache_data(scope="session", max_entries=3, show_spinner=False)
cached_calendar_html = cache_analysis(calendar_html)
cached_movie_records = cache_analysis(movie_records)
