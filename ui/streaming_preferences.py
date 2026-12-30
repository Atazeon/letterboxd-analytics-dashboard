import streamlit as st


storage = st.components.v2.component(
    "streaming_preferences",
    js="""
    let lastWrite;
    export default function ({data, setStateValue}) {
        const key = "letterboxd-analytics:streaming";
        try {
            if (data.revision) {
                if (data.revision !== lastWrite) {
                    localStorage.setItem(key, JSON.stringify(data.current));
                    lastWrite = data.revision;
                }
            } else if (data.current === null) {
                const preferences = JSON.parse(localStorage.getItem(key) || "null");
                if (preferences && typeof preferences === "object") {
                    setStateValue("preferences", preferences);
                }
            }
        } catch {}
    }
    """,
)


def sync_streaming_preferences():
    result = storage(
        key="streaming_preferences_storage",
        data={
            "current": st.session_state.get("preferred_streaming"),
            "revision": st.session_state.get("streaming_revision", 0),
        },
        on_preferences_change=lambda: None,
    )
    preferences = result.get("preferences")
    if isinstance(preferences, dict):
        st.session_state.setdefault("preferred_streaming", preferences)


def remember_streaming(key):
    region = st.session_state.get(key)
    services = st.session_state.get(f"{key}_services", []) + st.session_state.get(f"{key}_channels", [])
    preferences = {
        "region": region,
        "services": services,
        "include_free": st.session_state.get(f"{key}_free", False),
    }
    if preferences != st.session_state.get("preferred_streaming"):
        st.session_state["preferred_streaming"] = preferences
        st.session_state["streaming_revision"] = st.session_state.get("streaming_revision", 0) + 1
