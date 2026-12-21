# MovyMate

Find Indian movies by language, genre, actor or director. Save favourites to your watchlist or ask for a recommendation in English, Hindi, Gujarati or Hinglish.

> **Try asking** “3 Idiots jaisi comedy, 2015 ke baad, IMDb 7 se upar.”

![MovyMate showing movie search, filters and results](docs/screenshots/desktop.png)

## Start MovyMate on Windows

Already set up? Open PowerShell in the project folder and run this command.

```powershell
.\.venv\Scripts\python.exe -B app.py --open
```

Open [MovyMate](http://127.0.0.1:8501/) if the browser stays closed. Keep the terminal open while browsing. Press **Ctrl+C** to stop.

## First time here?

Install Python 3.11+ and Git. Run these commands once in PowerShell. If you already have the project open, skip the first two lines.

```powershell
git clone https://github.com/Zeelmakwana/MovyMate.git
cd MovyMate
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe update_project.py
.\.venv\Scripts\python.exe -B app.py --open
```

The first build downloads several hundred MB. The latest `main` works without a separate CSV or API key.

**Daily updates are optional.** Run `.\schedule-daily.ps1` once to schedule a silent 7 PM update when your laptop is plugged in, online and idle.

## How it works

MovyMate uses Python, FastAPI and SQLite. It checks each movie’s title and year against at least two sources. Ratings and other details may come from one source. Keep the catalog for personal use.

[Local AI setup](docs/guide.md#ask-ai) · [Developer guide](docs/guide.md) · [Data sources and credits](docs/guide.md#sources-and-attribution)

Built by [Zeel Makwana](https://github.com/Zeelmakwana).
