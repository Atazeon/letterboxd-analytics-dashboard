# Letterboxd Analytics

Explore your viewing history, find your next film, or pick something to watch together.

[Open the dashboard](https://letterboxdanalytics.streamlit.app/)

## Get started

- **New here?** Download your ZIP from Letterboxd under [Settings → Data → Export your data](https://letterboxd.com/settings/data/). Upload it and select **Open diary**, or select **Try Atazeon’s example** to explore without an export.
- **Share a saved profile** with **Share profile** beside the username. Copy the link to open its analytics directly. Opening a link leaves the browser’s remembered profile unchanged.
- **Already saved a profile?** Enter your saved username and select **Open diary**. The browser reopens your last saved profile when available. Use **Switch profile** to change diaries or [**Forget this device**](#saved-profiles) to clear local access.
- **Watching together?** Open [**Movie Night**](#movie-night) directly from the opening screen or from the sidebar.

## Explore the dashboard

| Sidebar section | What you’ll find |
| --- | --- |
| **Overview** | **Dashboard** shows your watching habits, favorites, most-watched films and Film Wrapped. Open **Achievements** for milestones, records and challenges or **Diary** for individual entries. |
| **Your taste** | **Personality** shows your rating habits, signature films, favorite themes and cinema blind spots. **Preferences** covers genres, decades, runtime and original languages. Choose [World Cinema](#world-cinema) for countries or **People** for directors and actors. **Evolution** compares viewing periods, highlights individual rating differences and consistent genre, decade and director biases against TMDB averages and lists hidden gems. |
| **Discover** | Get **Recommendations**, **Search** for films and people, rank your **Watchlist** or see what’s next in **Franchises**. |
| **Movie Night** | Choose **Compatibility** for two profiles or **Find a film** for shared watchlists and picks for two or more people. |

Open the sidebar with the arrow in the upper left. Select **Film search** to look up a film from any page. Select **Back** to return to the view you came from.

### Overview

**Customize dashboard** saves your choice of statistics and sections in this browser. **On this day** appears when you logged a film on today’s date in a previous year. On a saved profile, **Since last export** compares watched films, ratings and watchlist entries with the previous save.

Choose **All time** for your full library or select a year for dated diary entries. Tap a rating under a most-watched film to see its viewing date. **All diary entries** shows each viewing in the selected period.

Open **Achievements** for **Milestones**, **Records** and **Challenges**. The annual challenge tracker counts new production countries, release decades and films outside your most watched genre from earlier years. If there’s no earlier genre history, the goal is to explore ten genres. Progress uses distinct films logged in the selected year, or the latest diary year under **All time**.

Download square PNGs from **Share milestones**, **Share cinema personality** and **Share director rankings**. These use the dashboard colors and reflect the selected period or ranking filters.

For a shareable recap, choose a period under **Film Wrapped** and select **Create a Story**. Its dates are independent of the Overview filter. Choose **Colors** in the sidebar to change the dashboard, Film Wrapped and Movie Night cards. This browser remembers your choice across visits and profiles.

### World cinema

Under **Your taste → Preferences**, compare genres, decades, runtimes and original languages by films watched, average rating or number of favorites. Percentages use all distinct watched films. A film can count toward several genres. Choose a category to see its top favorites.

Open **Your taste → World Cinema** to see your most watched and highest rated production countries. Choose a country to see your favorites and find new films, or select **Surprise me with a new country** to explore a selection of countries outside your matched library. Missing credits can affect which countries appear new.

Country discovery prioritizes personal matches and fills gaps with popular and highly rated releases. It works without ratings and can show fewer than four films when choices are limited. Watched films, dismissed titles and sequels that require an unseen first film stay excluded.

Country rankings sit below the map. Director and actor rankings are under **People**. Each distinct film counts once per credit. Ranking by average requires three rated films. **Favorites only** limits rankings to films rated 4 stars or higher, leaving the map and discovery unchanged. The map uses [World Atlas](https://github.com/topojson/world-atlas) boundaries from Natural Earth. The rankings include smaller territories omitted from the map.

Under **Your taste → People**, select a director or actor by portrait, table row or name to see their released credits, including shorts. Switch between watched and unwatched films.

## Discover

Open **Discover → Recommendations** to find films. About once every three batches, **Try something different** features one well-rated film from a genre that makes up less than 5% of your matched ratings. It respects your filters and skips the suggestion when there’s no suitable film. Movie Night, country discovery, similar films and watchlist-only searches keep their usual selection rules.

Recommendations exclude TV adaptations and spin-offs identified by TMDB keywords or known film and collection IDs. Incomplete metadata can let some through. Select **Not interested** or **Seen it** to hide a pick in this browser.

**Franchises** automatically checks your watched films against TMDB collections. Progress counts released films and skips identified optional spin-offs. Select **View all films** for release order, your ratings and upcoming installments. The next pick flags earlier films you missed and shows a prediction and streaming options when available.

**Recommended** combines your series average and the predicted rating for the next film. **Recently watched** uses diary dates. Hidden franchises stay in **Hidden** in this browser until you unhide them.

**Recommendations → Upcoming releases** ranks popular films from the next 180 days by predicted stars. Countdowns use worldwide release dates. The age limit applies, and films without enough matching history appear last.

**Discover → Watchlist** ranks your watchlist by predicted stars. Pick a country to see streaming availability, then choose subscriptions or include free films to filter the list. **Compare subscriptions** ranks services by how many distinct unwatched films they include in that country, with add-ons listed separately. The comparison uses the entire watchlist. Listings can be incomplete, and large lists take longer to check.

In **Film search**, select **Add to comparison** for two or three films, then **Compare films** to compare predictions, runtimes and viewing options for your selected country. Switching profiles clears the comparison.

With one to four related ratings, the estimated range extends half a star below and above the prediction, bounded by 0.5 and 5 stars.

Recommendation cards show your predicted stars separately from TMDB’s score. Movie Night shows a prediction for each username. When there are no related ratings, the card says “Not enough data”.

In **Film search**, choose **Actors and directors** to look up a person. Choose a title from their filmography to see your predicted rating, viewing options and similar films. Films with acting and directing credits appear once with both roles.

Choose **Films** to search for a title like `Dune` and choose the version you want, or enter `Dune (1984)` directly. **Predicted rating** estimates what you might give the film, rounded to the nearest half star. It uses your ratings for films that share a director, cast member or genre. Directors and cast carry more weight than genres. Your average rating helps keep estimates stable when there are few close matches. When the film has at least 50 TMDB votes and you’ve rated at least five other films with that many votes, the prediction uses 20% of this personal estimate and 80% of the TMDB average adjusted by your usual rating difference. Otherwise the personal estimate is the starting point. The app then checks whether you tend to rate films with similar themes higher or lower than usual relative to TMDB. Shared TMDB keywords drive this adjustment, with more weight for films that also share genres. If you’ve already rated the film, you’ll see your actual rating alongside the prediction. The app excludes that film from all calculations and skips the estimate if no other films overlap.

In **Watchlist**, **Random unwatched watchlist pick** uses the same mood, age and streaming filters as Recommendations. Mood and age affect only the random pick on this tab. Choose a country for availability. The picker skips hidden films, upcoming releases and sequels whose first film you haven't seen.

Confidence describes how many distinct rated films share a director, cast member or genre with the pick. Limited means fewer than 5, moderate means 5–19 and high means 20 or more. Movie Night uses the lowest count in the group. This measures the amount of history available, not the probability you’ll like a film.

Personal recommendations and Movie Night use every rating that matches a TMDB film. The app checks every eligible watchlist entry before narrowing down the candidates. Diary details load automatically. The first lookup for a large profile can take a while. The app reuses TMDB responses in memory for up to 24 hours. With PostgreSQL configured, up to 2,048 public film and collection responses are also stored for up to seven days across restarts.

Search for a film and select **Find similar films**. Adjust the filters and select **Show similar films** to see unseen picks ranked by predicted rating. Films without a prediction come last. Select **Back to regular picks** to return to your usual recommendations.

Choose a **Mood** in personal recommendations or Movie Night to narrow the picks to comforting, feel-good, suspenseful, emotional, or mind-bending films. Mood is estimated from TMDB genres and keywords. Leave it on **Any mood** to see the full range.

You can set a maximum age rating, include or exclude watchlist films, and allow rewatches. Recommendations come in groups of four. The app favors variety across batches, including themes, franchises, directors and lead actors. With fewer than five matched ratings, community scores carry more weight in ranking. **More recommendations** adds another group without repeating titles. If a lookup fails, select **Retry failed lookups** to reuse successful requests in the same session.

### Where to watch

Choose a country in the recommendation or Movie Night filters, then open **Where to watch** on each card for JustWatch listings. Select **My streaming services** to limit picks to those services. Select **Include free films, with or without ads** to include free viewing options. If there aren’t enough matches, select **Include rentals**. The app remembers your country and services in the same browser. JustWatch supplies regional plan information. If it’s unavailable, the service list uses built-in exclusions.

## Saved profiles

Open your ZIP and select **Save this profile → Save profile**. Enter the six-digit code sent to the email address in the export. The app verifies access to that inbox. It cannot independently verify ownership of the Letterboxd username because ZIP contents are editable. Older profiles link to an inbox on their first verified update.

Anyone who knows the username can open the saved diary, ratings, watched films and watchlist or use Movie Night. The email stays private. To update the profile, upload a new ZIP with the same username and review the changes. Codes go to the original verified address even when the new ZIP lists a different email. Older exports require confirmation. You can undo the latest update in the same session.

Saving or opening a saved profile, including through Movie Night, automatically records predictions for unwatched, unrated watchlist films in the background. Each saved estimate includes the TMDB film ID, time and model version. Later verified saves can add the first rating dated after the prediction day. The original prediction stays fixed. After a model change, the app can drop unscored estimates for films no longer on the watchlist or in the ratings once both lists fully match. These records are private and are removed with the profile. The example and unsaved uploads are excluded.

Opening or saving a profile remembers its username in this browser. On your next visit the app checks that the profile is available before opening it. Use **Switch profile** to change profiles or **Forget this device** to return to the opening screen and clear the username and local update credentials. Remembering a username gives view access only.

On a personal device, **Remember this browser** allows updates for 30 days. Load a saved username and open **Manage profile** to delete the saved profile or change its email. Both require fresh verification. Changing email verifies both inboxes and revokes remembered browsers. Deleting a profile removes its saved data, backup and remembered browsers. It also clears that profile’s feedback and sign-in token in the current browser. Other browsers retain local data. General browser preferences and the separate Neon Auth account remain.

## Movie Night

After loading two or more profiles in **Find a film**, choose **Create Group Wrapped** for a downloadable graphic in your selected colors. It summarizes shared viewing and ratings without including usernames.

1. Save a profile for each person.
2. Enter your username or select **Use my loaded profile**. In **Compatibility**, enter one friend’s username. In **Find a film**, enter one or more friends’ usernames separated by commas. Select **Load profiles**.
3. Choose **Compatibility** for shared favorites, rating differences and genre comparisons. Select **Create compatibility card** to preview a Story (1080 × 1920) or square PNG. Usernames are hidden unless you select **Show usernames**. The download matches the preview.
4. Open **Find a film** to review the shared watchlist, adjust filters and select **Find movie-night picks**. The shared watchlist shows up to five posters, followed by a table of the remaining titles. Groups go straight to this view. Scores and compatibility cards are for pairs only.

Compatibility measures rating agreement across films you both rated. A match scores 100% and a 4½-star gap scores 0%, averaged across shared films. Below the score you’ll see shared favorites (both rated at least four stars) and the five biggest rating differences among the remaining films.

Films everyone saved and nobody has watched come first. Group ranking favors the highest minimum predicted rating, then the highest combined prediction. Among similarly ranked picks, the app favors viewers whose preferences have appeared less often in earlier batches. Each card shows individual estimates when available. By default, films anyone has seen are excluded. Allowing a rewatch admits films seen by just one person. Everyone must have seen a series opener before its sequels can appear.

## Data and film details

ZIP uploads stay in the current session unless you choose to save a profile. Saved profiles store the film data and diary dates needed by the app. The database stores no raw ZIPs, reviews, or unrelated account details.

In **Evolution**, choose month, quarter or year above the timeline. Rating differences and hidden gems each show up to five films on desktop and six on screens up to 760 pixels wide. **Hidden gems** includes favorites released at least six months ago with 1–999 TMDB votes and a TMDB popularity score below 10. Films on either of TMDB’s daily and weekly top 20 trending lists are excluded.

Film matching checks the title, original title and alternate names within one year of the Letterboxd year. When titles overlap, a feature matching the exact year takes priority. Vote count, popularity and runtime help resolve ties. The app flags unusually long runtimes for review and only searches TMDB’s film catalog. This helps when a festival premiere and wider release fall in different years. Search with a year to see nearby matches.

**Movie records** lists the longest and oldest films in the selected period. Busiest days and consecutive-day streaks use dated diary entries. All ties are included.

**Cinema personality** uses the full watched library for viewing habits and at least 10 rated films for scoring patterns. The strongest pattern gives the profile a name. Scales cover release era, TMDB vote counts, genre variety, generosity and rating spread when data is available. **What you love** compares genres, release decades and runtime bands with at least three ratings each. To keep a handful of high ratings from dominating, the ranking adds the equivalent of five ratings at your personal average. The cards show your actual averages.

**Your signature films** shows up to five films on desktop and six on mobile. Picks combine high ratings with recurring preferences, directors and differences from TMDB. Missing artwork never lowers a score. **Your favorite themes** groups related keywords and requires at least three films rated 4 stars or higher, two distinct examples and a theme average at least as high as your overall average. Film counts include unrated watches. The two sections avoid repeating collections and title prefixes.

**Cinema blind spots** highlights up to five standalone classics from directors outside your matched library, prioritizing genres you haven’t explored. It checks up to three pages of films released at least 20 years ago with 3,000 or more TMDB votes. **Share cinema personality** exports a square card with your theme colors, up to five signature posters and optional username.

Select a highlighted date in **Viewing calendar** to see the films you logged. **Biggest rating differences with TMDB** shows your rating, the TMDB average on a five-star scale and the difference below each poster. A positive gap means you rated the film higher.

Average rating, rating distribution, five-star favorites and TMDB comparisons use one current rating per film from ratings.csv. If the ratings file is missing, the latest rated diary entry for each film is used.

**Unique films** counts each film once. **Total viewings** includes rewatches. All-time totals count watched and rated films without diary dates once. Year filters use dated diary entries.

Open **Review film matches** on Dashboard to check flagged titles or search for the correct TMDB entry. Corrections on uploads are kept when you save the export. Corrections on saved profiles require a remembered browser or email verification.

Hours watched and genre counts include each watched or rated film once, plus additional diary viewings. They use available TMDB runtimes and genres. Only diary entries contribute to the monthly chart, calendar, most watched films and rating history.

## Email verification

Set `NEON_AUTH_URL` to your Neon Auth base URL and `APP_ORIGIN` to your dashboard’s HTTPS origin in Streamlit secrets or environment variables. Allow that origin in Neon Auth. Without both settings, email verification is disabled.

Each address can request one code per minute, five per hour and ten per day. Across the app, the limits are 50 per hour and 200 per day. These rolling limits include failed delivery attempts. Codes allow three attempts within ten minutes. Neon may enforce shorter limits.

## Run locally

Use Python 3.11 or later. Installing from `requirements.txt` automatically applies the pins in `requirements.lock`.

Exports can include up to 25,000 distinct films and 100,000 total rows across the diary, ratings, watched and watchlist files. Rewatches count toward the row limit.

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

Before starting a new database-backed deployment or upgrading one, run `python migrate.py` with `PROFILE_DATABASE_URL` in the environment or local `.env`. Use a role with schema permissions. The command applies pending SQL files from `migrations/` once, in filename order. The dashboard needs read and write access to the data tables and uses up to five connections per process.

For Streamlit Community Cloud, use `dashboard.py` as the entry point and configure both values in **Settings → Secrets**. Keep credentials out of Git.

To refresh the bundled example, replace `diary.csv` and `example-export.zip` with matching data, then run `python api_test.py` to regenerate `final_enriched_diary.csv` and `example-watched.csv`.

### Performance

The app reuses saved profiles for up to 30 seconds per server. Saves, corrections, email changes, undo and deletion clear that server’s copy immediately. A profile change on a different server may take up to 30 seconds to appear. The app checks permissions again when you make changes.

Opening Watchlist or Franchises can save the results alongside a saved profile in PostgreSQL. Results are reused for the same profile version, calendar day and prediction model. Uploads without a save stay in the session. Streaming availability is checked separately.

Set `PERFORMANCE_LOG=1` to log server timings for each full page run. The logs include the page name and milliseconds spent loading the profile, preparing the library and navigation, and rendering. They exclude browser rendering and network transfer to the viewer.

GitHub Actions runs the tests on pushes and pull requests with a temporary PostgreSQL database. Set TEST_DATABASE_URL to a disposable local database to include the saved profile tests locally.

```bash
python -m unittest discover -s tests -v
```

This product uses the TMDB API but is not endorsed or certified by TMDB.

## Developer prediction checks

Run these commands locally with the environment variables described above. The reports stay off the dashboard.

- `python prediction_audit.py example-export.zip --all-ratings` tests each matched film with its rating removed from the entire calculation.
- `python prediction_audit.py first.zip second.zip` compares the current model with keyword, genre and franchise variants on identical films per profile. It holds out the newest 20% by rating date, keeping ties together. All variants use only the earlier ratings for training. Keep personal exports outside the repository.
- `python prediction_audit.py --future` reads completed watchlist predictions from PostgreSQL and reports outcomes separately by model version. Same-day and undated ratings are excluded because their order is uncertain.

Each report shows the sample size, mean absolute error in stars and percentage within half a star. Films without a prediction are excluded.
