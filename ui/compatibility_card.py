from PIL import Image, ImageDraw

from ui.presentation import DEFAULT_PALETTE, draw_line, png_bytes, story_canvas


def sample_label(count):
    if count < 10:
        return "Early estimate"
    if count < 25:
        return "Limited sample"
    return "Moderate confidence" if count < 50 else "Stronger confidence"


def compatibility_card(names, score, count, favorites, story=False, palette=DEFAULT_PALETTE,
                       *, portrait=False, split=None, titles=True, ratings=True):
    white, muted = "#eef3f7", "#b8c6d4"
    if story:
        canvas, draw = story_canvas(palette)
        draw_line(draw, 76, 340, "Movie Night", 126, 930, white)
    else:
        canvas = Image.new("RGB", (1080, 1350 if portrait else 1080), palette.background)
        draw = ImageDraw.Draw(canvas)
        draw_line(draw, 540, 78, "LETTERBOXD ANALYTICS  /  MOVIE NIGHT", 32, 970, palette.accent, "mm")
        draw_line(draw, 540, canvas.height - 50, "letterboxdanalytics.streamlit.app", 26, 900, muted, "mm")

    def line(y, text, size, color=white):
        draw_line(draw, 540, y, text, size, 900, color, "mm")

    for i, name in enumerate(names):
        line((475 if story else 150) + i * 55, "@" + name, 42)
    center = 865 if story else 530 if portrait else 446
    radius = 249 if story else 226 if portrait else 178
    circle = (540 - radius, center - radius, 540 + radius, center + radius)
    draw.ellipse(circle, outline=palette.line, width=18)
    if score:
        draw.arc(circle, -90, -90 + score * 3.6, fill=palette.accent, width=18)
    line(center - 22, f"{score}%", 130 if story else 98)
    line(center + 65, "compatibility", 38 if story else 30, muted)
    label = "film" if count == 1 else "films"
    line(center + radius + 62, f"{count} {label} rated together · {sample_label(count)}", 32, muted)
    top = center + radius + 126
    height = (450 if story else canvas.height - top - 98)
    draw.rounded_rectangle((65, top, 1015, top + height), radius=28, fill=palette.panel)

    def film_label(row):
        values = f"{row[1]:g}/5 vs {row[2]:g}/5" if ratings else ""
        title = row[0] if titles else ""
        if len(title) > 32 and values:
            title = title[:31] + "…"
        return "   ".join(filter(None, (title, values)))

    rows = [("SHARED FAVORITES", palette.accent)] if favorites else []
    rows.extend((film_label(row), white) for row in favorites[:3] if titles or ratings)
    if len(rows) == 1:
        rows.append((f"{len(favorites)} featured" if favorites else "None selected", muted))
    if split and (titles or ratings):
        rows.extend([("BIGGEST SPLIT", palette.accent), (film_label(split), white)])
    if not rows:
        rows.append(("No shared favorites yet", muted))
    for i, (text, color) in enumerate(rows):
        line(top + (i+.5)*height/len(rows), text, min(38, 1550//max(1, len(text)), int(height/len(rows)*.75)), color)
    return png_bytes(canvas)
