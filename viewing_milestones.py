from html import escape

import pandas as pd
import streamlit as st

from movie_metadata import title_key


def viewing_milestones(diary, film_targets=(100, 500), hour_targets=(1000,)):
    entries = diary.dropna(subset=["Watched Date"]).sort_values("Watched Date", kind="stable")
    distinct = entries.assign(_title=entries["Name"].map(title_key)).drop_duplicates(["_title", "Year"])
    minutes = entries["Runtime"].fillna(0).cumsum()
    results = []
    for target in film_targets:
        entry = distinct.iloc[target - 1] if len(distinct) >= target else None
        results.append((f"{target:,} distinct films", len(distinct), target, entry))
    for target in hour_targets:
        crossing = entries.loc[minutes.ge(target * 60)]
        entry = crossing.iloc[0] if not crossing.empty else None
        hours = minutes.iloc[-1] / 60 if not entries.empty else 0
        results.append((f"{target:,} hours watched", hours, target, entry))
    return results


def render_viewing_milestones(diary):
    if not diary["Watched Date"].notna().any():
        return
    st.subheader("Viewing milestones", anchor=False)
    cards = []
    for label, progress, target, entry in viewing_milestones(diary):
        if entry is None:
            amount = f"{progress:,.1f}".removesuffix(".0")
            detail = f"{amount} of {target:,}"
        else:
            detail = f"{escape(entry['Name'])} · {entry['Watched Date']:%b %d, %Y}"
        cards.append(f'<section><strong>{label}</strong><progress aria-label="{label}" '
                     f'value="{min(progress, target)}" max="{target}"></progress><div>{detail}</div></section>')
    st.html('<div class="taste-summary milestones">' + "".join(cards) + '</div>')
    st.caption("All dated diary entries count, in diary order for same-day films. Hours include rewatches with known runtimes.")
