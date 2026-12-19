# Letterboxd Analytics

Explore your Letterboxd diary at [letterboxdanalytics.streamlit.app](https://letterboxdanalytics.streamlit.app/).

Upload the ZIP from Letterboxd's **Settings → Import & Export → Export your data**, or upload `diary.csv` directly. Select **See an example** to explore Atazeon's diary without uploading anything.

The dashboard shows diary entries, average ratings, hours watched, monthly viewing trends, genre and rating distributions, and recent five-star favorites. Rewatches count separately. Unrated entries count toward the diary total but not the average rating.

## Movie details

Letterboxd's diary export doesn't contain posters, runtimes, or genres. The app reuses known movie metadata from the example dataset and looks up other films through TMDB. Only titles and release years are sent to TMDB. Each match must have the same title or original title and a release year within one year of the diary entry.

Lookups run in batches of up to 100 unique films. For larger diaries, use **Load more movie details** to continue. Results are reused for rewatches and cached for one day. Failed requests can be retried without losing the uploaded diary. Films that can't be matched still appear in diary and rating statistics; missing posters use text instead. Hours and genre counts use only entries with available metadata, and the dashboard reports coverage.

## Upload privacy

Uploads are held in memory for the visitor's Streamlit session. The app never writes uploaded diaries to disk or GitHub. Each visitor has separate upload state. The shared cache contains only movie metadata, not ratings, watched dates, reviews, or complete diaries.

Only the active `diary.csv` is read from ZIP files; deleted and orphaned entries are ignored. Uploads and uncompressed diaries are limited to 20 MB.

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

The example works without a key. Uploaded diaries still show ratings and viewing trends when TMDB is unavailable.

## Streamlit deployment

Deploy `dashboard.py` from the `main` branch. In Streamlit Community Cloud, open the app's **Settings → Secrets** and add:

```toml
TMDB_API_KEY = "your_tmdb_api_key"
```

Visitors do not need their own API keys. Keep `.env` and `.streamlit/secrets.toml` out of Git; both are ignored.

## Update the example

`diary.csv` and `final_enriched_diary.csv` are Atazeon's example data. To replace the example, update `diary.csv`, configure a TMDB key locally, and run `python api_test.py`. This overwrites `final_enriched_diary.csv`. Visitor uploads never change these files.

## Checks

```bash
python -m unittest discover -s tests -v
```

This product uses the TMDB API but is not endorsed or certified by TMDB.
