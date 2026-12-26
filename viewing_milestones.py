from bisect import bisect_right
from html import escape

import streamlit as st

from movie_metadata import title_key


CHECKPOINTS = (50, 100, 500, 1000, 5000, 10000)


def viewing_milestones(diary, checkpoints=CHECKPOINTS):
    entries = diary.dropna(subset=["Watched Date"]).sort_values("Watched Date", kind="stable")
    distinct = entries.assign(_title=entries["Name"].map(title_key)).drop_duplicates(["_title", "Year"])
    minutes = entries["Runtime"].fillna(0).cumsum()
    hours = minutes.iloc[-1] / 60 if not entries.empty else 0
    results = []
    for label, rows, amount in [
        ("Distinct films", distinct, len(distinct)),
        ("Total viewings", entries, len(entries)),
        ("Hours watched", entries, hours),
    ]:
        index = bisect_right(checkpoints, amount)
        target = checkpoints[index] if index < len(checkpoints) else None
        previous = checkpoints[index - 1] if index else None
        entry = None
        if previous:
            position = minutes.searchsorted(previous * 60) if label == "Hours watched" else previous - 1
            entry = rows.iloc[position]
        results.append((label, amount, target, previous, entry))
    return results


def render_viewing_milestones(diary):
    if diary["Watched Date"].isna().all():
        return
    st.subheader("Viewing milestones", anchor=False)
    cards = []
    for label, amount, target, previous, entry in viewing_milestones(diary):
        goal = target or previous
        current = f"{int(amount):,}"
        status = f"{current} of {goal:,}" if target else f"{current} · All milestones reached"
        detail = ""
        if entry is not None:
            detail = (f"<small>{previous:,} reached with {escape(entry['Name'])} "
                      f"· {entry['Watched Date']:%b %d, %Y}</small>")
        cards.append(f'<section><strong>{label}</strong><b>{status}</b>'
                     f'<progress aria-label="{label}" value="{min(amount, goal)}" max="{goal}"></progress>'
                     f'{detail}</section>')
    st.html('<div class="taste-summary milestones">' + "".join(cards) + '</div>')
    st.caption("All dated diary entries count. Hours include rewatches with known runtimes and show whole hours completed.")
