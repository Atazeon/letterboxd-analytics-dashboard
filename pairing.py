from recommendations import rank_movies, recommend, watched_index, watched_movie


def recommend_pair(names, profiles, get, max_age_rating=None, allow_rewatch=False, progress=None):
    report = progress or (lambda message: None)
    pools = []
    for index, (name, profile) in enumerate(zip(names, profiles)):
        other = profiles[1 - index]
        pool = recommend(
            profile, get, candidate_pool=True, partner=other,
            allow_rewatches=allow_rewatch, max_age_rating=max_age_rating,
            progress=lambda message: report(f"{name} · {message}"),
        )
        if "candidates" not in pool:
            return {"movies": [], "notes": [f"{name}: {note}" for note in pool["notes"]]}
        pools.append(pool)

    seen = [watched_index(profile["watched"]) for profile in profiles]
    watchlists = [watched_index(profile["watchlist"]) for profile in profiles]
    combined = {**pools[0]["candidates"], **pools[1]["candidates"]}
    candidates = [
        movie for movie in combined.values()
        if sum(watched_movie(movie, history) for history in seen) <= int(allow_rewatch)
    ]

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

    shared = []
    for movie_id in rankings[0].keys() & rankings[1].keys():
        left, right = (ranked[movie_id] for ranked in rankings)
        reasons = []
        for name, movie in zip(names, (left, right)):
            reason = next((reason for reason in movie["reasons"] if not reason.startswith("Start here.")), None)
            if reason is None:
                break
            reasons.append(f"{name} · {reason}")
        if len(reasons) != 2:
            continue
        both_watchlisted = all(watched_movie(left, watchlist) or movie_id in pool["watchlist_ids"]
                               for watchlist, pool in zip(watchlists, pools))
        if both_watchlisted:
            reasons.insert(0, "On both watchlists.")
        shared.append({**left, "reasons": reasons, "pair_order": (
            min(left["score"], right["score"]), both_watchlisted,
            left["score"] + right["score"], movie_id,
        )})
    shared.sort(key=lambda movie: movie["pair_order"], reverse=True)
    notes = [] if shared else ["No films matched both profiles with these settings. Try a broader age rating or allow one rewatch."]
    return {"movies": shared, "notes": notes}
