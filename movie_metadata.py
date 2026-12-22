import json
import time
import unicodedata
import zlib
from concurrent.futures import ThreadPoolExecutor
from math import log10
from threading import BoundedSemaphore, Condition, local

import requests
from cachetools import TTLCache, cached


RATED_FIELDS = "credits,recommendations,similar,keywords"
_requests = BoundedSemaphore(4)
_worker = local()
_SEARCH_FIELDS = {"id", "title", "original_title", "release_date", "genre_ids", "popularity", "vote_count", "vote_average"}


def parallel_lookup(function, items):
    with ThreadPoolExecutor(max_workers=4) as pool:
        for start in range(0, len(items), 16):
            yield from pool.map(function, items[start:start + 16])


class MetadataError(Exception):
    pass


class MovieNotFound(MetadataError):
    pass


def title_key(title):
    return "".join(c for c in unicodedata.normalize("NFKD", title).casefold() if c.isalnum())


def tmdb_get(path, api_key, **params):
    return json.loads(zlib.decompress(_cached_response(path, api_key, **params)))


@cached(TTLCache(maxsize=64 * 1024 * 1024, ttl=86400, getsizeof=len), condition=Condition())
def _cached_response(path, api_key, **params):
    if not hasattr(_worker, "session"):
        _worker.session = requests.Session()
    for attempt in range(3):
        try:
            with _requests:
                response = _worker.session.get(
                    f"https://api.themoviedb.org/3/{path}",
                    params={"api_key": api_key, **params}, timeout=(5, 15),
                )
            if response.status_code in (401, 403):
                raise MetadataError("Movie details are temporarily unavailable because the app's TMDB key needs attention.")
            if response.status_code == 404:
                raise MovieNotFound("This title is no longer available on TMDB.")
            response.raise_for_status()
            data = response.json()
            if "credits" in data:
                credits = data["credits"]
                data["credits"] = {
                    "cast": credits.get("cast", [])[:5],
                    "crew": [person for person in credits.get("crew", []) if person.get("job") == "Director"],
                }
            pages = [data] if path == "search/movie" else [data.get("recommendations"), data.get("similar")]
            for page in pages:
                if page and "results" in page:
                    page["results"] = [{k: v for k, v in film.items() if k in _SEARCH_FIELDS} for film in page["results"]]
            return zlib.compress(json.dumps(data).encode(), level=1)
        except (requests.RequestException, ValueError):
            if attempt == 2:
                raise MetadataError("TMDB isn't responding right now. Your diary is still available; retry movie details in a moment.") from None
            time.sleep(2 ** attempt)


def movie_names(movie):
    aliases = movie.get("alternative_titles", {}).get("titles", [])
    titles = [movie.get("title", ""), movie.get("original_title", "")]
    titles.extend(alias.get("title", "") for alias in aliases)
    return {title_key(title) for title in titles if title}


def matching_movies(title, year, results, get):
    nearby = [m for m in results if (m.get("release_date") or "")[:4].isdigit()
              and abs(int(m["release_date"][:4]) - year) <= 1]
    nearby.sort(key=lambda m: abs(int(m["release_date"][:4]) - year))
    name = title_key(title)
    matches = [m for m in nearby if name in movie_names(m)]
    if not matches:
        for movie in nearby[:3]:
            try:
                aliases = get(f"movie/{movie['id']}/alternative_titles")
            except MovieNotFound:
                continue
            if any(title_key(alias.get("title", "")) == name for alias in aliases.get("titles", [])):
                matches.append(movie)
    if len(matches) < 2:
        return matches

    ranked = []
    for movie in matches:
        if not movie.get("runtime"):
            try:
                details = get(f"movie/{movie['id']}", append_to_response=RATED_FIELDS)
            except MovieNotFound:
                continue
            movie = {**movie, "runtime": details.get("runtime")}
        exact = int(movie["release_date"][:4]) == year
        votes = log10(1 + (movie.get("vote_count") or 0))
        popularity = log10(1 + (movie.get("popularity") or 0))
        feature = (movie.get("runtime") or 0) >= 40
        score = 2 * exact + votes + 0.5 * popularity + 0.5 * feature
        ranked.append((score, movie))
    return [movie for _, movie in sorted(ranked, key=lambda pair: pair[0], reverse=True)]


def find_movie(title, year, get):
    results = get("search/movie", query=title).get("results", [])
    matches = matching_movies(title, year, results, get)
    return matches[0] if matches else None


def rated_movie(title, year, get):
    best = find_movie(title, year, get)
    if best is None:
        return {}
    try:
        return get(f"movie/{best['id']}", append_to_response=RATED_FIELDS)
    except MovieNotFound:
        return {}


def fetch_movie_metadata(title, year, api_key):
    details = rated_movie(title, year, lambda path, **params: tmdb_get(path, api_key, **params))
    if not details:
        return {}
    poster = details.get("poster_path")
    return {
        "Runtime": details.get("runtime") or None,
        "Genres": ", ".join(g["name"] for g in details.get("genres", [])) or None,
        "Poster_URL": f"https://image.tmdb.org/t/p/w500{poster}" if poster else None,
        "TMDB_Rating": details.get("vote_average"),
        "Language": details.get("original_language"),
    }
