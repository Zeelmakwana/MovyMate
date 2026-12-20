"""Resolve project paths independently of the working directory."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
SEED = ROOT / "seed" / "original.csv"
CACHE = ROOT / ".source-cache"
DATA = ROOT / "data"
DATABASE = Path(os.getenv("FILM_CATALOG_PATH", DATA / "film_catalog.sqlite3")).expanduser().resolve()
TMDB_DATABASE = Path(os.getenv("MOVIE_DB_PATH", DATA / "movies.sqlite3")).expanduser().resolve()
