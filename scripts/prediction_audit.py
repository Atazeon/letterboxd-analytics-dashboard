"""Offline rating comparisons. Run with --help for usage."""
import argparse
import os
from collections import defaultdict
from pathlib import Path
from statistics import mean

from dotenv import load_dotenv

from core.diary_data import read_export
from core.export_profile import read_profile
from core.movie_metadata import tmdb_get
from core.prediction_tracking import MODEL
from core.recommendations import matched_films, predict_rating, rating_history
from storage.saved_profiles import ProfileStore


def report(label, errors):
    if not errors:
        return f"{label}: 0 films · no measured outcomes"
    within = sum(error <= 0.5 for error in errors) / len(errors)
    return f"{label}: {len(errors)} films · MAE {mean(errors):.3f} ★ · within 0.5 ★ {within:.1%}"


def collection(movie):
    return (movie.get("belongs_to_collection") or {}).get("id")


def adjust(score, ratings):
    if not ratings:
        return score
    return int(2 * (0.75 * score + 0.25 * mean(ratings)) + 0.5) / 2


def compare(training, targets):
    history = rating_history((movie, film["rating"]) for film, movie in training.values())
    variants = {name: [] for name in ("Current", "Without keywords", "Genre adjustment", "Franchise adjustment")}
    for key, (film, movie) in targets.items():
        others = {i: entry for i, entry in history.items() if i != key}
        score = predict_rating(movie, others).stars
        if score is None:
            continue
        plain = predict_rating({**movie, "keywords": {}}, others).stars
        genres = {genre["id"] for genre in movie.get("genres", [])}
        series = collection(movie)
        genre_ratings = []
        series_ratings = []
        for i, (_, rating, traits, _) in others.items():
            if genres.intersection(traits["genres"]):
                genre_ratings.append(rating)
            if series and series == collection(training[i][1]):
                series_ratings.append(rating)

        for errors, estimate in zip(variants.values(), (score, plain, adjust(score, genre_ratings), adjust(score, series_ratings))):
            errors.append(abs(estimate - film["rating"]))
    return variants


def splits(matched):
    dated = sorted(film["date"] for film, _ in matched.values() if film.get("date"))
    if len(dated) < 2:
        return matched, {}
    cutoff = dated[len(dated) * 4 // 5]
    earlier = {i: pair for i, pair in matched.items() if pair[0]["date"] and pair[0]["date"] < cutoff}
    newer = {i: pair for i, pair in matched.items() if pair[0]["date"] >= cutoff}
    return earlier, newer


def historical(path, get, all_ratings=False):
    raw = path.read_bytes()
    profile = read_profile(raw, path.name, read_export(raw, path.name, allow_empty=True))
    matched = {}
    for film, movie in matched_films(profile["rated"], get):
        matched.setdefault(movie["id"], (film, movie))
    if all_ratings:
        print(report("All ratings leave-one-out / Current", compare(matched, matched)["Current"]))
        return
    earlier, newer = splits(matched)
    for label, targets in (("Historical leave-one-out", earlier), ("Newer ratings", newer)):
        for model, errors in compare(earlier, targets).items():
            print(report(f"{label} / {model}", errors))


def prospective(store):
    with store.connect() as db:
        rows = db.execute("""
            SELECT entry->>'model', abs((entry->>'stars')::numeric - (entry->>'actual')::numeric)
            FROM letterboxd_profiles
            CROSS JOIN LATERAL jsonb_each(films->'_predictions') AS predictions(id, entry)
            WHERE entry ? 'actual'
        """).fetchall()
    errors = defaultdict(list)
    for model, error in rows:
        errors[model].append(error)
    return errors


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("exports", nargs="*", type=Path, help="Letterboxd ZIPs, one per independent profile")
    parser.add_argument("--all-ratings", action="store_true", help="Use every matched rating for leave-one-out instead of splitting by date")
    parser.add_argument("--future", action="store_true", help="Read saved outcomes from PROFILE_DATABASE_URL")
    args = parser.parse_args()
    load_dotenv()
    if not args.exports and not args.future:
        parser.error("Provide an export ZIP or --future")
    for number, path in enumerate(args.exports, 1):
        print(f"Profile {number} · {MODEL}")
        historical(path, lambda route, **params: tmdb_get(route, os.environ["TMDB_API_KEY"], **params), args.all_ratings)
    if args.future:
        results = prospective(ProfileStore(os.environ["PROFILE_DATABASE_URL"]))
        results.setdefault(MODEL, [])
        for model, errors in results.items():
            print(report(f"Saved before rating / {model}", errors))
