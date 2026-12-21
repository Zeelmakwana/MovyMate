# MovyMate developer guide

[Back to setup and launch](../README.md) · [Local AI](#ask-ai) · [Updates](#automatic-updates-and-recovery) · [Tests](#tests) · [Credits](#sources-and-attribution)

Run commands from the project root. The Windows examples use PowerShell.

## Project map

| Where | What belongs here |
| --- | --- |
| [app.py](../app.py) | Starts the local FastAPI server and handles browser requests |
| [web/](../web/) | Page, styles, JavaScript, logo and artwork |
| [movymate/](../movymate/) | Catalog pipeline, verification, local AI, recommendations, exports and audit |
| [movymate/sources/](../movymate/sources/) | Public feeds, IMDb, optional TMDB and [local CSV import](../movymate/sources/seed.py) |
| [movymate/paths.py](../movymate/paths.py) | Shared locations for downloaded files, input data and databases |
| `seed/` | Optional local CSV for matching plots and credits |
| `data/` | Generated datasets, database, job state and local backup |
| [update_project.py](../update_project.py) and [schedule-daily.ps1](../schedule-daily.ps1) | Updater and Windows task installer |
| [tests/](../tests/) | Unit tests and browser checks |

For a change to film matching, start with [verification.py](../movymate/verification.py). For ranking, see [recommend.py](../movymate/recommend.py). For page behavior, see [app.js](../web/app.js).

## Use the catalog

- **Explore** supports title aliases, partial names, Indian scripts, language, genre, release years and documented Hindi audio. Press `/` to search. Most voted uses IMDb vote count. Top rated requires at least 1,000 votes. Future years are marked upcoming. A year alone cannot establish that a film has opened in cinemas.
- **For you** accepts up to five choices per category. A result must match a chosen genre, actor or director. Each unique genre contributes 40 points, director 35 and cast member 25. TF-IDF similarity on metadata adds up to 30. Vote count, rating and ID break ties. Cards explain actual matches. Missing credits can limit recommendations.
- **Watchlist** stores up to 250 catalog IDs locally in this browser. Entries that go into review disappear from results until re-confirmed. Changing browser profile or hostname changes the storage location.
- **Data & exports** opens from the header update indicator on all screens. It shows the publication time, local download timestamps, coverage by year, reasons for exclusions, downloads, and an optional manual check. The browser checks the published version every minute and when the tab becomes visible.

### Ask AI

Open [Ask AI](http://127.0.0.1:8501/#ask), select an example or type your question, then press Enter. Try “3 Idiots jaisi comedy, 2015 ke baad, IMDb 7 se upar”, “Who directed Chhello Show?” or “ગુજરાતી કોમેડી 2018 પછી”. You can open a result, check the title and year sources, or save it to your watchlist.

- [ask.py](../movymate/ask.py) reads the published database. It recognizes common English, Hinglish, Hindi and Gujarati phrases. Check the displayed filters. “Above 7” excludes 7.0, while “7+” includes it. Missing ratings fail both filters. Movie details come directly from catalog fields.
- [semantic.py](../movymate/semantic.py) uses [multilingual E5](https://huggingface.co/intfloat/multilingual-e5-small) to compare story ideas with available plot summaries. Only a subset of films has a plot. Similarity is an estimate. The original plot language is preserved.
- Click **Find similar** in a film's details to compare available stories. When a plot is unavailable, the app looks for shared genres. The selected film is excluded. You can also combine filters, such as “Hindi movies above 7 under 2 hours”.
- [models.py](../movymate/models.py) lets [SmolLM2](https://huggingface.co/HuggingFaceTB/SmolLM2-135M-Instruct) choose a suggested film from up to three retrieved candidates. The app formats the answer from the selected record. The model cannot write to the database. No API key is needed and queries stay on this computer.

For a fresh installation, run these commands once after building the database. The first downloads approximately 275 MB to `.source-cache/ai/` and verifies SHA-256 hashes. The second builds the local plot index. Regular catalog updates refresh changed plots automatically. Without the models, catalog filters and text search still work.

```powershell
.\.venv\Scripts\python.exe -m movymate.models
.\.venv\Scripts\python.exe -m movymate.semantic
```

## Optional CSV

The current `main` branch can build a catalog from public feeds without a local CSV, TMDB token or AI models. The first build needs internet access and downloads several hundred MB. Keep the generated database, CSV exports, models and source caches local.

**Optional plots and credits** — To enrich matching films, put a UTF-8 file at `seed/original.csv` before the first build. Use IMDb IDs such as `tt1234567` in `movie_id` and include these column names.

```csv
movie_id,movie_name,year,genre,overview,director,cast
```

Without plot text, story similarity is limited. Title search, filters and preference matching still work. The CSV never counts as an independent verification source. If a previous build used the CSV and all its matches disappear, the updater keeps the previous catalog. Restore the file and rerun the update.

**Version history** — The v2.0.0 release requires the CSV. Use the latest `main` for optional CSV support. Git ignores the current `seed/` folder. The original CSV was committed in v1.0.0 and remains accessible in public Git history.

## Data files

| Path | Role |
| --- | --- |
| `seed/original.csv` | Optional input. The reference snapshot used 2,199 records. Only matched films receive its text and credits. |
| `data/movies_imdb.csv` | IMDb-linked films in the original eight-column layout. The app serves this file at `/download/legacy`. |
| `data/movies.csv` | Full checked catalog including title/year sources, identifiers, languages, rating, runtime, votes and snapshot timestamp. |
| `data/coverage.csv` | Film and Hindi evidence counts per recorded year and language. Multilingual titles appear in multiple groups. |
| `data/film_catalog.sqlite3` | Application database. See `proof` for the submitted titles and years, `checks` for matching providers, `audio` for editions and `pending` for unresolved or excluded source rows. |
| `data/movies.sqlite3` | Optional separate TMDB cache. Created by the TMDB commands or when a token is configured. |
| `data/film_catalog.log` and `data/film_catalog.status.json` | Rolling job log and latest job state. The UI displays failed runs and overdue checks. |
| `.source-cache/` | Downloaded source data, optional local models and plot index. |

Edits to generated CSVs are overwritten. For a custom database, set `FILM_CATALOG_PATH` consistently for the app and the updater. Custom database locations keep all three exports next to the database. The optional TMDB cache uses `MOVIE_DB_PATH`. Use separate paths for the two schemas.

## Verification rules

1. Check scope using a source listing Indian origin, including co-productions, or evidence of Hindi audio. The original language need not be Hindi.
2. Join stable IMDb, Wikidata, archive and TMDB IDs. Where no ID matches, a unique exact normalized title, year and shared director can link records if identifiers are compatible. Normalization retains combining marks in Indian scripts.
3. Require at least two different primary providers among IMDb, Wikidata, Indiancine.ma and configured TMDB to agree on one normalized title or alias and the year. All dated primary claims must agree. If a film carries an IMDb ID, the official title feed must contain it, list an eligible film type and non-adult flag, and confirm its year. Unconfirmed entries stay in review.
4. Keep disputed identifiers and same-title, same-year, same-director, same-language collisions with distinct IDs out of the published set. Some legitimate editions and festival release variations will be excluded. The source count describes agreement across publishers. Publishers may share upstream information.
5. Seed text, CBFC Watch and a distributor edition are supporting evidence only. The Hindi flag means the sources document Hindi as an original language, listed language, certified version or specific dubbed edition. A zero means unknown. Subtitles and a regional listing alone never qualify. Edition evidence does not establish current streaming availability.
6. Individual credits, plot text, country, language, genre, runtime and ratings may come from only one provider. Ratings and votes are attributed to IMDb. The latest years, regional cinema and dubbed versions still have gaps. The catalog does not promise exhaustive or error-free coverage.

## Architecture

```mermaid
flowchart TD
    A[User] --> B[Web Interface]
    B --> C[FastAPI Backend]
    C --> D[Movie Search]
    C --> E[Recommendation Engine]
    C --> F[AI Assistant]

    D --> G[(SQLite Database)]
    E --> G
    F --> G

    E --> H[TF-IDF Similarity]
    F --> I[Multilingual E5]
    F --> J[SmolLM2]

    K[External Data Sources] --> L[Data Collection]
    L --> M[Cleaning and Matching]
    M --> N[Multi-Source Verification]
    N --> G

    O[Daily Scheduler] --> L
    G --> P[CSV Exports]
    G --> Q[Plot Embedding Index]
    Q --> I
```

## API endpoints

| Method | Endpoint | Description |
|---|---|---|
| GET | `/` | Application homepage |
| GET | `/api/catalog` | Catalog statistics |
| GET | `/api/movies` | Search and recommendations |
| GET | `/api/film/{movie_id}` | Movie details |
| GET | `/api/people` | Actor and director suggestions |
| GET | `/api/status` | Dataset update status |
| POST | `/api/ask` | AI movie assistant |
| POST | `/api/refresh` | Start a source refresh |
| GET | `/download/{name}` | Download CSV exports |

## Automatic updates and recovery

The **MovyMate Daily Sync** Windows task has one trigger at **19:00 local time**. It starts through `pythonw.exe` without a console. It requests the lowest priority and waits for an idle, plugged-in computer with a network connection. It uses the current Windows account. The task requests 10 minutes of idle time and allows a two-hour wait. Windows determines when the computer is idle. Missed runs are skipped and there is no sign-in catch-up, wake-up or automatic retry.

Once started, the job can finish writing the database and exports even if you resume work. It still uses CPU, memory and bandwidth while running. Check `data/film_catalog.log` or **Data & exports** for status. Use **Refresh sources** only when you want an immediate manual refresh. To reinstall the schedule after moving the project, run `.\schedule-daily.ps1` in PowerShell.

An update checks eligible cached feeds. The cache lifetimes are five hours for assembled Wikidata records, two hours for individual properties, 23 hours for Indiancine.ma and 24 hours for CBFC Watch. IMDb publishes daily. The updater revalidates its files after 12 hours with conditional requests. Normal checks can reuse current files. **Refresh sources** in the interface requests a fresh check with a 15-minute manual cooldown. A full check may download several hundred MB.

```powershell
.\.venv\Scripts\python.exe update_project.py
.\.venv\Scripts\python.exe update_project.py --offline
.\.venv\Scripts\python.exe update_project.py --force
.\.venv\Scripts\python.exe -m movymate.audit
```

Run one update mode at a time. Offline requires previously downloaded files. The writer lock covers refresh and exports. A failed build rolls back publication. A loss of more than 10% of verified rows or more than 15% of a monitored feed blocks publication for investigation. The transaction checks database integrity and all confirmed titles and years before commit. Once that succeeds the exporter stages the files together, replaces them individually and attempts to restore the previous set on a file error. Close locked CSVs in Excel and rerun the update. `python -m movymate.exports` can recreate the CSVs separately from the database. `python -m movymate.audit` compares all exported cells with the database and verifies source evidence.

### Running privately on a Linux server

Keep the catalog private. The [IMDb data terms](https://help.imdb.com/article/imdb/general-information/can-i-use-imdb-data-in-my-software/G5JTRESSHJBBHTGX) limit this dataset to individual personal use. A public site needs appropriate rights for all displayed data and downloads. Review those rights before publishing. The current app accepts localhost requests.

1. Use an always-on Linux server with persistent disk storage. The web app and updater need the same project directory, database, exports and cache. Use a non-root account with write access. The following example assumes `/srv/movymate` and a server clock set to UTC.
2. Copy the source, `web/` and `requirements.txt` there. Include `seed/original.csv` only if you use it. Create a fresh Linux virtual environment. Keep the Windows virtual environment, backups and generated data on the laptop.

```bash
cd /srv/movymate
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m movymate.models  # optional for AI
.venv/bin/python -B update_project.py
```

3. Configure the server's service manager to run `/srv/movymate/.venv/bin/python -B /srv/movymate/app.py` at boot under that account. Leave it listening on 127.0.0.1. For personal access use [SSH forwarding](https://man.openbsd.org/ssh.1) with `ssh -N -L 8501:127.0.0.1:8501 user@server`, substituting your account and host. Open [MovyMate](http://127.0.0.1:8501/) while connected. The local port must be free. The server continues updating when the laptop is off.
4. Add this line to the same user's [crontab](https://manpages.ubuntu.com/manpages/noble/man5/crontab.5.html) with `crontab -e`. On a UTC server, 13:30 UTC is 19:00 India time. The app reads newly published snapshots automatically.

```cron
30 13 * * * cd /srv/movymate && nice -n 15 .venv/bin/python -B update_project.py
```

5. Check the server log and run `.venv/bin/python -m movymate.audit` after its first successful update. Hosting leaves the Windows schedule intact. To move all scheduled work to the server, run `Disable-ScheduledTask -TaskName 'MovyMate Daily Sync'` on Windows after verifying the server job. Use `Enable-ScheduledTask` with the same task name to switch local updates back on.

### Optional TMDB

Set `TMDB_READ_TOKEN` in the environment available to the user running the task. A normal or forced update then attempts a TMDB sync before the main build. A failure leaves the previous cache available and reports a warning. To inspect the cache or backfill a specific year, run `python -m movymate.sources.tmdb status` or `python -m movymate.sources.tmdb backfill 2025` in the virtual environment. No token is bundled. This product uses the TMDB API but is not endorsed or certified by TMDB.

## Tests

Unit tests use temporary databases, sample inputs and simulated API responses. They run without a local CSV, downloaded models or a running server.

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -B -m unittest discover -s tests -v
```

For the browser check, [start the app](../README.md#start-movymate-on-windows) in one terminal. Wait until the homepage opens, then run this command in a **second terminal** with Google Chrome installed.

```powershell
.\.venv\Scripts\python.exe -B tests/ui_smoke.py
```

Playwright uses an isolated browser profile. The check expects the sample films in the catalog. Add `--screenshots data/screens` to save PNG previews. If you see `ERR_CONNECTION_REFUSED`, check that the first terminal is still serving the app on port 8501.

## Sources and attribution

Information courtesy of [IMDb](https://www.imdb.com). Used with permission.

- [IMDb non-commercial datasets](https://data.imdb.com/non-commercial-datasets/) supply title basics and ratings. Use this local version only for [individual personal use under IMDb's conditions](https://help.imdb.com/article/imdb/general-information/can-i-use-imdb-data-in-my-software/G5JTRESSHJBBHTGX). Do not publish or redistribute the generated catalog.
- [Indiancine.ma](https://indiancine.ma/about) supplies factual title, year, language, director, genre and identifier metadata from its archive. The project describes its research and educational purpose and the CC BY-SA 3.0 terms for contributor materials. This project filters and normalizes the metadata and links individual archive records. [Source policy](https://indiancine.ma/copyrights) · [CC BY-SA 3.0](https://creativecommons.org/licenses/by-sa/3.0/)
- [Wikidata](https://www.wikidata.org/) supplies structured titles, identifiers, release years, countries, languages, genres and credits. Structured data are CC0. Film dubbing uses explicitly modeled edition and language statements. [Licensing](https://www.wikidata.org/wiki/Wikidata:Licensing) · [Film properties](https://www.wikidata.org/wiki/Wikidata:WikiProject_Movies/Properties)
- [CBFC Watch](https://cbfc.watch/about), by Aman Bhargava, Vivek Matthew and contributors, supplies the historical certificate records. Its data repository is licensed under ODbL 1.0. This build selects Hindi certificate metadata and links a subset to film identities. The resulting certificate-based data are provided under the ODbL. A pinned source revision and certificate identifier are retained for each linked record. [Data and license](https://github.com/diagram-chasing/censor-board-cuts) · [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/)
- Netflix's separately listed [Gujarati original](https://www.netflix.com/in/title/81496006) and [Hindi edition](https://www.netflix.com/in/title/81654978) document the `Chhello Show` example. No video or images are included.
- The original IMDb-ID CSV is the user's supplied file. Its provenance should be established before redistribution. Source-specific terms apply to their respective material.
- [TMDB](https://developer.themoviedb.org/reference/discover-movie) is an optional source. [Developer terms and attribution](https://developer.themoviedb.org/docs/faq)
- BookMyShow is not a feed in this build. Its [website terms](https://in.bookmyshow.com/terms-and-conditions) restrict bulk copying. A licensed feed would be needed to include it.
