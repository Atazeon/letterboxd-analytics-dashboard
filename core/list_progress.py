import csv
import re
from io import BytesIO, TextIOWrapper
from pathlib import PurePosixPath

from core.diary_data import MAX_BYTES, MAX_ROWS
from core.export_profile import MAX_FILMS
from core.movie_metadata import film_key


def list_files(archive):
    result = {}
    for member in archive.infolist():
        path = PurePosixPath(member.filename)
        if path.parent.name.lower() != "lists" or path.suffix.lower() != ".csv":
            continue
        if any(part.lower() in {"deleted", "orphaned", "__macosx"} for part in path.parts):
            continue
        if member.filename in result:
            raise ValueError("Duplicate list filenames. Upload the individual CSV instead.")
        result[member.filename] = member
    return sorted(result, key=str.casefold)


def read_list(data):
    if len(data) > MAX_BYTES:
        raise ValueError("Choose a list smaller than 20 MB.")
    rows = csv.reader(TextIOWrapper(BytesIO(data), encoding="utf-8-sig", newline=""), strict=True)
    name = url = ""
    try:
        for row in rows:
            fields = [v.strip().lower() for v in row]
            if "name" in fields and "year" in fields:
                break
            if {"date", "name", "url"}.issubset(fields):
                metadata = dict(zip(fields, next(rows, [])))
                name = metadata.get("name", "").strip()
                link = metadata.get("url", "").strip()
                if re.fullmatch(r"https://(?:boxd\.it/[a-zA-Z0-9]+|letterboxd\.com/[\w-]+/list/[\w%-]+)/?", link):
                    url = link
        else:
            raise ValueError("Choose a Letterboxd list CSV with Name and Year columns.")
        title_col, year = fields.index("name"), fields.index("year")
        films = {}
        for i, row in enumerate(rows, 1):
            if i > MAX_ROWS:
                raise ValueError(f"Choose a list with at most {MAX_ROWS:,} rows.")
            if not row:
                continue
            if len(row) <= max(title_col, year) or not row[title_col].strip() or not row[year].strip().isdecimal():
                raise ValueError(f"Check the film title and year on CSV line {rows.line_num}.")
            title, release = row[title_col].strip(), row[year].strip()
            if len(release) != 4 or not 1800 <= int(release) <= 2200:
                raise ValueError(f"Check the year on CSV line {rows.line_num}.")
            key = film_key(title, int(release))
            films.setdefault(key, {"title": title, "year": int(release)})
            if len(films) > MAX_FILMS:
                raise ValueError(f"Choose a list with at most {MAX_FILMS:,} distinct films.")
    except (csv.Error, UnicodeError) as error:
        raise ValueError("Couldn’t read this list. Upload the original UTF-8 CSV.") from error
    if not films:
        raise ValueError("This list has no films yet.")
    return name, url, films


def list_progress(films, profile):
    watched = {film_key(f["title"], f["year"]) for f in profile["watched"]}
    ratings = {film_key(f["title"], f["year"]): f["rating"] for f in profile["rated"]}
    watched.update(ratings)
    matches = profile.get("matches", {})
    seen_ids = {matches[key] for key in watched if key in matches}
    remaining, rows = [], []
    for key, film in films.items():
        seen = key in watched or matches.get(key) in seen_ids
        if not seen:
            remaining.append({**film, "tmdb_id": matches.get(key)})
        rows.append({"Film": f"{film['title']} ({film['year']})",
                     "Status": "Watched" if seen else "Unwatched",
                     "Rating": f"{ratings[key]:g} ★" if ratings.get(key) else "—"})
    return remaining, rows


def compare_lists(lists, profile):
    films = {}
    membership = {}
    for name, entries in lists:
        films.update(entries)
        for key in entries:
            membership.setdefault(key, []).append(name)
    _, rows = list_progress(films, profile)
    for row, names in zip(rows, membership.values()):
        row["Lists"] = len(names)
        row["Appears in"] = " · ".join(names)
    return sorted(rows, key=lambda row: (-row["Lists"], row["Film"].casefold()))
