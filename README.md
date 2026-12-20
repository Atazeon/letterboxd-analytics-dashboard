# Letterboxd Analytics

Explore your Letterboxd diary at [letterboxdanalytics.streamlit.app](https://letterboxdanalytics.streamlit.app/).

Upload the ZIP from Letterboxd's [Settings → Data → Export your data](https://letterboxd.com/settings/data/). Leave the ZIP and username blank and select **Open diary** to explore the example.

The dashboard shows diary entries, average ratings, hours watched, monthly viewing trends, genre and rating distributions, and recent five-star favorites. Rewatches count separately. Unrated entries count toward the diary total but not the average rating.

## Movie details

Letterboxd's diary export doesn't contain posters, runtimes, or genres. The app reuses known movie metadata from the example dataset and looks up other films through TMDB. Only titles and release years are sent to TMDB. Each match must have the same title, original title, or a verified TMDB alternate title, and a release year within one year of the diary entry.

Lookups run in batches of up to 100 unique films. For larger diaries, use **Load more movie details** to continue. Results are reused for rewatches and cached for one day. Failed requests can be retried without losing the uploaded diary. Films that can't be matched still appear in diary and rating statistics; missing posters use text instead. Hours and genre counts use only entries with available metadata, and the dashboard reports coverage.

## Recommendations

After opening a diary, select **Find recommendations**. The example uses Atazeon's diary, ratings, watched history, and watchlist.

A full ZIP supplies `ratings.csv`, `watched.csv`, and `watchlist.csv` alongside the diary. Current ratings take precedence over older diary ratings. Rewatches count once in the taste profile, and watched but unrated films are excluded from unseen picks without being treated as likes or dislikes.

The engine samples up to eight higher-rated films and four low-rated films, relative to your average across all uniquely rated films. It finds candidates through TMDB's related movies, genre and crew searches, and your watchlist, then weighs shared genres, directors, leading cast, languages, and decades. TMDB community ratings have a smaller influence. The candidate pool preserves picks from different favorites. Repeated franchises, directors, and source favorites receive a diversity penalty.

Results arrive in batches of up to four films with posters, runtime, a synopsis, TMDB community ratings, and explanations. Filter by maximum age rating, include or exclude watchlist films, and optionally allow rewatches. G and PG share one option. The filter uses U.S. film and TV ratings first and falls back to approximate UK, Canadian, or Australian equivalents. R and NC-17 share the highest option. Films without a supported rating are skipped when you set a limit. Unreleased films and adult-flagged titles are excluded. These are suggestions, not predicted ratings or compatibility percentages.

Lookups are bounded: up to 50 recent eligible watchlist films and 84 candidate detail checks per request. The screen reports how many rated films were matched and when the watchlist was sampled. If nothing matches, try broader filters or an export with more ratings.

Personalized results stay in the visitor's session. Only public movie API responses are shared in the one-day metadata cache.

## Movie night

Open **Movie night · Pair two profiles** and enter two saved Letterboxd usernames. Check the profile summaries, then select **Find movie-night picks**. Each card explains why it fits both people. The engine ranks by the weaker of the two taste scores and uses shared watchlist interest as a tiebreaker. Only watchlists included when saving are used.

Picks skip anything either person watched by default. The optional rewatch filter permits a film one person has seen. Sequels require both people to have seen the first film. Picks arrive in groups of four or two with no repeated titles. Each person needs at least one qualifying rating in their saved export.

## Upload privacy

Uploads are held in memory for the visitor's Streamlit session. The app never writes uploaded diaries to disk or GitHub. Each visitor has separate upload state. The shared cache contains only movie metadata, not ratings, watched dates, reviews, or complete diaries.

Diary charts read the active `diary.csv`. Recommendations also read the active ratings, watched, and watchlist CSV files. Reviews, deleted entries, and orphaned entries are ignored. Uploads and uncompressed diaries are limited to 20 MB; the additional recommendation files have a combined 20 MB uncompressed limit.

## Run locally

Use Python 3.11 or later.

```bash
git clone https://github.com/Atazeon/letterboxd-analytics-dashboard.git
cd letterboxd-analytics-dashboard
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
streamlit run dashboard.py
```

On Windows, activate the environment with `.venv\Scripts\activate`.

For automatic movie lookups, create a `.env` file in the repository root:

```dotenv
TMDB_API_KEY=your_tmdb_api_key
```

The example diary charts work without a key. Recommendations require a TMDB key. Uploaded diaries still show ratings and viewing trends when TMDB is unavailable.

## Streamlit deployment

Deploy `dashboard.py` from the `main` branch. In Streamlit Community Cloud, open the app's **Settings → Secrets** and add:

```toml
TMDB_API_KEY = "your_tmdb_api_key"
```

Visitors do not need their own API keys. Keep `.env` and `.streamlit/secrets.toml` out of Git; both are ignored.

## Update the example

`diary.csv` and `final_enriched_diary.csv` are Atazeon's example data. To replace the example, update `diary.csv`, configure a TMDB key locally, and run `python api_test.py`. This overwrites `final_enriched_diary.csv`. Also refresh example-export.zip with the matching diary.csv, ratings.csv, watched.csv, and watchlist.csv. Visitor uploads never change these files.

## Checks

```bash
python -m unittest discover -s tests -v
```

This product uses the TMDB API but is not endorsed or certified by TMDB.

## Saved profiles

Set `PROFILE_DATABASE_URL` to a PostgreSQL connection string in the app's private environment or Streamlit Secrets, with TLS enabled for a hosted database. The database role needs permission to create and use the `letterboxd_profiles` table. Saved profiles become available when the database is configured.

Under **Upload or load a diary**, upload the full Letterboxd ZIP and select **Save profile** to make it available by username. Keep the management key shown on first save. Upload a fresh ZIP with the same username to replace the saved profile. Anyone with a matching ZIP can replace it. Enter the key with the username to delete the profile. The watchlist is included by default. Uncheck Include my watchlist to leave it out. The database stores film information for recommendations, the username, and the last update time. Saving also stores the diary dates needed for charts. Raw ZIPs, reviews, and other account fields stay out of the database.
