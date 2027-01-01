from datetime import date, timedelta
from math import ceil

import streamlit as st

from core.movie_metadata import title_key
from ui.recommendation_feedback import browser_items, save_item


def forecast(diary, count, today):
    if diary is None or diary.empty or not count:
        return None
    first = diary.groupby(["Name", "Year"])["Watched Date"].min().dropna().dt.date
    if first.empty:
        return None
    recent = first[(first <= today) & (first > today - timedelta(days=365))]
    if len(recent) < 3:
        return None
    days = min(365, max(30, (today - first.min()).days + 1))
    left = (date(today.year, 12, 31) - today).days
    return today + timedelta(days=ceil(count * days / len(recent))), min(count, left * len(recent) // days)


def watchlist_tools(rows, profile, diary, owner):
    seen = profile.get("watched", []) + profile.get("rated", [])
    watched = {(title_key(f["title"]), f["year"]) for f in seen}
    ids = {f["tmdb_id"] for f in seen if f.get("tmdb_id")}
    unseen = [r for r in rows if r.get("key") not in watched and r.get("id") not in ids]
    today = date.today()
    runtimes = [r["runtime"] for r in unseen if r.get("runtime")]
    estimate = forecast(diary, len(unseen), today)
    if unseen:
        st.subheader(f"Unwatched watchlist · {len(unseen):,}", anchor=False)
        hours, finish, capacity = st.columns(3)
        hours.metric("Hours left" if len(runtimes) == len(unseen) else "Known hours",
                     f"{sum(runtimes) / 60:,.1f}" if runtimes else "—", border=True)
        hint = "Assumes you spend your recent first-watch pace on this watchlist. Needs three dated films in the past year."
        finish.metric("Estimated finish", estimate[0].strftime("%b %Y") if estimate else "—", help=hint, border=True)
        capacity.metric("By year end", f"{estimate[1]} of {len(unseen)}" if estimate else "—", help=hint, border=True)

    dates = {(title_key(f["title"]), f["year"]): f.get("date") for f in profile["watchlist"]}
    ages = {}
    for row in unseen:
        try:
            added = date.fromisoformat(dates.get(row.get("key")))
        except (ValueError, TypeError):
            continue
        if added <= today:
            ages[row["Film"]] = (today - added).days
    forgotten = next((r for r in unseen if ages.get(r["Film"], 0) >= 180 and (r["Predicted rating"] or 0) >= 4), None)
    if forgotten:
        st.text(f"Worth revisiting · {forgotten['Film']} · {ages[forgotten['Film']]:,} days on your list")
    elif unseen and not ages:
        st.caption("Upload a fresh export with watchlist dates to see how long films have been waiting.")
    if not rows:
        return ages, {row["Film"] for row in unseen}
    scope = "notes-" + owner
    notes = browser_items(scope)
    with st.popover("Watchlist notes"):
        st.caption("Saved in this browser only. Anyone using this browser can read them.")
        labels = sorted((r["Film"] for r in rows), key=lambda f: (f not in notes, f.casefold()))
        film = st.selectbox("Film", labels, format_func=lambda f: f + (" · note" if f in notes else ""))
        note = notes.get(film, "")
        key = f"note_{scope}_{film}_{hash(note)}"
        value = st.text_area("Why watch it, who recommended it, or who to watch with", value=note, key=key, max_chars=500)
        st.button("Save note", disabled=not value.strip(), on_click=save_item, args=(scope, film, value.strip()))
        if note:
            st.button("Delete note", on_click=save_item, args=(scope, film, None))
    return ages, {row["Film"] for row in unseen}
