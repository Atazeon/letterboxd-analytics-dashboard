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
    results = viewing_milestones(diary, films, total_minutes)
    results.sort(key=lambda item: item[1] / item[2] if item[1] is not None and item[2] else -1, reverse=True)
    for label, amount, target, previous, entry in results:
        if amount is None:
            continue
        goal = target or previous
        hours = label == "Hours watched"
        current = f"{amount:,.1f}" if hours else f"{amount:,}"
        percent = min(99.9, int(amount * 1000 / goal + 0.5) / 10) if target else 100
        status = f"{current} of {goal:,}" if target else f"{current} · All milestones reached"
        highlights.append((label, f"{percent:g}% · {status}"))
        detail = ""
        if previous:
            detail = f"{previous:,} reached"
            if entry is not None:
                detail += f" with {escape(entry['Name'])} · {entry['Watched Date']:%b %d, %Y}"
        if target:
            remaining = goal - amount
            unit = {"Hours watched": "hour", "Distinct films": "film", "Directors discovered": "director"}[label]
            if hours:
                if remaining < 1:
                    remaining, unit = round(remaining * 60), "minute"
                else:
                    remaining = round(remaining, 1)
            headline = f"{remaining:,} {unit}{'' if remaining == 1 else 's'} to go"
        else:
            headline = "Complete"
        cards.append(f'<section><strong>{label}</strong><b>{headline}</b>'
                     f'<div>{status}<span>{percent:g}%</span></div>'
                     f'<progress aria-label="{label}" value="{min(amount, goal)}" max="{goal}"></progress>'
                     f'<small>{detail}</small></section>')
    with st.container(horizontal=True, vertical_alignment="center"):
        st.subheader("Milestones", anchor=False, width="stretch")
        if highlights and st.button("Share milestones"):
            share_highlights(f"Milestones · {period}", highlights, "milestones.png")
    st.html(summary_cards(cards, "milestones"))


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


def render_challenges(diary, period, years):
    with st.container(horizontal=True, vertical_alignment="center"):
        st.subheader("Annual challenges", anchor=False, width="stretch")
        if period == "All time" and len(years) > 1:
            year = st.selectbox("Challenge year", years, width=120, label_visibility="collapsed")
        else:
            year = years[0] if period == "All time" else int(period)
            st.markdown(f"**{year}**", width="content")
    goals = challenges(diary, year)
    completed = sum(count >= target for _, count, target in goals)
    rows = []
    for title, count, target in goals:
        if title.startswith("Watch outside "):
            title = f"Films outside your previous top genre ({title.removeprefix('Watch outside ')})"
        title = {"Explore new countries": "New production countries", "Explore genres": "Genres watched",
                 "Watch across decades": "Release decades watched"}.get(title, title)
        status = "Complete" if count >= target else f"{target - count} to go"
        rows.append(f'<li><span>{escape(title)}</span><strong>{count} · Goal {target}</strong><b>{status}</b></li>')
    st.html(f'<div class="annual-goals"><strong>{completed} of {len(goals)} completed in {year}</strong>'
            f'<ul>{"".join(rows)}</ul></div>')
