import re
from contextlib import contextmanager
from html import escape
from io import BytesIO
from typing import NamedTuple

import streamlit as st

from ui.saved_profile_ui import require_current_profile
from PIL import Image, ImageDraw, ImageFont


class Palette(NamedTuple):
    background: str
    panel: str
    line: str
    accent: str
    stars: str


PALETTES = {
    "Mint · Original": Palette("#10151c", "#19232e", "#344454", "#68d7b0", "#e6bc83"),
    "Ocean blue": Palette("#091524", "#13263d", "#304d6c", "#74c4ff", "#ffcf86"),
    "Lavender": Palette("#151221", "#241e36", "#483d61", "#c0a3ff", "#ffbdcf"),
    "Sunset coral": Palette("#1c1217", "#302029", "#5b3a46", "#ff9187", "#ffd28a"),
    "Golden hour": Palette("#181510", "#29241c", "#504534", "#ffca65", "#ffdf9d"),
    "Silver": Palette("#101113", "#1e2023", "#404348", "#e0e4ea", "#c7d0df"),
}


DEFAULT_PALETTE = next(iter(PALETTES.values()))


theme_storage = st.components.v2.component(
    "color_theme_storage",
    js="""
    export default function ({data, setStateValue}) {
        const key = "letterboxd-analytics:color";
        try {
            const saved = localStorage.getItem(key);
            if (data.theme && data.theme !== saved) localStorage.setItem(key, data.theme);
            if (!data.theme && saved) setStateValue("theme", saved);
            const layoutKey = "letterboxd-analytics:dashboard";
            const layout = localStorage.getItem(layoutKey);
            if (data.layout && JSON.stringify(data.layout) !== layout)
                localStorage.setItem(layoutKey, JSON.stringify(data.layout));
            if (!data.layout && layout) setStateValue("layout", JSON.parse(layout));
        } catch {}
    }
    """,
)


def remember_theme():
    st.session_state["preferred_theme"] = st.session_state.color_theme


def sync_theme():
    state = st.session_state
    prefs = theme_storage(key="theme_storage", data={"theme": state.get("preferred_theme"),
                          "layout": state.get("preferred_dashboard")},
                          on_theme_change=lambda: None, on_layout_change=lambda: None)
    layout = prefs.get("layout")
    if isinstance(layout, list) and all(isinstance(item, str) for item in layout):
        state.setdefault("preferred_dashboard", layout)
    saved = prefs.get("theme")
    if "preferred_theme" not in state and isinstance(saved, str) and saved in PALETTES:
        state["preferred_theme"] = state["color_theme"] = saved


def selected_palette():
    return PALETTES.get(st.session_state.get("color_theme"), DEFAULT_PALETTE)


@contextmanager
def loading_films(message, count=5):
    slot = st.empty()
    slot.html(f'<div class="film-loading" role="status">{escape(message)}<div aria-hidden="true">{"<i></i>" * count}</div></div>')
    try:
        yield
    finally:
        slot.empty()


def film_url(movie_id):
    return f"https://letterboxd.com/tmdb/{int(movie_id)}" if movie_id else None


def poster_html(url, title, link, css_class=""):
    if url:
        responsive = ""
        if re.fullmatch(r"https://image\.tmdb\.org/t/p/w[0-9]+/[a-zA-Z0-9_.-]+", url):
            path = url.rsplit("/", 1)[1]
            sources = ", ".join(f"https://image.tmdb.org/t/p/w{size}/{path} {size}w" for size in (92, 154, 185, 342, 500))
            responsive = f' srcset="{sources}" sizes="auto, (max-width: 570px) 44vw, 210px"'
        image = f'<img class="{css_class}" src="{escape(url)}"{responsive} loading="lazy" decoding="async" alt="">'
    else:
        placeholder = "movie-poster movie-poster-placeholder" if css_class else "rewatch-poster-placeholder"
        image = f'<div class="{placeholder}">No poster available</div>'
    if isinstance(link, str) and re.fullmatch(r"https://(?:boxd\.it/[a-zA-Z0-9]+|letterboxd\.com/tmdb/[0-9]+)/?", link):
        return (f'<a class="poster-link" href="{link}" target="_blank" rel="noopener noreferrer" '
                f'aria-label="Open {escape(title)} on Letterboxd (opens in a new tab)">{image}</a>')
    return image


def poster_tile(title, poster, details="", link=None):
    if poster and poster.startswith("/"):
        poster = f"https://image.tmdb.org/t/p/w342{poster}"
    return (f'<div class="rewatch-details">{poster_html(poster, title, link)}'
            f'<div class="rewatch-title">{escape(title)}</div>{details}</div>')


_poster_columns = st.components.v2.component(
    "poster_columns",
    js="""
    export default function ({setStateValue}) {
        const sizes = [570, 760, 960].map(px => matchMedia(`(max-width: ${px}px)`));
        function update() {
            setStateValue("columns", 5 - sizes.filter(size => size.matches).length);
        }
        sizes.forEach(size => size.addEventListener("change", update));
        update();
        return () => sizes.forEach(size => size.removeEventListener("change", update));
    }
    """,
)


def poster_limit(key):
    return _poster_columns(key=key, default={"columns": 5}, on_columns_change=lambda: None).get("columns") or 5


def poster_grid(cards, *, ranked=False, compact=False, adaptive=False, mobile_limit=False):
    css = "poster-grid ranked" if ranked else "poster-grid"
    if adaptive:
        count = len(cards)
        rows = max(1, (count + 6) // 7)
        columns = max(5, (count + rows - 1) // rows)
        css += f" columns-{columns}"
        compact = count > 10
    if compact:
        css += " compact"
    if mobile_limit:
        css += " mobile-six"
    return f'<div class="{css}">{"".join(cards)}</div>'


def summary_cards(cards, css_class=""):
    return f'<div class="taste-summary {css_class}">{"".join(cards)}</div>'


def draw_line(draw, x, y, text, size, width, color, anchor="lm"):
    try:
        font = ImageFont.truetype("LiberationSans-Bold.ttf", size)
    except OSError:
        font = ImageFont.load_default(size)
    text = " ".join(text.split())[:256]
    if font.getlength(text) > width:
        while font.getlength(text + "…") > width:
            text = text[:-1]
        text += "…"
    draw.text((x, y), text, font=font, fill=color, anchor=anchor)


def png_bytes(image):
    output = BytesIO()
    image.save(output, "PNG")
    return output.getvalue()


def story_canvas(palette):
    image = Image.new("RGB", (1080, 1920), palette.background)
    draw = ImageDraw.Draw(image)

    draw.ellipse((740, -400, 1490, 350), fill=palette.line)
    draw.ellipse((845, -295, 1385, 245), fill=palette.background)
    draw_line(draw, 80, 195, "LETTERBOXD ANALYTICS", 36, 850, palette.accent)
    draw_line(draw, 540, 1780, "letterboxdanalytics.streamlit.app", 32, 900, "#b8c6d4", "mm")
    return image, draw


@st.dialog("Share highlights")
def share_highlights(title, rows, filename, *, check_access=None):
    if check_access:
        if not check_access():
            return
    else:
        require_current_profile()
    palette = selected_palette()
    image = Image.new("RGB", (1080, 1080), palette.background)
    draw = ImageDraw.Draw(image)
    draw_line(draw, 70, 90, "LETTERBOXD ANALYTICS", 32, 940, palette.accent)
    draw_line(draw, 70, 207, title, 74, 940, "#eef3f7")
    height = 670 // len(rows)
    for index, (label, value) in enumerate(rows):
        y = 300 + index * height
        draw.rounded_rectangle((70, y, 1010, y + height - 16), 22, fill=palette.panel)
        draw_line(draw, 102, y + height * .29, label, min(32, 1450 // max(1, len(label))), 870, "#eef3f7")
        draw_line(draw, 102, y + height * .65, value, 40, 870, palette.accent)
    draw_line(draw, 540, 1018, "letterboxdanalytics.streamlit.app", 26, 900, "#b8c6d4", "mm")
    png = png_bytes(image)
    st.image(png, width="stretch")
    st.download_button("Download PNG", png, file_name=filename, mime="image/png", on_click="ignore")
