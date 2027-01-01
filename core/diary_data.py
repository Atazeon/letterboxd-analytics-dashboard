from collections import Counter
from io import BytesIO
from pathlib import PurePosixPath
from zipfile import BadZipFile, ZipFile

import pandas as pd

from core.movie_metadata import title_key

MAX_ROWS = 100_000
MAX_BYTES = 20 * 1024 * 1024
METADATA_COLUMNS = ["Runtime", "Genres", "Poster_URL", "Film_URL", "TMDB_Rating", "Language", "Directors", "Countries", "Actors", "Keywords", "Votes", "Collection", "TMDB_ID", "Release", "Popularity"]


def rating_minimum(stats):
    return 5 if stats.Rated.ge(5).any() else 3


def export_files(archive):
    ignored = {"deleted", "orphaned", "__macosx", "lists"}
    files = {}
    for item in archive.infolist():
        path = PurePosixPath(item.filename.replace("\\", "/"))
        if item.is_dir() or any(part.lower() in ignored for part in path.parts[:-1]):
            continue
        files.setdefault(path.name.lower(), []).append((path.parent, item))
    diaries = files.get("diary.csv", [])
    if len(diaries) != 1:
        raise ValueError("The ZIP must contain one diary.csv. Upload the original Letterboxd ZIP.")
    folder = diaries[0][0]
    return {name: [item for parent, item in entries if parent == folder] for name, entries in files.items()}


def check_rows(count):
    if count > MAX_ROWS:
        raise ValueError(f"Your export exceeds {MAX_ROWS:,} rows across diary, ratings, watched and watchlist files.")


def read_film_csv(content, rows_read=0):
    return pd.read_csv(BytesIO(content), encoding="utf-8-sig", dtype={"Name": str},
                       keep_default_na=False, na_values=[""], nrows=MAX_ROWS - rows_read + 1)


def read_export(content, filename, allow_empty=False):
    if len(content) > MAX_BYTES:
        raise ValueError("Choose an export smaller than 20 MB.")
    if filename.lower().endswith(".zip"):
        try:
            with ZipFile(BytesIO(content)) as archive:
                member = export_files(archive)["diary.csv"][0]
                if member.file_size > MAX_BYTES:
                    raise ValueError("The diary inside this ZIP is larger than 20 MB.")
                with archive.open(member) as stream:
                    content = stream.read(MAX_BYTES + 1)
                if len(content) > MAX_BYTES:
                    raise ValueError("The diary inside this ZIP is larger than 20 MB.")
        except (BadZipFile, RuntimeError, NotImplementedError, OSError) as error:
            raise ValueError("This ZIP could not be read. Upload a fresh Letterboxd ZIP.") from error
    elif not filename.lower().endswith(".csv"):
        raise ValueError("Choose a Letterboxd ZIP export or diary.csv.")
    try:
        frame = read_film_csv(content)
    except (pd.errors.ParserError, pd.errors.EmptyDataError, UnicodeError) as error:
        raise ValueError("This CSV could not be read. Try a fresh Letterboxd export.") from error
    check_rows(len(frame))
    return normalize_diary(frame, allow_empty=allow_empty)


def normalize_diary(frame, allow_empty=False):
    required = {"Name", "Year", "Rating", "Watched Date"}
    if not required.issubset(frame.columns):
        raise ValueError("This is not a Letterboxd diary. Missing columns: " + ", ".join(sorted(required - set(frame.columns))) + ".")
    if frame.empty and not allow_empty:
        raise ValueError("This diary has no entries yet.")
    frame = frame.copy()
    frame["Name"] = frame["Name"].fillna("").astype(str).str.strip()
    if frame["Name"].eq("").any():
        raise ValueError("Some diary entries have no film title. Check the CSV and try again.")
    years = pd.to_numeric(frame["Year"], errors="coerce")
    frame["Year"] = years.where(years.between(1800, 2200) & years.mod(1).eq(0)).astype("Int64")
    ratings = pd.to_numeric(frame["Rating"], errors="coerce")
    frame["Rating"] = ratings.where(ratings.between(0.5, 5) & ratings.mul(2).mod(1).eq(0))
    frame["Watched Date"] = pd.to_datetime(frame["Watched Date"], format="%Y-%m-%d", errors="coerce")
    frame["Runtime"] = pd.to_numeric(frame.get("Runtime", pd.Series(index=frame.index, dtype=float)), errors="coerce")
    frame["Runtime"] = frame["Runtime"].where(frame["Runtime"].between(1, 10000))
    for column in ("Genres", "Poster_URL", "Language"):
        if column not in frame:
            frame[column] = pd.NA
    frame["Genres"] = frame["Genres"].astype("string").str.strip().replace("", pd.NA)
    frame["Poster_URL"] = frame["Poster_URL"].where(
        frame["Poster_URL"].fillna("").astype(str).str.match(r"^https://image\.tmdb\.org/t/p/[A-Za-z0-9_/.-]+$")
    )
    return frame.sort_values("Watched Date", ascending=False, na_position="last").reset_index(drop=True)


def add_known_metadata(frame, example):
    result = frame.copy()
    known = example.assign(_title=example["Name"].map(title_key)).drop_duplicates(["_title", "Year"]).set_index(["_title", "Year"])
    keys = pd.MultiIndex.from_arrays([result["Name"].map(title_key), result["Year"]])
    for column in METADATA_COLUMNS:
        if column not in result:
            result[column] = pd.NA
        if column in known:
            values = pd.Series(known[column].reindex(keys).to_numpy(), index=result.index)
            result[column] = values if result[column].isna().all() else result[column].where(result[column].notna(), values)
    return result


def diary_films(entries):
    ordered = entries.sort_values("Watched Date", ascending=False, kind="stable")
    ordered = ordered.assign(_title=ordered["Name"].map(title_key))
    groups = ordered.groupby(["_title", "Year"], dropna=False, sort=False)
    ordered["Views"] = groups["Name"].transform("size")
    ordered["Rating"] = groups["Rating"].transform("first")
    return ordered.drop_duplicates(["_title", "Year"]).drop(columns="_title")


def film_library(diary, profile):
    ratings = {(title_key(f["title"]), f["year"]): f["rating"] for f in profile["rated"]}
    views = Counter()
    films = {}
    for name, year, rating, date in diary[["Name", "Year", "Rating", "Watched Date"]].itertuples(index=False):
        key = title_key(name), year
        views[key] += 1
        films.setdefault(key, (name, year, date))
        if pd.isna(year) and pd.notna(rating):
            ratings.setdefault(key, rating)
    for group in ("watched", "rated"):
        for film in profile[group]:
            name, year = film["title"], film["year"]
            films.setdefault((title_key(name), year), (name, year, pd.NaT))
    rows = [(*film, ratings.get(key), views.get(key, 1)) for key, film in films.items()]
    result = pd.DataFrame(rows, columns=["Name", "Year", "Watched Date", "Rating", "Views"])
    return normalize_diary(result, allow_empty=True)
