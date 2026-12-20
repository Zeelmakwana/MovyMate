"""Sync the optional TMDB database or inspect its status."""
import argparse
import json
import os
import time
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from .tmdb_cache import catalog_state, connect, initialize, store_movie

DAY = timedelta(days=1)


class TMDB:
    def __init__(self, token):
        self.headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}

    def get(self, path, **params):
        url = "https://api.themoviedb.org/3" + path + "?" + urlencode(params)
        for attempt in range(5):
            try:
                request = Request(url, headers=self.headers)
                with urlopen(request, timeout=30) as response:
                    return json.load(response)
            except HTTPError as error:
                error.close()
                if error.code == 404 and path.startswith("/find/"):
                    return {"movie_results": []}
                if error.code == 404 and path.startswith("/movie/") and path[7:].isdigit():
                    return None
                if error.code != 429 and not 500 <= error.code < 600:
                    raise
                delay = error.headers.get("Retry-After", "")
                delay = int(delay) if delay.isdigit() else 2 ** attempt
                if attempt == 4 or delay > 120:
                    raise
            except (URLError, TimeoutError):
                if attempt == 4:
                    raise
                delay = 2 ** attempt
            time.sleep(delay)

    def ids(self, path, start, end, date_keys, **params):
        filters = {date_keys[0]: start.isoformat(), date_keys[1]: end.isoformat(), **params}
        first = self.get(path, page=1, **filters)
        pages = first["total_pages"]
        if pages > 500:
            if start == end:
                raise ValueError(f"TMDB page limit reached on {start} for {path}.")
            middle = start + (end - start) // 2
            return (self.ids(path, start, middle, date_keys, **params)
                    | self.ids(path, middle + DAY, end, date_keys, **params))
        found = {r["id"] for r in first["results"]}
        for page in range(2, pages + 1):
            found.update(r["id"] for r in self.get(path, page=page, **filters)["results"])
        return found

    def discover(self, start, end):
        return self.ids("/discover/movie", start, end, ("primary_release_date.gte", "primary_release_date.lte"),
                        with_origin_country="IN", include_adult="false", include_video="false",
                        sort_by="primary_release_date.asc")

    def changes(self, start, end):
        return self.ids("/movie/changes", start, end, ("start_date", "end_date"))

    def resolve(self, imdb):
        hits = self.get(f"/find/{imdb}", external_source="imdb_id")["movie_results"]
        return hits[0]["id"] if len(hits) == 1 else None

    def details(self, tid):
        record = self.get(f"/movie/{tid}", append_to_response="credits", language="en-US")
        if record is not None and record["id"] != tid:
            raise ValueError(f"Unexpected detail response for TMDB movie {tid}.")
        return record


def publish(db, client, ids, state, timestamp, matches=None, looked_up=(), daily_day=None, history_before=None):
    # Fetch first. Readers keep the last complete catalog during API calls.
    matches = matches or {}
    records = [(tid, client.details(tid)) for tid in sorted(ids)]
    with db:
        db.execute("BEGIN IMMEDIATE")
        if catalog_state(db)["version"] != state["version"]:
            raise RuntimeError("Another sync published a catalog first. Rerun this command.")
        for tid, record in records:
            imdb = matches.get(tid)
            if record is None:
                db.execute("UPDATE movies SET visible=0, checked_at=? WHERE tmdb_id=?", (timestamp, tid))
                continue
            if imdb and record.get("imdb_id") and record["imdb_id"] != imdb:
                raise ValueError(f"TMDB lookup and details disagree for {imdb}.")
            store_movie(db, record, timestamp, imdb)
        db.executemany("UPDATE movies SET lookup_at=? WHERE imdb_id=?", [(timestamp, i) for i in looked_up])
        db.execute("""UPDATE state SET version=version+1, last_daily=coalesce(?,last_daily),
                      history_before=coalesce(?,history_before) WHERE singleton=1""",
                   (daily_day, history_before))
    return len(records)


def daily(db, client, now):
    today = now.date()
    timestamp = now.isoformat(timespec="seconds")
    state = catalog_state(db)
    last = date.fromisoformat(state["last_daily"]) if state["last_daily"] else today
    if last > today:
        raise ValueError("Last sync is in the future. Check the system clock.")
    known = {row[0] for row in db.execute("SELECT tmdb_id FROM movies WHERE tmdb_id IS NOT NULL")}

    # Cover missed releases after downtime. Refresh known recent releases weekly.
    recent_start = min(today - 7 * DAY, last - DAY)
    recent = client.discover(recent_start, today + 30 * DAY)
    recently_fetched = {row[0] for row in db.execute(
        "SELECT tmdb_id FROM movies WHERE tmdb_id IS NOT NULL AND checked_at>=?",
        ((now - 7 * DAY).isoformat(timespec="seconds"),))}
    ids = recent - recently_fetched

    # Walk backwards through history automatically. Restart after a complete sweep.
    boundary = date.fromisoformat(state["history_before"]) if state["history_before"] else recent_start
    if last != today or state["last_daily"] is None:
        if boundary <= date(1900, 1, 1):
            boundary = recent_start
        new_boundary = max(boundary - 30 * DAY, date(1900, 1, 1))
        ids.update(client.discover(new_boundary, boundary - DAY) - known)
        boundary = new_boundary

    if known:
        changed = client.changes(max(today - 13 * DAY, last - DAY), today)
        ids.update(changed & known)
        # Also rotate through older records for fields that may lack change events.
        ids.update(row[0] for row in db.execute("""SELECT tmdb_id FROM movies
            WHERE tmdb_id IS NOT NULL AND checked_at<? ORDER BY checked_at,id LIMIT 50""",
            ((now - 7 * DAY).isoformat(timespec="seconds"),)))

    lookup = [row[0] for row in db.execute("""SELECT imdb_id FROM movies
        WHERE seed=1 AND tmdb_id IS NULL AND (lookup_at IS NULL OR lookup_at<?)
        ORDER BY lookup_at,id LIMIT 30""", ((now - 30 * DAY).isoformat(timespec="seconds"),))]
    matches = {}
    for imdb in lookup:
        tid = client.resolve(imdb)
        if tid is not None:
            if tid in matches and matches[tid] != imdb:
                raise ValueError(f"Two seed records map to TMDB movie {tid}.")
            matches[tid] = imdb
    ids.update(matches)
    count = publish(db, client, ids, state, timestamp, matches, lookup, today.isoformat(), boundary.isoformat())
    print(f"Daily sync complete. Checked {count} movie details and {len(lookup)} seed IDs.")


def backfill(db, client, year, now):
    for month in range(1, 13):
        start = date(year, month, 1)
        end = date(year + int(month == 12), month % 12 + 1, 1) - DAY
        state = catalog_state(db)
        known = {row[0] for row in db.execute("SELECT tmdb_id FROM movies WHERE tmdb_id IS NOT NULL")}
        new = client.discover(start, end) - known
        if new:
            publish(db, client, new, state, now.isoformat(timespec="seconds"))
        print(f"{start:%Y-%m} complete. Checked {len(new)} new IDs.", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("daily", help="Discover new films and update the catalog")
    fill = sub.add_parser("backfill", help="Import missing Indian films for a release year")
    fill.add_argument("year", type=int, choices=range(1880, 2100), metavar="YEAR")
    sub.add_parser("status", help="Show catalog counts and last successful daily sync")
    args = parser.parse_args()
    initialize()
    with closing(connect()) as db:
        if args.command != "status":
            token = os.environ.get("TMDB_READ_TOKEN", "").strip()
            if not token:
                parser.exit(2, "Set TMDB_READ_TOKEN to your TMDB API Read Access Token.\n")
            client = TMDB(token)
            now = datetime.now(timezone.utc)
            if args.command == "daily":
                daily(db, client, now)
            else:
                backfill(db, client, args.year, now)
        state = catalog_state(db)
        counts = db.execute("SELECT count(*), count(tmdb_id) FROM movies WHERE visible=1").fetchone()
        print(f"Visible movies: {counts[0]} | TMDB-linked: {counts[1]} | Last daily sync (UTC): "
              f"{state['last_daily'] or 'never'}")


if __name__ == "__main__":
    main()
