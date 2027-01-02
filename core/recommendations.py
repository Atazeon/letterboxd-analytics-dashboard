import random
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from math import log10
from threading import Condition
from time import monotonic, time
from typing import NamedTuple

from cachetools import TTLCache, cached

from core.movie_metadata import CANDIDATE_FIELDS, MetadataError, MovieNotFound, find_movie, movie_names, parallel_lookup, rated_movie, title_key


MODEL = "keywords-genres-v2"
_watchlist_lock = Condition()
_profile_pool = ThreadPoolExecutor(max_workers=4)


def traits(movie):
    groups = {group: dict(values) for group, values in features(movie).items()
              if group in ("directors", "cast", "genres")}
    groups["keywords"] = {k["id"] for k in movie.get("keywords", {}).get("keywords", [])}
    return groups


def community_rating(movie):
    score = movie.get("vote_average")
    if (movie.get("vote_count") or 0) >= 50 and score and 0 < score <= 10:
        return score / 2
    return None


def matched_films(films, get, failures=None, report=None):
    def resolve(film):
        try:
            return rated_movie(film["title"], film["year"], get, film.get("tmdb_id"))
        except MetadataError as error:
            if failures is None:
                raise
            failures.append(error)
            return None

    for index, (film, movie) in enumerate(zip(films, parallel_lookup(resolve, films)), 1):
        if report and (index == 1 or index % 10 == 0 or index == len(films)):
            report("Comparing ratings", index, len(films))
        if movie:
            yield film, movie


class RatingHistory(dict):
    incomplete = False


def rating_history(rated_movies):
    history = RatingHistory()
    for movie, rating in rated_movies:
        if movie:
            history.setdefault(movie["id"], (movie["title"], rating, traits(movie), community_rating(movie)))
    return history


def rating_label(stars, estimated_range=""):
    return estimated_range or (f"{stars:.1f} ★" if stars is not None else "")


class Prediction(NamedTuple):
    stars: float | None
    reasons: list[str]
    related: int
    strong: int = 0

    @property
    def confidence(self):
        return confidence(self.related, self.strong)

    @property
    def label(self):
        return rating_label(self.stars, self.estimated_range)

    @property
    def estimated_range(self):
        if self.stars is None or self.confidence != "Limited":
            return ""
        return f"{max(0.5, self.stars - 0.5):g}–{min(5, self.stars + 0.5):g} ★"


def watchlist_index(history):
    index = defaultdict(set)
    rating_sum = difference_sum = samples = 0
    for position, (_, rating, other, community) in enumerate(history.values()):
        rating_sum += rating
        if community is not None:
            difference_sum += rating - community
            samples += 1
        for group, values in other.items():
            for key in values:
                index[group, key].add(position)
    return index, list(history.items()), rating_sum, difference_sum, samples


def predict_rating(movie, history, prepared=None):
    target = traits(movie)
    total = weighted_ratings = 0
    count = 0
    strong = 0
    if movie["id"] in history:
        prepared = None
    if prepared:
        index, items, rating_sum, difference_sum, samples = prepared
        positions = set().union(*(index.get((group, key), ()) for group, values in target.items() for key in values))
        entries = (items[i] for i in sorted(positions))
    else:
        entries = history.items()
        rating_sum = difference_sum = samples = 0
    theme_weight = theme_difference = 0
    closest = None
    reasons = []
    for identifier, (title, rating, other, community) in entries:
        if identifier == movie["id"]:
            reasons.append(f"You rated this film {rating:g} ★. That rating is excluded from the prediction.")
            continue
        if not prepared:
            rating_sum += rating
        shared = {group: target[group].keys() & other[group].keys() for group in ("directors", "cast", "genres")}
        genres = target["genres"].keys() | other["genres"].keys()
        genre_overlap = len(shared["genres"]) / max(1, len(genres))
        if community is not None:
            difference = rating - community
            if not prepared:
                difference_sum += difference
                samples += 1
            common = target["keywords"] & other["keywords"]
            if common:
                overlap = len(common) / len(target["keywords"] | other["keywords"])
                weight = 4 * overlap * (1 + genre_overlap)
                theme_difference += weight * difference
                theme_weight += weight
        if not any(shared.values()):
            continue
        weight = genre_overlap ** 2
        weight += 3 * bool(shared["directors"]) + 1.5 * len(shared["cast"])
        count += 1
        strong += bool(shared["directors"] or shared["cast"] or len(shared["genres"]) >= 2)
        total += weight
        weighted_ratings += weight * rating
        if closest is None or weight > closest[0]:
            group = next(key for key in ("directors", "cast", "genres") if shared[key])
            names = ", ".join(sorted(target[group][key] for key in shared[group]))
            link = {"directors": "Directed by", "cast": "Featuring", "genres": "Shared genres"}[group]
            closest = weight, f"{link} {names} · You rated {title} {rating:g} ★."
    if not count:
        if not history:
            return Prediction(None, ["No ratings matched TMDB yet. A prediction needs ratings for other films."], 0)
        return Prediction(None, reasons + ["No other rated films share a director, lead cast member or genre with this film yet."], 0)
    average = rating_sum / (len(history) - (movie["id"] in history))
    estimate = (weighted_ratings + 2 * average) / (total + 2)
    community = community_rating(movie)
    usual_gap = difference_sum / samples if samples else 0
    if community is not None and samples >= 5:
        adjusted = community + usual_gap
        estimate = 0.2 * estimate + 0.8 * min(5, max(0.5, adjusted))
        reasons.append("Uses TMDB’s average adjusted for how you usually rate films.")
    if theme_weight:
        estimate += (theme_difference - theme_weight * usual_gap) / (theme_weight + 5)
    prediction = round(min(5, max(0.5, estimate)), 1)
    noun = "film" if count == 1 else "films"
    reasons.append(closest[1])
    reasons.append(f"{confidence(count, strong)} confidence based on {count} related {noun}.")
    return Prediction(prediction, reasons, count, strong)


def rank_watchlist(watchlist, history, get, previous=()):
    prepared = watchlist_index(history)

    def score(film):
        failed = False
        try:
            movie = rated_movie(film["title"], film["year"], get, film.get("tmdb_id"))
        except MetadataError:
            failed = True
            movie = None
        prediction = predict_rating(movie, history, prepared) if movie else None
        return {
            "retry": film if failed else None,
            "runtime": movie.get("runtime") if movie else None,
            "key": (title_key(film["title"]), film["year"]),
            "id": movie.get("id") if movie else None,
            "poster": movie.get("poster_path") if movie else None,
            "Film": f"{film['title']} ({film['year']})",
            "Predicted rating": prediction.stars if prediction else None,
            "Estimated range": prediction.estimated_range if prediction else "",
        }

    rows = [row for row in previous if not row.get("retry")]
    rows.extend(parallel_lookup(score, watchlist))
    return sorted(rows, key=lambda row: row["Predicted rating"] or 0, reverse=True)


def resolve_movie(film, get):
    return find_movie(film["title"], film["year"], get, film.get("tmdb_id"))


def watched_index(watched):
    keys = set()
    for film in watched:
        if film.get("tmdb_id"):
            keys.add(film["tmdb_id"])
        else:
            keys.add((title_key(film["title"]), film["year"]))
    return keys


def watched_movie(movie, watched):
    keys = watched if isinstance(watched, set) else watched_index(watched)
    if movie.get("id") in keys:
        return True
    release = movie.get("release_date") or ""
    if not release[:4].isdigit():
        return False
    names = movie_names(movie)
    year = int(release[:4])
    if any((name, year) in keys for name in names):
        return True
    aliases = names - {title_key(movie.get("title") or "")}
    return any((name, year + offset) in keys for name in aliases for offset in (-1, 1))


def export_film_seen(film, seen):
    if film.get("tmdb_id"):
        return film["tmdb_id"] in seen
    return (title_key(film["title"]), film["year"]) in seen


def features(movie):
    credits = movie.get("credits", {})
    return {
        "genres": [(item["id"], item["name"]) for item in movie.get("genres", [])],
        "directors": [(item["id"], item["name"]) for item in credits.get("crew", []) if item.get("job") == "Director"],
        "cast": [(item["id"], item["name"]) for item in credits.get("cast", [])[:5]],
        "languages": [(movie["original_language"], movie["original_language"])] if movie.get("original_language") else [],
        "decades": [(int(movie["release_date"][:4]) // 10 * 10, "")] if (movie.get("release_date") or "")[:4].isdigit() else [],
    }


TV_COLLECTIONS = {
    19387: "The X-Files", 87359: "Mission: Impossible", 925155: "Demon Slayer",
    1529614: "Jujutsu Kaisen", 96850: "Neon Genesis Evangelion", 1554359: "The Simpsons",
    275402: "SpongeBob", 925006: "Downton Abbey", 151: "Star Trek", 115575: "Star Trek",
    50457: "Sex and the City", 37139: "The Naked Gun", 747168: "Borat",
}
TV_SPINOFFS = {
    16320: "Serenity", 11299: "Cowboy Bebop", 1923: "Twin Peaks", 504827: "Bob’s Burgers",
    413594: "Sword Art Online", 12903: "Scooby-Doo", 151535: "Scooby-Doo", 14787: "Tom and Jerry",
}


EXCLUSIONS = ("Concert films", "Stand-up specials", "Documentaries", "Short films")


def excluded_content(movie, excluded):
    if not excluded:
        return False
    tags = {k.get("name", "").casefold() for k in movie.get("keywords", {}).get("keywords", [])}
    return bool(
        ("Concert films" in excluded and tags & {"concert", "live concert", "concert film", "concert movie"})
        or ("Stand-up specials" in excluded and tags & {"stand-up comedy", "stand-up", "stand up comedy", "stand-up special"})
        or ("Documentaries" in excluded and any(g["id"] == 99 for g in movie.get("genres", [])))
        or ("Short films" in excluded and ("short film" in tags or 0 < (movie.get("runtime") or 0) < 40))
    )


def based_on_tv(movie):
    if movie.get("id") in TV_SPINOFFS or (movie.get("belongs_to_collection") or {}).get("id") in TV_COLLECTIONS:
        return True
    for keyword in movie.get("keywords", {}).get("keywords", []):
        tag = keyword.get("name", "").casefold().replace("television", "tv").replace("spin-off", "spinoff")
        if keyword.get("id") == 269769 or tag in {
            "based on tv series", "based on tv show", "based on a tv series", "based on a tv show",
            "tv spinoff", "tv series spinoff", "spinoff of tv series", "continuation of tv series",
        }:
            return True
    return False


def discovery_eligible(movie, *, music=False):
    if movie.get("adult") or based_on_tv(movie) or excluded_content(movie, ("Short films",)):
        return False
    tags = {k.get("name", "").casefold() for k in movie.get("keywords", {}).get("keywords", [])}
    if tags & {"compilation", "compilation film", "anthology", "anthology film", "short compilation"}:
        return False
    text = (movie.get("title", "") + " " + (movie.get("overview") or "")).casefold()
    if any(term in text for term in ("compilation of short", "collection of short films", "short film compilation", "anthology of short")):
        return False
    genres = {g["id"] for g in movie.get("genres", [])}
    return music or 99 not in genres or (10402 not in genres and not excluded_content(movie, ("Concert films",)))


def is_superhero_movie(movie):
    keywords = movie.get("keywords", {}).get("keywords", [])
    if any("superhero" in item["name"].casefold() for item in keywords):
        return True
    studios = {"marvel studios", "marvel entertainment", "marvel enterprises",
               "marvel animation", "dc comics", "dc entertainment", "dc studios"}
    return any(company["name"].casefold() in studios for company in movie.get("production_companies", []))


MOODS = {
    "Comforting": ({10751, 10749, 16}, {27, 28, 53, 80, 10752, 9648, 12},
                   {"slice of life", "cozy", "heartwarming", "small town", "baking", "cooking", "gentle"}),
    "Feel-good": ({35, 10751, 10402}, {27, 28, 53, 80, 10752, 9648}, {"feel-good", "uplifting", "heartwarming"}),
    "Suspenseful": ({53, 9648, 27}, {35, 10751}, {"suspense", "tension", "psychological thriller"}),
    "Emotional": ({18, 10749}, {28, 27, 53, 80}, {"grief", "loss", "tearjerker", "coming of age"}),
    "Mind-bending": ({878, 9648}, {10751, 35, 28}, {"time loop", "time travel", "parallel universe", "mind bending", "plot twist"}),
}


def matches_mood(movie, mood):
    if not mood:
        return True
    include, exclude, terms = MOODS[mood]
    genres = {g["id"] for g in movie.get("genres", [])}
    keywords = {k["name"].casefold() for k in movie.get("keywords", {}).get("keywords", [])}
    if mood in ("Feel-good", "Comforting") and (is_superhero_movie(movie) or keywords & {"dark comedy", "black comedy", "tragedy"}):
        return False
    if mood == "Comforting":
        if genres & exclude or keywords & {"violence", "murder", "death", "grief", "revenge", "bullying"}:
            return False
        return bool(terms & keywords or (10751 in genres and genres & {16, 35}))
    return bool(terms & keywords or (genres & include and not genres & exclude))


AGE_RATINGS = ("G / PG", "PG-13", "R / NC-17")

RATING_GROUPS = {
    "US": (("G", "PG", "TV-Y", "TV-Y7", "TV-Y7-FV", "TV-G", "TV-PG"),
           ("PG-13", "TV-14"), ("R", "TV-MA"), ("NC-17",)),
    "GB": (("U", "PG"), ("12", "12A"), ("15",), ("18", "R18")),
    "AU": (("G", "PG"), (), ("M", "MA15+", "MA 15+"), ("R18+", "R 18+", "X18+")),
    "CA": (("G", "PG"), ("14A", "13+"), ("18A", "16+"), ("R", "18+")),
}

RATING_TIERS = {
    (region, label): min(tier, 2)
    for region, groups in RATING_GROUPS.items()
    for tier, labels in enumerate(groups)
    for label in labels
}


def movie_age_rating(movie):
    matches = []
    for region in movie.get("release_dates", {}).get("results", []):
        country = region["iso_3166_1"]
        for release in region["release_dates"]:
            label = release.get("certification", "").strip().upper()
            tier = RATING_TIERS.get((country, label))
            if tier is not None:
                matches.append((tier, country, label))
    if not matches:
        return None, None
    domestic = [match for match in matches if match[1] == "US"]
    tier, country, label = max(domestic or matches)
    return tier, label if country == "US" else f"{label} ({country})"


def taste_weight(rating, mean_rating):
    difference = rating - mean_rating
    if rating >= max(3, mean_rating):
        return max(difference, 0.5)
    return min(difference, 0)


def community_quality(movie):
    votes = max(0, movie.get("vote_count", 0))
    return (movie.get("vote_average", 0) * votes + 6.5 * 500) / (votes + 500)


def rank_movies(candidates, rated_movies, mean_rating, source_links, watchlist_ids, watched, allow_rewatches=False, today=None, limit=12, max_age_rating=None, diversify=True, explore=False):
    today = today or date.today()
    watched = watched if isinstance(watched, set) else watched_index(watched)
    affinity = defaultdict(lambda: defaultdict(float))
    support = defaultdict(Counter)
    evidence = defaultdict(lambda: defaultdict(list))
    related = defaultdict(set)
    for movie, rating in rated_movies:
        weight = taste_weight(rating, mean_rating)
        for group, values in features(movie).items():
            for key, _ in values:
                affinity[group][key] += weight
                support[group][key] += 1
                if group in ("genres", "directors", "cast"):
                    related[group, key].add(movie["id"])
                if weight > 0:
                    evidence[group][key].append((rating, movie["title"]))
    group_weights = {"genres": 1.2, "directors": 2.5, "cast": 0.8, "languages": 0.1, "decades": 0.2}
    for group, weights in affinity.items():
        for key in weights:
            weights[key] /= support[group][key] + 2
    ranked = []
    for movie in candidates:
        release = movie.get("release_date", "")
        try:
            release_day = date.fromisoformat(release or "")
        except ValueError:
            continue
        if not discovery_eligible(movie) or release_day > today or (not allow_rewatches and watched_movie(movie, watched)):
            continue
        rating_tier, age_rating = movie_age_rating(movie)
        if max_age_rating and (rating_tier is None or rating_tier > AGE_RATINGS.index(max_age_rating)):
            continue
        score = 0
        reasons = []
        if movie.get("series_starter"):
            reasons.append("Start here. This is the first film in the series.")
        movie_features = features(movie)
        for group, values in movie_features.items():
            score += group_weights[group] * sum(affinity[group].get(key, 0) for key, _ in values) / max(1, len(values))
        for group, role in (("directors", "directed by"), ("cast", "featuring")):
            matches = [
                (affinity[group][key], key, name) for key, name in movie_features[group]
                if key in evidence[group] and affinity[group][key] > 0
            ]
            if matches:
                _, key, name = max(matches)
                favorites = evidence[group][key]
                rating, favorite = max(favorites)
                if len(favorites) > 1:
                    minimum = min(score for score, _ in favorites)
                    reasons.append(f"You rated {len(favorites)} films {role} {name} at least {minimum:g} stars.")
                elif group == "directors":
                    reasons.append(f"{name} also directed {favorite}, which you rated {rating:g} stars.")
                else:
                    reasons.append(f"You gave {favorite} {rating:g} stars. {name} appears in both films.")
        sources = source_links.get(movie["id"], [])
        if sources:
            score += 0.35 * min(len(sources), 3)
            reasons.append(f"TMDB suggests this alongside {sources[0]}, a film you liked.")
        if movie["id"] in watchlist_ids:
            reasons.append("Already on your watchlist.")
        for genre_id, genre in movie_features["genres"]:
            if genre_id in evidence["genres"] and affinity["genres"][genre_id] > 0:
                rating, favorite = max(evidence["genres"][genre_id])
                reasons.append(f"Another {genre.lower()} film like {favorite}, which you rated {rating:g} stars.")
                break
        quality = community_quality(movie) - 6.5
        score += quality * (1 if len(rated_movies) < 5 else 0.5)
        if not reasons and movie.get("similar_to"):
            reasons.append(f"Similar to {movie['similar_to']}.")
        if (explore and not movie.get("series_starter") and movie_features["genres"] and quality > 0
                and (movie.get("vote_count") or 0) >= 150 and not watched_movie(movie, watched)):
            genre_id, genre = movie_features["genres"][0]
            count = support["genres"][genre_id]
            if count < len(rated_movies) * .05 and not any(
                support["genres"][key] >= len(rated_movies) * .2 for key, _ in movie_features["genres"]
            ):
                movie = {**movie, "rare_genre": genre, "rare_count": count, "rated_count": len(rated_movies)}
                if not reasons:
                    score = quality
        if not reasons and movie.get("country_pick"):
            votes = movie.get("vote_count") or 0
            score = quality + .22 * log10(1 + votes)
            genres = " · ".join(name for _, name in movie_features["genres"])
            reasons.append(f"{votes:,} ratings on TMDB" if votes else genres or "Country selection")
            movie = {**movie, "country_fallback": True}
        if not reasons and not movie.get("rare_genre"):
            continue
        matches = set().union(*(related[group, key] for group in ("genres", "directors", "cast")
                                for key, _ in movie_features[group]))
        matches.discard(movie["id"])
        ranked.append({**movie, "support_count": len(matches), "age_rating": age_rating, "score": score, "reasons": reasons[:2], "features": movie_features})
    if not diversify:
        return sorted(ranked, key=lambda movie: (movie["score"], movie["id"]), reverse=True)[:limit]

    selected = []
    collections = Counter()
    directors = Counter()
    source_counts = Counter()
    superhero_count = 0
    lead_genres = Counter()
    genre_counts = Counter()
    while ranked and len(selected) < limit:
        def adjusted(movie):
            collection = (movie.get("belongs_to_collection") or {}).get("id")
            penalty = 0.8 * collections[collection] if collection else 0
            penalty += 0.25 * sum(directors[key] for key, _ in movie["features"]["directors"])
            sources = source_links.get(movie["id"], [])
            if sources:
                penalty += 0.8 * min(source_counts[source] for source in sources)
            genres = movie["features"]["genres"]
            penalty += 0.45 * sum(genre_counts[key] for key, _ in genres) / max(1, len(genres))
            return movie["score"] - penalty
        eligible = [
            movie for movie in ranked
            if (superhero_count < 3 or not is_superhero_movie(movie))
            and (not movie["features"]["genres"] or lead_genres[movie["features"]["genres"][0][0]] < 3)
        ]
        if not eligible:
            break
        best = max(eligible, key=lambda movie: (adjusted(movie), movie["id"]))
        ranked.remove(best)
        selected.append(best)
        superhero_count += is_superhero_movie(best)
        genres = best["features"]["genres"]
        if genres:
            lead_genres[genres[0][0]] += 1
            genre_counts.update(key for key, _ in genres)
        collection = (best.get("belongs_to_collection") or {}).get("id")
        if collection:
            collections[collection] += 1
        directors.update(key for key, _ in best["features"]["directors"])
        source_counts.update(source_links.get(best["id"], []))
    return selected


def build_taste(ratings, positive_threshold, get, report):
    failures = []

    rated_movies = []
    matched_ids = set()
    sources = defaultdict(list)
    candidate_ids = {}
    matched_positive_ids = set()
    ratings = sorted(ratings, key=lambda film: (film["rating"], film["date"]), reverse=True)
    for film, movie in matched_films(ratings, get, failures, report):
        if movie["id"] in matched_ids:
            continue
        matched_ids.add(movie["id"])
        rating = film["rating"]
        fields = ("id", "title", "genres", "original_language", "release_date", "vote_count", "vote_average", "keywords")
        compact = {key: movie[key] for key in fields if key in movie}
        credits = movie.get("credits", {})
        compact["credits"] = {"crew": credits.get("crew", []), "cast": credits.get("cast", [])[:5]}
        rated_movies.append((compact, rating))
        if rating < positive_threshold:
            continue
        matched_positive_ids.add(movie["id"])
        for entry in (movie.get("recommendations", {}).get("results", []) or movie.get("similar", {}).get("results", [])):
            candidate_ids[entry["id"]] = entry
            if movie["title"] not in sources[entry["id"]]:
                sources[entry["id"]].append(movie["title"])
    if failures and not rated_movies:
        raise failures[0]
    history = rating_history(rated_movies)
    history.incomplete = bool(failures)
    return dict(ratings=rated_movies, history=history, positive=matched_positive_ids,
                sources=sources, candidates=candidate_ids)


def country_candidates(country, seen, dismissed, get):
    movies = {}
    for order, votes, page in [("vote_count", 0, 1), ("vote_average", 50, 1),
                               ("popularity", 1, 1), ("vote_count", 0, 2), ("vote_count", 0, 3)]:
        try:
            results = get("discover/movie", with_origin_country=country, page=page,
                          sort_by=f"{order}.desc", **{"vote_count.gte": votes,
                          "primary_release_date.lte": date.today().isoformat()})
        except MovieNotFound:
            continue
        for movie in results.get("results", []):
            if movie["id"] not in dismissed and not watched_movie(movie, seen):
                movies.setdefault(movie["id"], movie)
        if len(movies) >= 24:
            break
    return movies


def prepare_pool(profile, get, taste, report, *, watchlist_only=False, allow_rewatches=False, exclude_watchlist=False,
                 candidate_pool=False, group_seen=(), priority_watchlist=None, dismissed_ids=(), mood=None, country=None, similar=None, explore=False):
    if similar:
        allow_rewatches = False
    ratings = profile["rated"]
    own_seen = watched_index(profile["watched"])
    seen = own_seen.union(*group_seen)
    if not ratings and not country:
        return {"movies": [], "notes": ["Rate a film on Letterboxd and upload a fresh export to get recommendations."]}
    mean_rating = sum(film["rating"] for film in ratings) / len(ratings) if ratings else 3
    positive_threshold = max(3, mean_rating)
    if not country and not similar and (exclude_watchlist or not profile["watchlist"]) and not any(film["rating"] >= positive_threshold for film in ratings):
        return {"movies": [], "notes": ["Your export needs at least one film rated 3 stars or higher for recommendations."]}

    if not taste:
        built = build_taste(ratings, positive_threshold, get, report)
        if built["history"].incomplete:
            taste = built
        else:
            taste.update(built)
    rated_movies = taste["ratings"]
    matched_ids = taste["history"]
    matched_positive_ids = taste["positive"]
    sources = {} if similar or watchlist_only else taste["sources"]
    candidate_ids = {} if similar or watchlist_only else taste["candidates"].copy()
    watchlist_ids = set()
    priority_ids = set()
    priority_watchlist = priority_watchlist or set()
    watchlist = [film for film in profile["watchlist"] if allow_rewatches or not export_film_seen(film, seen)]
    watchlist_keys = watched_index(watchlist) if exclude_watchlist else set()
    if exclude_watchlist:
        watchlist = []
    watchlist = sorted(watchlist, key=lambda film: ((title_key(film["title"]), film["year"]) in priority_watchlist, film["date"]), reverse=True)

    if "watchlist" not in taste:
        taste["watchlist"] = TTLCache(maxsize=2000, ttl=3600)

    @cached(taste["watchlist"], key=lambda f: (f["title"], f["year"], f.get("tmdb_id")), condition=_watchlist_lock)
    def resolve(film):
        match = resolve_movie(film, get)
        if match:
            return {k: v for k, v in match.items() if k not in ("credits", "keywords", "recommendations", "similar")}

    matches = [] if country else parallel_lookup(resolve, watchlist)
    for index, (film, match) in enumerate(zip(watchlist, matches), 1):
        if index == 1 or index % 10 == 0 or index == len(watchlist):
            report("Checking watchlist", index, len(watchlist))
        if match:
            watchlist_ids.add(match["id"])
            if (title_key(film["title"]), film["year"]) in priority_watchlist:
                priority_ids.add(match["id"])
            candidate_ids[match["id"]] = match
    if similar:
        seed = get(f"movie/{similar[0]}", append_to_response="similar,recommendations")
        candidate_ids = {entry["id"]: entry for group in ("similar", "recommendations")
                         for entry in seed.get(group, {}).get("results", []) if entry.get("id") != similar[0]}
    elif not country and not matched_positive_ids and not watchlist_ids:
        return {"movies": [], "notes": ["Your highest-rated films couldn’t be matched on TMDB. A newer export with more ratings may help."]}
    genre_affinity = Counter()
    for movie, rating in rated_movies:
        weight = taste_weight(rating, mean_rating) / len(rated_movies)
        for genre in movie.get("genres", []):
            genre_affinity[genre["id"]] += weight
    discovery_groups = []
    if country:
        report("Finding films from this country")
        candidate_ids = country_candidates(country, seen, dismissed_ids, get)
        listed = watched_index(watchlist)
        watchlist_ids.update(mid for mid, item in candidate_ids.items() if watched_movie(item, listed))
    elif candidate_pool and not watchlist_only and not similar:
        report("Finding a wider mix of films you might like")
        favorite_directors = Counter(
            director for movie, _ in rated_movies if movie["id"] in matched_positive_ids
            for director, _ in features(movie)["directors"]
        )
        queries = [
            {"with_genres": genre} for genre, weight in genre_affinity.most_common(8) if weight > 0
        ] + [{"with_crew": person} for person, _ in favorite_directors.most_common(3)]
        if mood:
            include, exclude, _ = MOODS[mood]
            queries = [{"with_genres": genre, "without_genres": ",".join(map(str, sorted(exclude)))}
                       for genre in sorted(include)] + [q for q in queries if "with_crew" in q]
        if explore and not mood and rated_movies:
            counts = Counter(g["id"] for movie, _ in rated_movies for g in movie.get("genres", []))
            if counts:
                queries.append({"without_genres": ",".join(str(g) for g, _ in counts.most_common(4))})

        def discover(query):
            try:
                return get("discover/movie", **query, sort_by="vote_average.desc",
                           **{"vote_count.gte": 150}).get("results", [])
            except MovieNotFound:
                return None

        for results in parallel_lookup(discover, queries):
            if results is None:
                continue
            discovery_groups.append({movie["id"] for movie in results})
            for movie in results:
                candidate_ids.setdefault(movie["id"], movie)

    eligible = [
        movie for movie_id, movie in candidate_ids.items()
        if movie_id not in dismissed_ids
        and (allow_rewatches or (movie_id not in matched_ids and not watched_movie(movie, seen)))
        and (not watchlist_only or movie_id in watchlist_ids)
        and not watched_movie(movie, watchlist_keys)
        and (not allow_rewatches or sum(watched_movie(movie, viewer) for viewer in group_seen) <= 1)
    ]

    def initial_score(movie):
        genres = movie.get("genre_ids", [])
        preference = 0
        if mood:
            include, exclude, _ = MOODS[mood]
            if include.intersection(genres) and not exclude.intersection(genres):
                preference = 3
        return (preference + sum(genre_affinity[genre] for genre in genres) / max(len(genres), 1) * 1.2
                + 0.35 * min(len(sources.get(movie["id"], [])), 3)
                + 0.5 * (community_quality(movie) - 6.5) + 0.15 * (movie["id"] in watchlist_ids))
    eligible.sort(key=initial_score, reverse=True)
    shortlist = {movie["id"]: movie for movie in eligible if movie["id"] in priority_ids}
    for group in discovery_groups:
        for candidate in [movie for movie in eligible if movie["id"] in group][:4]:
            shortlist[candidate["id"]] = candidate
    shortlist_limit = 84 if discovery_groups else 60
    for candidate in eligible:
        if len(shortlist) >= shortlist_limit:
            break
        shortlist[candidate["id"]] = candidate
    return dict(shortlist=shortlist, limit=shortlist_limit, ratings=rated_movies, history=taste["history"],
                mean=mean_rating, sources=sources, watchlist_ids=watchlist_ids, excluded=watchlist_keys,
                own_seen=own_seen, positive=matched_positive_ids)


def resolve_pool(pool, details_by_id, series_openers, *, group_seen=(), watchlist_only=False,
                 dismissed_ids=(), mood=None, country=None, similar=None):
    matched_ids = pool["history"]
    watchlist_keys = pool["excluded"]
    candidates = {}
    for movie_id in pool["shortlist"]:
        details = details_by_id[movie_id]
        if details is None:
            continue
        if watched_movie(details, watchlist_keys):
            continue
        collection = (details.get("belongs_to_collection") or {}).get("id")
        if collection:
            opener = series_openers[collection]
            if opener is None:
                continue
            if opener["id"] != details["id"]:
                first = details_by_id[opener["id"]]
                if first is None:
                    continue
                own_started = opener["id"] in pool["positive"] or watched_movie(first, pool["own_seen"])
                if not own_started or not all(watched_movie(first, viewer) for viewer in group_seen):
                    if watchlist_only and opener["id"] not in pool["watchlist_ids"]:
                        continue
                    if watched_movie(first, watchlist_keys):
                        continue
                    details = {**first, "series_starter": True}
        if details["id"] in dismissed_ids or not matches_mood(details, mood):
            continue
        if country:
            if country not in (details.get("origin_country") or []) and not any(
                c.get("iso_3166_1") == country for c in details.get("production_countries", [])
            ):
                continue
            details = {**details, "country_pick": True}
        if similar:
            if details["id"] == similar[0] or details["id"] in matched_ids:
                continue
            details = {**details, "similar_to": similar[1]}
        existing = candidates.get(details["id"], {})
        if not existing.get("series_starter"):
            candidates[details["id"]] = details
    return candidates


def candidate_pools(profiles, get, report, cache, streaming_region, **filters):
    if cache is None:
        cache = {}

    def fingerprint(films):
        return tuple((f["title"], f["year"], f.get("tmdb_id"), f.get("rating"), f.get("date")) for f in films)

    identity = (MODEL, date.today(), tuple(tuple(fingerprint(profile[key]) for key in ("rated", "watched", "watchlist"))
                                          for profile in profiles))
    if cache.get("identity") != identity or monotonic() >= cache["expires"]:
        shared = cache.get("shared")
        cache.clear()
        tastes = [shared.setdefault((MODEL, films[0]), {}) if shared is not None else {} for films in identity[2]]
        cache.update(identity=identity, expires=monotonic() + 3600, tastes=tastes)
        if shared is not None:
            cache["shared"] = shared
    key = (filters, streaming_region, int(time() // 3600) if streaming_region else None)
    if cache.get("key") == key:
        return cache["pools"]

    if cache.get("pending") != key:
        cache.update(pending=key, responses={})
    get = cached(cache["responses"], condition=Condition())(get)

    def prepare(index):
        return prepare_pool(profiles[index], get, cache["tastes"][index], lambda *_: None, **filters)

    pools = []
    if len(profiles) == 1:
        pools.append(prepare_pool(profiles[0], get, cache["tastes"][0], report, **filters))
    else:
        report("Comparing profiles", 0, len(profiles))
        for pool in _profile_pool.map(prepare, range(len(profiles))):
            pools.append(pool)
            report("Comparing profiles", len(pools), len(profiles))
    if any("notes" in pool for pool in pools):
        cache.pop("responses")
        cache.pop("pending")
        return pools

    shortlist = list(dict.fromkeys(mid for pool in pools for mid in pool["shortlist"]))
    detail_fields = CANDIDATE_FIELDS + (",watch/providers" if streaming_region else "")

    failures = []

    def fetch_details(movie_id):
        try:
            details = get(f"movie/{movie_id}", append_to_response=detail_fields)
            if details.get("id") != movie_id or not details.get("title"):
                return None
        except MovieNotFound:
            return None
        except MetadataError as error:
            failures.append(error)
            return None
        if streaming_region:
            details = dict(details)
            providers = details.pop("watch/providers", {}).get("results", {})
            details["streaming"] = providers.get(streaming_region, {})
        return {**details, "predictions": {}}

    def find_opener(collection):
        try:
            return first_installment(get(f"collection/{collection}").get("parts", []))
        except MovieNotFound:
            return None
        except MetadataError as error:
            failures.append(error)
            return None

    details_by_id = {}
    for mid, details in zip(shortlist, parallel_lookup(fetch_details, shortlist)):
        details_by_id[mid] = details
        if len(details_by_id) % 5 == 0 or len(details_by_id) == len(shortlist):
            report("Comparing possible picks", len(details_by_id), len(shortlist))
    collections = list({collection for movie in details_by_id.values()
                        if movie and (collection := (movie.get("belongs_to_collection") or {}).get("id"))})
    series_openers = dict(zip(collections, parallel_lookup(find_opener, collections)))
    missing = list({m["id"] for m in series_openers.values() if m and m["id"] not in details_by_id})
    details_by_id.update(zip(missing, parallel_lookup(fetch_details, missing)))
    options = {k: v for k, v in filters.items() if k in ("group_seen", "watchlist_only", "dismissed_ids", "mood", "country", "similar")}
    for pool in pools:
        pool["candidates"] = resolve_pool(pool, details_by_id, series_openers, **options)
        del pool["shortlist"]
    if failures:
        if any(len(pool["candidates"]) < 4 for pool in pools):
            raise failures[0]
        return pools
    cache.pop("responses")
    cache.pop("pending")
    if not any(pool["history"].incomplete for pool in pools):
        cache.update(key=key, pools=pools)
    return pools


def recommend(profile, get, watchlist_only=False, allow_rewatches=False, progress=None, exclude_watchlist=False,
              max_age_rating=None, candidate_pool=False, dismissed_ids=(), streaming_region=None, mood=None,
              country=None, similar=None, cache=None, explore=False, excluded=()):
    explore = explore and candidate_pool and not (country or similar or watchlist_only)
    report = progress or (lambda *_: None)
    pool, = candidate_pools([profile], get, report, cache, streaming_region,
                            watchlist_only=watchlist_only, allow_rewatches=allow_rewatches, exclude_watchlist=exclude_watchlist,
                            candidate_pool=candidate_pool, dismissed_ids=frozenset(dismissed_ids), mood=mood, country=country, similar=similar, explore=explore)
    if "candidates" not in pool:
        return pool
    ratings = profile["rated"]
    rated_movies = pool["ratings"]
    movies = rank_movies(
        [m for m in pool["candidates"].values() if not excluded_content(m, excluded)], rated_movies, pool["mean"], pool["sources"], pool["watchlist_ids"], pool["own_seen"],
        allow_rewatches=allow_rewatches and not similar, limit=pool["limit"] if candidate_pool or similar else 12,
        max_age_rating=max_age_rating, diversify=not (candidate_pool or similar), explore=explore,
    )
    history = pool["history"]
    if country:
        movies.sort(key=lambda movie: movie.get("country_fallback", False))
    if similar:
        for movie in movies:
            if "Predicted rating" not in movie["predictions"]:
                movie["predictions"]["Predicted rating"] = predict_rating(movie, history)
        movies.sort(key=lambda movie: movie["predictions"]["Predicted rating"].stars or 0, reverse=True)
    film_label = "film" if len(ratings) == 1 else "films"
    notes = [f"Matched {len(rated_movies)} of {len(ratings)} rated {film_label} on TMDB."]
    if not movies and country:
        notes.append("No more unseen films found here. Choose another country or try a new one.")
    elif not movies:
        notes.append("No matches with these settings. Try changing the mood, age rating or watchlist filter, or allow rewatches.")
    return {"movies": movies, "notes": notes, "histories": {"Predicted rating": history}}



def recommendation_batch(candidates, shown, ranked=False, allow_partial=False, explore=False, variety_mode="Balanced"):
    def variety(movie):
        info = movie.get("features", {})
        keys = {("director", key) for key, _ in info.get("directors", [])}
        keys.update(("actor", key) for key, _ in info.get("cast", [])[:2])
        keys.update(("genre", key) for key, _ in info.get("genres", []))
        keys.update(("keyword", k["id"]) for k in movie.get("keywords", {}).get("keywords", []) if k.get("id"))
        collection = (movie.get("belongs_to_collection") or {}).get("id")
        if collection:
            keys.add(("collection", collection))
        if is_superhero_movie(movie):
            keys.add(("theme", "superhero"))
        return keys

    ids = {movie["id"] for movie in shown}
    titles = {title_key(movie["title"]) for movie in shown}
    previous = Counter(key for movie in shown for key in variety(movie))
    favored = Counter(name for movie in shown for name in movie.get("favored", ()))
    options = []
    discovery = None
    tried = {movie.get("explore_genre") for movie in shown}
    for movie in candidates:
        title = title_key(movie["title"])
        if movie["id"] in ids or title in titles:
            continue
        if genre := movie.get("rare_genre"):
            if explore and not discovery and genre not in tried:
                count = movie["rare_count"]
                detail = (f"{count} of your {movie['rated_count']} matched ratings are in this genre." if count
                          else "This genre is new to your matched ratings.")
                discovery = {**movie, "explore_genre": genre, "reasons": [detail]}
                ids.add(movie["id"])
                titles.add(title)
                continue
            if not movie["reasons"]:
                continue
        ids.add(movie["id"])
        titles.add(title)
        options.append((movie, variety(movie)))
    if len(options) + bool(discovery) < 4 and not allow_partial:
        return []

    batch = []
    used = variety(discovery) if discovery else set()
    for _ in range(min(3 if discovery else 4, len(options))):
        def overlap(option):
            movie, keys = option
            shared = keys & used
            strong = {key for key in keys if key[0] in ("theme", "collection")}
            repeat = sum(previous[key] for key in keys if key[0] != "genre")
            leaders = movie.get("favored", ())
            balance = sum(favored[name] for name in leaders) / len(leaders) if leaders else 0
            floor = movie.get("group_floor", 0)
            if ranked:
                prediction = movie.get("predictions", {}).get("Predicted rating")
                floor = (prediction.stars or 0) if prediction else 0
            if variety_mode == "Familiar":
                return (not movie.get("shared_unseen"), bool(strong & used))
            if variety_mode == "Adventurous":
                return (not movie.get("shared_unseen"), bool(strong & used), len(shared), repeat, -floor, balance)
            return (movie.get("country_fallback", False), bool(movie.get("rare_genre")), not movie.get("shared_unseen"), -floor, bool(strong & used),
                    len(shared), any(previous[key] for key in strong), balance, repeat)

        pick = min(options, key=overlap)
        options.remove(pick)
        batch.append(pick[0])
        used.update(pick[1])
        favored.update(pick[0].get("favored", ()))
    if discovery:
        batch.append(discovery)
    return batch


def upcoming_releases(get, history, watched, dismissed, today, max_age=None, excluded=()):
    end = today + timedelta(days=180)
    seen = watched_index(watched)
    results = get("discover/movie", sort_by="popularity.desc", **{
        "primary_release_date.gte": (today + timedelta(days=1)).isoformat(),
        "primary_release_date.lte": end.isoformat(),
    }).get("results", [])

    def score(mid):
        try:
            movie = get(f"movie/{mid}", append_to_response=CANDIDATE_FIELDS)
            release = movie.get("release_date") or ""
            if not today.isoformat() < release <= end.isoformat() or not discovery_eligible(movie):
                return
            if excluded_content(movie, excluded) or watched_movie(movie, seen) or movie.get("status") == "Canceled":
                return
            if max_age:
                tier, _ = movie_age_rating(movie)
                if tier is None or tier > AGE_RATINGS.index(max_age):
                    return
            series = movie.get("belongs_to_collection")
            if series:
                first = first_installment(get(f"collection/{series['id']}").get("parts", []))
                if not first or (first["id"] != mid and not watched_movie(first, seen)):
                    return
            return movie, predict_rating(movie, history)
        except MovieNotFound:
            return
        except MetadataError as error:
            failures.append(error)
            return

    failures = []
    ids = list(dict.fromkeys(item["id"] for item in results if item["id"] not in dismissed))
    picks = [pick for pick in parallel_lookup(score, ids) if pick]
    if not picks and failures:
        raise failures[0]
    return sorted(picks, key=lambda pair: (-(pair[1].stars or 0), pair[0]["release_date"]))[:6]


def first_installment(parts):
    return min((part for part in parts if part.get("release_date")),
               key=lambda part: part["release_date"], default=None)


def franchise_note(movie, parts, watched):
    release = movie.get("release_date") or ""
    earlier = [
        part for part in parts
        if part["id"] != movie["id"] and part.get("release_date")
        and part["release_date"] < release and part.get("title")
    ]
    if not earlier:
        return None
    previous = max(earlier, key=lambda part: part["release_date"])
    title = previous["title"]
    if watched_movie(previous, watched):
        return f"Continue the series. You’ve already seen {title}, the previous film."
    return f"This is a later entry in the series. Consider watching {title} first."

def confidence(count, strong=None):
    if strong is not None and strong < 5:
        count = min(count, 19)
    return "Limited" if count < 5 else "Moderate" if count < 20 else "High"


def random_watchlist_pick(profile, get, eligible, dismissed, previous=None):
    seen = watched_index(profile["watched"] + profile["rated"])
    choices = [film for film in profile["watchlist"] if not export_film_seen(film, seen)]
    random.shuffle(choices)
    fallback = None
    for film in choices:
        try:
            movie_id = film.get("tmdb_id")
            if not movie_id:
                match = resolve_movie(film, get)
                if not match:
                    continue
                movie_id = match["id"]
            if movie_id in dismissed:
                continue
            movie = get(f"movie/{movie_id}", append_to_response="credits,alternative_titles,keywords,release_dates,watch/providers")
            release = movie.get("release_date") or ""
            if not release or release > date.today().isoformat() or movie.get("adult") or watched_movie(movie, seen):
                continue
            if based_on_tv(movie) or not eligible(movie):
                continue
            collection = movie.get("belongs_to_collection")
            if collection:
                parts = get(f"collection/{collection['id']}").get("parts", [])
                first = first_installment(parts)
                if not first or (first["id"] != movie["id"] and not watched_movie(first, seen)):
                    continue
            if movie["id"] != previous:
                return movie
            fallback = movie
        except MovieNotFound:
            continue
    return fallback
