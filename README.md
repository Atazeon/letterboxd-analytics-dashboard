# Letterboxd Analytics

Explore your viewing history, find your next film, or pick something to watch with a friend.

[Open the dashboard](https://letterboxdanalytics.streamlit.app/)

## Get started

1. Download your ZIP from Letterboxd under [Settings → Data → Export your data](https://letterboxd.com/settings/data/).
2. Upload the ZIP and select **Open diary**. To try Atazeon’s example, select **Try Atazeon’s example**.
3. Use **Switch profile** above the tabs to open a different diary.

## Explore the dashboard

- **Overview** shows your stats, charts, calendar, five-star favorites and diary. Rating history appears directly under your most-watched films.
- **Your taste** shows your taste profile, hidden gems and biggest rating differences with TMDB.
- **Discover** lets you search for a movie or select **Find recommendations**. Use **Not interested** or **Seen it** to hide picks in this browser.
- **Movie Night** compares two saved profiles and recommends films for both of you.

Under **Discover**, search for a title like `Dune` and choose the version you want, or enter `Dune (1984)` directly. **Taste match** estimates how often you gave similar films at least 4 stars. It gives shared directors and cast more weight than shared genres. A small sample pulls the percentage toward 50%. Your own rating for the selected film is excluded. If there’s no overlap, the app skips the score.

Personal recommendations and Movie Night use every rating that matches a TMDB film. The app checks every eligible watchlist entry before narrowing down the candidates. Diary details load automatically. The first lookup for a large profile can take a while. The app reuses TMDB responses across features for up to 24 hours, subject to available cache space and app restarts.

Choose a **Mood** in personal recommendations or Movie Night to narrow the picks to feel-good, suspenseful, emotional, or mind-bending films. Mood is estimated from TMDB genres and keywords. Leave it on **Any mood** to see the full range.

You can set a maximum age rating, include or exclude watchlist films, and allow rewatches. Recommendations come in groups of four when possible, or two when the filters leave fewer varied picks. **More recommendations** adds another group without repeating titles.

## Saved profiles

After opening your ZIP, expand **Save this profile** and select **Save profile**. The app reads your Letterboxd username from the export. Anyone who knows that username can load the saved diary, including watched dates, and use the profile’s ratings, watched history, and watchlist for recommendations.

To return later, enter your username in **Saved Letterboxd username** and select **Open diary**. A new ZIP with the same username replaces the saved data. The update preview counts additions and removals separately for watched films, ratings, and watchlist entries. It also shows how many ratings changed. Older ZIPs require confirmation. The app compares the UTC dates in the export filenames, falling back to the most recent diary entries when either timestamp is missing. Keep the management key shown on the first save. Use it under **Manage profile** to restore the previous version or delete the profile. A save with different film data replaces the single backup. Restoring uses up that backup.

Lost your key? Open a Letterboxd ZIP with the same username, expand **Save this profile**, confirm that the old key should be invalidated, and select **Regenerate management key**. Copy the new key immediately. This only changes the key. The app checks the username in the ZIP, which can be edited, so anyone who supplies a matching export can take control of the saved profile.

Choose a country in the recommendation or Movie Night filters, then open **Where to watch** on each card for JustWatch listings. Select **My streaming services** to limit picks to those services. Select **Show free and free with ads movies** to include free viewing options. If there aren’t enough matches, select **Include rentals**. The app remembers your country and services in the same browser. JustWatch supplies regional plan information. If it’s unavailable, the service list uses built-in exclusions.

## Movie night

1. Save a profile for each person.
2. Open **Movie Night** from the start page or the tabs, enter both Letterboxd usernames, and select **Load both profiles**. If your saved diary is already open, **Use my loaded profile** fills your side of the pair.
3. Check **Genre preferences** to compare average ratings and film counts across shared genres. Every rated film is checked. The breakdown shows how many films had genre data for each person.
4. Check the last updated dates and film counts, then select **Find movie-night picks**.

Compatibility measures rating agreement across films you both rated. A match scores 100% and a 4½-star gap scores 0%, averaged across shared films. Below the score you’ll see shared favorites (both rated at least four stars) and the five biggest rating differences among the remaining films.

Picks are ranked by how well they fit both people, and each card gives a reason for each person. The **Shared watchlist** shows films both people saved and neither has watched. Eligible shared films get priority in the picks. By default, picks skip anything either person has seen. The rewatch option allows films one person has already seen. A sequel can appear once both people have watched the first film in its series.

## Data and movie details

ZIP uploads stay in the current session unless you choose to save a profile. Saved profiles store the film data and diary dates needed by the app. The database stores no raw ZIPs, reviews, or unrelated account details.

Under **Your taste**, **Taste profile** shows the genres, directors, and decades that appear most often among your films rated at least 4 stars, along with your busiest viewing days. **Hidden gems** lists those favorites with 1 to 4,999 TMDB votes, sorted by your rating and then by fewest votes.

Use **Viewing calendar** in **Overview** to see daily watch counts by year. **Biggest rating differences with TMDB** compares your current rating per film with the TMDB average on a five-star scale.

Average rating, rating distribution, five-star favorites and TMDB comparisons use one current rating per film from ratings.csv. If the ratings file is missing, the latest rated diary entry for each film is used.

Hours watched and genre counts include each watched or rated film once, plus additional diary viewings. They use available TMDB runtimes and genres. Only diary entries contribute to the monthly chart, calendar, most watched films and rating history.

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

For recommendations and movie lookups, set `TMDB_API_KEY` in a local `.env` file or in Streamlit Secrets. For saved profiles and Movie Night, set `PROFILE_DATABASE_URL` to a PostgreSQL connection string. Use TLS for hosted connections and a database role that can create and use the `letterboxd_profiles` table.

For Streamlit Community Cloud, use `dashboard.py` as the entry point and configure both values in **Settings → Secrets**. Keep credentials out of Git.

To refresh the bundled example, replace `diary.csv` and `example-export.zip` with matching data, then run `python api_test.py` to regenerate `final_enriched_diary.csv` and `example-watched.csv`.

GitHub Actions runs the tests on pushes and pull requests with a temporary PostgreSQL database. Set TEST_DATABASE_URL to a disposable local database to include the recovery test locally.

```bash
python -m unittest discover -s tests -v
```

This product uses the TMDB API but is not endorsed or certified by TMDB.
