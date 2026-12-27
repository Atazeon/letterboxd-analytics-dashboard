from html import escape
from io import BytesIO

from PIL import Image, ImageDraw, ImageFont


def poster_html(url, css_class=""):
    if url:
        return f'<img class="{css_class}" src="{escape(url)}" loading="lazy" alt="">'
    placeholder = "movie-poster movie-poster-placeholder" if css_class else "rewatch-poster-placeholder"
    return f'<div class="{placeholder}">No poster available</div>'


def poster_tile(title, poster, details=""):
    if poster and poster.startswith("/"):
        poster = f"https://image.tmdb.org/t/p/w342{poster}"
    return (f'<div class="rewatch-details">{poster_html(poster)}'
            f'<div class="rewatch-title">{escape(title)}</div>{details}</div>')


def poster_grid(cards, *, row=False):
    layout = 'class="poster-grid poster-strip" tabindex="0" role="region" aria-label="Watchlist posters"' if row and len(cards) > 2 else 'class="poster-grid"'
    return f'<div {layout}>{"".join(cards)}</div>'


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
