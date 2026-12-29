import json
from calendar import Calendar, day_name, month_name
from collections import Counter, defaultdict
from datetime import date
from html import escape

import pandas as pd
import streamlit as st

from presentation import share_highlights, film_url, poster_grid, poster_tile, summary_cards
from movie_metadata import title_key, MetadataError, parallel_lookup, rated_movie, tmdb_get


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
        st.caption("No rating differences to show yet.")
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


def render_posters(films, diary):
    st.subheader("Five-star favorites", anchor=False)
    favorites = films[films["Rating"].eq(5)]
    if favorites.empty:
        st.caption("No five-star films yet.")
    else:
        cards = [poster_card(row.Name, row.Year, row.Poster_URL, link=row.Film_URL) for row in favorites.itertuples()]
        st.html(poster_grid(cards))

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
            cards.append(poster_card(entries["Name"].iloc[0], year, poster, entries, entries["Film_URL"].iloc[0]))
    st.html(poster_grid(cards))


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


def taste_summary(films):
    favorites = films[films["Rating"].ge(4)]
    genres = favorites["Genres"].dropna().str.split(", ").explode().dropna()
    decades = (favorites["Year"].dropna() // 10 * 10).astype(int).astype(str) + "s"
    return {"Genres": Counter(genres), "Decades": Counter(decades)}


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
            "id": data.get("id"),
            "release_date": data.get("release_date"),
            "popularity": data.get("popularity"),
            "votes": data.get("vote_count") or 0,
            "poster": data.get("poster_path"),
        })
    return results


def render_taste(films):
    if not films["Rating"].ge(4).any():
        return
    st.subheader("Favorites · 4 stars and up", anchor=False)
    cards = []
    for label, counts in taste_summary(films).items():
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
        st.caption("No hidden gems yet.")
        return
    cards = []
    for film in gems[:6]:
        votes = film["votes"]
        details = (f'<div class="poster-stats"><b>{film["rating"]:g} ★</b>'
                   f'<span>{votes:,} TMDB {"vote" if votes == 1 else "votes"}</span></div>')
        cards.append(poster_tile(f"{film['title']} ({film['year']})", film.get("poster"), details, film_url(film.get("id"))))
    st.html(poster_grid(cards, ranked=True))


def cinema_personality(films, excluded=()):
    rated = films.dropna(subset=["Rating"])
    if len(rated) < 10:
        return []
    excluded = {title_key(name.split(": ", 1)[0]) for name in excluded}
    minimum = min(20, max(5, len(rated) // 20))
    observations = []
    genres = rated["Genres"].dropna().str.split(", ").explode()
    groups = {"genre": genres}
    if "Year" in rated:
        groups["decade"] = (rated["Year"].dropna() // 10 * 10).astype(int).astype(str) + "s"
    if "Runtime" in rated:
        runtime = rated["Runtime"].dropna()
        groups["length"] = runtime[runtime > 0].ge(120).map({True: "2 hours or longer", False: "under 2 hours"})
    for kind, labels in groups.items():
        pool = rated.loc[rated.index.isin(labels.index)]
        candidates = []
        for label, index in labels.groupby(labels).groups.items():
            mask = pool.index.isin(index)
            inside, outside = pool[mask], pool[~mask]
            if min(len(inside), len(outside)) < minimum:
                continue
            a, b = inside["Rating"], outside["Rating"]
            lift = a.mean() - b.mean()
            if lift < max(.15, 1.5 * (a.sem() ** 2 + b.sem() ** 2) ** .5):
                continue
            subject = {"genre": str(label).lower(), "decade": f"films from the {label}",
                       "length": f"films {label}"}[kind]
            title = f"You rate {subject} higher" if kind != "length" else f"You prefer {'longer' if label.startswith('2') else 'shorter'} films"
            detail = f"{a.mean():.2f} stars across {len(a)} {subject + ' films' if kind == 'genre' else subject}, compared with {b.mean():.2f} for the other {len(b)}."
            if kind == "genre":
                titles = inside["Name"].str.split(": ", n=1).str[0].map(title_key)
                picks = inside[~titles.isin(excluded)].sort_values("Rating", ascending=False, kind="stable")
                picks = picks.loc[~titles.loc[picks.index].duplicated()].head(2)
                if not picks.empty:
                    detail += " " + ", ".join(f"{r.Name} ({r.Rating:g} ★)" for r in picks.itertuples()) + "."
            candidates.append((lift * len(a) / (len(a) + minimum), title, detail))
        if candidates:
            observations.append(max(candidates, key=lambda item: item[0])[1:])
    scores = rated["Rating"]
    if "TMDB_Rating" in rated:
        gaps = compare_ratings(rated)["Gap"].dropna()
        if len(gaps) >= 10:
            close = gaps.abs().le(.5).sum()
            observations.append(("Where you agree with TMDB",
                                 f"{close / len(gaps):.0%} of your ratings are within half a star of the TMDB average ({close} of {len(gaps)})."))
    if len(observations) < 3 and not genres.empty:
        best = genres.value_counts()
        observations.append((f"{best.index[0]} leads your rated films",
                             f"{best.iloc[0]} of {genres.index.nunique()} films with known genres are tagged {best.index[0].lower()}."))
    if len(observations) < 3:
        common = scores.value_counts()
        observations.append(("Your most used score", f"You gave {common.index[0]:g} stars to {common.iloc[0]} of {len(scores)} films ({common.iloc[0]/len(scores):.0%})."))
    if len(observations) < 3:
        high = scores.ge(4).sum()
        observations.append(("Four stars and up", f"{high} of {len(scores)} films earned at least 4 stars ({high/len(scores):.0%})."))
    if len(observations) < 3:
        median = scores.median()
        observations.append(("Your rating range", f"Your scores span {scores.min():g} to {scores.max():g} stars, with a median of {median:g}."))
    return observations


THEMES = {
    "superheroes": ("superhero", "masked superhero", "super power", "secret identity", "superhero team"),
    "space exploration": ("space travel", "outer space", "space exploration", "astronaut", "spaceship"),
    "coming of age": ("coming of age", "teenage life", "growing up", "adolescence"),
    "family ties": ("family relationships", "father son relationship", "mother daughter relationship", "siblings", "family drama"),
    "second chances": ("redemption", "second chance", "starting over"),
    "crime and justice": ("organized crime", "mafia", "gangster", "criminal underworld"),
    "survival": ("survival", "stranded", "post-apocalyptic future", "wilderness survival"),
    "time and memory": ("time travel", "time loop", "memory loss", "amnesia"),
    "identity and belonging": ("identity crisis", "self discovery", "self-discovery", "double life", "alienation"),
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
    return {THEME_NAMES.get(term, term) for term in terms if term in THEME_NAMES or term in THEMES or term in {
        "space", "city", "hero", "love", "war", "betrayal", "romance", "loyalty", "courage", "motherhood",
        "fatherhood", "isolation", "loneliness", "rebellion", "sacrifice", "forgiveness", "destiny", "justice",
        "jealousy", "rivalry", "fate", "guilt", "nostalgia", "freedom", "cultural identity", "immortality",
    }}


def series_key(row):
    collection = getattr(row, "Collection", None)
    if pd.notna(collection):
        return int(collection)
    return title_key(row.Name.split(": ", 1)[0])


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
        axis("Mainstream", "Lesser-known", rare, f"{rare:.0%} have fewer than 1,000 TMDB votes")
        older = films[films["Year"].lt(date.today().year) & films["Votes"].between(1, 999) & films["Rating"].ge(4)]
        if len(older) >= max(3, len(scores) * .15):
            types.append((.6 + len(older)/len(scores), "The Hidden Gem Hunter",
                          f"You gave 4 stars or more to {len(older)} films from previous years with fewer than 1,000 TMDB votes."))

    genres = films["Genres"].dropna().astype("string").str.split(", ").explode().value_counts()
    if not genres.empty:
        breadth = 1 / (genres / genres.sum()).pow(2).sum()
        axis("Specialist", "Adventurous", (breadth - 1) / 12, f"{len(genres)} genres across your library")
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
    spread = scores.std()
    axis("Narrow range", "Wide range", spread / 1.5, f"Your scores typically vary by {spread:.2f} stars around your average")
    types.append((0, "The All-Rounder", f"Your average is {scores.mean():.2f} stars across {len(scores)} films. You’ve used {scores.nunique()} different scores."))
    return max(types)[1:], axes


def taste_dna(films):
    totals = Counter()
    examples = defaultdict(list)
    covered = favorites = 0
    series = {}
    for row in films.dropna(subset=["Keywords"]).sort_values("Rating", ascending=False, kind="stable").itertuples():
        themes = film_themes(row.Keywords)
        if not themes and not json.loads(row.Keywords):
            continue
        covered += 1
        totals.update(themes)
        if pd.notna(row.Rating) and row.Rating >= 4:
            series.setdefault(row.Name, series_key(row))
            favorites += 1
            for theme in themes:
                examples[theme].append(row.Name)
    if covered < 10 or favorites < 3:
        return []
    baseline = favorites / covered

    def lift(theme):
        return (len(examples[theme]) - baseline * totals[theme]) / (totals[theme] + 5)

    patterns = []
    selected = []
    used = set()
    for theme in sorted(examples, key=lambda term: (term not in THEMES, -lift(term), term)):
        titles = examples[theme]
        if len(titles) < min(8, max(3, favorites // 30)) or lift(theme) < .05:
            continue
        names = set(titles)
        if any(2 * len(names & other) >= min(len(names), len(other)) for other in selected):
            continue
        picks = {}
        for title in titles:
            key = series[title]
            if key not in used:
                picks.setdefault(key, title)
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


def defining_films(rated, themes, used):
    genres = rated["Genres"].dropna().str.split(", ").explode()
    stats = rated["Rating"].reindex(genres.index).groupby(genres).agg(["mean", "size"])
    affinity = ((stats["mean"] - rated["Rating"].mean()) * stats["size"] / (stats["size"] + 5)).to_dict()
    candidates = []
    floor = min(3, rated["Rating"].median())
    for row in rated.itertuples():
        if series_key(row) in used or row.Rating < floor:
            continue
        tags = set(row.Genres.split(", ")) if pd.notna(row.Genres) else set()
        match = film_themes(row.Keywords) & themes
        gap = max(0, min(1, row.Gap)) if pd.notna(row.Gap) else 0
        score = row.Rating + .5 * gap + max((affinity[g] for g in tags), default=0) + .35 * bool(match)
        candidates.append((score, tags | match, row))
    selected = []
    covered = set()
    while candidates and len(selected) < 5:
        _, tags, row = max(candidates, key=lambda item: item[0] + .4 * min(2, len(item[1] - covered))
                           + .5 * pd.notna(item[2].Poster_URL))
        selected.append(row)
        covered.update(tags)
        candidates = [item for item in candidates if series_key(item[2]) != series_key(row)]
    return selected


def render_cinema_personality(films):
    st.subheader("Your cinema personality", anchor=False)
    rated = compare_ratings(films)
    if len(rated) < 10:
        st.caption("Rate at least 10 different films to see patterns in your ratings.")
        return
    (identity, reason), axes = personality_profile(films, rated)
    scales = "".join(
        f'<div><div><strong>{left}</strong><strong>{right}</strong></div>'
        f'<div class="taste-track"><i style="left:{value:.1%}"></i></div><span>{detail}</span></div>'
        for left, right, value, detail in axes
    )
    st.html(f'<section class="taste-profile"><h3>{identity}</h3>{escape(reason)}'
            f'<div class="taste-scales">{scales}</div></section>')

    if st.button("Share cinema personality"):
        highlights = [(detail, f"{left}  /  {right}") for left, right, _, detail in axes[:5]]
        share_highlights(identity, highlights or [("Films rated", str(len(rated)))], "personality.png")

    patterns = taste_dna(films)
    examples = {name for _, _, _, names in patterns for name in names}
    by_name = {}
    for row in rated[rated["Name"].isin(examples)].sort_values("Rating", ascending=False, kind="stable").itertuples():
        by_name.setdefault(row.Name, row)
    picks = defining_films(rated, {theme for theme, *_ in patterns}, {series_key(r) for r in by_name.values()})
    observations = cinema_personality(films, examples | {r.Name for r in picks})
    st.subheader("Your rating patterns", anchor=False)
    st.html(summary_cards([f"<section><strong>{escape(title)}</strong>{escape(text)}</section>"
                           for title, text in observations], "personality"))
    if picks:
        st.subheader("Films that define you", anchor=False)
        st.html(poster_grid([poster_tile(f"{r.Name} ({int(r.Year)})" if pd.notna(r.Year) else r.Name,
                                         r.Poster_URL if pd.notna(r.Poster_URL) else None,
                                         f'<div class="poster-stats"><b>{r.Rating:g} ★</b></div>', getattr(r, 'Film_URL', None)) for r in picks]))
    if patterns:
        st.subheader("Taste DNA", anchor=False)
        cards = []
        for theme, count, total, names in patterns:
            tiles = "".join(poster_card(r.Name, r.Year, r.Poster_URL, link=getattr(r, "Film_URL", None)) for r in (by_name[name] for name in names))
            cards.append(f'<section><strong>{escape(theme.capitalize())}</strong>'
                         f'{count} of {total} watched earned 4+ stars<div class="poster-grid">{tiles}</div></section>')
        st.html(f'<div class="theme-cards">{"".join(cards)}</div>')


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
        st.caption("Rate a film at least 4 stars to see hidden gems.")
        return
    return saved[1]


def render_evolution(diary, films, profile, context, api_key):
    render_timeline(diary)
    st.subheader("Biggest rating differences with TMDB", anchor=False)
    render_gaps(compare_ratings(films))
    st.subheader("Hidden gems", anchor=False)
    favorites = load_favorites(profile, context, api_key)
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


def render_timeline(diary):
    dates = diary["Watched Date"].dropna()
    st.subheader("Taste over time", anchor=False)
    if dates.dt.to_period("M").nunique() < 2:
        st.caption("Log films in two different months to see your timeline.")
        return
    options = {"Month": "M", "Quarter": "Q", "Year": "Y"}
    periods = [name for name, freq in options.items() if dates.dt.to_period(freq).nunique() >= 2]
    default = "Year" if dates.dt.year.nunique() >= 4 else "Quarter" if "Quarter" in periods else "Month"
    if len(periods) > 1:
        st.session_state.setdefault("taste_period", default)
        default = st.segmented_control("Group viewings by", periods, required=True, key="taste_period",
                                       label_visibility="collapsed")
    st.html(taste_timeline(taste_periods(diary, options[default])))
