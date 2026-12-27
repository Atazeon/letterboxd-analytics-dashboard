from PIL import Image, ImageDraw

from presentation import draw_line, png_bytes, story_canvas


def compatibility_card(names, score, count, favorites, story=False):
    mint, white, muted = "#79e3bc", "#f3f6fa", "#afc3ce"
    if story:
        canvas, draw = story_canvas()
        draw_line(draw, 76, 340, "Movie Night", 126, 930, white)
    else:
        canvas = Image.new("RGB", (1080, 1080), "#101820")
        draw = ImageDraw.Draw(canvas)
        draw_line(draw, 540, 78, "LETTERBOXD ANALYTICS  /  MOVIE NIGHT", 32, 970, mint, "mm")
        draw_line(draw, 540, 1030, "letterboxdanalytics.streamlit.app", 26, 900, muted, "mm")

    def line(y, text, size, color=white):
        draw_line(draw, 540, y, text, size, 900, color, "mm")

    for i, name in enumerate(names):
        line((475 if story else 150) + i * 55, "@" + name, 42)
    center = 865 if story else 446
    radius = 249 if story else 178
    circle = (540 - radius, center - radius, 540 + radius, center + radius)
    draw.ellipse(circle, outline="#253440", width=18)
    if score:
        draw.arc(circle, -90, -90 + score * 3.6, fill=mint, width=18)
    line(center - 22, f"{score}%", 130 if story else 98)
    line(center + 65, "compatibility", 38 if story else 30, muted)
    label = "film" if count == 1 else "films"
    line(center + radius + 62, f"{count} {label} rated together" + ("  ·  Early estimate" if count < 5 else ""), 32, muted)
    top, height = (1280, 355) if story else (744, 236)
    draw.rounded_rectangle((65, top, 1015, top + height), radius=28, fill="#1d303c")
    line(top + height // 5, "SHARED FAVORITES", 30, mint)
    titles = [title for title, _, _ in favorites[:3]] or ["No shared favorites yet"]
    for i, title in enumerate(titles):
        line(top + height * (.6 + (i - (len(titles) - 1) / 2) * .22), title, 40 if story else 36)
    return png_bytes(canvas)
