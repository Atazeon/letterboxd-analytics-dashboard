import os
from pathlib import Path

import pandas as pd
from dotenv import load_dotenv

from diary_data import film_library, normalize_diary
from export_profile import read_profile
from movie_metadata import fetch_movie_metadata, parallel_lookup


def main():
    load_dotenv()
    api_key = os.getenv("TMDB_API_KEY", "").strip()
    if not api_key:
        raise SystemExit("Set TMDB_API_KEY before refreshing the example.")

    diary = pd.read_csv("diary.csv")
    diary["Name"] = diary["Name"].str.strip()
    diary["Year"] = pd.to_numeric(diary["Year"], errors="coerce").astype("Int64")
    archive = Path("example-export.zip")
    profile = read_profile(archive.read_bytes(), archive.name, diary)
    films = film_library(normalize_diary(diary), profile)
    keys = list(films.dropna(subset=["Year"])[["Name", "Year"]].itertuples(index=False, name=None))
    details = parallel_lookup(lambda key: fetch_movie_metadata(*key, api_key), keys)
    metadata = pd.DataFrame([{**data, "Name": name, "Year": year} for (name, year), data in zip(keys, details)])
    enriched = diary.merge(metadata, how="left", on=["Name", "Year"])
    enriched.to_csv("final_enriched_diary.csv", index=False)
    logged = set(diary[["Name", "Year"]].itertuples(index=False, name=None))
    extra = metadata[[key not in logged for key in keys]]
    extra.to_csv("example-watched.csv", index=False)
    print(f"Saved {len(diary)} diary entries and {len(extra)} additional films.")


if __name__ == "__main__":
    main()
