import json
from bisect import bisect_right
from html import escape

import pandas as pd
import streamlit as st

from presentation import summary_cards
from movie_metadata import title_key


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


def render_viewing_milestones(diary, films, total_minutes):
    if films.empty:
        return
    st.subheader("Viewing milestones", anchor=False)
    cards = []
    for label, amount, target, previous, entry in viewing_milestones(diary, films, total_minutes):
        goal = target or previous
        if amount is None:
            cards.append(f"<section><strong>{label}</strong>Unavailable</section>")
            continue
        current = f"{amount:,.1f}" if label == "Hours watched" else f"{amount:,}"
        status = f"{current} of {goal:,}" if target else f"{current} · All milestones reached"
        detail = ""
        if entry is not None:
            detail = (f"<small>{previous:,} reached with {escape(entry['Name'])} "
                      f"· {entry['Watched Date']:%b %d, %Y}</small>")
        cards.append(f'<section><strong>{label}</strong><b>{status}</b>'
                     f'<progress aria-label="{label}" value="{min(amount, goal)}" max="{goal}"></progress>'
                     f'{detail}</section>')
    st.html(summary_cards(cards, "milestones"))
    st.caption("Each director counts once, including co-directors. All time includes watched films without diary entries. Dates require a complete viewing history.")
