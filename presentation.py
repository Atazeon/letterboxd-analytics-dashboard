import re
from html import escape
from io import BytesIO

import streamlit as st
from PIL import Image, ImageDraw, ImageFont


def film_url(movie_id):
    return f"https://letterboxd.com/tmdb/{int(movie_id)}" if movie_id else None


def letterboxd_link(movie_id, escaped_title):
    return (f'<a class="letterboxd-link" href="{film_url(movie_id)}" target="_blank" '
            f'rel="noopener noreferrer" aria-label="Letterboxd – {escaped_title} (opens in a new tab)">'
            'Letterboxd <span aria-hidden="true">↗</span></a>')


def poster_html(url, title, link, css_class=""):
    if url:
        image = f'<img class="{css_class}" src="{escape(url)}" loading="lazy" alt="">'
        if isinstance(link, str) and re.fullmatch(r"https://(?:boxd\.it/[a-zA-Z0-9]+|letterboxd\.com/tmdb/[0-9]+)/?", link):
            return (f'<a class="poster-link" href="{link}" target="_blank" rel="noopener noreferrer" '
                    f'aria-label="Open {escape(title)} on Letterboxd (opens in a new tab)">{image}</a>')
        return image
    placeholder = "movie-poster movie-poster-placeholder" if css_class else "rewatch-poster-placeholder"
    return f'<div class="{placeholder}">No poster available</div>'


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


def poster_grid(cards):
    return f'<div class="poster-grid">{"".join(cards)}</div>'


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


def story_canvas():
    image = Image.new("RGB", (1080, 1920), "#101820")
    draw = ImageDraw.Draw(image)

    draw.ellipse((740, -400, 1490, 350), fill="#18423f")
    draw.ellipse((845, -295, 1385, 245), fill="#101820")
    draw_line(draw, 80, 195, "LETTERBOXD ANALYTICS", 36, 850, "#79e3bc")
    draw_line(draw, 540, 1780, "letterboxdanalytics.streamlit.app", 32, 900, "#afc3ce", "mm")
    return image, draw
