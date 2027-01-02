import re
from functools import lru_cache, partial
from io import BytesIO
from math import ceil
from textwrap import wrap
from typing import NamedTuple

import pandas as pd
import requests
import streamlit as st
from PIL import Image, ImageDraw, ImageOps

from core.diary_data import diary_films
from core.movie_metadata import parallel_lookup
from ui.presentation import draw_line, png_bytes, selected_palette
from ui.saved_profile_ui import require_current_profile


@lru_cache(maxsize=128)
def poster(url):
    if not re.fullmatch(r"https://image\.tmdb\.org/t/p/\w+/[\w.-]+", url):
        return None
    try:
        response = requests.get(url, timeout=4, allow_redirects=False)
        response.raise_for_status()
        return ImageOps.fit(Image.open(BytesIO(response.content)).convert("RGB"), (262, 393))
    except (OSError, ValueError):
        return None


FORMATS = {"Story": 1920, "Portrait": 1350, "Square": 1080}
WHITE = "#eef3f7"


class Tile(NamedTuple):
    title: str
    url: str = ""
    rating: str = ""
    note: str = ""
    photo: str = ""


def post_png(title, subtitle, tiles, handle, palette, height, *, titles=True, ratings=True,
             numbered=False, countries=None, periods=None):
    image = Image.new("RGB", (1080, height), palette.background)
    draw = ImageDraw.Draw(image)
    line = partial(draw_line, draw)
    margin = 145 if height == 1920 else 56
    line(54, margin, "LETTERBOXD ANALYTICS", 26, 500, palette.accent)
    line(1026, margin, handle, 28, 450, WHITE, "rm")
    draw.line((54, margin + 36, 1026, margin + 36), fill=palette.line, width=2)
    line(50, margin + 118, title, min(88, 1730 // max(len(title), 1)), 980, WHITE)
    line(54, margin + 194, subtitle if tiles else "", min(35, 1730 // max(len(subtitle), 1)), 972, palette.accent)
    top, bottom = margin + 246, height - margin
    if countries is not None:
        from ui.world_cinema import draw_map
        atlas = draw_map(countries, palette)
        size = min(972, (bottom - top) * 11 // 10)
        image.paste(atlas.resize((size, size // 2), Image.Resampling.LANCZOS), ((1080 - size) // 2, top))
        top += size // 2 + 18
    if not tiles:
        stats = subtitle.split("   /   ")
        for i, stat in enumerate(stats):
            number, _, label = stat.partition(" ")
            y = top + (bottom-top) * (i+.5)/len(stats)
            line(540, y-30, number, 105, 940, WHITE, "mm")
            line(540, y+60, label.upper(), 32, 940, palette.accent, "mm")
        return png_bytes(image)
    urls = list(dict.fromkeys(url for tile in tiles for url in (tile.url, tile.photo) if url))
    images = dict(zip(urls, parallel_lookup(poster, urls)))
    gap = 16
    captions = (56 if titles else 0) + (32 if any(t.note or (ratings and t.rating) for t in tiles) else 0)
    count = len(tiles)
    if countries is not None:
        columns = count
    elif periods:
        columns = count // 2
    elif numbered and count == 10 and height < 1920:
        columns = 5
    else:
        columns = min(range(1, count + 1), key=lambda n: max(
            (n / 972), ceil(count / n) * 1.5 / (bottom - top)) * (1 + (ceil(count/n)*n-count)/count*.25))
    rows = ceil(count / columns)
    cell = (bottom - top + gap) // rows
    if periods:
        captions += 48
    width = min((972 + gap) // columns - gap, (cell - gap - captions) * 2 // 3)
    art_h = width * 3 // 2
    spacing = min((972 + gap) // columns, width + 52)
    for i, tile in enumerate(tiles):
        row, col = divmod(i, columns)
        n = min(columns, count - row * columns)
        x = 540 + (2 * col - n + 1) * spacing // 2
        y = top + cell * row + (cell - gap - art_h - captions) // 2
        if periods:
            if not col:
                line(540, y + 16, periods[row], 32, 940, palette.accent, "mm")
            y += 48
        left = x - width // 2
        art = images.get(tile.url)
        if art:
            image.paste(art.resize((width, art_h), Image.Resampling.LANCZOS), (left, y))
        else:
            draw.rectangle((left, y, left+width, y+art_h), fill=palette.panel)
            line(x, y + art_h//2, f"{i+1:02}", min(76, width//3), width-8, palette.accent, "mm")
        if tile.photo and images.get(tile.photo):
            side = width // 2
            image.paste(ImageOps.fit(images[tile.photo], (side, side)), (left, y + art_h - side))
        if numbered:
            side = min(58, width//3)
            draw.rectangle((left, y, left+side, y+side), fill=palette.accent)
            line(left+side//2, y+side//2, str(i+1), side//2, side, palette.background, "mm")
        y += art_h + 19
        if titles:
            size = min(26, spacing//8)
            parts = wrap(tile.title, max(5, int((spacing-10)/(size*.55))), max_lines=2, placeholder="…")
            for j, part in enumerate(parts):
                line(x, y + j*27, part, size, spacing-10, WHITE, "mm")
            y += 56
        detail = " · ".join(filter(None, (tile.note, tile.rating if ratings else "")))
        if detail:
            line(x, y, detail, min(26, spacing//7), spacing-10, palette.stars, "mm")
    return png_bytes(image)


def film_tile(row, note=""):
    return Tile(row.Name, row.Poster_URL if pd.notna(row.Poster_URL) else "",
                f"{row.Rating:g}/5" if pd.notna(row.Rating) else "", note)


def choose_films(frame, limit, key, defaults=None):
    choices = {f"{r.Name} ({r.Year})": r for r in frame.itertuples()}
    initial = list(choices)[:limit] if defaults is None else [v for v in defaults if v in choices][:limit]
    if limit == 1:
        names = list(choices)
        selected = st.selectbox("Featured film", names, index=names.index(initial[0]) if initial else 0, key=key)
        return [choices[selected]]
    if len(initial) > 20 and not st.checkbox("Customize film selection"):
        return list(choices.values())
    chosen = st.multiselect("Featured films", list(choices), default=initial, key=key, max_selections=limit)
    return [choices[name] for name in chosen if name in choices]


def share_button(label):
    return st.button(label, icon=":material/ios_share:", type="tertiary", width="content")


def post_controls(username, key):
    shape = st.segmented_control("Format", list(FORMATS), default="Story", required=True)
    handle = ""
    if st.checkbox("Show username", key=key):
        name = username or st.text_input("Letterboxd username", max_chars=31).strip().lstrip("@")
        if name:
            handle = "@" + name
    titles = st.checkbox("Show film titles", True)
    ratings = st.checkbox("Show ratings", True)
    return handle, selected_palette(), FORMATS[shape], titles, ratings


@st.dialog("Create a post", width="large")
def editor(kind, films, username, *, diary=None, dates=None, period="All time", comparison=None,
           role="Directors", order="Most watched", favorites=False, api_key=None, year=None):
    require_current_profile()
    controls, preview = st.columns([1, 1])
    with controls:
        handle, palette, height, titles, ratings = post_controls(username, f"{kind}_username_{username}")
        post = compose(kind, films, diary, dates, period, comparison, role, order, favorites, api_key, year)
        if not post:
            return
        title, subtitle, tiles, options = post
        if not tiles and not (kind == "Film Wrapped" and subtitle):
            st.info("Choose at least one film to create this post.")
            return
        pages = max(1, ceil(len(tiles)/20))
        page = st.number_input(f"Image number (1–{pages})", 1, pages) if pages > 1 else 1
        if kind == "My Hot Takes" and not ratings:
            subtitle = "Films I disagreed with TMDB about"
        png = post_png(title, subtitle, tiles[(page-1)*20:page*20], handle, palette, height,
                       titles=titles, ratings=ratings, **options)
        st.download_button("Download PNG", png, file_name=f"{kind.lower().replace(' ', '-')}-{page}.png",
                           mime="image/png", on_click="ignore", type="primary")
    preview.image(png, width="stretch")


def recap(kind, diary, dates):
    from ui.film_wrapped import wrapped_summary

    dated = diary.dropna(subset=["Watched Date"])
    if dated.empty:
        st.info("This post needs dated diary entries.")
        return
    if kind == "My Month in Film":
        months = dated["Watched Date"].dt.to_period("M")
        month = st.selectbox("Month", sorted(months.unique(), reverse=True), format_func=lambda m: m.strftime("%B %Y"))
        dates = (month.start_time, month.end_time)
        title = month.strftime("%B %Y")
    else:
        if not dates:
            years = sorted(dated["Watched Date"].dt.year.unique(), reverse=True)
            selected = st.selectbox("Year", years)
            dates = (pd.Timestamp(selected, 1, 1), pd.Timestamp(selected, 12, 31))
        a, b = dates
        title = f"Film Wrapped · {a.year}" if a.year == b.year else "Film Wrapped"
        if (a.month, a.day, b.month, b.day) != (1, 1, 12, 31):
            title = f"Film Wrapped · {a:%b %d, %Y} – {b:%b %d, %Y}"
    summary = wrapped_summary(dated, *dates)
    stats = [f"{summary['unique']} films", f"{summary['viewings']} viewings"]
    if pd.notna(summary["minutes"]):
        partial = summary["known_runtimes"] < summary["viewings"]
        stats.append(f"{summary['minutes']/60:.1f} hours" + (" logged" if partial else ""))
    subtitle = "   /   ".join(st.multiselect("Statistics", stats, default=stats))
    films = summary["films"]
    if kind == "My Month in Film":
        return title, subtitle, films.iloc[::-1], len(films)
    return title, subtitle, films.sort_values("Rating", ascending=False, kind="stable"), 6


def comparison_post(diary, comparison):
    if comparison:
        labels, frames = comparison
    else:
        months = diary["Watched Date"].dt.to_period("M")
        available = sorted(months.dropna().unique())
        if len(available) < 2:
            st.info("Log films in two different months to compare them.")
            return
        a, b = st.select_slider("Compare months", list(map(str, available)), value=(str(available[0]), str(available[-1])))
        if a == b:
            st.info("Choose two different months.")
            return
        labels = [pd.Period(v, freq="M").strftime("%B %Y") for v in (a, b)]
        frames = [diary[months == v] for v in (a, b)]
    frames = [diary_films(frame).sort_values("Rating", ascending=False) for frame in frames]
    limit = min(3, *map(len, frames))
    tiles = []
    for i, frame in enumerate(frames):
        st.markdown(f"**{labels[i]}**")
        rows = choose_films(frame, limit, f"era_{i}_{labels[i]}_{limit}")
        tiles.extend(film_tile(row) for row in rows)
    if not rows or len(tiles) != 2*len(rows):
        st.info("Choose the same number of films for each period.")
        return
    return "Then vs. Now", "My film diary", tiles, {"periods": labels}


def people_post(films, role, order, favorites, api_key):
    from ui.people import SORTS, person_films, portrait, ranked_people
    from ui.world_cinema import cached_rankings

    pool = films.sort_values("Rating", ascending=False, kind="stable")
    roles = ["Directors", "Actors"]
    role = st.selectbox("Credits", roles, index=roles.index(role))
    order = st.selectbox("Rank by", list(SORTS), index=list(SORTS).index(order))
    stats = cached_rankings(films[films.Rating >= 4] if favorites else films, role)
    ranked = ranked_people(stats, SORTS[order]).head(5)
    photos = parallel_lookup(lambda p: portrait(p, api_key), ranked.index.tolist())
    tiles = []
    for person, photo in zip(ranked.itertuples(), photos):
        credits = person_films(pool, role, person.Index)
        labels = {f"{r.Name} ({r.Year})": r for r in credits.itertuples()}
        pick = st.selectbox(person.Name, list(labels), key=f"credit_{role}_{person.Index}")
        tiles.append(film_tile(labels[pick], person.Name)._replace(photo=photo or ""))
    if not tiles:
        st.info("No credits qualify for this ranking yet.")
        return
    return f"My top {role.lower()}", order + (" · Favorites only" if favorites else ""), tiles, {"numbered": True}


def achievement(films, diary, period, year):
    from ui.viewing_milestones import MEDALS, challenges, viewing_milestones

    defaults = None
    years = sorted(diary["Watched Date"].dropna().dt.year.unique(), reverse=True)
    periods = ["All time", *map(str, years)]
    period = st.selectbox("Period", periods, index=periods.index(str(period)))
    entries = diary if period == "All time" else diary[diary["Watched Date"].dt.year == int(period)]
    pool = films if period == "All time" else diary_films(entries)
    minutes = (pool.Runtime * pool.Views).sum(min_count=1)
    earned = {f"{previous:,} {label.lower()}": (period, row)
              for label, _, _, previous, row in viewing_milestones(entries, pool, minutes) if previous}
    if years:
        if period == "All time":
            year = st.selectbox("Challenge year", years, index=years.index(year) if year in years else 0)
        else:
            year = int(period)
        for name, label, count, _, level, row in challenges(diary, year):
            if level:
                earned[f"{MEDALS[level-1]} · {name}"] = (f"{year} · {count} {label.lower()}", row)
    if not earned:
        st.info("Your first milestone or challenge medal will appear here when you earn it.")
        return
    title = st.selectbox("Achievement", list(earned))
    subtitle, entry = earned[title]
    if entry is not None:
        subtitle += f" · {entry['Watched Date']:%b %d, %Y}"
        defaults = [f"{entry.Name} ({entry.Year})"]
    else:
        subtitle = f"Milestone reached · {period}"
    return title, subtitle, pool.sort_values("Rating", ascending=False), defaults


def compose(kind, films, diary, dates, period, comparison, role, order, favorites, api_key, year):
    from ui.personality import (
        cached_compare_ratings,
        cached_personality_profile,
        signature_summary,
    )
    from ui.world_cinema import cached_rankings

    title, subtitle, limit, options = kind, "", 6, {}
    pool = films.sort_values("Rating", ascending=False, kind="stable")
    defaults = None
    if kind in ("Film Wrapped", "My Month in Film"):
        result = recap(kind, diary, dates)
        if not result:
            return
        title, subtitle, pool, limit = result
    elif kind == "My Top 10":
        limit = 10
        options["numbered"] = True
        subtitle = "My favorites, in order"
    elif kind == "Five-star Collection":
        pool = pool[pool.Rating == 5]
        limit = len(pool)
    elif kind == "Rewatch Collection":
        pool = pool[pool.Views > 1].sort_values("Views", ascending=False, kind="stable")
        limit = 10
        subtitle = "The films I keep coming back to"
    elif kind == "My Hot Takes":
        pool = cached_compare_ratings(films)
        pool = pool[pool.Gap.abs().ge(.5)].sort_values("Gap", key=abs, ascending=False)
        subtitle = "My rating vs. the TMDB average"
    elif kind in ("Cinema Personality", "Film Starter Pack"):
        rated = cached_compare_ratings(films)
        if kind == "Cinema Personality" and len(rated) < 10:
            st.info("Rate at least 10 films to create a personality post.")
            return
        if len(rated) >= 10:
            _, picks, _ = signature_summary(films, rated, None)
            defaults = list(dict.fromkeys([f"{r.Name} ({r.Year})" for r, _ in picks] +
                                          [f"{r.Name} ({r.Year})" for r in pool.head(6).itertuples()]))
            if kind == "Cinema Personality":
                (title, _, _), axes = cached_personality_profile(films, rated)
                subtitle = "  /  ".join(b if x > .5 else a for a, b, x, _ in
                                         sorted(axes, key=lambda a: -abs(a[2]-.5))[:3])
        if kind == "Film Starter Pack":
            subtitle = "My taste in six films"
    elif kind == "World Cinema":
        countries = cached_rankings(films, "Countries")
        options["countries"] = countries
        pool = pool.dropna(subset=["Countries"])
        defaults = [f"{r.Name} ({r.Year})" for r in pool.drop_duplicates("Countries").head(4).itertuples()]
        subtitle = f"{len(countries)} production countries"
        limit = 4
    elif kind == "Then vs. Now":
        return comparison_post(diary, comparison)
    elif kind == "People":
        return people_post(films, role, order, favorites, api_key)
    elif kind == "Achievements":
        result = achievement(films, diary, period, year)
        if not result:
            return
        title, subtitle, pool, defaults = result
        limit = 1
    if pool.empty:
        st.info("No films in this collection yet.")
        return
    rows = choose_films(pool, limit, f"{kind}_{title}_films", defaults)
    tiles = [film_tile(r, f"{r.Views} plays" if kind == "Rewatch Collection" else "") for r in rows]
    if kind == "My Hot Takes":
        tiles = [tile._replace(rating=f"{r.Rating:g} vs {r.Average:.1f} / 5") for tile, r in zip(tiles, rows)]
    if kind == "Five-star Collection":
        subtitle = f"{len(tiles)} films rated five stars" if len(tiles) != 1 else "One five-star film"
    if kind == "Film Starter Pack" and len(tiles) != 6:
        subtitle = "The films that define my taste"
    if kind == "My Top 10":
        title = f"My Top {len(tiles)}"
    return title, subtitle, tiles, options


def gallery(df, profile, matches, context, api_key, username, example):
    from core.pairing import compare_ratings
    from ui.library import library_state, load_details
    from ui.pairing_ui import preview_compatibility
    from ui.taste import FIELDS
    from ui.world_cinema import cached_rankings

    state = library_state(df, profile, matches, context)
    films = load_details(state, matches, api_key, ["Poster_URL"], example=example)
    templates = {
        "Film Wrapped": 6, "My Top 10": 10, "My Month in Film": 12,
        "Cinema Personality": 5, "Film Starter Pack": 6, "My Hot Takes": 3,
        "Five-star Collection": 9, "Rewatch Collection": 4, "World Cinema": 3,
        "People": 5, "Then vs. Now": 6, "Achievements": 1, "Compatibility": 2,
    }
    extras = {"Film Wrapped": ["Runtime"], "Cinema Personality": FIELDS["Personality"],
              "Film Starter Pack": FIELDS["Personality"], "My Hot Takes": ["TMDB_Rating"],
              "People": ["Directors", "Actors"], "World Cinema": ["Countries"],
              "Achievements": ["Runtime", "Directors", "Genres", "Countries", "Language"]}
    covers = films.dropna(subset=["Poster_URL"]).sort_values("Rating", ascending=False).head(12)
    tiles = [film_tile(row) for row in covers.itertuples()] or [Tile("Film")]
    palette = selected_palette()
    for i, (kind, count) in enumerate(templates.items()):
        if i % 3 == 0:
            columns = st.columns(3)
        with columns[i % 3]:
            sample = (tiles[i % len(tiles):] + tiles[:i % len(tiles)])[:count]
            countries = tuple(cached_rankings(films, "Countries").index) if kind == "World Cinema" else ()
            st.image(thumbnail(kind, tuple(sample), palette, countries), width="stretch")
            if st.button(kind, key=f"template_{i}", width="stretch"):
                if kind == "Compatibility":
                    pair = st.session_state.get("movie_pair")
                    if not pair or len(pair["names"]) != 2:
                        st.session_state.page = "Compatibility"
                        st.rerun()
                    score, favorites, differences = compare_ratings([record[0] for record in pair["records"]])
                    if score:
                        preview_compatibility(pair["names"], *score, favorites, differences)
                    else:
                        st.info("Both profiles need a rating in common.")
                else:
                    films = load_details(state, matches, api_key, extras.get(kind, []), example=example)
                    editor(kind, films, username, diary=state["entries"], api_key=api_key)


@st.cache_data(scope="session", max_entries=26, show_spinner=False)
def thumbnail(kind, tiles, palette, countries):
    periods = ["THEN", "NOW"] if kind == "Then vs. Now" and len(tiles) % 2 == 0 else None
    png = post_png(kind, "LAYOUT PREVIEW", tiles, "", palette, 1080, numbered=kind in ("My Top 10", "People"),
                   countries=pd.DataFrame(index=countries) if kind == "World Cinema" else None,
                   periods=periods, titles=False, ratings=False)
    return png_bytes(Image.open(BytesIO(png)).resize((360, 360), Image.Resampling.LANCZOS))
