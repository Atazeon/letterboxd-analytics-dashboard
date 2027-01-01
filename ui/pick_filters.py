import streamlit as st

from core.recommendations import AGE_RATINGS, EXCLUSIONS, MOODS
from ui.recommendation_feedback import browser_items, save_item

WATCHLIST = ["Include watchlist films", "Watchlist only", "Exclude watchlist films"]
VARIETY = ["Balanced", "Familiar", "Adventurous"]
DISPLAY = ["Show ratings", "Hide ratings", "Hide ratings and synopsis"]


def apply_preset(values, keys):
    for field, (key, options) in keys.items():
        if field in values and values[field] in options:
            st.session_state[key] = values[field]
    st.session_state[keys["exclude"][0]] = [v for v in EXCLUSIONS if v in values.get("exclude", [])]
    streaming = values.get("streaming", {})
    if isinstance(streaming, dict):
        st.session_state["preferred_streaming"] = streaming
        st.session_state["streaming_revision"] = st.session_state.get("streaming_revision", 0) + 1


def pick_filters(context, group=False, similar=False, has_watchlist=False):
    scope = "pair" if group else "recommendation"
    prefix = "filter_pair_" if group else "filter_"
    keys = {
        "age": (f"{prefix}age_{context}", ["Any rating", *AGE_RATINGS]),
        "mood": (f"{scope}_mood_{context}", ["Any mood", *MOODS]),
        "exclude": (f"{prefix}exclude_{context}", ()),
        "display": (f"{prefix}display_{context}", DISPLAY),
    }
    if not similar:
        keys["variety"] = (f"{prefix}variety_{context}", VARIETY)
        keys["rewatch"] = (f"{prefix}rewatch_{context}", [False, True])
    if not group:
        keys["watchlist"] = (f"watchlist_filter_{context}", WATCHLIST)
    store = "presets-" + scope
    with st.popover("More filters", icon=":material/tune:", width="stretch"):
        variety = VARIETY[0] if similar else st.selectbox(
            "Variety", VARIETY, key=keys["variety"][0],
            help="Familiar favors the strongest matches. Adventurous spreads picks across genres and filmmakers.",
        )
        watchlist = WATCHLIST[0]
        if not group and has_watchlist:
            watchlist = st.selectbox("Watchlist", WATCHLIST, key=keys["watchlist"][0])
        rewatch = not similar and st.checkbox(
            "Allow a rewatch for one person" if group else "Allow rewatches", key=keys["rewatch"][0],
        )
        excluded = st.multiselect("Exclude", EXCLUSIONS, key=keys["exclude"][0],
                                  help="Uses TMDB tags and genres. Shorts include films under 40 minutes.")
        display = st.selectbox("Blind recommendations", DISPLAY, key=keys["display"][0])
        defaults = {field: options[0] for field, (_, options) in keys.items() if options}
        st.button("Reset filters", on_click=apply_preset,
                  args=({**defaults, "streaming": None}, keys), help="Keep your country and streaming services.")
        presets = browser_items(store)
        st.markdown("**Presets in this browser**")
        if presets:
            selected = st.selectbox("Saved filters", sorted(presets))
            apply, delete = st.columns(2)
            apply.button("Apply", on_click=apply_preset, args=(presets[selected], keys))
            delete.button("Delete", on_click=save_item, args=(store, selected, None))
        name = st.text_input("Preset name", max_chars=40).strip()

        def save():
            values = {field: st.session_state.get(key) for field, (key, _) in keys.items()}
            region = f"{scope}_watch_region"
            values["streaming"] = {
                "region": st.session_state.get(region),
                "services": st.session_state.get(region + "_services", []) + st.session_state.get(region + "_channels", []),
                "include_free": st.session_state.get(region + "_free", False),
            }
            save_item(store, name, values)

        st.button("Update preset" if name in presets else "Save preset", disabled=not name, on_click=save)
    return watchlist, rewatch, tuple(excluded), display, variety
