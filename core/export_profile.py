from io import BytesIO
from zipfile import BadZipFile, ZipFile

import pandas as pd

from core.diary_data import MAX_BYTES, MAX_ROWS, check_rows, export_files
from core.movie_metadata import title_key


MAX_FILMS = 25_000


def records(frame, date_column="Date"):
    if not {"Name", "Year"}.issubset(frame.columns):
        raise ValueError("Export files must contain Name and Year columns.")
    years = pd.to_numeric(frame["Year"], errors="coerce")
    ratings = pd.to_numeric(frame.get("Rating", pd.Series(index=frame.index, dtype=float)), errors="coerce")
    dates = frame.get(date_column, pd.Series("", index=frame.index)).fillna("")
    result = []
    for title, year, rating, day in zip(frame["Name"].fillna("").astype(str).str.strip(), years, ratings, dates):
        if not title or pd.isna(year) or not 1800 <= year <= 2200 or year % 1:
            continue
        if pd.isna(rating) or not 0.5 <= rating <= 5 or rating * 2 % 1:
            rating = None
        result.append({"title": title, "year": int(year), "rating": rating, "date": str(day)})
    return result


def unique_films(films):
    result = {}
    for film in sorted(films, key=lambda item: item["date"], reverse=True):
        result.setdefault((title_key(film["title"]), film["year"]), film)
    return list(result.values())


def make_profile(diary, ratings=None, watched=None, watchlist=None):
    diary_films = records(diary, "Watched Date")
    current_ratings = records(ratings) if ratings is not None else []
    rating_source = diary_films if ratings is None else current_ratings
    rated = unique_films(film for film in rating_source if film["rating"] is not None)
    watched_films = records(watched) if watched is not None else []
    return {
        "rated": rated,
        "watched": unique_films(diary_films + current_ratings + watched_films),
        "watchlist": unique_films(records(watchlist)) if watchlist is not None else [],
    }


def read_profile(content, filename, diary):
    if not filename.lower().endswith(".zip"):
        return make_profile(diary)
    if len(content) > MAX_BYTES:
        raise ValueError("Choose an export smaller than 20 MB.")
    rows = len(diary)
    check_rows(rows)
    tables = {}
    try:
        with ZipFile(BytesIO(content)) as archive:
            files = export_files(archive)
            total = 0
            for name in ("ratings.csv", "watched.csv", "watchlist.csv"):
                members = files.get(name, [])
                if len(members) > 1:
                    raise ValueError(f"The export contains more than one {name}.")
                if not members:
                    continue
                total += members[0].file_size
                if total > MAX_BYTES:
                    raise ValueError("The recommendation files inside this ZIP exceed 20 MB.")
                with archive.open(members[0]) as stream:
                    data = stream.read(MAX_BYTES + 1)
                if len(data) > MAX_BYTES:
                    raise ValueError("An export file is too large.")
                try:
                    frame = pd.read_csv(BytesIO(data), encoding="utf-8-sig", nrows=MAX_ROWS - rows + 1)
                except pd.errors.EmptyDataError:
                    continue
                if not {"Name", "Year"}.issubset(frame.columns):
                    raise ValueError(f"{name} is missing Name or Year columns.")
                rows += len(frame)
                check_rows(rows)
                tables[name] = frame
    except (BadZipFile, RuntimeError, NotImplementedError, OSError, UnicodeError, pd.errors.ParserError) as error:
        raise ValueError("The recommendation files couldn't be read. Try a fresh Letterboxd export.") from error
    profile = make_profile(diary, tables.get("ratings.csv"), tables.get("watched.csv"), tables.get("watchlist.csv"))
    films = {(title_key(name), year) for name, year in zip(diary["Name"], diary["Year"].fillna(0))}
    for group in ("watched", "watchlist"):
        films.update((title_key(film["title"]), film["year"]) for film in profile[group])
    if len(films) > MAX_FILMS:
        raise ValueError(f"Your export exceeds {MAX_FILMS:,} distinct films, including your watchlist.")
    return profile
