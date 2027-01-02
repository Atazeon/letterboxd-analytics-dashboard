import json
import time
import unicodedata
import zlib
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from email.utils import parsedate_to_datetime
from math import log10
from threading import BoundedSemaphore, Condition, local

import requests
from cachetools import TTLCache, cached
from cachetools.keys import hashkey


MATCHER_VERSION = 6
CANDIDATE_FIELDS = "credits,alternative_titles,keywords,release_dates"
RATED_FIELDS = "credits,recommendations,similar,keywords"
_requests = BoundedSemaphore(4)
_worker = local()
_persistent = None
_retry_at = 0.0
_retry_lock = Condition()


def use_movie_cache(cache):
    global _persistent
    _persistent = cache


def flush_movies():
    if _persistent:
        _persistent.flush()


def retry_delay(value, fallback):
    try:
        return max(0, int(value))
    except (ValueError, TypeError):
        try:
            return max(0, parsedate_to_datetime(value).timestamp() - time.time())
        except (ValueError, TypeError, OverflowError):
            return fallback


_SEARCH_FIELDS = {"id", "title", "original_title", "release_date", "genre_ids", "popularity", "vote_count", "vote_average"}


def _start_worker():
    _worker.lookup = True


_pool = ThreadPoolExecutor(max_workers=4, initializer=_start_worker)


def parallel_lookup(function, items):
    if getattr(_worker, "lookup", False):
        yield from map(function, items)
        return
    pending, ready = {}, {}
    first = submitted = 0
    try:
        while first < len(items):
            while submitted < min(len(items), first + 16) and len(pending) < 4:
                pending[_pool.submit(function, items[submitted])] = submitted
                submitted += 1
            done, _ = wait(pending, return_when=FIRST_COMPLETED)
            for future in done:
                ready[pending.pop(future)] = future
            while first in ready:
                yield ready.pop(first).result()
                first += 1
    finally:
        for future in pending:
            future.cancel()


class MetadataError(Exception):
    pass


class MovieNotFound(MetadataError):
    pass


def title_key(title):
    return "".join(c for c in unicodedata.normalize("NFKD", title).casefold() if c.isalnum())


def tmdb_get(path, api_key, **params):
    bundle = params.get("append_to_response") == CANDIDATE_FIELDS + ",watch/providers"
    if bundle:
        params["append_to_response"] = CANDIDATE_FIELDS
    listings = path.startswith("watch/providers/") or path.endswith("/watch/providers")
    hour = int(time.time() // 3600) if listings else None
    data = json.loads(zlib.decompress(_cached_response(path, api_key, hour, bundle=bundle, **params)))
    if bundle:
        data["watch/providers"] = tmdb_get(f"{path}/watch/providers", api_key)
    return data


_responses = TTLCache(maxsize=64 * 1024 * 1024, ttl=86400, getsizeof=len)
_response_lock = Condition()


@cached(_responses, key=lambda *args, bundle=False, **params: hashkey(*args, **params), condition=_response_lock)
def _cached_response(path, api_key, hour, *, bundle=False, **params):
    global _retry_at
    kind, _, identifier = path.partition("/")
    cache_id = None
    if _persistent and identifier.isdigit():
        if kind == "movie" and params == {"append_to_response": RATED_FIELDS}:
            cache_id = int(identifier)
        elif kind == "movie" and params == {"append_to_response": CANDIDATE_FIELDS}:
            cache_id = -2 * int(identifier)
        elif kind == "collection" and not params:
            cache_id = -2 * int(identifier) - 1
    if cache_id is not None:
        payload = _persistent.take(cache_id)
        if payload and payload.startswith(b"cast2:"):
            return payload.removeprefix(b"cast2:")
    if bundle:
        params["append_to_response"] += ",watch/providers"
    if not hasattr(_worker, "session"):
        _worker.session = requests.Session()
    for attempt in range(3):
        try:
            with _requests:
                while True:
                    with _retry_lock:
                        wait = _retry_at - time.monotonic()
                    if wait <= 0:
                        break
                    if wait > 5:
                        raise MetadataError("TMDB is busy. Try the missing films again later.")
                    time.sleep(wait)
                response = _worker.session.get(
                    f"https://api.themoviedb.org/3/{path}",
                    params={"api_key": api_key, **params}, timeout=(5, 15),
                )
                if response.status_code in (429, 503):
                    delay = retry_delay(response.headers.get("Retry-After"), 2 ** attempt)
                    with _retry_lock:
                        _retry_at = max(_retry_at, time.monotonic() + delay)
                    if attempt == 2 or delay > 5:
                        raise MetadataError("TMDB is busy. Try the missing films again later.")
                    continue
            if response.status_code in (401, 403):
                raise MetadataError("Film details are temporarily unavailable because the app's TMDB key needs attention.")
            if response.status_code == 404:
                raise MovieNotFound("This title is no longer available on TMDB.")
            response.raise_for_status()
            data = response.json()
            if bundle and "watch/providers" in data:
                providers = zlib.compress(json.dumps(data.pop("watch/providers")).encode(), level=1)
                with _response_lock:
                    _responses[hashkey(f"{path}/watch/providers", api_key, int(time.time() // 3600))] = providers
            if "credits" in data:
                credits = data["credits"]
                data["credits"] = {
                    "cast": [{"id": p["id"], "name": p["name"]} for p in credits.get("cast", []) if p.get("id") and p.get("name")],
                    "crew": [person for person in credits.get("crew", []) if person.get("job") == "Director"],
                }
            pages = [data] if path == "search/movie" else [data.get("recommendations"), data.get("similar")]
            for page in pages:
                if page and "results" in page:
                    page["results"] = [{k: v for k, v in film.items() if k in _SEARCH_FIELDS} for film in page["results"]]
            payload = zlib.compress(json.dumps(data).encode(), level=1)
            if cache_id is not None:
                _persistent.queue(cache_id, b"cast2:" + payload)
            return payload
        except (requests.RequestException, ValueError):
            if attempt == 2:
                raise MetadataError("TMDB isn't responding right now. Your diary is still available; retry film details in a moment.") from None
            time.sleep(2 ** attempt)


def movie_names(movie):
    aliases = (movie.get("alternative_titles") or {}).get("titles") or []
    titles = [movie.get("title", ""), movie.get("original_title", "")]
    titles.extend(alias.get("title", "") for alias in aliases)
    return {title_key(title) for title in titles if title}


def matching_movies(title, year, results, get):
    nearby = [m for m in results if m.get("id") is not None and m.get("media_type", "movie") == "movie" and (m.get("release_date") or "")[:4].isdigit()
              and abs(int(m["release_date"][:4]) - year) <= 1]
    nearby.sort(key=lambda m: abs(int(m["release_date"][:4]) - year))
    name = title_key(title)
    if not name:
        return []
    matches = [m for m in nearby if name in movie_names(m)]
    if not any(int(m["release_date"][:4]) == year for m in matches):
        for movie in nearby:
            if matches and int(movie["release_date"][:4]) != year:
                break
            try:
                aliases = get(f"movie/{movie['id']}/alternative_titles")
            except MovieNotFound:
                continue
            if any(title_key(alias.get("title") or "") == name for alias in aliases.get("titles", [])):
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
        ranked.append(((exact and feature, score), movie))
    return [movie for _, movie in sorted(ranked, key=lambda pair: pair[0], reverse=True)]


def film_key(title, year):
    return f"{title_key(title)}:{year}"


def apply_matches(profile, matches):
    for group in ("watched", "rated", "watchlist"):
        for film in profile.get(group, []):
            key = film_key(film["title"], film["year"])
            if key in matches:
                film["tmdb_id"] = matches[key]
            else:
                film.pop("tmdb_id", None)


def find_movie(title, year, get, movie_id=None):
    if movie_id:
        movie = get(f"movie/{movie_id}", append_to_response=RATED_FIELDS)
        return {**movie, "genre_ids": [g["id"] for g in movie.get("genres", [])]}
    results = get("search/movie", query=title).get("results", [])
    matches = matching_movies(title, year, results, get)
    if not matches:
        return None
    best = matches[0]
    reason = ""
    if len(matches) > 1:
        reason = "Multiple candidates"
    elif int(best["release_date"][:4]) != year:
        reason = "Release year differs"
    elif title_key(title) not in movie_names(best):
        reason = "Alternate title"
    return {**best, "review_reason": reason}


def rated_movie(title, year, get, movie_id=None):
    best = {"id": movie_id} if movie_id else find_movie(title, year, get)
    if best is None:
        return {}
    try:
        details = get(f"movie/{best['id']}", append_to_response=RATED_FIELDS)
        if not details:
            return {}
        reason = best.get("review_reason", "")
        if not movie_id and 0 < (details.get("runtime") or 0) < 40:
            reason = reason or "Short film"
        if not movie_id and (details.get("runtime") or 0) >= 240:
            reason = reason or "Long runtime · check for a series"
        return {**details, "review_reason": reason}
    except MovieNotFound:
        return {}


@cached(TTLCache(maxsize=4096, ttl=86400), condition=Condition())
def fetch_movie_metadata(title, year, api_key, movie_id=None):
    details = rated_movie(title, year, lambda path, **params: tmdb_get(path, api_key, **params), movie_id)
    if not details:
        return {}
    poster = details.get("poster_path")
    return {
        "Review": details["review_reason"],
        "TMDB_ID": details.get("id"),
        "Release": details.get("release_date"),
        "Popularity": details.get("popularity"),
        "Directors": json.dumps({str(p["id"]): p["name"] for p in details.get("credits", {}).get("crew", [])
                                 if p.get("job") == "Director" and p.get("id")}, ensure_ascii=False),
        "Actors": json.dumps({str(p["id"]): p["name"] for p in details.get("credits", {}).get("cast", [])
                              if p.get("id") and p.get("name")}, ensure_ascii=False),
        "Keywords": json.dumps([k["name"] for k in details.get("keywords", {}).get("keywords", []) if k.get("name")], ensure_ascii=False),
        "Countries": ",".join(c["iso_3166_1"] for c in details.get("production_countries", []) if c.get("iso_3166_1")) or None,
        "Runtime": details.get("runtime") or None,
        "Genres": ", ".join(g["name"] for g in details.get("genres", [])) or None,
        "Film_URL": f"https://letterboxd.com/tmdb/{details['id']}" if details.get("id") else None,
        "Poster_URL": f"https://image.tmdb.org/t/p/w500{poster}" if poster else None,
        "Votes": details.get("vote_count"),
        "Collection": (details.get("belongs_to_collection") or {}).get("id"),
        "TMDB_Rating": details.get("vote_average"),
        "Language": details.get("original_language"),
    }
