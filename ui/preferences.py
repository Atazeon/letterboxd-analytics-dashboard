from html import escape

import pandas as pd
import pycountry
import streamlit as st

from core.diary_data import rating_minimum
from ui.presentation import poster_grid, summary_cards
from ui.saved_profile_ui import require_current_profile
from ui.world_cinema import rated_tile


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
        stats = stats[stats.Rated >= rating_minimum(stats)]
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
    columns = ["Name", "Rating", "Year", "Poster_URL", "Film_URL", "Genres", "Runtime", "Language"]
    render_preferences(films.reindex(columns=columns), groups)


@st.cache_data(scope="session", max_entries=2, show_spinner=False)
def render_preferences(films, _groups):
    cards, panels = [], []
    for kind, labels, counts in _groups:
        if counts.empty:
            continue
        ranked = preference_stats(counts, "Average")
        best = None
        if not ranked.empty:
            best = ranked.index[0]
            row = ranked.iloc[0]
            label = "Ideal runtime" if kind == "Runtime" else f"Favorite {kind.lower()}"
            cards.append(f'<section><span>{label}</span><b>{escape(str(best))}</b>'
                         f'<progress aria-label="{label} average rating" value="{row.Average:.2f}" max="5"></progress>'
                         f'<div><strong>{row.Average:.2f} ★</strong><span>{int(row.Rated):,} rated</span></div></section>')
        panels.append(preference_panel(films, kind, labels, counts, best))
    if cards:
        st.html(summary_cards(cards, "pref-highlights"))
    if panels:
        st.html('<div class="preferences">' + "".join(panels) + '</div>')
    else:
        st.info("No film details available yet.")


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
        stats = preference_stats(counts, "Average")
        if stats.empty:
            continue
        best = stats.iloc[0]
        preferences[kind] = (str(best.name), best.Average, int(best.Rated))
    return preferences


cache_analysis = st.cache_data(scope="session", max_entries=3, show_spinner=False)
cached_breakdown = cache_analysis(breakdown)
