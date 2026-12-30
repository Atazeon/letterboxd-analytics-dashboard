from datetime import datetime, timezone

from core.recommendations import MODEL, matched_films, predict_rating, rating_history, watched_index, watched_movie


def snapshot(profile, previous, get, now=None):
    now = now or datetime.now(timezone.utc)
    records = dict(previous)
    ratings = {}
    for film, movie in matched_films(profile["rated"], get):
        ratings.setdefault(movie["id"], (movie, film["rating"]))
        key = str(movie["id"])
        entry = records.get(key)
        if entry and "actual" not in entry:
            day = film.get("date", "")
            if day and day > entry["at"][:10] and day <= now.date().isoformat():
                records[key] = {**entry, "actual": film["rating"]}

    history = rating_history(ratings.values())
    if not history:
        return records
    watched = watched_index(profile.get("watched", []))
    watchlist = profile.get("watchlist", [])
    active = set()
    for _, movie in matched_films(watchlist, get):
        key = str(movie["id"])
        active.add(key)
        if key in records or movie["id"] in history or watched_movie(movie, watched):
            continue
        stars = predict_rating(movie, history).stars
        if stars is not None:
            records[key] = {"stars": stars, "at": now.isoformat(), "model": MODEL}
    if len(active) == len(watchlist) and len(ratings) == len(profile["rated"]):
        for key, entry in previous.items():
            if entry["model"] != MODEL and "actual" not in records[key] and key not in active and int(key) not in history:
                records.pop(key)
    return records
