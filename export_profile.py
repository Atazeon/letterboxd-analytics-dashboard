from io import BytesIO
from pathlib import PurePosixPath
from zipfile import BadZipFile, ZipFile

import pandas as pd

from diary_data import MAX_BYTES
from movie_metadata import title_key


def records(frame, date_column="Date"):
    if not {"Name", "Year"}.issubset(frame.columns):
        raise ValueError("Export files must contain Name and Year columns.")
    result = []
    for _, row in frame.iterrows():
        title = str(row["Name"]).strip() if pd.notna(row["Name"]) else ""
        year = pd.to_numeric(row["Year"], errors="coerce")
        if not title or pd.isna(year) or not 1800 <= year <= 2200 or year % 1:
            continue
        rating = pd.to_numeric(row.get("Rating"), errors="coerce")
        if pd.isna(rating) or not 0.5 <= rating <= 5 or rating * 2 % 1:
            rating = None
        result.append({"title": title, "year": int(year), "rating": rating, "date": str(row.get(date_column, ""))})
    return result


def unique_films(films):
    result = {}
    for film in sorted(films, key=lambda item: item["date"], reverse=True):
        result.setdefault((title_key(film["title"]), film["year"]), film)
    return list(result.values())


def make_profile(diary, ratings=None, watched=None, watchlist=None):
    diary_films = records(diary, "Watched Date")
    diary_rated = [film for film in unique_films(diary_films) if film["rating"] is not None]
    current_ratings = records(ratings) if ratings is not None else []
    rated = {(title_key(film["title"]), film["year"]): film for film in diary_rated} if ratings is None else {}
    rated.update({(title_key(film["title"]), film["year"]): film for film in current_ratings if film["rating"] is not None})
    watched_films = records(watched) if watched is not None else []
    return {
        "rated": list(rated.values()),
        "watched": unique_films(diary_films + current_ratings + watched_films),
        "watchlist": unique_films(records(watchlist)) if watchlist is not None else [],
    }


def read_profile(content, filename, diary):
    if not filename.lower().endswith(".zip"):
        return make_profile(diary)
    if len(content) > MAX_BYTES:
        raise ValueError("Choose an export smaller than 20 MB.")
    tables = {}
    try:
        with ZipFile(BytesIO(content)) as archive:
            active = [item for item in archive.infolist() if not item.is_dir() and not {p.lower() for p in PurePosixPath(item.filename).parts[:-1]} & {"deleted", "orphaned", "__macosx"}]
            diaries = [item for item in active if PurePosixPath(item.filename).name.lower() == "diary.csv"]
            if len(diaries) != 1:
                raise ValueError("The ZIP must contain one active diary.csv.")
            folder = PurePosixPath(diaries[0].filename).parent
            total = 0
            for name in ("ratings.csv", "watched.csv", "watchlist.csv"):
                members = [item for item in active if PurePosixPath(item.filename).parent == folder and PurePosixPath(item.filename).name.lower() == name]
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
                    frame = pd.read_csv(BytesIO(data), encoding="utf-8-sig")
                except pd.errors.EmptyDataError:
                    continue
                if not {"Name", "Year"}.issubset(frame.columns):
                    raise ValueError(f"{name} is missing Name or Year columns.")
                tables[name] = frame
    except (BadZipFile, RuntimeError, NotImplementedError, OSError, UnicodeError, pd.errors.ParserError) as error:
        raise ValueError("The recommendation files couldn't be read. Try a fresh Letterboxd export.") from error
    return make_profile(diary, tables.get("ratings.csv"), tables.get("watched.csv"), tables.get("watchlist.csv"))
