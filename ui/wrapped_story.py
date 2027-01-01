from io import BytesIO
from functools import lru_cache, partial
import re

import pandas as pd
import requests
import streamlit as st

from ui.saved_profile_ui import require_current_profile
from ui.presentation import DEFAULT_PALETTE, draw_line, png_bytes, selected_palette, story_canvas
from PIL import Image, ImageDraw, ImageOps


@lru_cache(maxsize=64)
def poster(url):
    if not re.fullmatch(r"https://image\.tmdb\.org/t/p/\w+/[\w.-]+", url):
        return None
    try:
        response = requests.get(url, timeout=4, allow_redirects=False)
        response.raise_for_status()
        return ImageOps.fit(Image.open(BytesIO(response.content)).convert("RGB"), (262, 393))
    except (OSError, ValueError):
        return None


def story_png(period, username, stats, films, palette=DEFAULT_PALETTE):
    image, draw = story_canvas(palette)
    white, gray = "#eef3f7", "#b8c6d4"
    line = partial(draw_line, draw)
    if username:
        line(80, 535, username, 38, 910, palette.accent)
    line(76, 340, "Film Wrapped", 126, 930, white)
    line(82, 462, period, 44, 910, gray)
    top = 590 if films else 725
    for i, (label, value) in enumerate(stats.items()):
        y = top + i * (145 if films else 230)
        draw.rounded_rectangle((75, y, 1005, y + (126 if films else 200)), 25, fill=palette.panel)
        center = y + (63 if films else 100)
        line(110, center, label, 40, 480, gray)
        line(960, center, value, 65, 370, palette.accent, "rm")
    if films:
        y = 1130 if stats else 810
        line(80, y, "MY PICKS", 34, 800, palette.accent)
        for i, (title, url) in enumerate(films):
            x = 540 + (2 * i - len(films) + 1) * 159
            artwork = poster(url)
            if artwork:
                image.paste(artwork, (x - 131, y + 58))
            else:
                draw.rounded_rectangle((x - 131, y + 58, x + 131, y + 451), 20, fill=palette.line)
                line(x, y + 254, str(i + 1).zfill(2), 98, 240, palette.accent, "mm")
            words = title.split()
            first = ""
            while words and len(first + words[0]) < 16:
                first = (first + " " + words.pop(0)).strip()
            line(x, y + 500, first or title, 30, 295, white, "mm")
            if first and words:
                line(x, y + 540, " ".join(words), 30, 295, gray, "mm")
    return png_bytes(image)


def optional_handle(username, key):
    if st.checkbox("Show username", key=key):
        name = username or st.text_input("Letterboxd username", max_chars=31).strip().lstrip("@")
        if name:
            return "@" + name
    return ""


@st.dialog("Create a Story", width="large")
def story_preview(entries, summary, period, username):
    require_current_profile()
    controls, preview = st.columns([3, 2])
    with controls:
        options = {"Unique films": str(summary["unique"]), "Viewings": str(summary["viewings"])}
        if pd.notna(summary["minutes"]):
            label = "Hours watched" if summary["known_runtimes"] == summary["viewings"] else "Known hours"
            options[label] = f"{summary['minutes'] / 60:,.1f}"
        stats = {label: value for label, value in options.items() if st.checkbox(label, value=True)}
        handle = optional_handle(username, f"story_username_{username}")
        titles = {}
        for row in pd.concat([summary["favorites"], summary["rewatches"], entries]).itertuples():
            title = row.Name + (f" ({row.Year})" if pd.notna(row.Year) else "")
            titles.setdefault(title, row.Poster_URL if pd.notna(row.Poster_URL) else "")
        selected = st.multiselect("Featured films", list(titles), default=list(titles)[:3], max_selections=3)
        if not stats and not selected:
            st.info("Select a statistic or film to preview your Story.")
            return
        png = story_png(period, handle, stats, [(title, titles[title]) for title in selected], selected_palette())
        st.download_button("Download Story PNG", png, file_name="film-wrapped.png", mime="image/png", on_click="ignore")
    preview.image(png, width="stretch")


def personality_png(identity, secondary, axes, picks, patterns, handle, palette):
    image = Image.new("RGB", (1080, 1080), palette.background)
    draw = ImageDraw.Draw(image)
    line = partial(draw_line, draw)
    white = "#eef3f7"
    line(60, 73, "LETTERBOXD ANALYTICS", 29, 480, palette.accent)
    if handle:
        line(1020, 73, handle, 29, 470, white, "rm")
    line(58, 157, identity, min(68, 1440 // len(identity)), 964, white)
    if secondary:
        line(60, 222, f"Also a match · {secondary[0]}", 32, 960, palette.accent)
    traits = sorted(axes, key=lambda axis: abs(axis[2] - .5), reverse=True)[:3]
    for i, (left, right, value, _) in enumerate(traits):
        y = 294 + i * 54
        line(60, y, left, 24, 265, white)
        line(1020, y, right, 24, 265, white, "rm")
        draw.rounded_rectangle((340, y-4, 740, y+4), 4, fill=palette.line)
        x = 340 + round(value * 400)
        draw.ellipse((x-10, y-10, x+10, y+10), fill=palette.accent)
    if picks:
        line(60, 475, "SIGNATURE FILMS", 24, 960, palette.accent)
        for i, (row, role) in enumerate(picks[:5]):
            x = 60 + i * 196 + (5 - min(len(picks), 5)) * 98
            line(x + 88, 803, role.split(" · ")[0], 16, 182, white, "mm")
            artwork = poster(row.Poster_URL) if pd.notna(row.Poster_URL) else None
            if artwork:
                image.paste(artwork.resize((176, 264), Image.Resampling.LANCZOS), (x, 515))
            else:
                draw.rounded_rectangle((x, 515, x + 176, 779), 14, fill=palette.panel)
                line(x + 88, 647, row.Name, 21, 154, white, "mm")
    if patterns:
        line(60, 841, "FAVORITE THEMES", 24, 960, palette.accent)
        themes = "  ·  ".join(theme for theme, *_ in patterns)
        line(60, 900, themes, min(30, 1550 // len(themes)), 960, white)
    draw.line((60, 976, 1020, 976), fill=palette.line, width=2)
    line(60, 1025, "letterboxdanalytics.streamlit.app", 25, 950, white)
    return png_bytes(image)


@st.dialog("Share cinema personality")
def personality_preview(identity, secondary, axes, picks, patterns, username):
    require_current_profile()
    handle = optional_handle(username, f"personality_username_{username}")
    png = personality_png(identity, secondary, axes, picks, patterns, handle, selected_palette())
    st.image(png, width="stretch")
    st.download_button("Download PNG", png, file_name="personality.png", mime="image/png", on_click="ignore")
