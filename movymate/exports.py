"""Stage both movie datasets and the coverage report from a single read transaction."""
import csv
import shutil
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path

from .paths import DATABASE

IMDB_CSV = "movies_imdb.csv"
EXPORTS = {
    "movies.csv": """SELECT m.*, c.confirmed_by, c.source_count, c.runtime AS runtime_minutes,
                    c.rating AS imdb_rating,c.votes AS imdb_votes,c.format, r.synced_utc
                    FROM movies m JOIN checks c ON c.movie_id=m.id CROSS JOIN refresh r
                    ORDER BY year,movie_name,id""",
    "coverage.csv": "SELECT * FROM coverage ORDER BY year,language",
    IMDB_CSV: """SELECT row_number() OVER (ORDER BY year DESC,movie_name,id)-1 AS "",
                    imdb_id AS movie_id,movie_name,year,genre,overview,director,"cast"
                    FROM movies WHERE imdb_id IS NOT NULL ORDER BY year DESC,movie_name,id""",
}


def targets(database=DATABASE, directory=None):
    dest = Path(directory or database.parent)
    return {name: dest / name for name in EXPORTS}


def export(directory=None, database=DATABASE):
    dest = Path(directory or database.parent)
    dest.mkdir(parents=True, exist_ok=True)
    files = targets(database, dest)
    with tempfile.TemporaryDirectory(dir=dest) as temp:
        stage = Path(temp)
        with closing(sqlite3.connect(f"{database.as_uri()}?mode=ro", uri=True)) as db:
            db.execute("BEGIN")
            for name, query in EXPORTS.items():
                path = stage / name
                result = db.execute(query)
                with path.open("w", newline="", encoding="utf-8-sig") as output:
                    writer = csv.writer(output)
                    writer.writerow(c[0] for c in result.description)
                    writer.writerows(result)
        # Windows may have an export open in Excel. Restore the previous set on failure.
        replaced = []
        try:
            for name, path in files.items():
                backup = stage / (name+".bak")
                if path.exists():
                    shutil.copy2(path, backup)
                (stage/name).replace(path)
                replaced.append((path,backup))
        except OSError:
            for path, backup in reversed(replaced):
                if backup.exists():
                    backup.replace(path)
                else:
                    path.unlink(missing_ok=True)
            raise
    print("Wrote both film exports and coverage.csv", flush=True)


if __name__ == "__main__":
    with closing(sqlite3.connect(str(DATABASE)+".lock",timeout=1)) as lock:
        lock.execute("BEGIN IMMEDIATE")
        export()
