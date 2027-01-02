# Letterboxd Analytics

Explore your viewing history, find your next film, or pick something to watch together.

[Open the dashboard](https://letterboxdanalytics.streamlit.app/)

## Get started

Download your ZIP from Letterboxd under [Settings → Data → Export your data](https://letterboxd.com/settings/data/). Upload it and select **Open diary**, or select **Try Atazeon’s example** to explore without an export.

Exports can include up to 25,000 distinct films and 100,000 total rows across the diary, ratings, watched and watchlist files. Rewatches count toward the row limit.

**Saved profiles are public by default.** Anyone with the username can view a public diary, ratings, watched films and watchlist (including dates added). Select **Private profile** before saving or change visibility later under **Manage profile**. Private profiles require email verification and cannot join Movie Night. Uploading a ZIP alone keeps it in your session.

## Run locally

Use Python 3.11 or later. Installing from `requirements.txt` automatically applies the pins in `requirements.lock`.

```bash
git clone https://github.com/Atazeon/letterboxd-analytics-dashboard.git
cd letterboxd-analytics-dashboard
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
streamlit run dashboard.py
```

On Windows, activate the environment with `.venv\Scripts\activate`.

For recommendations and movie lookups, set `TMDB_API_KEY` in a local `.env` file or in Streamlit Secrets. For saved profiles and Movie Night, set `PROFILE_DATABASE_URL` to a PostgreSQL connection string. Use TLS for hosted connections.

Before starting a new database-backed deployment or upgrading one, run `python -m scripts.migrate` with `PROFILE_DATABASE_URL` in the environment or local `.env`. Use a role with schema permissions. The command applies pending SQL files from `migrations/` once, in filename order. The dashboard needs read and write access to the data tables and uses up to five connections per process.

For Streamlit Community Cloud, use `dashboard.py` as the entry point and configure the required values in **Settings → Secrets**. Keep credentials out of Git.

To enable verification codes, configure `NEON_AUTH_URL` and `APP_ORIGIN` as described in [email verification](docs/development.md#email-verification).

## Guides

- [Dashboard and film discovery](docs/features.md)
- [Create a post](docs/features.md#create-a-post) exports a Story, portrait or square image.
- [List progress](docs/features.md#list-progress) tracks watched films and suggests what to watch next from a Letterboxd list.
- [Saved profiles](docs/features.md#saved-profiles) and [Movie Night](docs/features.md#movie-night)
- [Predicted ratings and confidence](docs/predictions.md)
- [Development, example refresh and tests](docs/development.md)

This product uses the TMDB API but is not endorsed or certified by TMDB.
