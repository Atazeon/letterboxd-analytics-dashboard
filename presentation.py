from html import escape
from io import BytesIO

from PIL import ImageFont


def poster_html(url, css_class=""):
    if url:
        return f'<img class="{css_class}" src="{escape(url)}" loading="lazy" alt="">'
    placeholder = "movie-poster movie-poster-placeholder" if css_class else "rewatch-poster-placeholder"
    return f'<div class="{placeholder}">No poster available</div>'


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
