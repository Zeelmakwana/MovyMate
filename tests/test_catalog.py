import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from io import BytesIO
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

from movymate.sources.tmdb_cache import catalog_state, connect, initialize
from movymate.sources.tmdb import TMDB, daily


def details(tid, imdb, title):
    return dict(id=tid, imdb_id=imdb, title=title, adult=False, release_date="2026-11-25",
                overview="A family solves a mystery.", original_language="gu", origin_country=["IN"],
                genres=[{"name": "Mystery"}], credits={"crew": [{"name": "A Director", "job": "Director"}],
                "cast": [{"order": 0, "name": "An Actor"}]}, vote_count=12, vote_average=7.5,
                status="Released", runtime=109, poster_path="/example.jpg")


class CatalogSyncTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / "movies.sqlite3"
        seed = Path(folder.name) / "original.csv"
        seed.write_text(
            "movie_id,movie_name,year,genre,overview,director,cast\n"
            "tt15354916,Jawan,2023,Action,Add a Plot,,\n"
            "tt0077451,Don,1978,Action,,,\n"
            "tt0000002,Don,2006,Action,,,\n"
            "tt0000003,Don,2007,Action,,,\n",
            encoding="utf-8",
        )
        initialize(path, seed)
        self.db = connect(path)
        self.addCleanup(self.db.close)
        self.client = TMDB("test")
        self.now = datetime(2026, 11, 25, tzinfo=timezone.utc)
        self.records = {91: details(91, "tt15354916", "Jawan"), 92: details(92, "tt0000000001", "Don")}
        self.fail_id = None
        self.gone_id = None

    def response(self, req, timeout):
        url = urlsplit(req.full_url)
        path = url.path.removeprefix("/3")
        params = parse_qs(url.query)
        if path == "/discover/movie":
            self.assertEqual(params["with_origin_country"], ["IN"])
            self.assertEqual(params["include_adult"], ["false"])
            # Put the two movies on separate pages to exercise pagination.
            payload = {"total_pages": 2, "results": [{"id": 90 + int(params["page"][0])}]}
        elif path == "/movie/changes":
            payload = {"total_pages": 1, "results": [{"id": 91}, {"id": 92}]}
        elif path.startswith("/find/"):
            self.assertEqual(params["external_source"], ["imdb_id"])
            payload = {"movie_results": [{"id": 91}] if path.endswith("tt15354916") else []}
        else:
            tid = int(path.rsplit("/", 1)[1])
            self.assertEqual(params["append_to_response"], ["credits"])
            if tid == self.fail_id:
                raise TimeoutError("offline")
            if tid == self.gone_id:
                raise HTTPError(req.full_url, 404, "gone", {}, None)
            payload = self.records[tid]
        return BytesIO(json.dumps(payload).encode())

    def sync(self):
        with patch("movymate.sources.tmdb.urlopen", self.response), patch("movymate.sources.tmdb.time.sleep"):
            daily(self.db, self.client, self.now)

    def count(self):
        return self.db.execute("SELECT count(*) FROM movies WHERE visible=1").fetchone()[0]

    def test_empty_cache_can_sync_without_local_csv(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "fresh.sqlite3"
            initialize(path, Path(folder) / "missing.csv")
            db = connect(path)
            try:
                with patch.object(self, "db", db):
                    self.assertEqual(self.count(), 0)
                    self.sync()
                    self.assertEqual(self.count(), 2)
            finally:
                db.close()

    def test_seed_preserves_identity_and_cleans_unknowns(self):
        self.assertEqual(self.count(), 4)
        dons = self.db.execute("SELECT year FROM movies WHERE movie_name='Don' ORDER BY year")
        self.assertEqual([r[0] for r in dons], [1978, 2006, 2007])
        self.assertFalse(self.db.execute("SELECT 1 FROM movies WHERE overview='Add a Plot'").fetchone())

    def test_upsert_corrections_failure_and_recovery(self):
        self.sync()
        self.assertEqual(self.count(), 5)
        r = self.db.execute("SELECT * FROM movies WHERE tmdb_id=92").fetchone()
        self.assertEqual((r["original_language"], r["director"], r["cast"]), ("gu", "A Director", "An Actor"))
        self.sync()
        self.assertEqual(self.count(), 5)
        old = dict(catalog_state(self.db))
        self.now += timedelta(days=1)
        self.records[91]["release_date"] = "2023-09-07"
        self.records[91]["overview"] = "Updated overview."
        self.fail_id = 92
        with self.assertRaises(TimeoutError):
            self.sync()
        self.assertEqual(dict(catalog_state(self.db)), old)
        self.assertEqual(self.db.execute("SELECT year FROM movies WHERE tmdb_id=91").fetchone()[0], 2026)
        self.fail_id = None
        self.gone_id = 92
        self.sync()
        self.assertEqual(self.count(), 4)
        self.assertEqual(self.db.execute("SELECT year FROM movies WHERE tmdb_id=91").fetchone()[0], 2023)
        self.assertEqual(catalog_state(self.db)["last_daily"], "2026-11-26")

    def test_new_id_missing_imdb_can_later_link_to_seed(self):
        self.records[92]["imdb_id"] = None
        self.sync()
        self.assertEqual(self.count(), 5)
        self.records[92]["imdb_id"] = "tt0077451"
        self.sync()
        self.assertEqual(self.count(), 4)
        row = self.db.execute("SELECT * FROM movies WHERE tmdb_id=92").fetchone()
        self.assertEqual((row["imdb_id"], row["seed"]), ("tt0077451", 1))


if __name__ == "__main__":
    unittest.main()
