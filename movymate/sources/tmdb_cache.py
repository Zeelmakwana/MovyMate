"""Storage and identifier checks for the optional TMDB feed."""
import csv
import sqlite3

from ..paths import SEED, TMDB_DATABASE
from ..verification import plot, year_of


def connect(path=TMDB_DATABASE):
    connection = sqlite3.connect(path, timeout=30)
    connection.row_factory = sqlite3.Row
    return connection


def initialize(path=TMDB_DATABASE, seed=SEED):
    path.parent.mkdir(parents=True, exist_ok=True)
    db = connect(path)
    try:
        if db.execute("SELECT 1 FROM sqlite_master WHERE name='state'").fetchone():
            return
        db.execute("PRAGMA journal_mode=WAL")
        with db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT 1 FROM sqlite_master WHERE name='state'").fetchone():
                return
            db.execute("""CREATE TABLE movies (
                id INTEGER PRIMARY KEY, imdb_id TEXT UNIQUE, tmdb_id INTEGER UNIQUE,
                movie_name TEXT NOT NULL, year INTEGER, genre TEXT, overview TEXT,
                director TEXT, cast TEXT, original_language TEXT, release_date TEXT,
                status TEXT, runtime INTEGER, poster_path TEXT, vote_average REAL,
                vote_count INTEGER, origin_countries TEXT, seed INTEGER DEFAULT 0,
                visible INTEGER DEFAULT 1, checked_at TEXT, lookup_at TEXT
            )""")
            db.execute("""CREATE TABLE state (
                singleton INTEGER PRIMARY KEY CHECK(singleton=1), version INTEGER NOT NULL,
                last_daily TEXT, history_before TEXT
            )""")
            with seed.open(encoding="utf-8-sig", newline="") as file:
                for r in csv.DictReader(file):
                    db.execute("""INSERT INTO movies
                        (imdb_id, movie_name, year, genre, overview, director, cast, seed)
                        VALUES (?, ?, ?, ?, ?, ?, ?, 1)""",
                        (r["movie_id"].strip(), r["movie_name"].strip(), year_of(r["year"]),
                         r["genre"].strip(), plot(r["overview"]), r["director"].strip(), r["cast"].strip()))
            db.execute("INSERT INTO state(singleton,version) VALUES (1,1)")
    finally:
        db.close()


def catalog_state(db):
    return db.execute("SELECT * FROM state WHERE singleton=1").fetchone()


def store_movie(db, movie, checked_at, matched_imdb=None):
    tid = movie["id"]
    imdb = movie.get("imdb_id") or matched_imdb
    by_tmdb = db.execute("SELECT * FROM movies WHERE tmdb_id=?", (tid,)).fetchone()
    by_imdb = db.execute("SELECT * FROM movies WHERE imdb_id=?", (imdb,)).fetchone()
    if (by_tmdb and by_tmdb["seed"] and imdb and by_tmdb["imdb_id"] != imdb):
        raise ValueError(f"Seed identifier changed for TMDB movie {tid}. Review before merging.")
    if by_imdb and by_imdb["tmdb_id"] not in (None, tid):
        raise ValueError(f"Conflicting identifiers for TMDB movie {tid}. Review before merging.")
    if by_tmdb and by_imdb and by_tmdb["id"] != by_imdb["id"]:
        db.execute("DELETE FROM movies WHERE id=?", (by_tmdb["id"],))
    previous = by_imdb or by_tmdb
    imdb = imdb or (previous["imdb_id"] if previous else None)
    title = movie.get("title") or movie.get("original_title")
    if not title:
        raise ValueError(f"TMDB movie {tid} has no title.")
    credits = movie["credits"]
    cast_names = [p["name"] for p in sorted(credits["cast"], key=lambda p: p.get("order", 9999))]
    director_names = [p["name"] for p in credits["crew"] if p.get("job") == "Director"]
    countries = movie.get("origin_country") or []
    visible = not movie["adult"] and (not countries or "IN" in countries or bool(previous and previous["seed"]))
    fields = {
        "tmdb_id": tid, "imdb_id": imdb, "movie_name": title,
        "release_date": movie.get("release_date") or None, "year": year_of(movie.get("release_date")),
        "genre": ", ".join(g["name"] for g in movie["genres"]), "overview": plot(movie.get("overview")),
        "cast": ", ".join(dict.fromkeys(cast_names)), "director": ", ".join(dict.fromkeys(director_names)),
        "original_language": movie.get("original_language"), "status": movie.get("status"),
        "runtime": movie.get("runtime") or None, "poster_path": movie.get("poster_path"),
        "vote_average": movie.get("vote_average") if movie.get("vote_count") else None,
        "vote_count": movie.get("vote_count"), "origin_countries": ", ".join(countries),
        "visible": int(visible), "checked_at": checked_at,
    }
    # All column names below come from the fixed dictionary above.
    if previous:
        assignments = ", ".join(f"{name}=?" for name in fields)
        db.execute(f"UPDATE movies SET {assignments} WHERE id=?", (*fields.values(), previous["id"]))
    else:
        names = ", ".join(fields)
        placeholders = ", ".join("?" for _ in fields)
        db.execute(f"INSERT INTO movies ({names}) VALUES ({placeholders})", tuple(fields.values()))
