import sqlite3
from contextlib import closing
from movymate.verification import verify
import tempfile
import unittest
from pathlib import Path

from movymate.pipeline import Catalog, add_archive, add_certificates, add_wikidata, publish


class ArchiveTests(unittest.TestCase):
    def test_eligibility_identity_and_language_evidence(self):
        cat=Catalog()
        add_wikidata(cat,{"Q1":{"title":["Example"],"year":["1965-01-01"],"language":["Gujarati"],
                                "country":["India"],"imdb":["tt1234567"],"director":["Director A"]}})
        add_archive(cat,[{"id":"A","title":"Example","year":1965,"country":["India"],"language":["Gujarati"],
                          "imdbId":"1234567","director":["Director A"]},
                         {"id":"B","title":"Example","year":2001,"country":["India"],"language":["Tamil"]},
                         {"id":"C","title":"Old","year":1950,"country":["India"]},
                         {"id":"D","title":"Foreign","year":2023,"country":["Japan"],"language":["Japanese"]}])
        self.assertEqual(len(cat.films),2)
        self.assertEqual(len(cat.films[0]["sources"]),2)
        self.assertFalse(cat.films[0]["audio"])
        self.assertEqual(len(cat.pending),2)
        cert={"certificate_id":"cert","cert_no":"123","title":"Example (Dubbed)",
              "matched_title":"Example","film_name_full":"EXAMPLE (DUBBED) (HINDI)",
              "imdb_id":"1234567","year":"1965","cert_date":"22072022.0",
              "credit_director":"Director A","directors":"Director A","duration":"111.00 MM.SS",
              "runtime":"111","revision":"abc","countries":"India"}
        add_certificates(cat,[cert])
        self.assertEqual(len(cat.films),2)
        self.assertEqual(len(cat.films[0]["audio"]),1)
        add_wikidata(cat,{"Q2":{"title":["Example"],"year":["2001-03-06"],"country":["India"],"archive":["B"]}})
        cat.films = verify(cat, {"tt1234567": dict(kind="movie", adult="0", primary="Example",
                                                  original="Example", year=1965, genres=[])})
        with tempfile.TemporaryDirectory() as t:
            dbfile=Path(t)/"archive.sqlite3"
            publish(cat,dbfile)
            publish(cat,dbfile)
            with closing(sqlite3.connect(dbfile)) as db:
                self.assertEqual(db.execute("SELECT count(*) FROM movies").fetchone()[0],2)
                self.assertEqual(db.execute("SELECT count(*) FROM audio").fetchone()[0],1)
                self.assertEqual(db.execute("PRAGMA integrity_check").fetchone()[0],"ok")
                self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(),[])

    def test_one_certificate_cannot_merge_two_similarly_named_films(self):
        cat=Catalog()
        cat.add("Wikidata","Q2","","Example",1965,{"imdb":"tt1234567"},directors=["Director A"])
        other=cat.add("Indiancine.ma","B","","Example",1965,{"imdb":"tt7654321"},directors=["Director A"])
        self.assertEqual(len(cat.films),2)
        self.assertTrue(other)
        cat.add("Test","conflict","","Example",1965,{"imdb":"tt1234567","archive":"Z"})
        self.assertEqual(cat.external["archive","Z"],0)


