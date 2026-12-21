from io import BytesIO

from PIL import Image, ImageDraw, ImageFont


def compatibility_card(names, score, count, favorites):
    canvas = Image.new("RGB", (1080, 1080), "#10151c")
    draw = ImageDraw.Draw(canvas)
    mint, white, muted = "#66d5b2", "#edf3f6", "#abbcca"

    def line(y, text, size, color=white):
        try:
            font = ImageFont.truetype("LiberationSans-Bold.ttf", size)
        except OSError:
            font = ImageFont.load_default(size)
        text = " ".join(text.split())[:240]
        if font.getlength(text) > 900:
            while font.getlength(text + "…") > 900:
                text = text[:-1]
            text += "…"
        draw.text((540, y), text, font=font, fill=color, anchor="mm")

    line(80, "MOVIE NIGHT", 34, mint)
    for index, name in enumerate(names):
        line(155 + index * 56, "@" + name, 46)
    circle = (364, 272, 716, 624)
    draw.ellipse(circle, outline="#253440", width=18)
    draw.arc(circle, -90, -90 + score * 3.6, fill=mint, width=18)
    line(428, f"{score}%", 100)
    line(506, "compatibility", 32, muted)
    label = "film" if count == 1 else "films"
    line(680, f"{count} {label} rated together" + ("  ·  Early estimate" if count < 5 else ""), 32, muted)
    draw.rounded_rectangle((55, 739, 1025, 992), radius=28, fill="#19242f")
    line(785, "SHARED FAVORITES", 27, mint)
    for i, (title, _, _) in enumerate(favorites[:3]):
        line(888 + (i - (min(3, len(favorites)) - 1) / 2) * 52, title, 37)
    if not favorites:
        line(888, "No shared favorites yet", 36, muted)
    line(1037, "letterboxdanalytics.streamlit.app", 26, muted)
    output = BytesIO()
    canvas.save(output, format="PNG")
    return output.getvalue()
