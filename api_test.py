import os
from functools import lru_cache

import pandas as pd
from dotenv import load_dotenv

from diary_data import METADATA_COLUMNS
from movie_metadata import fetch_movie_metadata


def main():
    load_dotenv()
    api_key = os.getenv("TMDB_API_KEY", "").strip()
    if not api_key:
        raise SystemExit("Set TMDB_API_KEY before refreshing the example.")

    diary = pd.read_csv("diary.csv")
    diary["Name"] = diary["Name"].str.strip()
    diary["Year"] = pd.to_numeric(diary["Year"], errors="coerce").astype("Int64")
    diary[METADATA_COLUMNS] = None
    lookup = lru_cache(maxsize=None)(fetch_movie_metadata)
    for index, row in diary.dropna(subset=["Year"]).iterrows():
        details = lookup(row["Name"], int(row["Year"]), api_key)
        for column, value in details.items():
            diary.at[index, column] = value

    diary.to_csv("final_enriched_diary.csv", index=False)
    print(f"Saved {len(diary)} entries to final_enriched_diary.csv")


if __name__ == "__main__":
    main()
