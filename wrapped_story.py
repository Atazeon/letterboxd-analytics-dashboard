from io import BytesIO
from functools import lru_cache
import re

import pandas as pd
import requests
import streamlit as st
from PIL import Image, ImageDraw, ImageFont, ImageOps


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


def story_png(period, username, stats, films):
    image = Image.new("RGB", (1080, 1920), "#101820")
    draw = ImageDraw.Draw(image)
    mint, white, gray = "#79e3bc", "#f3f6fa", "#afc3ce"

    def line(x, y, text, size, width, color=white, anchor="lm"):
        font = ImageFont.truetype("LiberationSans-Bold.ttf", size)
        text = " ".join(text.split())[:256]
        if font.getlength(text) > width:
            while font.getlength(text + "…") > width:
                text = text[:-1]
            text += "…"
        draw.text((x, y), text, fill=color, font=font, anchor=anchor)

    draw.ellipse((740, -400, 1490, 350), fill="#18423f")
    draw.ellipse((845, -295, 1385, 245), fill="#101820")
    line(80, 195, "LETTERBOXD ANALYTICS", 36, 850, mint)
    if username:
        line(80, 535, username, 38, 910, mint)
    line(76, 340, "Film Wrapped", 126, 930)
    line(82, 462, period, 44, 910, gray)
    top = 590 if films else 725
    for i, (label, value) in enumerate(stats.items()):
        y = top + i * (145 if films else 230)
        draw.rounded_rectangle((75, y, 1005, y + (126 if films else 200)), 25, fill="#1d303c")
        center = y + (63 if films else 100)
        line(110, center, label, 40, 480, gray)
        line(960, center, value, 65, 370, mint, "rm")
    if films:
        y = 1130 if stats else 810
        line(80, y, "MY PICKS", 34, 800, mint)
        for i, (title, url) in enumerate(films):
            x = 540 + (2 * i - len(films) + 1) * 159
            artwork = poster(url)
            if artwork:
                image.paste(artwork, (x - 131, y + 58))
            else:
                draw.rounded_rectangle((x - 131, y + 58, x + 131, y + 451), 20, fill="#204441")
                line(x, y + 254, str(i + 1).zfill(2), 98, 240, mint, "mm")
            words = title.split()
            first = ""
            while words and len(first + words[0]) < 16:
                first = (first + " " + words.pop(0)).strip()
            line(x, y + 500, first or title, 30, 295, white, "mm")
            if first and words:
                line(x, y + 540, " ".join(words), 30, 295, gray, "mm")
    line(540, 1780, "letterboxdanalytics.streamlit.app", 32, 900, gray, "mm")
    output = BytesIO()
    image.save(output, "PNG")
    return output.getvalue()


@st.dialog("Create a Story", width="large")
def story_preview(entries, summary, period, username):
    controls, preview = st.columns([3, 2])
    with controls:
        options = {"Unique films": str(summary["unique"]), "Viewings": str(summary["viewings"])}
        if pd.notna(summary["minutes"]):
            label = "Hours watched" if summary["known_runtimes"] == summary["viewings"] else "Known hours"
            options[label] = f"{summary['minutes'] / 60:,.1f}"
        stats = {label: value for label, value in options.items() if st.checkbox(label, value=True)}
        handle = ""
        if st.checkbox("Show username", key=f"story_username_{username}"):
            name = username or st.text_input("Letterboxd username", max_chars=31).strip().lstrip("@")
            if name:
                handle = "@" + name
        titles = {}
        for row in pd.concat([summary["favorites"], summary["rewatches"], entries]).itertuples():
            title = row.Name + (f" ({row.Year})" if pd.notna(row.Year) else "")
            titles.setdefault(title, row.Poster_URL if pd.notna(row.Poster_URL) else "")
        selected = st.multiselect("Featured films", list(titles), default=list(titles)[:3], max_selections=3)
        if not stats and not selected:
            st.info("Select a statistic or film to preview your Story.")
            return
        png = story_png(period, handle, stats, [(title, titles[title]) for title in selected])
        st.download_button("Download Story PNG", png, file_name="film-wrapped.png", mime="image/png", on_click="ignore")
    preview.image(png, width="stretch")
