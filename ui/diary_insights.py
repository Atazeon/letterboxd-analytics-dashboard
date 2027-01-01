import json
from calendar import Calendar, day_name, month_name
from collections import Counter, defaultdict
from datetime import date
from html import escape

import pandas as pd
import pycountry
import streamlit as st

from ui.saved_profile_ui import require_current_profile

from ui.wrapped_story import personality_preview
from ui.world_cinema import rated_tile
from ui.presentation import loading_films, film_url, poster_grid, poster_html, poster_tile, summary_cards
from core.movie_metadata import film_key, title_key, MetadataError, parallel_lookup, rated_movie, tmdb_get


def compare_ratings(frame):
    rated = frame.dropna(subset=["Rating"]).copy()
    scores = pd.to_numeric(rated["TMDB_Rating"], errors="coerce")
    rated["Average"] = scores.where(scores.between(0, 10, inclusive="right")) / 2
    rated["Gap"] = rated["Rating"] - rated["Average"]
    return rated


def rating_gaps(rated):
    gaps = rated.dropna(subset=["Gap"]).round({"Gap": 2, "Average": 2})
    return gaps[gaps["Gap"].ne(0)].sort_values("Gap", key=abs, ascending=False, kind="stable").head(6)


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


def render_gaps(frame):
    films = rating_gaps(frame)
    if films.empty:
        st.info("No rating differences found among films with a TMDB score.")
        return
    cards = []
    for film in films.itertuples():
        title = film.Name + (f" ({int(film.Year)})" if pd.notna(film.Year) else "")
        poster = getattr(film, "Poster_URL", None)
        details = (f'<div class="poster-stats"><span>You <b>{film.Rating:g} ★</b></span>'
                   f'<span>TMDB {film.Average:g} / 5</span><strong>Gap {film.Gap:+g} ★</strong></div>')
        cards.append(poster_tile(title, poster if pd.notna(poster) else None, details, getattr(film, "Film_URL", None)))
    st.html(poster_grid(cards, ranked=True))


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
        st.html(poster_grid(cards, compact=len(cards) > 10))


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
    st.html(poster_grid(cards, compact=len(cards) > 10))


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
        ranges = [(r.first, r.last) for r in spans[spans["size"].eq(longest)].itertuples()]
        records.append(("Longest streak", f"{longest} day{'s' if longest != 1 else ''}", ranges))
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
    for label, value, ties in records:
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
    st.html(cached_calendar_html(frame, int(year)))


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


def preference_groups(films):
    yield "Genre", films["Genres"].dropna().astype(str).str.split(", ").explode().dropna()
    yield "Decade", (films["Year"].dropna() // 10).astype(int).astype(str) + "0s"
    lengths = films["Runtime"].dropna()
    yield "Runtime", lengths[lengths > 0].map(runtime_band)


def language_name(code):
    language = pycountry.languages.get(alpha_2=code)
    return language.name if language else code.upper()


def group_counts(films, labels):
    ratings = films["Rating"].reindex(labels.index)
    stats = ratings.groupby(labels, observed=True).agg(Films="size", Rated="count", Average="mean")
    stats["Favorites"] = ratings.ge(4).groupby(labels, observed=True).sum()
    return stats


def preference_stats(stats, metric):
    if metric == "Average":
        stats = stats[stats.Rated >= 3]
    return stats.sort_values([metric, "Rated"], ascending=False, kind="stable")


def breakdown(films):
    languages = films["Language"].dropna().replace(["", "xx", "und"], pd.NA).dropna().map(language_name)
    return [(kind, labels, group_counts(films, labels))
            for kind, labels in [*preference_groups(films), ("Language", languages)]]


def preference_panel(films, kind, labels, counts, best):
    stats = preference_stats(counts, "Films")
    if kind == "Decade":
        stats = stats.sort_index()
    elif kind == "Runtime":
        stats = stats.reindex([runtime_band(m) for m in (80, 90, 120, 150, 180)]).dropna(subset=["Films"])
    overall = films.Rating.mean()
    peak = stats.Films.max()
    members = labels.groupby(labels).groups
    rows = []
    for rank, (name, row) in enumerate(stats.iterrows(), 1):
        count = int(row.Films)
        title = escape(str(name))
        score = f"{row.Average:.2f} ★" if row.Rated else "Unrated"
        volume = f"{count} {'film' if count == 1 else 'films'}"
        share = "&lt;1%" if count * 100 < len(films) else f"{count / len(films):.0%}"
        if kind == "Decade":
            content = (f'<b>{score}</b><small>{count}</small><i style="--share:{count / peak:.7f}"></i>'
                       f'<strong>{title}</strong>')
        elif kind == "Language":
            content = f'<strong>{rank}. {title}</strong><span>{volume} · {share}</span><b>{score}</b>'
        else:
            detail = volume
            if kind == "Genre":
                width = 100 * count / len(films)
                detail += f" · {share}"
                if row.Rated >= 3 and row.Average - overall >= .01:
                    detail += f' · <em>+{row.Average - overall:.2f} ★</em>'
            else:
                width = 20 * row.Average if row.Rated else 0
            content = (f'<strong>{title}</strong><span>{detail}</span><b>{score}</b>'
                       f'<i style="width:{width:.2f}%"></i>')
        subset = films.loc[members[name]].sort_values(["Rating", "Name"], ascending=[False, True])
        tiles = [rated_tile(r) for r in subset.head(5).itertuples()]
        leading = "leading" if name == best else ""
        rows.append(f'<details name="prefs-{kind}" class="{leading}"><summary>{content}</summary>'
                    f'<div class="pref-picks">{title} · {int(row.Rated)} rated · {int(row.Favorites)} rated 4+'
                    f'{poster_grid(tiles)}</div></details>')
    if kind in ("Genre", "Language") and len(rows) > 8:
        rows[8:] = ['<details class="pref-more"><summary>Show all</summary>' + "".join(rows[8:]) + '</details>']
    heading = {"Genre": "Genres", "Decade": "Decades", "Runtime": "Runtime", "Language": "Original languages"}[kind]
    note = {"Genre": "Select a genre to see films. + indicates a rating above your average.",
            "Decade": "Films watched by release decade", "Runtime": "Average rating out of 5"}
    caption = f'<p>{note[kind]}</p>' if kind in note else ""
    style = f' style="--decades:{len(rows)}"' if kind == "Decade" else ""
    return (f'<section class="prefs-{kind}"><h3>{heading}</h3>{caption}'
            f'<div class="pref-chart"{style}>{"".join(rows)}</div></section>')


def render_taste(films, groups):
    require_current_profile()
    cards, panels = [], []
    for kind, labels, counts in groups:
        if counts.empty:
            continue
        ranked = preference_stats(counts, "Average")
        best = None
        if not ranked.empty:
            best = ranked.index[0]
            row = ranked.iloc[0]
            label = "Ideal runtime" if kind == "Runtime" else f"Favorite {kind.lower()}"
            cards.append(f'<section><strong>{label}</strong><b>{escape(str(best))}</b>'
                         f'<div>{row.Average:.2f} ★ · {int(row.Rated)} rated</div></section>')
        panels.append(preference_panel(films, kind, labels, counts, best))
    if cards:
        st.html(summary_cards(cards, "pref-highlights"))
    if panels:
        st.html('<div class="preferences">' + "".join(panels) + '</div>')
    else:
        st.info("No film details available yet.")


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
    for film in gems[:6]:
        votes = film["votes"]
        details = (f'<div class="poster-stats"><b>{film["rating"]:g} ★</b>'
                   f'<span>{votes:,} TMDB {"vote" if votes == 1 else "votes"}</span></div>')
        cards.append(poster_tile(f"{film['title']} ({film['year']})", film.get("poster"), details, film_url(film.get("id"))))
    st.html(poster_grid(cards, ranked=True))


def runtime_band(minutes):
    if minutes < 90:
        return "Under 90 min"
    if minutes < 120:
        return "90–119 min"
    if minutes < 150:
        return "120–149 min"
    return "150–179 min" if minutes < 180 else "180+ min"


def favorites_by_category(rated, groups=None):
    preferences = {}
    if groups is None:
        groups = [(kind, labels, group_counts(rated, labels)) for kind, labels in preference_groups(rated)]
    for kind, _, counts in groups:
        if kind == "Language":
            continue
        stats = counts[counts.Rated >= 3]
        if stats.empty:
            continue
        scores = (stats.Average * stats.Rated + 5 * rated["Rating"].mean()) / (stats.Rated + 5)
        best = stats.assign(score=scores).sort_values(["score", "Rated"], ascending=False).iloc[0]
        preferences[kind] = (str(best.name), best.Average, int(best.Rated))
    return preferences


THEMES = {
    "psychological tension": ("psychological thriller", "mind game", "psychological manipulation", "paranoia"),
    "morally complex characters": ("anti hero", "antihero", "moral dilemma", "ethical dilemma", "moral ambiguity", "crisis of conscience"),
    "superheroes": ("superhero", "masked superhero", "super power", "secret identity", "superhero team"),
    "space exploration": ("space travel", "outer space", "space exploration", "astronaut", "spaceship"),
    "coming of age": ("coming of age", "teenage life", "growing up", "adolescence"),
    "dysfunctional families": ("dysfunctional family", "family conflict", "estranged family"),
    "mind-bending stories": ("nonlinear timeline", "unreliable narrator", "alternate reality", "reality vs fantasy"),
    "family ties": ("family relationships", "father son relationship", "mother daughter relationship", "siblings", "family drama"),
    "second chances": ("redemption", "second chance", "starting over"),
    "crime and justice": ("organized crime", "mafia", "gangster", "criminal underworld"),
    "survival": ("survival", "stranded", "post-apocalyptic future", "wilderness survival"),
    "time travel": ("time travel", "time loop", "time machine", "changing the past"),
    "memory and identity": ("memory loss", "amnesia", "false memory", "memory manipulation"),
    "identity and self-discovery": ("identity crisis", "self discovery", "self-discovery", "double life", "alienation"),
    "revenge": ("revenge", "vengeance", "revenge plot", "vigilante"),
    "artificial intelligence": ("artificial intelligence (a.i.)", "artificial intelligence", "android", "sentient machine"),
    "dystopian futures": ("dystopia", "dystopian future", "cyberpunk", "totalitarian regime"),
    "the supernatural": ("haunting", "ghost", "haunted house", "supernatural", "demonic possession"),
    "mysteries": ("whodunit", "murder mystery", "murder investigation", "detective", "unsolved crime"),
    "high-stakes heists": ("heist", "bank robbery", "bank robber", "robbery"),
    "political intrigue": ("political thriller", "conspiracy", "political corruption", "espionage"),
    "ambition": ("ambition", "obsession", "rise to power", "perfectionism"),
    "friendship": ("friendship", "best friend", "childhood friends", "unlikely friendship"),
    "love and loss": ("unrequited love", "lost love", "heartbreak", "break-up", "grief"),
}
THEME_NAMES = {term: name for name, terms in THEMES.items() for term in terms}


def film_themes(value):
    if pd.isna(value):
        return set()
    terms = {word.strip().casefold() for word in json.loads(value)}
    return {THEME_NAMES.get(term, term) for term in terms if term in THEME_NAMES or term in THEMES}


def series_keys(row):
    keys = {title_key(row.Name.split(": ", 1)[0])}
    collection = getattr(row, "Collection", None)
    if pd.notna(collection):
        keys.add(int(collection))
    return keys


def personality_profile(films, rated):
    scores = rated["Rating"]
    matched, _, gap, _ = rating_personality(rated)
    axes = []
    types = []

    def axis(left, right, value, detail):
        axes.append((left, right, max(0, min(1, value)), detail))

    years = films["Year"].dropna()
    if len(years) >= 5:
        recent = years.gt(date.today().year - 20).mean()
        axis("Classic", "Modern", recent, f"{recent:.0%} released in the past 20 years")
        if recent < .5:
            types.append((1 - recent, "The Nostalgist", f"{1-recent:.0%} of your dated films are at least 20 years old."))

    votes = films["Votes"].dropna()
    votes = votes[votes > 0]
    if len(votes) >= 10:
        rare = votes.lt(1000).mean()
        axis("Mainstream", "Undiscovered", rare, f"{rare:.0%} have fewer than 1,000 TMDB votes")
        popular = votes.ge(10000).mean()
        if popular >= .5:
            types.append((popular, "The Blockbuster Fan", f"{popular:.0%} of your matched films have at least 10,000 TMDB votes."))
        older = films[films["Year"].lt(date.today().year) & films["Votes"].between(1, 999) & films["Rating"].ge(4)]
        if len(older) >= max(3, len(scores) * .15):
            types.append((.6 + len(older)/len(scores), "The Hidden Gem Hunter",
                          f"You gave 4 stars or more to {len(older)} films from previous years with fewer than 1,000 TMDB votes."))

    genres = films["Genres"].dropna().astype("string").str.split(", ").explode().value_counts()
    if not genres.empty:
        breadth = 1 / (genres / genres.sum()).pow(2).sum()
        axis("Genre loyalist", "Adventurous", (breadth - 1) / 12, f"{len(genres)} genres across your library")
        countries = films["Countries"].dropna().astype("string").str.split(",").explode().nunique()
        if breadth >= 8 and countries >= 5:
            types.append((min(.9, breadth / 15), "The Explorer", f"Your films span {len(genres)} genres and {countries} production countries."))

    directors = Counter(name for value in films["Directors"].dropna() for name in json.loads(value).values() if name)
    if directors:
        name, count = directors.most_common(1)[0]
        if count >= max(3, len(films) * .035):
            types.append((.6 + count/len(films), "The Auteur Fan", f"You’ve watched {count} films directed by {name}."))

    if gap is not None:
        axis("Critical", "Generous", .5 + gap / 2, f"{gap:+.2f} stars vs. TMDB across {matched} films")
        if gap <= -.25:
            types.append((.5 - gap, "The Critic", f"Your scores average {-gap:.2f} stars below TMDB across {matched} films."))
    high = scores.ge(4).mean()
    if high >= .55:
        types.append((high, "The Enthusiast", f"You gave {high:.0%} of your {len(scores)} rated films at least 4 stars."))
    if len(scores) >= 20 and scores.ge(4.5).mean() <= .1 and scores.max() >= 4.5:
        types.append((.75, "The Perfectionist", f"Just {scores.ge(4.5).sum()} of your {len(scores)} ratings reach 4½ stars."))
    independent = films["Keywords"].dropna().map(lambda tags: "independent film" in json.loads(tags))
    if independent.sum() >= max(5, len(films) * .15):
        types.append((.6 + independent.sum()/len(films), "The Independent Spirit",
                      f"You’ve watched {independent.sum()} films tagged as independent."))
    if "Views" in films and films.Views.sum() >= 10:
        repeats = int(films.Views.sub(1).clip(lower=0).sum())
        share = repeats / films.Views.sum()
        axis("Familiar favorites", "New discoveries", 1 - share, f"{repeats} of {films.Views.sum():,} viewings were rewatches")
        if share >= .2:
            types.append((.55 + share, "The Rewatcher", f"You returned to familiar films for {share:.0%} of your viewings."))
    runtimes = films.Runtime.dropna()
    if len(runtimes) >= 5:
        median = runtimes.median()
        axis("Short and sweet", "Epic cinema", (median - 75) / 90, f"Median runtime of {median:g} minutes")
    if len(types) < 2 and len(years) >= 10 and recent >= .75:
        types.append((.45, "The Modernist", f"{recent:.0%} of your films were released in the last 20 years."))
    if len(types) < 2 and len(runtimes) >= 10 and median >= 130:
        types.append((.45, "The Epic Fan", f"Half of your films run at least {median:g} minutes."))
    if not types:
        types.append((0, "The All-Rounder", f"Your average is {scores.mean():.2f} stars across {len(scores)} films. You’ve used {scores.nunique()} different scores."))
    types.sort(reverse=True)
    _, identity, reason = types[0]
    secondary = types[1][1:] if len(types) > 1 else None
    return (identity, reason, secondary), axes


def favorite_themes(films):
    groups = defaultdict(list)
    for row in films.dropna(subset=["Keywords"]).itertuples():
        for theme in sorted(film_themes(row.Keywords)):
            groups[theme].append(row)
    baseline = films["Rating"].mean()
    candidates = []
    for theme, rows in groups.items():
        rated = [r for r in rows if pd.notna(r.Rating)]
        favorites = [r for r in rated if r.Rating >= 4]
        if len(favorites) < 3:
            continue
        average = sum(r.Rating for r in rated) / len(rated)
        if average < baseline:
            continue
        score = (average * len(rated) + 5 * baseline) / (len(rated) + 5)
        candidates.append((score, theme, average, len(rows), favorites))
    patterns = []
    used = set()
    covered = []
    for _, theme, average, total, favorites in sorted(candidates, reverse=True):
        ids = {r.Index for r in favorites}
        if any(2 * len(ids & other) >= min(len(ids), len(other)) for other in covered):
            continue
        picks = []
        reserved = used.copy()
        for row in sorted(favorites, key=lambda r: -r.Rating):
            keys = series_keys(row)
            if keys.isdisjoint(reserved):
                picks.append(row)
                reserved.update(keys)
            if len(picks) == 2:
                used = reserved
                covered.append(ids)
                patterns.append((theme.capitalize(), average, total, picks))
                break
        if len(patterns) == 8:
            break
    return patterns


def signature_films(rated, preferences, patterns):
    used = set().union(*(series_keys(r) for _, _, _, examples in patterns for r in examples))
    themes = [name.lower() for name, *_ in patterns]
    genre = preferences.get("Genre", (None,))[0]
    decade = preferences.get("Decade", (None,))[0]
    directors = Counter(name for value in rated.loc[rated.Rating >= 4, "Directors"].dropna()
                        for name in json.loads(value).values())
    floor = min(4, rated.Rating.quantile(.75))
    rows = [r for r in rated.itertuples() if r.Rating >= floor]
    genres = rated.Genres.astype("string").dropna().str.split(", ")
    frequencies = genres.explode().value_counts() / max(len(genres), 1)

    def defining(row):
        matches = len(set(themes) & film_themes(row.Keywords))
        if pd.notna(row.Directors):
            matches += any(directors[n] >= 3 for n in json.loads(row.Directors).values())
        matches += pd.notna(row.Genres) and genre in row.Genres.split(", ")
        matches += pd.notna(row.Year) and f"{int(row.Year) // 10}0s" == decade
        matches += pd.notna(row.Runtime) and runtime_band(row.Runtime) == preferences.get("Runtime", (None,))[0]
        return row.Rating + .25 * matches

    picks = []

    def choose(label, candidates, score):
        eligible = (r for r in candidates if series_keys(r).isdisjoint(used))
        row = max(eligible, key=score, default=None)
        if row is not None:
            picks.append((row, label))
            used.update(series_keys(row))

    favorites = [r for r in rows if r.Rating >= 4]
    choose("Defining film", rows, defining)
    choose("Comfort film", (r for r in favorites if getattr(r, "Views", 1) > 1), lambda r: (r.Views, r.Rating))
    choose("Personal discovery", (r for r in favorites if pd.notna(r.Votes) and 0 < r.Votes < 1000
                                  and pd.notna(r.Year) and r.Year < date.today().year - 1), lambda r: (r.Rating, -r.Votes))
    choose("Against the crowd", (r for r in favorites if pd.notna(r.Gap) and r.Gap >= .5), lambda r: r.Gap)
    choose("Unexpected favorite", (r for r in favorites if pd.notna(r.Genres) and
                                   all(frequencies.get(g, 1) < .1 for g in r.Genres.split(", "))), lambda r: r.Rating)
    if len(picks) < 5 and genre:
        choose(f"Favorite genre · {genre}", (r for r in rows if pd.notna(r.Genres) and genre in r.Genres.split(", ")), defining)
    if len(picks) < 5 and decade:
        choose(f"Favorite decade · {decade}", (r for r in rows if pd.notna(r.Year) and f"{int(r.Year)//10}0s" == decade), defining)
    return picks


def personal_insights(films, rated, patterns=()):
    insights = []
    genres = films.assign(genre=films.Genres.astype("string").str.split(", ")).explode("genre")
    stats = genres.groupby("genre").Rating.agg(["size", "count", "mean"])
    reliable = stats[stats["count"] >= 5]
    if not reliable.empty:
        common = stats["size"].idxmax()
        best = reliable["mean"].idxmax()
        score = reliable.loc[best, "mean"]
        if common == best:
            insights.append(f"{best} is your most watched genre and averages {score:.2f} stars across {reliable.loc[best, 'count']} ratings.")
        elif common in reliable.index and score - reliable.loc[common, "mean"] >= .15:
            insights.append(f"You watch {common} most often, but {best} earns your highest average at {score:.2f} stars.")
    if patterns:
        theme, average, _, examples = patterns[0]
        first, second = examples
        insights.append(f"You rate films with the theme “{theme}” {average:.2f} stars on average, including favorites like {first.Name} and {second.Name}.")
    lengths = rated.dropna(subset=["Runtime"])
    top = lengths[lengths.Rating >= 4]
    other = lengths[lengths.Rating < 4]
    if min(len(top), len(other)) >= 5:
        diff = round(top.Runtime.mean()) - round(other.Runtime.mean())
        if abs(diff) >= 5:
            difference = f"{abs(diff)} minutes {'longer' if diff > 0 else 'shorter'}"
            insights.append(f"Films you give four stars or more run {difference} on average than the rest.")
    if len(insights) < 2:
        periods = genres.groupby(["genre", genres.Year // 10]).Rating.agg(["count", "mean"])
        strong = periods[(periods["count"] >= 5) & (periods["mean"] >= rated.Rating.mean() + .25)]
        if not strong.empty:
            name, decade = strong["mean"].idxmax()
            row = strong.loc[(name, decade)]
            insights.append(f"Your {int(row['count'])} ratings for {name} films from the {int(decade)}0s average {row['mean']:.2f} stars.")
    if not insights:
        score = rated.Rating.mode().iloc[0]
        insights.append(f"You’ve given {score:g} stars to {rated.Rating.eq(score).sum()} of your {len(rated)} rated films. Your overall average is {rated.Rating.mean():.2f}.")
    return insights


def contradictions(rated, picks, patterns):
    used = set().union(*(series_keys(row) for row, _ in picks),
                       *(series_keys(row) for _, _, _, examples in patterns for row in examples))
    candidates = []
    genres = rated.Genres.astype("string").str.split(", ").explode().dropna()
    known = rated.Genres.count()
    counts = genres.value_counts()
    sums = rated.Rating.loc[genres.index].groupby(genres.to_numpy()).sum()
    years = rated.Year.dropna()
    cutoff = date.today().year - 20
    modern = years.gt(cutoff).mean()
    baseline = rated.Rating.mean()
    for row in rated[rated.Rating >= 4.5].itertuples():
        if pd.notna(row.Year) and len(years) >= 20:
            if modern >= .85 and row.Year <= cutoff:
                candidates.append((modern, "A classic among modern favorites", row,
                                   f"{modern:.0%} of your rated films with known years came out in the last 20 years."))
            elif modern <= .15 and row.Year > cutoff:
                candidates.append((1 - modern, "A modern favorite", row,
                                   f"{1-modern:.0%} of your rated films with known years are at least 20 years old."))
        if pd.isna(row.Genres):
            continue
        for genre in row.Genres.split(", "):
            count = counts[genre]
            if count >= 6:
                others = (sums[genre] - row.Rating) / (count - 1)
                if others <= baseline - .4 and row.Rating - others >= 1:
                    candidates.append((row.Rating - others, "A genre exception", row,
                                       f"Your other {count-1} {genre} films average {others:.2f} stars."))
            if count >= 2 and count <= known * .05:
                candidates.append((1 - count / known, "A rare pick", row,
                                   f"You’ve rated just {count} {genre} films out of {known} with genre data."))
    exceptions = {}
    for _, label, row, reason in sorted(candidates, key=lambda item: (item[0], item[2].Rating), reverse=True):
        keys = series_keys(row)
        if label not in exceptions and keys.isdisjoint(used):
            exceptions[label] = (row, reason)
            used.update(keys)
    return exceptions


def render_dna(patterns, baseline):
    st.subheader("Your cinematic DNA", anchor=False, help="Select a theme to see examples. Larger themes reflect stronger ratings and more evidence.")
    tags = []
    for rank, (theme, average, count, examples) in enumerate(patterns):
        gap = average - baseline
        size = 1 + .55 / (1 + rank * .6)
        films = poster_grid([rated_tile(row) for row in examples])
        tags.append(f'<details name="cinema-dna"><summary style="font-size:{size:.2f}rem">{escape(theme)}</summary>'
                    f'<p>{count} watched · {average:.2f} ★ · {gap:+.2f} vs your average</p>{films}</details>')
    st.html(f'<div class="cinema-dna">{"".join(tags)}</div>')


@st.cache_resource(scope="session", max_entries=1, ttl=3600, show_spinner=False)
def signature_summary(films, rated, _groups):
    preferences = favorites_by_category(rated, _groups)
    patterns = favorite_themes(films)
    picks = signature_films(rated, preferences, patterns[:3])
    featured = set().union(*(series_keys(row) for row, _ in picks))
    patterns = [pattern for pattern in patterns if all(series_keys(r).isdisjoint(featured) for r in pattern[3])]
    return personal_insights(films, rated, patterns), patterns, picks, contradictions(rated, picks, patterns)


def render_cinema_personality(films, username, groups=None):
    rated = cached_compare_ratings(films)
    if len(rated) < 10:
        st.info(f"You’ve rated {len(rated)} of the 10 films needed for your cinema personality.")
        return
    (identity, reason, secondary), axes = cached_personality_profile(films, rated)
    scales = "".join(
        f'<div><div><strong>{left}</strong><strong>{right}</strong></div>'
        f'<div class="taste-track"><i style="left:{value:.1%}"></i></div><span>{detail}</span></div>'
        for left, right, value, detail in axes
    )
    subtitle = f"<strong>Also a match · {secondary[0]}</strong><p>{escape(secondary[1])}</p>" if secondary else ""
    st.html(f'<section class="taste-profile"><h3>{identity}</h3><p>{escape(reason)}</p>{subtitle}</section>')
    st.subheader("Your viewing traits", anchor=False)
    st.html(f'<div class="taste-scales">{scales}</div>')
    insights, patterns, picks, exceptions = signature_summary(films, rated, groups)
    if picks:
        st.subheader("Your signature films", anchor=False)
        st.html(poster_grid([rated_tile(row, reason) for row, reason in picks], ranked=True))
    if patterns:
        render_dna(patterns, rated.Rating.mean())
    st.subheader("Your taste in one paragraph", anchor=False)
    st.html(f'<p class="taste-story">{escape(" ".join(insights))}</p>')
    if exceptions:
        st.subheader("Your cinematic contradictions", anchor=False)
        cards = []
        for label, (row, reason) in exceptions.items():
            title = escape(row.Name)
            cards.append(f'<section>{record_poster(row._asdict())}<article><small>{label}</small><strong>{title}</strong>'
                         f'<b>{row.Rating:g} ★</b><p>{escape(reason)}</p></article></section>')
        st.html(f'<div class="taste-exceptions">{"".join(cards)}</div>')
    if st.button("Share cinema personality", width="stretch"):
        personality_preview(identity, secondary, axes, picks, patterns[:3], username)


def load_favorites(profile, context, api_key, films):
    if not api_key:
        st.info("Film details are unavailable right now.")
        return
    saved = st.session_state.get("favorite_details")
    if not saved or saved[0] != context:
        try:
            with loading_films("Looking up your highest-rated films…"):
                saved = (context, favorite_details(profile["rated"], api_key, films))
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


def rating_bias(rated):
    matched = rated.dropna(subset=["Gap"])
    if len(matched) < 10:
        return []
    baseline = matched.Gap.mean()
    groups = defaultdict(list)
    for row in matched.itertuples():
        if pd.notna(row.Year):
            groups["Decade", f"{int(row.Year) // 10 * 10}s"].append(row.Gap)
        if pd.notna(row.Genres):
            for genre in set(row.Genres.split(", ")):
                if genre:
                    groups["Genre", genre].append(row.Gap)
        if pd.notna(row.Directors):
            for name in set(json.loads(row.Directors).values()):
                if name:
                    groups["Director", name].append(row.Gap)
    strongest = {}
    for (kind, name), gaps in groups.items():
        n = len(gaps)
        if n < (3 if kind == "Director" else 5):
            continue
        gap = sum(gaps) / n
        shift = gap - baseline
        if abs(shift) < .25 or abs(gap) < .25 or shift * gap <= 0:
            continue
        if sum((value - baseline) * shift > 0 for value in gaps) * 3 < 2 * n:
            continue
        score = abs(shift) * n / (n + 5)
        if kind not in strongest or score > strongest[kind][0]:
            strongest[kind] = (score, name, gap, n)
    return [(kind, name, gap, n) for kind, (_, name, gap, n) in strongest.items()]


def render_evolution(diary, films, profile, context, api_key):
    render_timeline(diary)
    st.subheader("Biggest rating differences with TMDB", anchor=False)
    rated = cached_compare_ratings(films)
    render_gaps(rated)
    patterns = rating_bias(rated)
    if patterns:
        st.markdown("**Where your ratings consistently differ from TMDB**")
        st.html(summary_cards([
            f"<section>{kind}<strong>{escape(name)}</strong>{gap:+.2f} ★ vs TMDB · {n} films</section>"
            for kind, name, gap, n in patterns
        ]))
    st.subheader("Hidden gems", anchor=False)
    favorites = load_favorites(profile, context, api_key, films)
    if favorites:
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
    return f'<div class="taste-timeline" tabindex="0" role="region" aria-label="Taste over time">{"".join(cards)}</div>'


@st.fragment
def render_timeline(diary):
    require_current_profile()
    dates = diary["Watched Date"].dropna()
    st.subheader("Taste over time", anchor=False)
    if dates.dt.to_period("M").nunique() < 2:
        st.info("Log films in two different months to see your timeline.")
        return
    options = {"Month": "M", "Quarter": "Q", "Year": "Y"}
    periods = [name for name, freq in options.items() if dates.dt.to_period(freq).nunique() >= 2]
    default = "Year" if dates.dt.year.nunique() >= 4 else "Quarter" if "Quarter" in periods else "Month"
    if len(periods) > 1:
        st.session_state.setdefault("taste_period", default)
        default = st.selectbox("Group viewings by", periods, width=150, key="taste_period",
                                       label_visibility="collapsed")
    st.html(taste_timeline(cached_taste_periods(diary, options[default])))


cache_analysis = st.cache_data(scope="session", max_entries=3, show_spinner=False)
cached_breakdown = cache_analysis(breakdown)
cached_compare_ratings = cache_analysis(compare_ratings)
cached_calendar_html = cache_analysis(calendar_html)
cached_movie_records = cache_analysis(movie_records)
cached_personality_profile = cache_analysis(personality_profile)
cached_taste_periods = cache_analysis(taste_periods)
