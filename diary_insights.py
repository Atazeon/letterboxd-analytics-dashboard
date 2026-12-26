from calendar import Calendar, month_name
from collections import Counter, defaultdict
from datetime import date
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


def rating_personality(frame):
    rated = frame.dropna(subset=["Rating"])
    community = pd.to_numeric(rated["TMDB_Rating"], errors="coerce")
    matched = community.between(0, 10, inclusive="right")
    count = int(matched.sum())
    if count < 10:
        return count, len(rated), None, None

    gap = (rated.loc[matched, "Rating"] - community[matched] / 2).mean()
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
    st.caption("Both ratings use a five-star scale. A difference under a quarter star counts as close to average.")


def render_gaps(frame):
    films = rating_gaps(frame)
    if films.empty:
        st.caption("No rating differences to show yet.")
        return
    st.caption("Your current rating for each film compared with the TMDB average, both out of 5.")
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


def poster_card(name, year, poster, entries=None):
    title = escape(f"{name} ({year})" if pd.notna(year) else name)
    art = (
        f'<img src="{escape(poster)}" loading="lazy" alt="">'
        if pd.notna(poster) else '<div class="rewatch-poster-placeholder">No poster available</div>'
    )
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
    grouped = diary.groupby(["Name", "Year"], dropna=False)
    most = grouped.size().max()
    if most < 2:
        st.caption("Films you’ve logged at least twice will appear here.")
        return
    st.caption("Tap a rating to see the viewing date.")
    cards = []
    for (name, year), entries in grouped:
        if len(entries) == most:
            poster = next(iter(entries["Poster_URL"].dropna()), None)
            cards.append(poster_card(name, year, poster, entries))
    st.html(f'<div class="poster-grid">{"".join(cards)}</div>')


def render_calendar(frame):
    years = sorted(frame["Watched Date"].dropna().dt.year.unique(), reverse=True)
    if not years:
        st.caption("Add watched dates to see your viewing calendar.")
        return
    year = st.selectbox("Calendar year", years, width=160, key="overview_calendar") if len(years) > 1 else years[0]
    st.caption(f"{year} · Darker to brighter green shows 1, 2 or 3+ viewings. Hover over a date for titles.")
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


def render_gems(favorites, api_key):
    st.caption("Rated 4 stars or higher, out for at least six months and under 1,000 TMDB votes. Popular and trending films are excluded.")
    try:
        trending = {m["id"] for period in ("day", "week")
                    for m in tmdb_get(f"trending/movie/{period}", api_key)["results"]}
    except MetadataError:
        st.caption("Trending films are unavailable. Check back later for hidden gems.")
        return
    gems = hidden_gems(favorites, trending)
    if not gems:
        st.caption("No hidden gems match these criteria yet.")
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

    rewatches = rated[rated["Views"].gt(1)]
    if len(rewatches) >= 3:
        examples = rewatches.sort_values(["Views", "Rating"], ascending=False, kind="stable").head(3)
        titles = ", ".join(f"{row.Name} ({int(row.Views)} viewings, {row.Rating:g} ★)" for row in examples.itertuples())
        observations.append(("Films you return to",
                             f"You rewatched {len(rewatches)} of your rated films. Your most watched examples include {titles}."))
    return observations


def render_cinema_personality(films):
    st.subheader("Cinema Personality", anchor=False)
    if films["Rating"].count() < 10:
        st.caption("Rate at least 10 different films to see patterns in your ratings.")
        return
    observations = cinema_personality(films)
    if not observations:
        st.caption("There’s no clear pattern in your highest ratings, genres, or rewatches yet.")
        return
    cards = "".join(f"<section><strong>{escape(heading)}</strong>{escape(description)}</section>"
                    for heading, description in observations)
    st.html(f'<div class="taste-summary personality">{cards}</div>')


def render_profile_insights(profile, diary, context, api_key):
    st.subheader("Taste profile", anchor=False)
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
        st.caption("Rate a film at least 4 stars to see your taste profile and hidden gems.")
        return
    render_taste(saved[1], diary)
    st.subheader("Hidden gems", anchor=False)
    render_gems(saved[1], api_key)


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
                <div class="taste-genres">{favorites or '<small>No qualifying genres</small>'}</div>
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
        default = st.segmented_control("Group viewings by", periods, default=default, required=True,
                                       label_visibility="collapsed")
    st.caption("Average rating out of 5 and highest-rated genres. Each genre needs two rated viewings in that period.")
    st.html(taste_timeline(taste_periods(diary, options[default])))
