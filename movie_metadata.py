import time
import unicodedata

import requests


class MetadataError(Exception):
    pass


class MovieNotFound(MetadataError):
    pass


def title_key(title):
    return "".join(c for c in unicodedata.normalize("NFKD", title).casefold() if c.isalnum())


def tmdb_get(path, api_key, **params):
    for attempt in range(3):
        try:
            response = requests.get(
                f"https://api.themoviedb.org/3/{path}",
                params={"api_key": api_key, **params}, timeout=(5, 15),
            )
            if response.status_code in (401, 403):
                raise MetadataError("Movie details are temporarily unavailable because the app's TMDB key needs attention.")
            if response.status_code == 404:
                raise MovieNotFound("This title is no longer available on TMDB.")
            response.raise_for_status()
            return response.json()
        except (requests.RequestException, ValueError):
            if attempt == 2:
                raise MetadataError("TMDB isn't responding right now. Your diary is still available; retry movie details in a moment.") from None
            time.sleep(2 ** attempt)


def movie_names(movie):
    aliases = movie.get("alternative_titles", {}).get("titles", [])
    titles = [movie.get("title", ""), movie.get("original_title", "")]
    titles.extend(alias.get("title", "") for alias in aliases)
    return {title_key(title) for title in titles if title}


def find_movie(title, year, get):
    results = get("search/movie", query=title).get("results", [])
    nearby = [movie for movie in results if movie.get("release_date", "")[:4].isdigit() and abs(int(movie["release_date"][:4]) - year) <= 1]
    nearby.sort(key=lambda movie: abs(int(movie["release_date"][:4]) - year))
    normalized_title = title_key(title)
    for movie in nearby:
        if normalized_title in movie_names(movie):
            return movie
    for movie in nearby[:3]:
        try:
            aliases = get(f"movie/{movie['id']}/alternative_titles")
        except MovieNotFound:
            continue
        if any(title_key(alias.get("title", "")) == normalized_title for alias in aliases.get("titles", [])):
            return movie
    return None


def fetch_movie_metadata(title, year, api_key):
    best = find_movie(title, year, lambda path, **params: tmdb_get(path, api_key, **params))
    if best is None:
        return {}
    try:
        details = tmdb_get(f"movie/{best['id']}", api_key)
    except MovieNotFound:
        return {}
    poster = details.get("poster_path")
    return {
        "Runtime": details.get("runtime") or None,
        "Genres": ", ".join(g["name"] for g in details.get("genres", [])) or None,
        "Poster_URL": f"https://image.tmdb.org/t/p/w500{poster}" if poster else None,
        "TMDB_Rating": details.get("vote_average"),
        "Language": details.get("original_language"),
    }
