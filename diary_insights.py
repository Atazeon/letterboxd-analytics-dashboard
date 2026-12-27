import json
from calendar import Calendar, day_name, month_name
from collections import Counter, defaultdict
from datetime import date
from html import escape

import pandas as pd
import streamlit as st

from presentation import poster_html, summary_cards
from movie_metadata import title_key, MetadataError, parallel_lookup, rated_movie, tmdb_get


def compare_ratings(frame):
    rated = frame.dropna(subset=["Rating"]).copy()
    scores = pd.to_numeric(rated["TMDB_Rating"], errors="coerce")
    rated["Average"] = scores.where(scores.between(0, 10, inclusive="right")) / 2
    rated["Gap"] = rated["Rating"] - rated["Average"]
    return rated


def rating_gaps(rated):
    gaps = rated.dropna(subset=["Gap"]).round({"Gap": 2, "Average": 2})
    return gaps[gaps["Gap"].ne(0)].sort_values("Gap", key=abs, ascending=False).head(10)


def rating_personality(rated):
    matched = rated["Gap"].notna()
    count = int(matched.sum())
    if count < 10:
        return count, len(rated), None, None

    gap = rated["Gap"].mean()
    if gap >= 0.25:
        label = "Generous"
    elif gap <= -0.25:
        label = "Harsh"
    else:
        label = "Close to average"
    return count, len(rated), gap, label


def render_rating_personality(films):
    st.subheader("Rating Personality", anchor=False)
    matched, total, gap, label = rating_personality(films)
    if label is None:
        st.caption(f"At least 10 films need both ratings. {matched} of your {total} rated films have a TMDB average.")
        return
    st.html(f'<div class="taste-summary"><section><strong>{label}</strong>'
            f'<b>{gap:+.2f} stars</b> compared with TMDB across {matched} of your {total} rated films.</section></div>')


def render_gaps(frame):
    films = rating_gaps(frame)
    if films.empty:
        st.caption("No rating differences to show yet.")
        return
    rows = ""
    for name, year, rating, average, gap in films[["Name", "Year", "Rating", "Average", "Gap"]].itertuples(index=False, name=None):
        title = escape(name) + (f" ({year})" if pd.notna(year) else "")
        rows += f"<tr><td>{title}</td><td>{rating:g} ★</td><td>{average:g}</td><td>{gap:+g}</td></tr>"
    st.html(f"""<div class="diary-table gaps"><table class="film-table">
        <thead><tr><th>Film</th><th>You</th><th>TMDB / 5</th><th>Gap</th></tr></thead>
        <tbody>{rows}</tbody></table></div>""")


def viewing_chart(counts, label, horizontal=False):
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
    layers = [{"mark": {"type": "bar", "cornerRadiusEnd": 4, "color": "#68d7b0"}}]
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
    for watched, name in frame.loc[frame["Watched Date"].dt.year == year, ["Watched Date", "Name"]].itertuples(index=False):
        days[watched.month, watched.day].append(name)
    months = []
    for month in range(1, 13):
        cells = "".join(f"<span>{letter}</span>" for letter in "MTWTFSS")
        for day in Calendar().itermonthdays(year, month):
            if not day:
                cells += "<span></span>"
                continue
            titles = days.get((month, day), [])
            label = f"{month_name[month]} {day}" + (" · " + escape(", ".join(titles)) if titles else "")
            if titles:
                cells += (f'<details name="calendar-day" data-count="{min(len(titles), 3)}" title="{label}">'
                          f'<summary aria-label="{label}">{day}</summary><div>{label}</div></details>')
            else:
                cells += f'<span data-count="0">{day}</span>'
        months.append(f"<section><b>{month_name[month]}</b><div>{cells}</div></section>")
    total = sum(map(len, days.values()))
    summary = f"{total} {'entry' if total == 1 else 'entries'} over {len(days)} {'day' if len(days) == 1 else 'days'}"
    return f'<strong>{summary}</strong><div class="viewing-calendar">{"".join(months)}</div>'


def poster_card(name, year, poster, entries=None):
    title = escape(f"{name} ({year})" if pd.notna(year) else name)
    art = poster_html(poster if pd.notna(poster) else None)
    details = f'<div class="rewatch-title" title="{title}">{title}</div>'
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
    return f'<div class="rewatch-details">{art}{details}</div>'


def render_posters(films, diary):
    st.subheader("Five-star favorites", anchor=False)
    favorites = films[films["Rating"].eq(5)]
    if favorites.empty:
        st.caption("No five-star films yet.")
    else:
        cards = [poster_card(row.Name, row.Year, row.Poster_URL) for row in favorites.itertuples()]
        st.html(f'<div class="poster-grid">{"".join(cards)}</div>')

    if diary.empty:
        return
    st.subheader("Most watched", anchor=False)
    grouped = diary.groupby([diary["Name"].map(title_key), "Year"], dropna=False)
    most = grouped.size().max()
    if most < 2:
        st.caption("Films you’ve logged at least twice will appear here.")
        return
    cards = []
    for (_, year), entries in grouped:
        if len(entries) == most:
            poster = next(iter(entries["Poster_URL"].dropna()), None)
            cards.append(poster_card(entries["Name"].iloc[0], year, poster, entries))
    st.html(f'<div class="poster-grid">{"".join(cards)}</div>')


def movie_records(films, diary):
    records = []
    for column, label, suffix in (("Runtime", "Longest film", " min"), ("Year", "Oldest film", "")):
        values = films[column].dropna()
        if values.empty:
            continue
        best = values.max() if column == "Runtime" else values.min()
        titles = [f"{r.Name} ({r.Year})" if suffix and pd.notna(r.Year) else r.Name
                  for r in films[films[column].eq(best)].itertuples()]
        records.append((label, f"{best:g}{suffix}", titles))
    days = diary["Watched Date"].dropna().dt.normalize().value_counts().sort_index()
    if not days.empty:
        peak = days.max()
        dates = days[days == peak].index
        records.append(("Busiest day", f"{peak} viewing{'s' if peak != 1 else ''}", dates.strftime("%b %d, %Y").tolist()))
        dates = days.index.to_series()
        runs = dates.diff().dt.days.ne(1).cumsum()
        spans = dates.groupby(runs).agg(["first", "last", "size"])
        longest = spans["size"].max()
        ranges = [f"{r.first:%b %d, %Y} – {r.last:%b %d, %Y}" if longest > 1 else f"{r.first:%b %d, %Y}"
                  for r in spans[spans["size"].eq(longest)].itertuples()]
        records.append(("Longest streak", f"{longest} day{'s' if longest != 1 else ''}", ranges))
    return records


def render_movie_records(films, diary):
    records = movie_records(films, diary)
    if records:
        cards = (f"<section><strong>{label}</strong><b>{value}</b><div>{'<br>'.join(map(escape, ties))}</div></section>"
                 for label, value, ties in records)
        st.html(summary_cards(cards, "movie-records"))


def render_calendar(frame):
    years = sorted(frame["Watched Date"].dropna().dt.year.unique(), reverse=True)
    with st.container(horizontal=True, vertical_alignment="center"):
        st.markdown("**Viewing calendar**", width="content")
        year = st.selectbox("Calendar year", years, width=120, key="overview_calendar",
                            label_visibility="collapsed") if len(years) > 1 else years[0]
        if len(years) == 1:
            st.caption(str(year))
    st.html(calendar_html(frame, int(year)))


def taste_summary(favorites):
    groups = {"Genres": Counter(), "Directors": Counter(), "Decades": Counter()}
    for film in favorites:
        groups["Genres"].update(film["genres"])
        groups["Directors"].update(film["directors"])
        groups["Decades"][f"{film['year'] // 10 * 10}s"] += 1
    return groups


def hidden_gems(favorites, trending=(), today=None):
    today = today or date.today()
    cutoff = (pd.Timestamp(today) - pd.DateOffset(months=6)).date().isoformat()

    return sorted(
        (film for film in favorites
         if film["rating"] >= 4 and 0 < film["votes"] < 1000
         and film.get("release_date") and film["release_date"] <= cutoff
         and film.get("popularity") is not None and film["popularity"] < 10
         and film.get("id") and film["id"] not in trending),
        key=lambda film: (-film["rating"], film["votes"], film["title"]),
    )


def favorite_details(rated, api_key):
    def lookup(film):
        return rated_movie(film["title"], film["year"], lambda path, **params: tmdb_get(path, api_key, **params), film.get("tmdb_id"))

    favorites = [film for film in rated if film["rating"] >= 4]
    results = []
    for film, data in zip(favorites, parallel_lookup(lookup, favorites)):
        results.append({
            **film,
            "genres": {g["name"] for g in data.get("genres", [])},
            "directors": {p["name"] for p in data.get("credits", {}).get("crew", []) if p["job"] == "Director"},
            "id": data.get("id"),
            "release_date": data.get("release_date"),
            "popularity": data.get("popularity"),
            "votes": data.get("vote_count") or 0,
        })
    return results


def render_taste(favorites):
    st.caption("Your favorites among films rated 4 stars or higher")
    cards = []
    for label, counts in taste_summary(favorites).items():
        lines = "".join(
            f"<div><span>{escape(name)}</span><b>{count}</b></div>"
            for name, count in sorted(counts.items(), key=lambda pair: (-pair[1], pair[0]))[:3]
        )
        cards.append(f"<section><strong>{label}</strong>{lines or 'No matches yet'}</section>")
    st.html(summary_cards(cards))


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
    count = f"{top.iloc[0]} of {total} dated {'entries' if total != 1 else 'entry'}"
    if len(top) > 1:
        count += " on each day"
    st.html(summary_cards([
        f"<section><strong>You watch most often on <b>{label}</b></strong>{count}</section>"
    ], "top-weekday"))


def render_gems(favorites, api_key):
    st.caption("Lesser-known films you rated 4 stars or higher.")
    try:
        trending = {m["id"] for period in ("day", "week")
                    for m in tmdb_get(f"trending/movie/{period}", api_key)["results"]}
    except MetadataError:
        st.caption("Trending films are unavailable. Check back later for hidden gems.")
        return
    gems = hidden_gems(favorites, trending)
    if not gems:
        st.caption("No hidden gems yet.")
        return
    rows = "".join(
        f"<tr><td>{escape(f['title'])} ({f['year']})</td><td>{f['rating']:g} ★</td><td>{f['votes']:,}</td></tr>"
        for f in gems
    )
    st.html(f"""<div class="diary-table gaps"><table class="film-table">
        <thead><tr><th>Film</th><th>You</th><th>TMDB votes</th></tr></thead>
        <tbody>{rows}</tbody></table></div>""")


def cinema_personality(films):
    rated = films.dropna(subset=["Rating"])
    if len(rated) < 10:
        return []

    highlights = rated[rated["Rating"].ge(4)]
    observations = []
    if not highlights.empty:
        examples = highlights.sort_values("Rating", ascending=False, kind="stable").head(3)
        titles = ", ".join(f"{row.Name} ({row.Rating:g} ★)" for row in examples.itertuples())
        observations.append(("Films you rated highly",
                             f"You gave {len(highlights)} of {len(rated)} films at least 4 stars. Examples include {titles}."))

    genres = rated.assign(Genre=rated["Genres"].str.split(", ")).explode("Genre").dropna(subset=["Genre"])
    if genres["Genre"].nunique() >= 2:
        stats = genres.groupby("Genre")["Rating"].agg(["mean", "size"])
        stats = stats[stats["size"].ge(5)].sort_values("mean", ascending=False, kind="stable")
        for genre, row in stats.iterrows():
            other = rated.loc[~rated.index.isin(genres.index[genres["Genre"].eq(genre)]) & rated["Genres"].notna()]
            if len(other) < 5 or row["mean"] - other["Rating"].mean() < 0.5:
                continue
            examples = genres[genres["Genre"].eq(genre)].sort_values("Rating", ascending=False, kind="stable").head(2)
            titles = ", ".join(f"{film.Name} ({film.Rating:g} ★)" for film in examples.itertuples())
            observations.append((f"You rate {genre.lower()} higher",
                                 f"You averaged {row['mean']:.2f} stars across {int(row['size'])} {genre.lower()} films "
                                 f"and {other['Rating'].mean():.2f} across {len(other)} films outside that genre. Examples include {titles}."))
            break

    return observations


def taste_dna(films):
    totals = Counter()
    examples = defaultdict(list)
    covered = favorites = 0
    for row in films.dropna(subset=["Keywords"]).sort_values("Rating", ascending=False, kind="stable").itertuples():
        themes = {term.strip().casefold() for term in json.loads(row.Keywords) if term.strip()}
        if not themes:
            continue
        covered += 1
        totals.update(themes)
        if pd.notna(row.Rating) and row.Rating >= 4:
            favorites += 1
            for theme in themes:
                examples[theme].append(row.Name)
    if covered < 10 or favorites < 3:
        return []
    def lift(theme):
        return len(examples[theme]) / favorites - totals[theme] / covered

    patterns = []
    selected = []
    used = set()
    for theme in sorted(examples, key=lambda term: (-lift(term), term)):
        titles = examples[theme]
        if len(titles) < 3 or lift(theme) < .05:
            continue
        names = set(titles)
        if any(2 * len(names & other) >= min(len(names), len(other)) for other in selected):
            continue
        picks = {}
        for title in titles:
            series = title_key(title.split(": ", 1)[0])
            if series not in used:
                picks.setdefault(series, title)
            if len(picks) == 2:
                break
        if len(picks) < 2:
            continue
        used.update(picks)
        selected.append(names)
        patterns.append((theme, len(titles), totals[theme], list(picks.values())))
        if len(patterns) == 3:
            break
    return patterns


def render_cinema_personality(films):
    st.subheader("Cinema Personality", anchor=False)
    if films["Rating"].count() < 10:
        st.caption("Rate at least 10 different films to see patterns in your ratings.")
        return
    observations = cinema_personality(films)
    if not observations:
        st.caption("There’s no clear pattern in your highest ratings or genres yet.")
        return
    cards = (f"<section><strong>{escape(heading)}</strong>{escape(description)}</section>"
                    for heading, description in observations)
    st.html(summary_cards(cards, "personality"))
    patterns = taste_dna(films)
    if patterns:
        st.markdown("**Taste DNA**")
        cards = (f"<section><strong>{escape(theme.title())}</strong>"
                 f"You gave <b>{count} of {total}</b> films with this theme 4 stars or more."
                 f"<div>{escape(titles[0])}<br>{escape(titles[1])}</div></section>"
                 for theme, count, total, titles in patterns)
        st.html(summary_cards(cards, "personality"))


def load_favorites(profile, context, api_key):
    if not api_key:
        st.info("Movie details are unavailable right now.")
        return
    saved = st.session_state.get("favorite_details")
    if not saved or saved[0] != context:
        try:
            with st.spinner("Looking up your highest-rated films…"):
                saved = (context, favorite_details(profile["rated"], api_key))
                st.session_state["favorite_details"] = saved
        except MetadataError as error:
            st.warning(str(error))
            return
    if not saved[1]:
        st.caption("Rate a film at least 4 stars to see favorite genres, directors and hidden gems.")
        return
    return saved[1]


def render_profile_insights(profile, diary, films, context, api_key):
    render_cinema_personality(films)
    favorites = load_favorites(profile, context, api_key)
    if favorites:
        render_taste(favorites)
    render_evolution(diary)
    ratings = compare_ratings(films)
    render_rating_personality(ratings)
    st.markdown("**Biggest rating differences with TMDB**")
    render_gaps(ratings)
    if favorites:
        st.subheader("Hidden gems", anchor=False)
        render_gems(favorites, api_key)


def taste_periods(diary, frequency):
    rows = []
    for period, entries in diary.groupby(diary["Watched Date"].dt.to_period(frequency)):
        genres = entries.dropna(subset=["Rating", "Genres"]).copy()
        genres["Genre"] = genres["Genres"].str.split(", ")
        stats = genres.explode("Genre").groupby("Genre")["Rating"].agg(["mean", "size"])
        top = stats[stats["size"] >= 2].sort_values(["mean", "size"], ascending=False).head(3)
        label = period.strftime("%Y" if frequency == "Y" else "%b %Y")
        if frequency == "Q":
            label = f"{period.start_time:%b}–{period.end_time:%b %Y}"
        ratings = entries["Rating"].dropna()
        rows.append((label, len(entries), len(ratings), ratings.mean(), top["mean"].to_dict()))
    return rows


def taste_timeline(rows):
    cards = []
    for label, views, rated, average, genres in reversed(rows):
        volume = f"{views} viewing" + ("s" if views != 1 else "")
        if rated != views:
            volume += f" · {rated} rated"
        score = f"{average:.2f} ★" if rated else "Unrated"
        width = average * 20 if rated else 0
        favorites = "".join(
            f'<span>{escape(name)} <b>{value:.1f} ★</b></span>' for name, value in genres.items()
        )
        cards.append(f"""
            <div class="taste-period">
                <div><strong>{label}</strong><small>{volume}</small></div>
                <div class="taste-average"><b>{score}</b>
                    <div class="taste-track"><div style="width:{width:.2f}%"></div></div>
                </div>
                <div class="taste-genres">{favorites or '<small>Too few ratings</small>'}</div>
            </div>""")
    return f'<div class="taste-timeline">{"".join(cards)}</div>'


def render_evolution(diary):
    dates = diary["Watched Date"].dropna()
    if dates.dt.to_period("M").nunique() < 2:
        return
    options = {"Month": "M", "Quarter": "Q", "Year": "Y"}
    periods = [name for name, freq in options.items() if dates.dt.to_period(freq).nunique() >= 2]
    default = "Year" if dates.dt.year.nunique() >= 4 else "Quarter" if "Quarter" in periods else "Month"
    st.subheader("Taste over time", anchor=False)
    if len(periods) > 1:
        default = st.segmented_control("Group viewings by", periods, default=default, required=True, key="taste_period",
                                       label_visibility="collapsed")
    st.html(taste_timeline(taste_periods(diary, options[default])))
