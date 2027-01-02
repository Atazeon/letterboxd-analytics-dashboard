import json
from collections import Counter, defaultdict
from datetime import date
from html import escape

import pandas as pd
import streamlit as st

from core.movie_metadata import title_key
from ui.diary_insights import record_poster
from ui.preferences import favorites_by_category, runtime_band
from ui.presentation import poster_grid, poster_tile, summary_cards
from ui.world_cinema import rated_tile
from ui.wrapped_story import editor, share_button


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

    def axis(left, right, value, stat, detail):
        axes.append((left, right, max(0, min(1, value)), (stat, detail)))

    years = films["Year"].dropna()
    if len(years) >= 5:
        recent = years.gt(date.today().year - 20).mean()
        axis("Classic", "Modern", recent, f"{recent:.0%}", "Released in the past 20 years")
        if recent < .5:
            types.append((1 - recent, "The Nostalgist", f"{1-recent:.0%} of your dated films are at least 20 years old."))

    votes = films["Votes"].dropna()
    votes = votes[votes > 0]
    if len(votes) >= 10:
        rare = votes.lt(1000).mean()
        axis("Mainstream", "Lesser known", rare, f"{rare:.0%}", "Under 1,000 votes on TMDB")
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
        axis("Genre loyalist", "Adventurous", (breadth - 1) / 12, f"{len(genres)} genres", f"Most watched · {genres.index[0]}")
        countries = films["Countries"].dropna().astype("string").str.split(",").explode().nunique()
        if breadth >= 8 and countries >= 5:
            types.append((min(.9, breadth / 15), "The Explorer", f"Your films span {len(genres)} genres and {countries} production countries."))

    directors = Counter(name for value in films["Directors"].dropna() for name in json.loads(value).values() if name)
    if directors:
        name, count = directors.most_common(1)[0]
        if count >= max(3, len(films) * .035):
            types.append((.6 + count/len(films), "The Auteur Fan", f"You’ve watched {count} films directed by {name}."))

    if gap is not None:
        axis("Critical", "Generous", .5 + gap / 2, f"{gap:+.2f} ★", f"Compared with TMDB across {matched:,} films")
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
        axis("Rewatches", "First watches", 1 - share, f"{1-share:.0%}",
             f"{int(films.Views.sum()) - repeats:,} of {int(films.Views.sum()):,} were first watches")
        if share >= .2:
            types.append((.55 + share, "The Rewatcher", f"You returned to familiar films for {share:.0%} of your viewings."))
    runtimes = films.Runtime.dropna()
    if len(runtimes) >= 5:
        median = runtimes.median()
        axis("Short and sweet", "Epic cinema", (median - 75) / 90, f"{median:g} min", "Median film length")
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
    return patterns, picks, contradictions(rated, picks, patterns)


def render_cinema_personality(films, username, groups=None):
    rated = cached_compare_ratings(films)
    if len(rated) < 10:
        st.info(f"You’ve rated {len(rated)} of the 10 films needed for your cinema personality.")
        return
    (identity, reason, secondary), axes = cached_personality_profile(films, rated)
    scales = "".join(
        f'<section><strong>{stat}</strong><span>{escape(detail)}</span>'
        f'<div class="taste-track"><i style="left:{min(value,.5):.2%};width:{abs(value-.5):.2%}"></i></div>'
        f'<footer><span>{left}</span><span>{right}</span></footer></section>'
        for left, right, value, (stat, detail) in axes
    )
    subtitle = f"<strong>Also a match · {secondary[0]}</strong><p>{escape(secondary[1])}</p>" if secondary else ""
    st.html(f'<section class="taste-profile"><h3>{identity}</h3><p>{escape(reason)}</p>{subtitle}</section>')
    st.subheader("Your viewing traits", anchor=False)
    st.html(f'<div class="taste-scales">{scales}</div>')
    patterns, picks, exceptions = signature_summary(films, rated, groups)
    if picks:
        st.subheader("Your signature films", anchor=False)
        st.html(poster_grid([rated_tile(row, reason) for row, reason in picks], ranked=True))
    if patterns:
        render_dna(patterns, rated.Rating.mean())
    if exceptions:
        st.subheader("Your cinematic contradictions", anchor=False)
        cards = []
        for label, (row, reason) in exceptions.items():
            title = escape(row.Name)
            cards.append(f'<section>{record_poster(row._asdict())}<article><small>{label}</small><strong>{title}</strong>'
                         f'<b>{row.Rating:g} ★</b><p>{escape(reason)}</p></article></section>')
        st.html(f'<div class="taste-exceptions">{"".join(cards)}</div>')
    if share_button("Share cinema personality"):
        editor("Cinema Personality", films, username)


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


def render_rating_differences(films):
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


cache_analysis = st.cache_data(scope="session", max_entries=3, show_spinner=False)
cached_compare_ratings = cache_analysis(compare_ratings)
cached_personality_profile = cache_analysis(personality_profile)
