# Predicted ratings

## How a film is scored

**Predicted rating** estimates what you might give the film, rounded to one decimal place. It uses your ratings for films that share a director, cast member or genre. Directors and cast carry more weight than genres. Your average rating helps keep estimates stable when there are few close matches. When the film has at least 50 TMDB votes and you’ve rated at least five other films with that many votes, the prediction uses 20% of this personal estimate and 80% of the TMDB average adjusted by your usual rating difference. Otherwise the personal estimate is the starting point. The app then checks whether you tend to rate films with similar themes higher or lower than usual relative to TMDB. Shared TMDB keywords drive this adjustment, with more weight for films that also share genres. If you’ve already rated the film, you’ll see your actual rating alongside the prediction. The app excludes that film from all calculations and skips the estimate if no other films overlap.

Recommendation cards show your predicted stars separately from TMDB’s score. Movie Night shows a prediction for each username. When there are no related ratings, the card says “Not enough data”.

## Confidence and ranges

Confidence describes how many distinct rated films share a director, cast member or genre with the pick. Limited means fewer than 5. High requires at least 20 related films, including 5 that share a director, a lead cast member or at least two genres. Other predictions are moderate. Movie Night uses the lowest count in the group. This measures the amount of history available, not the probability you’ll like a film.

With one to four related ratings, the estimated range extends half a star below and above the prediction, bounded by 0.5 and 5 stars.

## Tracking future predictions

Saving or opening a saved profile, including through Movie Night, automatically records predictions for unwatched, unrated watchlist films in the background. Each saved estimate includes the TMDB film ID, time and model version. Later verified saves can add the first rating dated after the prediction day. The original prediction stays fixed. After a model change, the app can drop unscored estimates for films no longer on the watchlist or in the ratings once both lists fully match. These records are private and are removed with the profile. The example and unsaved uploads are excluded.

## Developer prediction checks

Run these commands locally from the repository root after [local setup](../README.md#run-locally). The reports stay off the dashboard.

- `python -m scripts.prediction_audit data/example-export.zip --all-ratings` tests each matched film with its rating removed from the entire calculation.
- `python -m scripts.prediction_audit first.zip second.zip` compares the current model with keyword, genre and franchise variants on identical films per profile. It holds out the newest 20% by rating date, keeping ties together. All variants use only the earlier ratings for training. Keep personal exports outside the repository.
- `python -m scripts.prediction_audit --future` reads completed watchlist predictions from PostgreSQL and reports outcomes separately by model version. Same-day and undated ratings are excluded because their order is uncertain.

Each report shows the sample size, mean absolute error in stars and percentage within half a star. Films without a prediction are excluded.
