import json
from bisect import bisect_right
from html import escape

import pandas as pd
import streamlit as st

from ui.presentation import poster_html, share_highlights, summary_cards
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


ICONS = {
    "World explorer": "M2 12h20M12 2a10 10 0 1 0 .01 0M12 2q-9 10 0 20q9-10 0-20",
    "Genre sampler": "M12 2l10 6-10 6L2 8zM2 13l10 6 10-6",
    "Beyond the usual": "M4 20L10 5l11-2-2 11zM4 20l10-10",
    "Across the decades": "M12 2a10 10 0 1 0 .01 0M12 6v6l5 3",
    "Director discovery": "M3 6h12v12H3zM15 10l6-4v12l-6-4",
    "Around the world": "M3 4h18v13H9l-6 4zM7 9h10M7 13h6",
    "Film marathon": "M2 5h20v14H2zM6 5v14M18 5v14M2 10h4m12 0h4M2 14h4m12 0h4",
}
MEDALS = ("Bronze", "Silver", "Gold", "Platinum")


def challenges(diary, year):
    dated = diary.dropna(subset=["Watched Date"]).sort_values("Watched Date", kind="stable")
    prior = dated[dated["Watched Date"].dt.year < year]
    current = dated[dated["Watched Date"].dt.year == year].drop_duplicates(["Name", "Year"]).reset_index(drop=True)

    def labels(frame, column):
        values = frame.get(column, pd.Series(dtype="string")).dropna()
        if column == "Directors":
            return values.map(json.loads).explode().dropna()
        return values.astype(str).str.split(",").explode().str.strip().replace("", pd.NA).dropna()

    def discoveries(column):
        items = labels(current, column).drop_duplicates()
        return items[~items.isin(labels(prior, column))].index

    genres = labels(current, "Genres")
    previous = labels(prior, "Genres").value_counts()
    if previous.empty:
        genre_goal = ("Genre sampler", "Different genres", (3, 5, 10, 15), genres.drop_duplicates().index)
    else:
        top = previous.index[0]
        outside = genres.index.unique().difference(genres[genres == top].index, sort=False)
        genre_goal = ("Beyond the usual", f"Films outside {top}", (10, 25, 50, 100), outside)
    decades = (current["Year"].dropna() // 10).drop_duplicates()
    languages = labels(current, "Language").replace(["xx", "und"], pd.NA).dropna().drop_duplicates()
    goals = [
        ("World explorer", "New production countries", (3, 5, 10, 20), discoveries("Countries")),
        genre_goal,
        ("Across the decades", "Release decades", (3, 5, 8, 12), decades.index),
        ("Director discovery", "New directors", (5, 15, 30, 60), discoveries("Directors")),
        ("Around the world", "Original languages", (3, 5, 10, 15), languages.index),
        ("Film marathon", "Distinct films", (25, 50, 100, 200), current.index),
    ]
    results = []
    for title, label, targets, hits in goals:
        level = bisect_right(targets, len(hits))
        unlock = current.iloc[hits[targets[level - 1] - 1]] if level else None
        results.append((title, label, len(hits), targets, level, unlock))
    return results


def render_challenges(diary, period, years):
    with st.container(horizontal=True, vertical_alignment="center"):
        st.subheader("Annual challenges", anchor=False, width="stretch")
        if period == "All time" and len(years) > 1:
            year = st.selectbox("Challenge year", years, width=120, label_visibility="collapsed")
        else:
            year = years[0] if period == "All time" else int(period)
            st.markdown(f"**{year}**", width="content")
    goals = challenges(diary, year)
    earned = sum(goal[4] for goal in goals)
    latest = max((row["Watched Date"] for *_, row in goals if row is not None), default=None)
    cards, highlights, upcoming = [], [], []
    for title, label, count, targets, level, row in goals:
        medal = MEDALS[level - 1] if level else "Unranked"
        target = targets[min(level, len(targets) - 1)]
        status = "All medals earned"
        if level < len(targets):
            status = f"{target - count} more for {MEDALS[level]}"
            upcoming.append((count / target, title, status))
        detail = ""
        if row is not None:
            day = row["Watched Date"]
            tag = "Latest unlock" if day == latest else "Unlocked"
            poster = poster_html(row.Poster_URL, row.Name, row.get("Film_URL")) if pd.notna(row.get("Poster_URL")) else ""
            detail = (f'<aside class="{"latest" if day == latest else ""}">{poster}<span><small>{tag} · {day:%b %d}</small>'
                      f'{escape(row.Name)}</span></aside>')
        progress = f"{count} / {target}" if level < len(targets) else str(count)
        icon = (f'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" '
                f'aria-hidden="true"><path d="{ICONS[title]}"/></svg>')
        cards.append(f'<section><header>{icon}<strong>{title}</strong><span class="tier-{level}">{medal}</span></header>'
                     f'<div>{escape(label)}<b>{progress}</b></div>'
                     f'<progress aria-label="{title}" value="{min(count, target)}" max="{target}"></progress>'
                     f'<small>{status}</small>{detail}</section>')
        highlights.append((f"{title} · {medal}", f"{label} · {progress}"))
    summary = f"{earned} of {len(goals) * len(MEDALS)} medals"
    with st.container(horizontal=True, vertical_alignment="center"):
        st.markdown(f"**{summary} earned**", width="stretch")
        if st.button("Share challenges"):
            share_highlights(f"{year} · {summary}", highlights, f"challenges-{year}.png")
    st.progress(earned / (len(goals) * len(MEDALS)))
    if upcoming:
        _, title, status = max(upcoming, key=lambda item: item[0])
        st.markdown(f"**Up next** · {title} · {status}")
    st.html(summary_cards(cards, "annual-goals"))
