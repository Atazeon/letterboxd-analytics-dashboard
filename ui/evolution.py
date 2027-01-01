from collections import Counter
from datetime import timedelta
from functools import partial
from html import escape
from math import ceil, floor

import pandas as pd
import streamlit as st

from core.diary_data import diary_films
from core.movie_metadata import title_key
from ui.diary_insights import compare_ratings, film_themes, preference_stats
from ui.presentation import draw_line, png_bytes, poster_grid, poster_tile, selected_palette, story_canvas, summary_cards
from ui.saved_profile_ui import require_current_profile
from ui.world_cinema import rated_tile
from ui.wrapped_story import optional_handle, poster


PERIODS = {"Month": "M", "Quarter": "Q", "Year": "Y"}


def period_label(period):
    return period.strftime("%b %Y") if period.freqstr == "M" else str(period).replace("Q", " Q")


def taste_periods(diary, frequency):
    periods = diary["Watched Date"].dt.to_period(frequency)
    return diary.groupby(periods).Rating.agg(Viewings="size", Rated="count", Average="mean")


def films_by_genre(entries):
    films = diary_films(entries.dropna(subset=["Rating", "Genres"]))
    return films.assign(Genre=films.Genres.astype("string").str.split(", ")).explode("Genre").groupby("Genre")


def genre_ratings(groups):
    stats = groups.Rating.agg(Rated="count", Average="mean")
    return preference_stats(stats, "Average").Average


def comparison(entries):
    ratings = entries.Rating.dropna()
    stats = {"Viewings": (len(entries), "")}
    groups = films_by_genre(entries)
    genres = genre_ratings(groups)
    if len(ratings) >= 3:
        stats["Rating spread"] = (ratings.std(ddof=0), " ★")
        stats["Average rating"] = (ratings.mean(), " ★")
        if not genres.empty:
            stats["Favorite genre"] = (genres.index[0], "")
        stats["Rated 4+ stars"] = (100 * ratings.ge(4).mean(), "%")
        stats["Five stars"] = (100 * ratings.eq(5).mean(), "%")
    runtimes = pd.to_numeric(entries.Runtime, errors="coerce").dropna()
    if len(runtimes) >= 3:
        stats["Average runtime"] = (runtimes.mean(), " min")
    countries = set(entries.Countries.dropna().astype(str).str.split(",").explode()) - {""}
    if countries:
        stats["Countries explored"] = (len(countries), "")
    gaps = compare_ratings(entries).Gap.dropna()
    if len(gaps) >= 3:
        stats["Mean gap from TMDB"] = (gaps.abs().mean(), " ★")
    return stats, genres, groups


def comparison_rows(before, after):
    rows = []
    for label, (a, unit) in before.items():
        if label not in after:
            continue
        b = after[label][0]
        if isinstance(a, str):
            rows.append((label, a, b, "—" if a == b else "Changed"))
            continue
        precision = 2 if unit == " ★" else 1 if unit == "%" else 0
        delta = round(float(b) - float(a), precision)
        change = f"{delta:+.{precision}f}{' pp' if unit == '%' else unit}" if delta else "—"
        rows.append((label, f"{a:.{precision}f}{unit}", f"{b:.{precision}f}{unit}", change))
    return rows


def top_films(entries):
    return diary_films(entries.dropna(subset=["Rating"])).sort_values("Rating", ascending=False)


def rating_domain(averages):
    low = max(0, floor((averages.min() - .1) * 4) / 4)
    high = min(5, ceil((averages.max() + .1) * 4) / 4)
    return [min(low, high - .5), high]


def show_timeline(stats, groups, frequency, palette):
    st.subheader("Rating timeline", anchor=False)
    points = [{"Period": period_label(period), "Average": round(row.Average, 2) if row.Rated else None,
               "Viewings": int(row.Viewings), "Rated": int(row.Rated)}
              for period, row in stats.iterrows()]
    rated = stats.dropna(subset=["Average"])
    if rated.empty:
        st.caption("Rate films in your diary to see a rating timeline.")
        return
    eligible = rated[rated.Rated >= 3]
    if len(eligible) >= 2:
        if len(eligible) < len(rated):
            st.caption("Showing periods with at least 3 ratings.")
        points = [point for point in points if not 0 < point["Rated"] < 3]
    else:
        eligible = rated
        st.caption("Early trend · Includes periods with fewer than 3 ratings.")
    domain = rating_domain(eligible.Average)
    peaks = []
    if len(eligible) >= 2 and eligible.Rated.ge(3).all() and eligible.Average.nunique() > 1:
        high, low = eligible.Average.idxmax(), eligible.Average.idxmin()
        peaks = [period_label(high), period_label(low)]
        st.caption(f"Highest · {period_label(high)} · {rated.at[high, 'Average']:.2f} ★     |     "
                   f"Lowest · {period_label(low)} · {rated.at[low, 'Average']:.2f} ★")
    labels = []
    if len(points) <= 7:
        labels.append({
            "transform": [{"filter": "isValid(datum.Average)"}],
            "mark": {"type": "text", "fontWeight": "bold", "fontSize": 12, "color": "#eef3f7",
                     "dy": {"expr": "scale('y', datum.Average) < 24 ? 17 : -17"}},
            "encoding": {"text": {"field": "Average", "type": "quantitative", "format": ".2f"}},
        })
    chart = st.vega_lite_chart(spec={
        "height": 270, "data": {"values": points},
        "encoding": {
            "x": {"field": "Period", "type": "ordinal", "sort": None,
                  "axis": {"title": None, "labelAngle": -35, "labelOverlap": "greedy"}},
            "y": {"field": "Average", "type": "quantitative", "scale": {"domain": domain, "zero": False, "nice": False},
                  "axis": {"title": None, "tickCount": 6, "format": ".2~f"}},
            "tooltip": [{"field": k, "type": "nominal" if k == "Period" else "quantitative"} for k in points[0]],
        },
        "layer": [
            {"mark": {"type": "line", "color": palette.accent}},
            {"mark": {"type": "circle", "cursor": "pointer", "opacity": 1},
             "params": [{"name": "period", "select": {"type": "point", "fields": ["Period"], "toggle": False}}],
             "encoding": {"size": {"condition": {"param": "period", "empty": False, "value": 185}, "value": 85},
                          "color": {"condition": {"test": {"field": "Period", "oneOf": peaks},
                                                  "value": palette.stars}, "value": palette.accent}}},
            *labels,
        ],
    }, width="stretch", key=f"evolution_{frequency}", on_select="rerun", selection_mode="period")
    picked = chart.selection.period
    if picked:
        label = picked[0]["Period"]
        match = next((p for p in stats.index if period_label(p) == label), None)
        if match is not None:
            films = top_films(groups.get_group(match))
            st.markdown(f"**Highest rated · {label}**")
            st.html(poster_grid([rated_tile(r) for r in films.head(6).itertuples()], ranked=True))
    else:
        st.caption("Select a point to see your top films from that period.")


def shifts_html(changes, film_groups, labels):
    cards = []
    for genre, delta in changes.items():
        picks = []
        for groups, label in zip(film_groups, labels):
            films = groups.get_group(genre).sort_values("Rating", ascending=False).head(3)
            picks.append(f'<strong>{label}</strong>' + poster_grid([rated_tile(r) for r in films.itertuples()]))
        cards.append(f'<details name="shifts"><summary>{escape(genre)} <b>{delta:+.2f} ★</b></summary>'
                     f'<div>{"".join(picks)}</div></details>')
    return '<div class="genre-shifts">' + "".join(cards) + '</div>'


def distribution(frames, labels, palette):
    values = []
    for frame, label in zip(frames, labels):
        ratings = frame.Rating.dropna()
        if len(ratings) < 3:
            return
        counts = ratings.value_counts()
        for i in range(1, 11):
            count = int(counts.get(i / 2, 0))
            values.append({"Period": label, "Stars": i / 2, "Ratings": count, "Share": count / len(ratings)})
    st.subheader("How you rate films", anchor=False)
    st.vega_lite_chart(spec={
        "height": 175, "data": {"values": values}, "mark": "bar",
        "encoding": {
            "x": {"field": "Stars", "type": "ordinal", "axis": {"labelAngle": 0, "title": None}},
            "xOffset": {"field": "Period"},
            "y": {"field": "Share", "type": "quantitative", "axis": {"format": ".0%", "title": None}},
            "color": {"field": "Period", "type": "nominal", "scale": {"domain": labels, "range": [palette.stars, palette.accent]},
                      "legend": {"orient": "bottom", "title": None}},
            "tooltip": [{"field": "Period", "type": "nominal"}, {"field": "Stars", "type": "ordinal"},
                        {"field": "Ratings", "type": "quantitative"}, {"field": "Share", "type": "quantitative", "format": ".1%"}],
        },
    }, width="stretch")


def viewing_eras(diary):
    films = diary.dropna(subset=["Genres"]).copy()
    films["Quarter"] = films["Watched Date"].dt.to_period("Q")
    films = films.drop_duplicates(["Quarter", "Name", "Year"])
    films["Tags"] = films.Genres.str.split(", ")
    if "Keywords" in films:
        films["Tags"] = [sorted(set(genres) | {theme.capitalize() for theme in film_themes(tags)})
                         for genres, tags in zip(films.Tags, films.Keywords)]
    totals = Counter(films.Tags.explode())
    eras = []
    for period, rows in films.groupby("Quarter"):
        outside = len(films) - len(rows)
        if len(rows) < 5 or outside < 5:
            continue
        best = None
        for genre, n in Counter(rows.Tags.explode()).items():
            share = n / len(rows)
            lift = share - (totals[genre] - n) / outside
            if n >= 4 and share >= .4 and lift >= .2 and (not best or lift > best[0]):
                best = (lift, genre)
        if best:
            genre = best[1]
            if eras and eras[-1][0] == genre and eras[-1][2] + 1 == period:
                previous = eras.pop()
                rows = pd.concat([previous[3], rows])
                start = previous[1]
            else:
                start = period
            eras.append((genre, start, period, rows))
    return eras


def rewatch_changes(diary):
    rated = diary.dropna(subset=["Rating", "Watched Date"]).sort_values("Watched Date", kind="stable")
    keys = [rated.Name.map(title_key), rated.Year]
    changes = []
    for _, rows in rated.groupby(keys, dropna=False):
        if len(rows) < 2:
            continue
        first, last = rows.iloc[0], rows.iloc[-1]
        if first["Watched Date"] < last["Watched Date"] and first.Rating != last.Rating:
            changes.append((last.Rating - first.Rating, first, last))
    return sorted(changes, key=lambda item: abs(item[0]), reverse=True)


@st.cache_data(scope="session", max_entries=1, show_spinner=False)
def show_history(diary):
    eras = viewing_eras(diary)
    if eras:
        st.subheader("Your viewing eras", anchor=False)
        for genre, start, end, rows in reversed(eras[-3:]):
            matches = rows[rows.Tags.map(lambda tags, genre=genre: genre in tags)]
            st.markdown(f"**{escape(genre)} era · {start.start_time:%b %Y} – {end.end_time:%b %Y}**")
            st.caption(f"{len(matches)} of {len(rows)} films with genre credits")
            picks = diary_films(matches).sort_values("Rating", ascending=False)
            st.html(poster_grid([rated_tile(r) for r in picks.head(5).itertuples()]))
    changes = rewatch_changes(diary)
    if changes:
        st.subheader("Films you changed your mind about", anchor=False)
        for title, direction in (("Grew on you", 1), ("Didn’t hold up", -1)):
            tiles = []
            for delta, first, last in changes:
                if delta * direction <= 0:
                    continue
                name = last.Name + (f" ({last.Year})" if pd.notna(last.Year) else "")
                info = (f'<div class="poster-stats"><b>{first.Rating:g} ★ → {last.Rating:g} ★</b>'
                        f'<span>{first["Watched Date"]:%b %d, %Y} → {last["Watched Date"]:%b %d, %Y}</span></div>')
                tiles.append(poster_tile(name, last.Poster_URL if pd.notna(last.Poster_URL) else None, info, last.get("Film_URL")))
                if len(tiles) == 5:
                    break
            if tiles:
                st.markdown(f"**{title}**")
                st.html(poster_grid(tiles))


def evolution_png(rows, labels, shifts, frames, handle, palette):
    image, draw = story_canvas(palette)
    line = partial(draw_line, draw)
    line(75, 315, "My film evolution", 88, 940, "#eef3f7")
    if handle:
        line(80, 410, handle, 38, 920, palette.accent)
    for x, label, color in zip((640, 900), labels, (palette.stars, palette.accent)):
        line(x, 505, label, 38, 235, color, "mm")
    for i, (metric, before, after, _) in enumerate(rows):
        y = 590 + i * 65
        line(80, y, metric, 34, 425, "#eef3f7")
        size = 28 if metric == "Favorite genre" else 34
        line(640, y, before.replace(" ★", ""), size, 240, palette.stars, "mm")
        line(900, y, after.replace(" ★", ""), size, 240, palette.accent, "mm")
    if not shifts.empty:
        change = max(shifts.items(), key=lambda item: abs(item[1]))
        line(80, 1190, f"{change[0]}   {change[1]:+.2f} stars", 44, 910, palette.accent)
    for i, (frame, label) in enumerate(zip(frames, labels)):
        x = 80 + 480 * i
        line(x, 1300, label, 35, 430, "#eef3f7")
        for j, film in enumerate(top_films(frame).head(2).itertuples()):
            left = x + 220 * j
            art = poster(film.Poster_URL) if pd.notna(film.Poster_URL) else None
            if art:
                image.paste(art.resize((202, 303)), (left, 1345))
            line(left + 101, 1690 if art else 1490, film.Name, 26, 204, "#eef3f7", "mm")
    return png_bytes(image)


@st.dialog("Share your evolution")
def share_evolution(rows, labels, shifts, frames, username):
    require_current_profile()
    handle = optional_handle(username, f"evolution_username_{username}")
    png = evolution_png(rows, labels, shifts, frames, handle, selected_palette())
    st.image(png, width=340)
    st.download_button("Download PNG", png, file_name="evolution.png", mime="image/png", on_click="ignore")


def custom_periods(diary):
    dates = diary["Watched Date"].dt.date
    low, high = pd.Timestamp(dates.min()).date(), pd.Timestamp(dates.max()).date()
    middle = low + (high - low) // 2
    defaults = [(low, middle), (middle + timedelta(days=1), high)]
    ranges = [column.date_input(label, default, min_value=low, max_value=high, format="YYYY-MM-DD")
              for column, label, default in zip(st.columns(2), ("First period", "Second period"), defaults)]
    if any(len(span) != 2 for span in ranges):
        st.info("Select both dates for each period.")
        return
    if ranges[0] == ranges[1]:
        st.info("Choose two different periods to compare them.")
        return
    frames = [diary[dates.between(a, b)] for a, b in ranges]
    if any(frame.empty for frame in frames):
        st.info("Choose dates with at least one viewing in each period.")
        return
    labels = [f"{a:%d %b %Y} – {b:%d %b %Y}" if a != b else f"{a:%d %b %Y}" for a, b in ranges]
    return labels, frames


def consistent_genres(diary):
    ratings = films_by_genre(diary).Rating
    stats = ratings.agg(["size", "median"])
    stats["close"] = ratings.apply(lambda scores: (scores - scores.median()).abs().le(.5).mean())
    return stats[stats["size"] >= 5].sort_values(["close", "size"], ascending=False)


@st.cache_data(scope="session", max_entries=2, show_spinner=False)
def rating_consistency(diary):
    if diary.Rating.count() < 5:
        return
    stats = consistent_genres(diary)
    if stats.empty:
        return
    st.subheader("Rating consistency", anchor=False,
                 help="Share of films within half a star of your median for each genre. Requires five distinct rated films.")
    rows = list(stats.head(1).iterrows())
    if len(stats) > 1 and stats.iloc[0].close != stats.iloc[-1].close:
        rows.extend(stats.tail(1).iterrows())
    cards = []
    for label, (genre, row) in zip(["Most consistent", "Most varied"], rows):
        cards.append(f'<section><strong>{label} · {escape(genre)}</strong><b>{row.close:.0%}</b>'
                     f'<div>Within ½ star of {row["median"]:g} ★ · {int(row["size"])} films</div></section>')
    st.html(summary_cards(cards, "pref-highlights"))


cached_comparison = st.cache_resource(scope="session", max_entries=4, show_spinner=False)(comparison)


@st.cache_data(scope="session", max_entries=2, show_spinner=False)
def period_stats(activity):
    return {name: taste_periods(activity, freq) for name, freq in PERIODS.items()}


@st.fragment
def render_evolution(entries, username):
    require_current_profile()
    diary = entries.dropna(subset=["Watched Date"])
    ratings = diary[["Name", "Year", "Rating", "Genres", "Watched Date"]]
    activity = diary[["Watched Date", "Rating"]]
    periods = period_stats(activity)
    options = [name for name, stats in periods.items() if len(stats) >= 2]
    if diary["Watched Date"].dt.date.nunique() < 2:
        st.info("Log films on two different days to compare your viewing history.")
        rating_consistency(ratings)
        show_history(diary)
        return
    options = options or ["Month"]
    default = next((name for name in reversed(options) if periods[name].Rated.ge(3).sum() >= 2), options[-1])
    if len(options) > 1:
        if st.session_state.get("taste_period") not in options:
            st.session_state["taste_period"] = default
        default = st.segmented_control("Group by", options, required=True, key="taste_period", label_visibility="collapsed")
    frequency = PERIODS[default]
    stats = periods[default]
    groups = diary.groupby(diary["Watched Date"].dt.to_period(frequency))
    available = stats.index.map(period_label).tolist()
    eligible = stats.index[stats.Rated.ge(3)].map(period_label).tolist()
    st.subheader("Then vs. now", anchor=False, help="A lower rating spread means your ratings were closer together.")
    palette = selected_palette()
    selection = None
    if len(available) < 2 or st.toggle("Custom dates"):
        selection = custom_periods(diary)
    else:
        start, end = (eligible if len(eligible) >= 2 else available)[-2:]
        if len(available) > 2:
            start, end = st.select_slider("Compare the two endpoints", available, value=(start, end),
                                          key=f"evolution_range_{frequency}")
        if start == end:
            st.info("Choose two different periods to compare them.")
        else:
            selection = [start, end], [groups.get_group(stats.index[available.index(label)]) for label in (start, end)]
    if selection:
        labels, frames = selection
        (before, old, first), (after, new, second) = map(cached_comparison, frames)
        rows = comparison_rows(before, after)
        table = pd.DataFrame(rows, columns=["", *labels, "Change"]).to_html(index=False, border=0, classes="film-table")
        st.html(f'<div class="evolution-table">{table}</div>')
        shifts = (new - old).dropna().sort_values(ascending=False)
        shifts = shifts[shifts.abs() >= .25]
    if len(available) >= 2:
        show_timeline(stats, groups, frequency, palette)
    if selection:
        if not shifts.empty:
            st.subheader("Changing genre preferences", anchor=False,
                         help="At least three rated films in each period and a change of at least a quarter star.")
            for title, changes in (("Growing on you", shifts[shifts > 0].head(3)),
                                   ("Losing interest", shifts[shifts < 0].nsmallest(3))):
                if not changes.empty:
                    st.markdown(f"**{title}**")
                    st.html(shifts_html(changes, (first, second), labels))
        distribution(frames, labels, palette)
    rating_consistency(ratings)
    show_history(diary)
    if selection and len(rows) >= 3 and st.button("Share your evolution", width="stretch"):
        share_evolution(rows, labels, shifts, frames, username)
