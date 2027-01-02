# Development

Run commands from the repository root after [local setup](../README.md#run-locally).

## Project layout

- `dashboard.py` starts Streamlit, loads the active profile and routes sidebar selections.
- `ui/` renders pages and manages session state and presentation.
- `core/` parses exports, matches films and calculates predictions and recommendations.
- `storage/` handles saved profiles, email verification and persistent movie metadata.
- `scripts/` contains maintenance commands. Database migrations live in `migrations/`.

## Refresh the example

Replace `data/example-export.zip` with a sanitized ZIP containing only `diary.csv`, `watched.csv`, `ratings.csv` and `watchlist.csv` at its root. Remove private details before committing. Set `TMDB_API_KEY` and run `python -m scripts.refresh_example` to regenerate `data/final_enriched_diary.csv` and `data/example-watched.csv`.

## Email verification

Set `NEON_AUTH_URL` to your Neon Auth base URL and `APP_ORIGIN` to your dashboard’s HTTPS origin in Streamlit secrets or environment variables. Allow that origin in Neon Auth. Without both settings, email verification is disabled.

Each address can request one code per minute, five per hour and ten per day. Across the app, the limits are 50 per hour and 200 per day. These rolling limits include failed delivery attempts. Codes allow three attempts within ten minutes. Neon may enforce shorter limits.

### Performance

The app reuses saved profiles for up to 30 seconds per server. Saves, corrections, email changes, undo and deletion clear that server’s copy immediately. A profile change on a different server may take up to 30 seconds to appear. The app checks permissions again when you make changes.

Opening Watchlist or Franchises can save the results alongside a saved profile in PostgreSQL. Results are reused for the same profile version, calendar day and prediction model. Uploads without a save stay in the session. Streaming availability is checked separately.

Set `PERFORMANCE_LOG=1` to log server timings for each full page run. The logs include the page name and milliseconds spent loading the profile and rendering the page including navigation and film metadata. They exclude browser rendering and network transfer to the viewer.

## Tests

GitHub Actions runs the tests on pushes and pull requests with a temporary PostgreSQL database. Dashboard tests run without local app credentials. Set `TEST_DATABASE_URL` to a disposable local database to include the saved profile tests locally.

```bash
python -m unittest discover -s tests -v
```

See [developer prediction checks](predictions.md#developer-prediction-checks) for offline accuracy reports.

## Manual recovery

Use a private channel. Record the exact username and proposed replacement address before issuing any codes. For a dispute, contact the current owner separately without disclosing either party’s address. Review evidence connecting the claimant to the saved data. A recycled username or a bio alone is insufficient. Leave unresolved claims unchanged and never send a claimant the existing export.

After review, run `python -m scripts.recover_profile` from a private administrator terminal with the correct database configured. The command requires a linked account. For an older unlinked profile, verify the live bio manually if disputed and resolve the dispute before directing anyone through first save.

1. Send the generated bio challenge privately to the claimant. Ask them to edit the bio on the exact account under review.
2. Send the separate reply challenge only to the proposed inbox. Require a reply from that address. Never request an app OTP.
3. Visit the exact Letterboxd URL printed by the script. Confirm the username and copy the code from the live bio yourself. Reject screenshots and redirects to other usernames. Enter the private reply separately. Abort if either check fails.
4. Both challenges expire after 30 minutes. Restarting generates new codes. A concurrent profile change blocks recovery. Success changes the linked email, revokes remembered devices and invalidates prior profile versions. Ask the claimant to remove the bio code and open the profile with the new address.
