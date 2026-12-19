import time
import unicodedata

import requests


class MetadataError(Exception):
    pass


def title_key(title):
    return "".join(c for c in unicodedata.normalize("NFKD", title).casefold() if c.isalnum())


def fetch_movie_metadata(title, year, api_key):
    def get(path, **params):
        for attempt in range(3):
            try:
                response = requests.get(
                    f"https://api.themoviedb.org/3/{path}",
                    params={"api_key": api_key, **params}, timeout=(5, 15),
                )
                if response.status_code in (401, 403):
                    raise MetadataError("Movie details are temporarily unavailable because the app's TMDB key needs attention.")
                if response.status_code == 429 or response.status_code >= 500:
                    if attempt < 2:
                        time.sleep(2 ** attempt)
                        continue
                response.raise_for_status()
                return response.json()
            except (requests.RequestException, ValueError):
                if attempt == 2:
                    raise MetadataError("TMDB isn't responding right now. Your diary is still available; retry movie details in a moment.") from None
                time.sleep(2 ** attempt)
        raise MetadataError("Movie details are temporarily unavailable.")

    results = get("search/movie", query=title).get("results", [])
    matches = []
    for result in results:
        date = result.get("release_date", "")
        if not date[:4].isdigit() or abs(int(date[:4]) - year) > 1:
            continue
        names = [result.get("title", ""), result.get("original_title", "")]
        if any(title_key(name) == title_key(title) for name in names):
            matches.append(result)
    if not matches:
        return {}
    best = min(matches, key=lambda movie: abs(int(movie["release_date"][:4]) - year))
    details = get(f"movie/{best['id']}")
    poster = details.get("poster_path")
    return {
        "Runtime": details.get("runtime") or None,
        "Genres": ", ".join(g["name"] for g in details.get("genres", [])) or None,
        "Poster_URL": f"https://image.tmdb.org/t/p/w500{poster}" if poster else None,
        "TMDB_Rating": details.get("vote_average"),
        "Language": details.get("original_language"),
    }
