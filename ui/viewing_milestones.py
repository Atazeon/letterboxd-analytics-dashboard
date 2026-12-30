import json
from bisect import bisect_right
from html import escape

import pandas as pd
import streamlit as st

from ui.presentation import share_highlights, summary_cards
from core.movie_metadata import title_key


CHECKPOINTS = (50, 100, 500, 1000, 5000, 10000)


def viewing_milestones(diary, films, total_minutes, checkpoints=CHECKPOINTS):
    entries = diary.dropna(subset=["Watched Date"]).sort_values("Watched Date", kind="stable")
    distinct = entries.assign(_title=entries["Name"].map(title_key)).drop_duplicates(["_title", "Year"])
    minutes = entries["Runtime"].fillna(0).cumsum()
    views = int(films["Views"].sum())
    hours = total_minutes / 60 if pd.notna(total_minutes) else None
    credits = films.get("Directors", pd.Series(dtype="string")).dropna().map(json.loads)
    directors = {person for row in credits for person in row}
    results = []
    for label, rows, amount in [
        ("Distinct films", distinct, len(films)),
        ("Directors discovered", None, len(directors) or None),
        ("Hours watched", entries, hours),
    ]:
        goals = (25, 50, 100, 250, 500, 1000, 5000, 10000) if rows is None else checkpoints
        index = bisect_right(goals, amount or 0)
        target = goals[index] if index < len(goals) else None
        previous = goals[index - 1] if index else None
        entry = None
        dated = len(distinct) == len(films) if label == "Distinct films" else len(entries) == views
        if label == "Hours watched":
            dated = dated and entries["Runtime"].notna().all() and entries["Runtime"].sum() == total_minutes
        if rows is None:
            if previous and len(entries) == views and len(credits) == len(films) and all(credits):
                discoveries = entries.assign(director=entries["Directors"].map(lambda value: list(json.loads(value)) if pd.notna(value) else [])).explode("director")
                discoveries = discoveries.dropna(subset=["director"]).drop_duplicates("director")
                if len(discoveries) >= previous:
                    entry = discoveries.iloc[previous - 1]
        elif previous and dated:
            position = minutes.searchsorted(previous * 60) if label == "Hours watched" else previous - 1
            entry = rows.iloc[position]
        results.append((label, amount, target, previous, entry))
    return results


def render_viewing_milestones(diary, films, total_minutes, period="All time"):
    highlights = []
    cards = []
    for label, amount, target, previous, entry in viewing_milestones(diary, films, total_minutes):
        goal = target or previous
        if amount is None:
            cards.append(f"<section><strong>{label}</strong>Unavailable</section>")
            continue
        current = f"{amount:,.1f}" if label == "Hours watched" else f"{amount:,}"
        percent = min(99.9, int(amount * 1000 / goal + 0.5) / 10) if target else 100
        status = f"{current} of {goal:,}" if target else f"{current} · All milestones reached"
        status = f"{percent:g}% · {status}"
        highlights.append((label, status))
        detail = ""
        if entry is not None:
            detail = (f"<small>{previous:,} reached with {escape(entry['Name'])} "
                      f"· {entry['Watched Date']:%b %d, %Y}</small>")
        cards.append(f'<section><strong>{label}</strong><b>{status}</b>'
                     f'<progress aria-label="{label}" value="{min(amount, goal)}" max="{goal}"></progress>'
                     f'{detail}</section>')
    st.html(summary_cards(cards, "milestones"))
    if highlights and st.button("Share milestones"):
        share_highlights(f"Milestones · {period}", highlights, "milestones.png")


def challenges(diary, year):
    dated = diary.dropna(subset=["Watched Date"]).drop_duplicates(["Name", "Year", "Watched Date"])
    prior = dated[dated["Watched Date"].dt.year < year]
    current = dated[dated["Watched Date"].dt.year == year].drop_duplicates(["Name", "Year"])

    def values(frame, column):
        return set(frame[column].dropna().str.split(",").explode().str.strip()) - {""}

    goals = []
    if dated["Countries"].notna().any():
        new = values(current, "Countries") - values(prior, "Countries")
        goals.append(("Explore new countries", len(new), 5))
    if dated["Genres"].notna().any():
        favorites = prior["Genres"].dropna().str.split(", ").explode().value_counts()
        if not favorites.empty:
            genre = favorites.index[0]
            count = current["Genres"].dropna().str.split(", ").map(lambda genres: genre not in genres).sum()
            goals.append((f"Watch outside {genre}", int(count), 10))
        else:
            goals.append(("Explore genres", len(values(current, "Genres")), 10))
    goals.append(("Watch across decades", (current["Year"].dropna() // 10).nunique(), 5))
    return goals


def render_challenges(diary, period):
    dates = diary["Watched Date"].dropna()
    if dates.empty:
        return
    year = dates.dt.year.max() if period == "All time" else int(period)
    st.subheader(f"{year} film challenges", anchor=False)
    cards = []
    for title, count, target in challenges(diary, year):
        status = f"{count} · Goal of {target} reached" if count >= target else f"{count} of {target}"
        cards.append(f'<section><strong>{escape(title)}</strong><b>{status}</b>'
                     f'<progress aria-label="{escape(title)}" value="{min(count, target)}" max="{target}"></progress></section>')
    st.html(summary_cards(cards, "milestones"))
