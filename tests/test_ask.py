import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
import app
from movymate import semantic
from movymate.ask import numeric_filters, clean, vocabulary
from movymate.pipeline import Catalog, publish
from movymate.verification import verify


class AskTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        path = Path(tmp.name)/"ask.sqlite3"
        cls.db = patch.object(app,"DATABASE",path)
        cls.db.start()
        cls.addClassCleanup(cls.db.stop)
        cls.addClassCleanup(vocabulary.cache_clear)
        cat = Catalog()
        for n,(title,year,language,rating) in enumerate([
            ("College Friends",2009,"Hindi",8.1), ("Friends Reunited",2019,"Gujarati",8.0),
            ("Earlier",2015,"Gujarati",8.0), ("Tie",2020,"Gujarati",7.0),
            ("No Rating",2020,"Gujarati",None), ("Who",2023,"Tamil",7.5),
        ]):
            names = [title,"મિત્રો"] if n==1 else [title]
            for source in ("Wikidata","Indiancine.ma"):
                cat.add(source,str(n),"https://example.org/film",title,year,{"wikidata":str(n+1)},
                        aliases=names,genres=["Comedy"],languages=[language],countries=["India"],
                        directors=["A Director"],cast=["An Actor"],overview="Friends meet after college.")
            cat.films[-1]["titles"].update(names)
            cat.films[-1]["imdb"] = dict(rating=rating,votes=1000 if rating else None,
                                         runtime=90 if n == 1 else 120)
        cat.films = verify(cat,{})
        publish(cat,path)
        cls.client = TestClient(app.app)
        cls.addClassCleanup(cls.client.close)

    def ask(self,question):
        with patch("movymate.models.installed",return_value=False):
            result = self.client.post("/api/ask",json={"question":question})
        self.assertEqual(result.status_code,200)
        return result.json()

    def test_strict_filters_across_languages(self):
        for q in ("Gujarati comedy after 2015 rated above 7",
                  "Gujarati comedy 2015 ke baad IMDb 7 se upar",
                  "गुजराती कॉमेडी २०१५ के बाद IMDb ७ से ऊपर",
                  "ગુજરાતી કોમેડી ૨૦૧૫ પછી ૭ થી વધુ"):
            with self.subTest(q=q):
                result=self.ask(q)
                self.assertEqual([i["movie_name"] for i in result["items"]],["Friends Reunited"])
                self.assertEqual(len(result["items"][0]["sources"]),2)

    def test_inclusive_rating_and_missing_values(self):
        self.assertEqual(numeric_filters(clean("since 2015 IMDb 7.5+")),
                         [("year",">=",2015),("rating",">=",7.5)])
        self.assertEqual(len(self.ask("Gujarati comedy after 2015 IMDb 7+")["items"]),2)
        self.assertFalse(self.ask("Gujarati comedy after 2030")["items"])

    def test_similar_excludes_anchor_and_keeps_constraints(self):
        data = self.ask("College Friends jaisi comedy 2015 ke baad IMDb 7 se upar")
        self.assertEqual([i["movie_name"] for i in data["items"]],["Friends Reunited","Who"])
        self.assertFalse(self.ask("Like ZZZNotAFilm")["items"])

    def test_facts_alias_and_unknown(self):
        self.assertIn("A Director",self.ask("Who directed મિત્રો?")["answer"])
        self.assertFalse(self.ask("Who directed ZZZNotAFilm?")["items"])
        self.assertIn("missing",self.ask("IMDb rating of No Rating")["answer"])
        self.assertFalse(self.ask("Who directed a movie called Unlisted College Friends?")["items"])
        self.assertIn("An Actor",self.ask("College Friends 2009 ke actors kaun hai?")["answer"])

    def test_runtime_and_rating_are_independent(self):
        data = self.ask("comedy under 2 hours IMDb above 7")
        self.assertIn("Minutes < 120",data["filters"])
        self.assertIn("IMDb > 7",data["filters"])
        self.assertEqual([r["movie_name"] for r in data["items"]], ["Friends Reunited"])
        self.assertFalse(self.ask("Comedy under 90 minutes")["items"])

    def test_explicit_year_for_reference_film(self):
        data = self.ask("College Friends (2009) jaisi comedy after 2015")
        self.assertIn("Like College Friends (2009)",data["filters"])
        self.assertIn("Year > 2015",data["filters"])
        self.assertTrue(data["items"])
        self.assertTrue(all(row["year"]>2015 for row in data["items"]))

    def test_find_similar_uses_the_selected_film(self):
        data = self.ask("Movies like College Friends (2009)")
        self.assertIn("Like College Friends (2009)",data["filters"])
        self.assertTrue(data["items"])
        self.assertNotIn("College Friends",[r["movie_name"] for r in data["items"]])
        self.assertFalse(self.ask("Movies like College Friends (2021)")["items"])

    def test_unsupported_and_unrelated_questions(self):
        self.assertFalse(self.ask("College Friends on Netflix?")["items"])
        self.assertFalse(self.ask("films about deep space mining on Pluto")["items"])

    def test_only_retrieved_records_can_be_selected(self):
        with patch("movymate.models.installed",return_value=True),patch(
                "movymate.models.choose_evidence",return_value=1) as choose:
            data = self.client.post("/api/ask",json={"question":"Gujarati comedy"}).json()
        choose.assert_called_once()
        self.assertEqual(data["focus"],data["items"][1]["id"])
        self.assertIn(data["items"][1]["movie_name"],data["answer"])

    def test_input_limit(self):
        for value in ("","x"*301):
            self.assertEqual(self.client.post("/api/ask",json={"question":value}).status_code,422)


class IndexTests(unittest.TestCase):
    def test_reuse_unchanged_and_retire_old_plots(self):
        with tempfile.TemporaryDirectory() as tmp, patch("movymate.models.installed",return_value=True), \
                patch.object(semantic,"embed",return_value=[[1.,0.],[0.,1.]]) as embed:
            dbfile=Path(tmp)/"movies.sqlite3"
            index=Path(tmp)/"plots.npz"
            with closing(sqlite3.connect(dbfile)) as db:
                db.execute("CREATE TABLE movies(overview TEXT)")
                db.executemany("INSERT INTO movies VALUES(?)",[("Plot A",),("Plot B",),("Plot B",),("",)])
                db.commit()
                semantic.build_index(dbfile,index)
                semantic.build_index(dbfile,index)
                embed.assert_called_once()
                self.assertEqual(set(embed.call_args.args[0]),{"passage: Plot A","passage: Plot B"})
                db.execute("UPDATE movies SET overview='Plot C' WHERE overview='Plot A'")
                db.commit()
                embed.return_value=[[1.,0.]]
                semantic.build_index(dbfile,index)
                embed.assert_called_with(["passage: Plot C"])
                self.assertEqual(set(semantic.vectors(index)),{semantic.digest(p) for p in ("Plot B","Plot C")})
