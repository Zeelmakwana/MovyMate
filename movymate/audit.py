"""Read-only audit of the current SQLite snapshot, its proofs and all three exports."""
import csv
import json
import sqlite3
from contextlib import closing
from itertools import groupby, zip_longest

from .exports import EXPORTS, targets
from .paths import DATABASE
from .verification import PRIMARY, normalize


def validate(db):
    if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
        raise ValueError("SQLite integrity check failed")
    if db.execute("PRAGMA foreign_key_check").fetchone():
        raise ValueError("Dangling film references")
    if db.execute("""SELECT 1 FROM movies m LEFT JOIN checks c ON c.movie_id=m.id
        WHERE c.source_count IS NULL OR c.source_count<2 OR m.year<1951
        OR m.hindi_audio!=EXISTS(SELECT 1 FROM audio WHERE movie_id=m.id)
        OR NOT EXISTS(SELECT 1 FROM titles WHERE movie_id=m.id AND title=m.movie_name)
        OR NOT EXISTS(SELECT 1 FROM sources WHERE movie_id=m.id)
        OR (m.imdb_id IS NOT NULL AND NOT EXISTS(
            SELECT 1 FROM sources WHERE movie_id=m.id AND source='IMDb' AND source_id=m.imdb_id))
        LIMIT 1""").fetchone():
        raise ValueError("Incomplete identity, proof or audio evidence")
    if db.execute("SELECT 1 FROM pending JOIN sources USING(source,source_id) LIMIT 1").fetchone():
        raise ValueError("Accepted and rejected source overlap")
    # Check one film at a time instead of keeping every provider's aliases in RAM.
    evidence = db.execute("""
        SELECT m.id,m.movie_name,m.year,c.confirmed_by,c.source_count,p.source,p.names,p.year
        FROM movies m JOIN checks c ON c.movie_id=m.id
        LEFT JOIN sources s ON s.movie_id=m.id
        LEFT JOIN proof p ON p.movie_id=s.movie_id AND p.source=s.source AND p.source_id=s.source_id
        ORDER BY m.id""")
    total = 0
    for mid, group in groupby(evidence, key=lambda row: row[0]):
        records = set()
        key = None
        for _, title, year, confirmed_by, count, source, names, claimed_year in group:
            if source in PRIMARY and claimed_year:
                if key is None:
                    key = normalize(title)
                if not key or claimed_year != year or not any(normalize(x)==key for x in json.loads(names)):
                    raise ValueError(f"Conflicting title or year for {mid}")
                records.add(source)
        if records != set(confirmed_by.split(", ")) or len(records)!=count:
            raise ValueError(f"Incorrect confirmation count for {mid}")
        total += 1
    return total


def compare(db, files):
    for name, query in EXPORTS.items():
        result = db.execute(query)
        with files[name].open(encoding="utf-8-sig", newline="") as f:
            reader = csv.reader(f)
            if next(reader) != [c[0] for c in result.description]:
                raise ValueError(f"Column mismatch in {name}")
            n = 0
            for n, (expected, actual) in enumerate(zip_longest(result, reader), 1):
                if expected is None or actual != [str(v) if v is not None else "" for v in expected]:
                    raise ValueError(f"Data mismatch in {name} at row {n}")
        print(f"{name} matches ({n:,} rows)")


if __name__ == "__main__":
    with closing(sqlite3.connect(DATABASE.as_uri()+"?mode=ro", uri=True)) as db:
        db.execute("BEGIN")
        print(f"{validate(db):,} titles and years cross-checked")
        compare(db, targets())
