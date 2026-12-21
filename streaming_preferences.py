import streamlit as st


storage = st.components.v2.component(
    "streaming_preferences",
    js="""
    export default function ({data, setStateValue}) {
        const key = "letterboxd-analytics:streaming";
        let preferences = null;
        let saved = false;
        try {
            if (data.pending !== null) {
                localStorage.setItem(key, JSON.stringify(data.pending));
                saved = true;
            }
            preferences = JSON.parse(localStorage.getItem(key) || "null");
        } catch {}
        setStateValue("preferences", {preferences, saved});
    }
    """,
)


def sync_streaming_preferences():
    pending = st.session_state.get("pending_streaming")
    result = storage(
        key="streaming_preferences_storage",
        data={"pending": pending},
        on_preferences_change=lambda: None,
    )
    response = result.get("preferences") or {}
    preferences = response.get("preferences")
    if pending is None and isinstance(preferences, dict):
        st.session_state.setdefault("preferred_streaming", preferences)
    elif pending is not None and response.get("saved") and preferences == pending:
        st.session_state.pop("pending_streaming", None)


def remember_streaming(key, default):
    region = st.session_state.get(key)
    services = st.session_state.get(f"{key}_services", [])
    preferences = {"region": region, "services": services}
    if preferences != default:
        st.session_state["preferred_streaming"] = preferences
        st.session_state["pending_streaming"] = preferences
