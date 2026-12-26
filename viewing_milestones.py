from bisect import bisect_right
from html import escape

import pandas as pd
import streamlit as st

from movie_metadata import title_key


CHECKPOINTS = (50, 100, 500, 1000, 5000, 10000)


def viewing_milestones(diary, films, total_minutes, checkpoints=CHECKPOINTS):
    entries = diary.dropna(subset=["Watched Date"]).sort_values("Watched Date", kind="stable")
    distinct = entries.assign(_title=entries["Name"].map(title_key)).drop_duplicates(["_title", "Year"])
    minutes = entries["Runtime"].fillna(0).cumsum()
    views = int(films["Views"].sum())
    hours = total_minutes / 60 if pd.notna(total_minutes) else None
    results = []
    for label, rows, amount in [
        ("Distinct films", distinct, len(films)),
        ("Total viewings", entries, views),
        ("Hours watched", entries, hours),
    ]:
        index = bisect_right(checkpoints, amount or 0)
        target = checkpoints[index] if index < len(checkpoints) else None
        previous = checkpoints[index - 1] if index else None
        entry = None
        dated = len(distinct) == len(films) if label == "Distinct films" else len(entries) == views
        if label == "Hours watched":
            dated = dated and entries["Runtime"].notna().all() and entries["Runtime"].sum() == total_minutes
        if previous and dated:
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
    st.html('<div class="taste-summary milestones">' + "".join(cards) + '</div>')
    st.caption("Milestones use the Overview totals. Dates appear when the viewing history is complete.")
