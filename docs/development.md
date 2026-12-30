# Development

Run commands from the repository root after [local setup](../README.md#run-locally).

## Project layout

- `dashboard.py` starts Streamlit, loads the active profile and routes sidebar selections.
- `ui/` renders pages and manages session state and presentation.
- `core/` parses exports, matches films and calculates predictions and recommendations.
- `storage/` handles saved profiles, email verification and persistent movie metadata.
- `scripts/` contains maintenance commands. Database migrations live in `migrations/`.

## Refresh the example

Replace `data/diary.csv` and `data/example-export.zip` with matching, sanitized data. Remove private account details before committing any example files. Set `TMDB_API_KEY` and run `python -m scripts.refresh_example` to regenerate `data/final_enriched_diary.csv` and `data/example-watched.csv`.

## Email verification

Set `NEON_AUTH_URL` to your Neon Auth base URL and `APP_ORIGIN` to your dashboard’s HTTPS origin in Streamlit secrets or environment variables. Allow that origin in Neon Auth. Without both settings, email verification is disabled.

Each address can request one code per minute, five per hour and ten per day. Across the app, the limits are 50 per hour and 200 per day. These rolling limits include failed delivery attempts. Codes allow three attempts within ten minutes. Neon may enforce shorter limits.

### Performance

The app reuses saved profiles for up to 30 seconds per server. Saves, corrections, email changes, undo and deletion clear that server’s copy immediately. A profile change on a different server may take up to 30 seconds to appear. The app checks permissions again when you make changes.

Opening Watchlist or Franchises can save the results alongside a saved profile in PostgreSQL. Results are reused for the same profile version, calendar day and prediction model. Uploads without a save stay in the session. Streaming availability is checked separately.

Set `PERFORMANCE_LOG=1` to log server timings for each full page run. The logs include the page name and milliseconds spent loading the profile and rendering the page including navigation and film metadata. They exclude browser rendering and network transfer to the viewer.

## Tests

GitHub Actions runs the tests on pushes and pull requests with a temporary PostgreSQL database. Set TEST_DATABASE_URL to a disposable local database to include the saved profile tests locally.

```bash
python -m unittest discover -s tests -v
```

See [developer prediction checks](predictions.md#developer-prediction-checks) for offline accuracy reports.
