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
    with st.expander("Viewing milestones"):
        st.caption("Based on dated diary entries. Hours use known runtimes. Entries on the same day follow diary order.")
        for label, progress, target, entry in viewing_milestones(diary):
            st.markdown(f"**{label}**")
            if entry is not None:
                st.text(f"{entry['Name']} · {entry['Watched Date']:%b %d, %Y}")
            else:
                st.progress(min(progress / target, 1.0), text=f"{progress:,.1f}".removesuffix(".0") + f" of {target:,}")
