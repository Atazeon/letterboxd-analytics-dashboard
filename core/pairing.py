from core.movie_metadata import title_key
from core.recommendations import excluded_content, candidate_pools, predict_rating, rank_movies, watched_index, watched_movie


def compatible(left, right):
    return not (left.get("tmdb_id") and right.get("tmdb_id")) or left["tmdb_id"] == right["tmdb_id"]


def compare_ratings(profiles):
    left, right = [
        {(title_key(film["title"]), film["year"]): film for film in profile["rated"]}
        for profile in profiles
    ]
    common = sorted(key for key in left.keys() & right.keys() if compatible(left[key], right[key]))
    if not common:
        return None, [], []
    rows = [
        (f"{left[key]['title']} ({key[1]})", left[key]["rating"], right[key]["rating"])
        for key in common
    ]
    gaps = [abs(first - second) for _, first, second in rows]
    score = round(100 * (1 - sum(gaps) / (4.5 * len(rows))))
    favorites, disagreements = [], []
    for row, gap in zip(rows, gaps):
        if min(row[1:]) >= 4:
            favorites.append(row)
        elif gap > 0:
            disagreements.append(row)
    favorites.sort(key=lambda row: sum(row[1:]), reverse=True)
    disagreements.sort(key=lambda row: abs(row[1] - row[2]), reverse=True)
    return (score, len(rows)), favorites, disagreements[:5]


def group_highlights(profiles, shared_count):
    watched = []
    ratings = {}
    for profile in profiles:
        watched.append({(title_key(f["title"]), f["year"]) for f in profile["watched"]})
        for film in profile["rated"]:
            key = title_key(film["title"]), film["year"]
            ratings.setdefault(key, []).append(film)
    rows = [("Different films watched", f"{len(set.union(*watched)):,}"),
            ("Watched by everyone", f"{len(set.intersection(*watched)):,}"),
            ("On everyone's watchlist and unseen", f"{shared_count:,}")]
    common = []
    for films in ratings.values():
        if len(films) != len(profiles) or len({f.get("tmdb_id") for f in films if f.get("tmdb_id")}) > 1:
            continue
        stars = [f["rating"] for f in films]
        common.append((sum(stars) / len(stars), max(stars) - min(stars), films[0]["title"]))
    if common:
        best = max(common, key=lambda item: (item[0], -item[1]))
        rows.append(("Highest group average", f"{best[2]} · {best[0]:.2f} stars"))
        split = max((item for item in common if item != best), key=lambda item: item[1], default=None)
        if split and split[1]:
            rows.append(("Biggest disagreement", f"{split[2]} · {split[1]:g} stars apart"))
    else:
        stars = [f["rating"] for films in ratings.values() for f in films]
        if stars:
            rows.append(("Average across all ratings", f"{sum(stars) / len(stars):.2f} stars"))
            rows.append(("Five-star ratings", f"{stars.count(5):,}"))
    return rows


def shared_unwatched(profiles):
    watchlists = [
        {(title_key(film["title"]), film["year"]): film for film in profile["watchlist"]}
        for profile in profiles
    ]
    seen = watched_index([film for profile in profiles for film in profile["watched"]])
    shared = []
    for key, film in watchlists[0].items():
        if key in seen or not all(key in items for items in watchlists):
            continue
        ids = {items[key]["tmdb_id"] for items in watchlists if items[key].get("tmdb_id")}
        if len(ids) <= 1 and not ids.intersection(seen):
            shared.append(film)
    return shared


def recommend_pair(names, profiles, get, max_age_rating=None, allow_rewatch=False, progress=None, streaming_region=None, mood=None, cache=None, excluded=()):
    report = progress or (lambda message, *counts: None)
    shared_keys = {(title_key(f["title"]), f["year"]) for f in shared_unwatched(profiles)}
    seen = [watched_index(profile["watched"]) for profile in profiles]
    pools = candidate_pools(profiles, get, report, cache, streaming_region, candidate_pool=True,
                            group_seen=seen, allow_rewatches=allow_rewatch, priority_watchlist=shared_keys, mood=mood)
    for name, pool in zip(names, pools):
        if "notes" in pool:
            return {"movies": [], "notes": [f"{name}: {note}" for note in pool["notes"]]}

    watchlists = [watched_index(profile["watchlist"]) for profile in profiles]
    combined = {key: movie for pool in pools for key, movie in pool["candidates"].items()}
    candidates = [
        movie for movie in combined.values()
        if not excluded_content(movie, excluded) and sum(watched_movie(movie, history) for history in seen) <= int(allow_rewatch)
    ]

    report("Ranking films for everyone", 0, len(profiles) + 1)
    rankings = []
    for pool, watchlist in zip(pools, watchlists):
        watchlist_ids = pool["watchlist_ids"] | {
            movie["id"] for movie in candidates if watched_movie(movie, watchlist)
        }
        ranked = rank_movies(
            candidates, pool["ratings"], pool["mean"], pool["sources"], watchlist_ids, set(),
            allow_rewatches=True, max_age_rating=max_age_rating, diversify=False,
            limit=len(candidates),
        )
        rankings.append({movie["id"]: movie for movie in ranked})

        report("Ranking films for everyone", len(rankings), len(profiles) + 1)
    histories = {name: pool["history"] for name, pool in zip(names, pools)}
    shared = []
    for movie_id in set.intersection(*(set(ranked) for ranked in rankings)):
        matches = [ranked[movie_id] for ranked in rankings]
        movie = matches[0]
        reasons = []
        for name, match in zip(names, matches):
            reason = next((r for r in match["reasons"] if not r.startswith("Start here.")), None)
            if reason:
                reasons.append(f"{name} · {reason}")
        if len(reasons) != len(names):
            continue
        everyone_saved = all(watched_movie(movie, watchlist) or movie_id in pool["watchlist_ids"]
                             for watchlist, pool in zip(watchlists, pools))
        shared_unseen = everyone_saved and not any(watched_movie(movie, history) for history in seen)
        if everyone_saved:
            reasons.insert(0, "On both watchlists." if len(names) == 2 else "On everyone’s watchlist.")
        scores = [match["score"] for match in matches]
        preferences = scores
        order = (shared_unseen, min(scores), everyone_saved, sum(scores), movie_id)
        if len(names) > 2:
            predictions = movie["predictions"]
            for name, history in histories.items():
                if name not in predictions:
                    predictions[name] = predict_rating(movie, history)
            stars = [predictions[name].stars or 0 for name in names]
            preferences = stars
            order = (shared_unseen, min(stars), sum(stars), min(scores), movie_id)
        best = max(preferences)
        favored = tuple(name for name, value in zip(names, preferences) if value == best)
        shared.append({**movie, "favored": favored if len(favored) < len(names) else (),
                       "group_floor": min(preferences) if len(names) > 2 else 0,
                       "support_count": min(m["support_count"] for m in matches),
                       "reasons": reasons, "shared_unseen": shared_unseen, "pair_order": order})
    shared.sort(key=lambda movie: movie["pair_order"], reverse=True)
    report("Ranking films for everyone", len(profiles) + 1, len(profiles) + 1)
    notes = [] if shared else ["No films matched everyone. Try a different mood, age rating or rewatch setting."]
    return {"movies": shared, "notes": notes, "histories": histories}
