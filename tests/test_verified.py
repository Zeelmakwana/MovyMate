import csv
import gzip
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

import app
from movymate.audit import validate
from movymate.exports import export, IMDB_CSV
from movymate.sources.imdb import read_films
from movymate.pipeline import Catalog, publish, add_wikidata, add_archive, add_local
from movymate.verification import verify, duration_minutes, genres, language_names, normalize


def sample(year=2021):
    cat = Catalog()
    add_wikidata(cat,{"Q4":{"title":["Example Show"],"native":["મારો શો"],"year":["2021-01-01"],
                              "language":["Gujarati"],"country":["India"],"imdb":["tt1234567"],
                              "director":["Director A"],"cast":["Asha"],"genre":["drama film"]}})
    add_archive(cat,[dict(id="AA", title="Example Show", year=year, country=["India"],language=["Gujarati"],
                          director=["Director A"],imdbId="1234567")])
    return cat


def imdb(**options):
    return {"tt1234567":dict({"primary":"Example Show","original":"My Show","year":2021,"rating":7.4,
                             "votes":2000,"kind":"movie","adult":"0","genres":["Drama"]},**options)}


class VerificationTests(unittest.TestCase):
    def test_optional_csv_and_protection_against_losing_existing_plots(self):
        with tempfile.TemporaryDirectory() as folder:
            seed = Path(folder) / "original.csv"
            database = Path(folder) / "catalog.sqlite3"
            with patch("movymate.pipeline.SEED", seed), patch(
                    "movymate.pipeline.TMDB_DATABASE", Path(folder) / "missing.sqlite3"):
                def rebuild():
                    cat = sample()
                    add_local(cat)
                    cat.films = verify(cat, imdb())
                    publish(cat, database)

                rebuild()
                seed.write_text("movie_id,movie_name,year,genre,overview,director,cast\n"
                                "tt1234567,Example Show,2021,Drama,Example plot,Director A,Asha\n",
                                encoding="utf-8")
                rebuild()
                seed.unlink()
                with self.assertRaisesRegex(ValueError, "local CSV matches disappeared"):
                    rebuild()
                with closing(sqlite3.connect(database)) as db:
                    self.assertEqual(db.execute("SELECT overview FROM movies").fetchone()[0], "Example plot")
                    self.assertEqual(validate(db), 1)

    def test_malformed_csv_is_not_silently_skipped(self):
        with tempfile.TemporaryDirectory() as folder:
            seed = Path(folder) / "original.csv"
            seed.write_text("movie_id,movie_name\ntt1234567,Example Show\n", encoding="utf-8")
            with patch("movymate.pipeline.SEED", seed), self.assertRaisesRegex(ValueError, "missing columns"):
                add_local(sample())

    def test_display_names_keep_source_evidence_intact(self):
        cat = Catalog()
        for source in ["Wikidata", "Indiancine.ma"]:
            cat.add(source, source, "", "Friends &amp; Family", 2018, {"wikidata":"Q2"})
        film, = verify(cat, {})
        self.assertEqual(film["title"], "Friends & Family")
        self.assertEqual(film["titles"], {"Friends & Family"})
        self.assertIn("Friends &amp; Family", film["claims"]["Wikidata", "Wikidata"][0])

    def test_shared_id_does_not_override_year(self):
        cat = sample(1966)
        self.assertFalse(verify(cat,imdb()))
        self.assertEqual(cat.pending["Indiancine.ma","AA"][3],"release years disagree")

    def test_external_id_does_not_override_title_or_type(self):
        for record in (imdb(primary="Unrelated"), imdb(year=1999), imdb(kind="tvSeries"),
                       imdb(adult="1"), imdb(year=None), {}):
            with self.subTest(record=record):
                self.assertFalse(verify(sample(),record))

    def test_seed_and_certificate_do_not_count_as_publishers(self):
        cat = Catalog()
        for source in ["Indiancine.ma", "Project CSV", "CBFC Watch"]:
            cat.add(source,source,"","Same title",2011,{"archive":"AB"})
        self.assertEqual(verify(cat,{}),[])
        with tempfile.TemporaryDirectory() as folder, self.assertRaises(ValueError):
            publish(cat,Path(folder)/"denied.sqlite3")

    def test_duplicate_ids_do_not_merge_credits(self):
        cat = sample()
        add_archive(cat, [dict(id="BB",title="Example Show",year=2021,country=["India"],
                               language=["Gujarati"],director=["Director A"],imdbId="7654321")])
        records = imdb()
        records["tt7654321"] = records["tt1234567"].copy()
        self.assertEqual(verify(cat,records), [])
        self.assertIn("possible duplicate",cat.pending["Indiancine.ma","BB"][3])

    def test_canonical_terms(self):
        self.assertNotEqual(normalize("कल"), normalize("कला"))
        self.assertEqual(genres(["Drama","drama","drama film"]),{"Drama"})
        self.assertEqual(language_names(["ENGLISH","Hindi (EST)","Gujrati","Music","Hinid"]),["English","Gujarati"])
        self.assertAlmostEqual(duration_minutes("105.47 MM.SS"),105+47/60)
        with self.assertRaises(ValueError):
            duration_minutes("105.91 MM.SS")

    def test_official_gzip_subset(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            with gzip.open(base/"basics","wt",encoding="utf8") as f:
                f.write("tconst\ttitleType\tprimaryTitle\toriginalTitle\tisAdult\tstartYear\tendYear\truntimeMinutes\tgenres\n")
                f.write("tt1234567\tmovie\tExample Show\tExample\t0\t2021\t\\N\t111\tDrama,Comedy\n")
                f.write("tt9876543\tmovie\tUnrelated\tUnrelated\t0\t2021\t\\N\t\\N\t\\N\n")
            with gzip.open(base/"ratings","wt",encoding="utf8") as f:
                f.write("tconst\taverageRating\tnumVotes\ntt1234567\t7.7\t234\n")
            with patch("movymate.sources.imdb.download",side_effect=lambda kind,**kwargs:base/kind):
                films=read_films(["tt1234567"])
            self.assertEqual(list(films),["tt1234567"])
            self.assertEqual(films["tt1234567"]["votes"],234)
            self.assertEqual(films["tt1234567"]["genres"],["Drama","Comedy"])


class PublishedTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.dbfile = self.root/"snapshot.sqlite3"
        self.cat = sample()
        self.cat.films=verify(self.cat,imdb())
        publish(self.cat,self.dbfile)
        self.client=TestClient(app.app)
        self.addCleanup(self.client.close)
        dbpatch=patch.object(app,"DATABASE",self.dbfile)
        dbpatch.start()
        self.addCleanup(dbpatch.stop)

    def test_api_and_details(self):
        for term in ["My Show", "મારો શો", "ASHA","Director A"]:
            data=self.client.get("/api/movies",params={"q":term,"language":"Gujarati"}).json()
            self.assertEqual(data["total"],1)
        self.assertEqual(self.client.get("/api/movies?hindi=true").json()["total"],0)
        self.assertEqual(self.client.get("/api/movies?order=garbage").status_code,422)
        movie=self.client.get("/api/film/imdb:tt1234567").json()
        self.assertEqual(movie["source_count"],3)
        self.assertEqual(movie["genre"],"Drama")
        self.assertEqual(movie["rating"],7.4)
        self.assertEqual(self.client.get("/api/catalog").json()["coverage"],[[2021,"Gujarati",1,0]])
        self.assertEqual(self.client.get("/api/film/imdb:absent").status_code,404)

    def test_recommendations_require_a_match(self):
        data=self.client.get("/api/movies?director=Nobody").json()
        self.assertEqual(data["total"],0)
        data=self.client.get("/api/movies?preferences=Drama&preferences=drama&actor=Asha").json()
        self.assertEqual(data["items"][0]["reasons"],["Drama","Asha"])

    def test_manual_job_is_local_and_rate_limited(self):
        headers = {"origin":"http://testserver","x-movymate":"refresh"}
        with patch("app.subprocess.Popen") as launch, patch.object(app,"_worker",None), patch.object(app,"_last_request",None):
            self.assertEqual(self.client.post("/api/refresh").status_code,403)
            self.assertEqual(self.client.post("/api/refresh",headers=headers).status_code,202)
            launch.return_value.poll.return_value = 0
            self.assertEqual(self.client.post("/api/refresh",headers=headers).status_code,429)
            self.assertEqual(launch.call_count,1)
            self.assertEqual(launch.call_args.args[0][-1],"--force")

    def test_rejects_empty_database(self):
        blank=self.root/"blank.db"
        blank.touch()
        with patch.object(app,"DATABASE",blank):
            self.assertEqual(self.client.get("/api/status").status_code,503)

    def test_publication_rolls_back(self):
        with closing(sqlite3.connect(self.dbfile)) as db:
            db.execute("CREATE TRIGGER fail BEFORE INSERT ON movies BEGIN SELECT RAISE(ABORT,'test'); END")
        with self.assertRaises(sqlite3.IntegrityError):
            publish(self.cat,self.dbfile)
        with closing(sqlite3.connect(self.dbfile)) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM checks").fetchone()[0],1)
            self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(),[])

    def test_audit_rejects_missing_or_conflicting_evidence(self):
        with closing(sqlite3.connect(self.dbfile)) as db:
            self.assertEqual(validate(db),1)
            db.execute("UPDATE proof SET year=2000 WHERE source='IMDb'")
            with self.assertRaisesRegex(ValueError, "Conflicting title or year"):
                validate(db)
            db.rollback()
            db.execute("DELETE FROM proof WHERE source='IMDb'")
            with self.assertRaisesRegex(ValueError, "Incorrect confirmation count"):
                validate(db)

    def test_export_and_locked_file(self):
        export(database=self.dbfile)
        with (self.root/IMDB_CSV).open(encoding="utf-8-sig",newline="") as file:
            self.assertEqual(next(csv.DictReader(file))["movie_id"],"tt1234567")
        (self.root/"movies.csv").write_text("old",encoding="utf8")
        replace = Path.replace
        def locked(src,dest):
            if dest.name=="coverage.csv":
                raise PermissionError("File open")
            return replace(src,dest)
        with patch.object(Path,"replace",locked),self.assertRaises(PermissionError):
            export(database=self.dbfile)
        self.assertEqual((self.root/"movies.csv").read_text(encoding="utf8"),"old")
