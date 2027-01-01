import streamlit as st


feedback_storage = st.components.v2.component(
    "recommendation_feedback",
    js="""
    export default function ({data, setStateValue}) {
        const key = "letterboxd-analytics:feedback:" + data.profile;
        let choices = {};
        let available = true;
        try {
            choices = JSON.parse(localStorage.getItem(key) || "{}");
            if (data.action) {
                if (data.action.id === null) {
                    choices = {};
                } else if (data.action.reason === null) {
                    delete choices[data.action.id];
                } else {
                    Object.defineProperty(choices, data.action.id, {value: data.action.reason, enumerable: true});
                }
                localStorage.setItem(key, JSON.stringify(choices));
            }
        } catch {
            available = false;
        }
        setStateValue("feedback", {choices, available, action: data.action});
    }
    """,
)


def browser_items(profile_key):
    pending_key = f"pending_feedback_{profile_key}"
    action = st.session_state.get(pending_key)
    component = feedback_storage(
        key=f"feedback_storage_{profile_key}",
        data={"profile": profile_key, "action": action},
        on_feedback_change=lambda: None,
    )
    response = component.get("feedback") or {}
    choices = dict(response.get("choices") or {})
    if action:
        if response.get("action") == action and response.get("available"):
            st.session_state.pop(pending_key, None)
        elif action["id"] is None:
            choices.clear()
        else:
            choices[str(action["id"])] = action["reason"]
    if response.get("available") is False:
        st.caption("Browser storage is unavailable. Changes only apply to this session.")
        choices.update(st.session_state.get(f"session_feedback_{profile_key}", {}))
    return {key: value for key, value in choices.items() if value is not None}


def read_feedback(profile_key):
    choices = browser_items(profile_key)
    st.session_state["hidden_choices"] = choices
    return {int(movie_id) for movie_id in choices if movie_id.isdecimal() and choices[movie_id] is not None}


def save_item(profile_key, movie_id, reason):
    st.session_state[f"pending_feedback_{profile_key}"] = {"id": movie_id, "reason": reason}
    st.session_state.setdefault(f"session_feedback_{profile_key}", {})[str(movie_id)] = reason


def clear_feedback(profile_key):
    st.session_state[f"pending_feedback_{profile_key}"] = {"id": None}
    st.session_state.pop(f"session_feedback_{profile_key}", None)
