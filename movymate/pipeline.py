"""Build and publish the searchable catalog from current sources."""
import json
import re
import sqlite3
from collections import defaultdict
from contextlib import closing
from datetime import date, datetime, timezone

from .audit import validate
from .paths import CACHE, DATABASE, SEED, TMDB_DATABASE
from .sources.imdb import download as download_imdb, read_films
from .sources.public import CACHE_MODE, archive_rows, certificate_rows, wikidata_rows
from .sources.seed import seed_rows
from .verification import ISO_LANG, duration_minutes, language_names, normalize, plot, verify, year_of

FIRST = 1951
SKIP_GENRES = {"tv series","television series","tv episode","television episode","music video","video game","dvd extras","apu trilogy extras","monsoon wedding extras","trailer","trailers","tv show"}
EMPTY = {"none","n/a","unknown","null","-"}


def vals(values):
    values = [values] if isinstance(values, str) else (values or [])
    return [str(x).strip() for x in values if x and str(x).strip() and str(x).strip().lower() not in EMPTY]


def imdb_id(value):
    match = re.fullmatch(r"(?:tt)?(\d{1,10})(?:\.0)?",str(value or "").strip())
    return "tt"+match[1].zfill(7) if match and int(match[1]) else ""


def cert_title(value):
    title = re.split(r"\((?:fresh\s+dub|dub(?:bed)?\b|hindi\b|colou?r\b|[23]-d\b)",value or "",maxsplit=1,flags=re.I)[0]
    title = re.sub(r"\s+-\s+(?:fresh\s+)?dub(?:bed)?\b.*$", "",title,flags=re.I)
    return normalize(title)



SCHEMA = """
CREATE TABLE IF NOT EXISTS movies (
 id TEXT PRIMARY KEY, movie_name TEXT NOT NULL, year INTEGER NOT NULL, genre TEXT, director TEXT,
 "cast" TEXT, overview TEXT, languages TEXT, countries TEXT, imdb_id TEXT, tmdb_id TEXT,
 wikidata_id TEXT, archive_id TEXT, hindi_audio INTEGER, status TEXT);
CREATE TABLE IF NOT EXISTS sources (
 movie_id TEXT NOT NULL, source TEXT NOT NULL, source_id TEXT NOT NULL, url TEXT,
 PRIMARY KEY(source,source_id), FOREIGN KEY(movie_id) REFERENCES movies(id));
CREATE TABLE IF NOT EXISTS titles (movie_id TEXT REFERENCES movies(id), title TEXT, PRIMARY KEY(movie_id,title));
CREATE INDEX IF NOT EXISTS title_alias ON titles(title COLLATE NOCASE);
CREATE TABLE IF NOT EXISTS audio (
 movie_id TEXT NOT NULL, kind TEXT NOT NULL, url TEXT NOT NULL, edition_id TEXT NOT NULL,
 PRIMARY KEY(movie_id,kind,edition_id), FOREIGN KEY(movie_id) REFERENCES movies(id));
CREATE TABLE IF NOT EXISTS languages (
 movie_id TEXT NOT NULL, language TEXT NOT NULL, PRIMARY KEY(movie_id,language),
 FOREIGN KEY(movie_id) REFERENCES movies(id));
CREATE TABLE IF NOT EXISTS pending (
 source TEXT NOT NULL, source_id TEXT NOT NULL, title TEXT, reason TEXT NOT NULL,
 PRIMARY KEY(source,source_id));
CREATE TABLE IF NOT EXISTS refresh (id INTEGER PRIMARY KEY CHECK(id=1), synced_utc TEXT NOT NULL);
CREATE VIEW IF NOT EXISTS coverage AS SELECT m.year,coalesce(l.language,'Unknown') AS language,
 count(*) AS matched_films,sum(m.hindi_audio) AS documented_hindi FROM movies m
 LEFT JOIN languages l ON l.movie_id=m.id GROUP BY m.year,coalesce(l.language,'Unknown');
CREATE INDEX IF NOT EXISTS source_movie ON sources(movie_id);
CREATE TABLE IF NOT EXISTS checks (
 movie_id TEXT PRIMARY KEY REFERENCES movies(id), confirmed_by TEXT NOT NULL,
 source_count INTEGER NOT NULL, runtime INTEGER, rating REAL, votes INTEGER, format TEXT);
CREATE TABLE IF NOT EXISTS proof (
 movie_id TEXT REFERENCES movies(id), source TEXT, source_id TEXT, names TEXT, year INTEGER,
 PRIMARY KEY(movie_id,source,source_id));
CREATE TABLE IF NOT EXISTS feeds (name TEXT PRIMARY KEY, records INTEGER, fetched_utc TEXT);
CREATE TABLE IF NOT EXISTS genres (
 movie_id TEXT REFERENCES movies(id), genre TEXT, PRIMARY KEY(movie_id,genre));
CREATE INDEX IF NOT EXISTS by_genre ON genres(genre,movie_id);
CREATE TABLE IF NOT EXISTS search (
 movie_id TEXT PRIMARY KEY REFERENCES movies(id), main TEXT, names TEXT, directors TEXT, actors TEXT);
CREATE INDEX IF NOT EXISTS movie_year ON movies(year);
CREATE INDEX IF NOT EXISTS movie_imdb ON movies(imdb_id);
CREATE INDEX IF NOT EXISTS movie_title ON movies(movie_name COLLATE NOCASE);
CREATE INDEX IF NOT EXISTS by_language ON languages(language,movie_id);
"""


class Catalog:
    def __init__(self):
        self.films = []
        self.external = {}
        self.signatures = defaultdict(set)
        self.pending = {}

    def hold(self,source,ref,title,reason):
        self.pending[source,str(ref)] = (source,str(ref),title,reason)

    def add(self,source,ref,url,title,year,ids,*,countries=(),languages=(),genres=(),directors=(),
            cast=(),overview="",audio=(),eligible=True,aliases=()):
        ref = str(ref)
        title = (title or "").strip()
        ids = {k:str(v) for k,v in ids.items() if v}
        if year and year < FIRST:
            self.hold(source,ref,title,"outside date range")
            return
        directors = vals(directors)
        tokens = {normalize(d) for d in directors if d}
        signatures = {(normalize(title),year,d) for d in tokens} if title and year else set()
        hits = {self.external[(k,v)] for k,v in ids.items() if (k,v) in self.external}
        if not hits and signatures:
            candidates = set().union(*(self.signatures[s] for s in signatures))
            # Never use a weak match between conflicting stable film identifiers.
            candidates = {i for i in candidates if all(k not in self.films[i]["ids"] or
                self.films[i]["ids"][k]==v for k,v in ids.items())}
            if len(candidates)==1:
                hits = candidates
        if len(hits)>1:
            self.hold(source,ref,title,"conflicting film identifiers")
            return
        idx = next(iter(hits),None)
        if idx is None:
            if not title or not year or year < FIRST or not eligible:
                reason = ("outside date range" if year and year<FIRST else
                          "unknown release year" if not year else "unconfirmed origin or Hindi audio" if not eligible else "missing title")
                self.hold(source,ref,title,reason)
                return
            idx = len(self.films)
            self.films.append(dict(title=title,titles={title},year=year,ids={},countries=set(),languages=set(),genres=set(),
                             directors=set(),cast=set(),overview="",sources={},audio=set(), claims={}, scope=False))
        film = self.films[idx]
        if any(k in film["ids"] and film["ids"][k]!=v for k,v in ids.items()):
            self.hold(source,ref,title,"conflicting source identifier")
            return
        if source in {"Project CSV", "CBFC Watch"} and (
                (year and film["year"] != year) or
                normalize(title) not in {normalize(t) for t in film["titles"]}):
            self.hold(source,ref,title,"supporting title or year differs")
            return
        film["claims"][source,ref] = ([title, *vals(aliases)], year)
        if source in {"Indiancine.ma", "Wikidata", "TMDB"} and eligible and year and title:
            film["scope"] = True
        film["ids"].update(ids)
        self.external.update({(k,v):idx for k,v in ids.items()})
        for s in signatures:
            self.signatures[s].add(idx)
        if title:
            film["titles"].add(title)
        self.pending.pop((source,ref),None)
        film["sources"][source,ref]=url
        film["genres"].update(vals(genres))
        film["directors"].update(directors)
        film["cast"].update(vals(cast))
        film["languages"].update(language_names(languages))
        country_alias = {"USA":"United States", "UK":"United Kingdom", "U.S.A.":"United States"}
        film["countries"].update(country_alias.get(c, c) for c in vals(countries))
        film["audio"].update(audio)
        if overview and not film["overview"]:
            film["overview"]=plot(overview)
        return film


def add_wikidata(cat, items):
    for qid, r in sorted(items.items()):
        def first(k):
            return next(iter(sorted(r.get(k,[]))),"")
        url = "https://www.wikidata.org/wiki/"+qid
        languages = language_names(r.get("language"))
        audio = [("Hindi original",url,qid)] if "Hindi" in languages else []
        audio.extend(("Hindi dubbed edition",e,e.rsplit("/",1)[-1]) for e in r.get("dubs",[]))
        years = [year_of(x[:4]) for x in r.get("year",[]) if x[:4].isdigit()]
        year = min((v for v in years if v),default=None)
        ids={"wikidata":qid}
        for source, field in (("imdb","imdb"),("archive","archive"),("tmdb","tmdb")):
            if len(set(r.get(field,[])))==1:
                ids[source]=imdb_id(first(field)) if source=="imdb" else first(field)
        film = cat.add("Wikidata",qid,url,first("title") or first("native"),year,ids,
                countries=r.get("country"),languages=languages,directors=r.get("director"),genres=r.get("genre"),
                cast=r.get("cast"), aliases=r.get("native"), audio=audio,eligible=("India" in r.get("country",[]) or bool(audio)))
        if film:
            film["titles"].update(vals(r.get("native")))


def add_archive(cat,rows):
    for r in rows:
        key=r["id"]
        url="https://indiancine.ma/"+key
        langs=language_names(r.get("language"))
        countries=vals(r.get("country"))
        genres=vals(r.get("genre"))
        if SKIP_GENRES.intersection(g.casefold() for g in genres):
            cat.hold("Indiancine.ma",key,r.get("title"),"non-film format")
            continue
        # Archive language is a catalogued film language; it does not label the edition as a dub.
        audio=[("Hindi listed film language",url,key)] if "Hindi" in langs else []
        cat.add("Indiancine.ma",key,url,r.get("title"),year_of(r.get("year")),
                {"archive":key,"imdb":imdb_id(r.get("imdbId"))},countries=countries,languages=langs,
                genres=genres,directors=r.get("director"),audio=audio,eligible=("India" in countries or bool(audio)))


def add_certificates(cat,rows):
    for r in rows:
        key=r["certificate_id"] or r["cert_no"]
        if not key:
            continue
        title=r["film_name_full"] or r["title"]
        imdb=imdb_id(r["imdb_id"])
        year=year_of(r["year"])
        cert_year=year_of(str(r["cert_date"]).split(".")[0][-4:])
        director=normalize(r["credit_director"])
        directors=vals(r["directors"].split("|"))
        director_ok=bool(director and director in {normalize(d) for d in directors})
        try:
            runtime_ok=abs(float(r["runtime"])-duration_minutes(r["duration"]))<=3
        except (IndexError,ValueError):
            runtime_ok=False
        explicit = bool(re.search(r"\bdub(?:bed)?\b",title+" "+r["title"],re.I))
        # Later dubs often have a much later certificate than the original. Only accept
        # this extra case for distinctive long titles with matching feature runtimes.
        distinctive = len(set(re.findall(r"\w+",r["matched_title"]))) >= 4
        compatible_year = year and cert_year and (abs(year-cert_year)<=1 or
                          (explicit and distinctive and year<=cert_year))
        corroborated = director_ok or (runtime_ok and compatible_year)
        names = {cert_title(r["title"]), cert_title(r["film_name_full"])}
        if not (imdb and year and r["matched_title"] and normalize(r["matched_title"]) in names and corroborated):
            cat.hold("CBFC Watch",key,title,"Hindi certificate awaiting a reliable film match")
            continue
        url="https://github.com/diagram-chasing/censor-board-cuts/blob/"+r["revision"]+"/data/raw/metadata.csv"
        kind="Hindi dubbed edition" if explicit else "Certified Hindi version"
        cat.add("CBFC Watch",key,url,r["matched_title"],year,{"imdb":imdb},
                directors=directors,countries=r["countries"].split("|"), audio=[(kind,url,key)])


def add_local(cat):
    # Keep the user's text and credits on positively matched films. Unconfirmed seed entries
    # remain available in the original CSV and the review list.
    for r in seed_rows(SEED):
        imdb=imdb_id(r["movie_id"])
        cat.add("Project CSV",imdb,"",r["movie_name"],year_of(r["year"]),{"imdb":imdb},
                genres=r["genre"].split(","),directors=r["director"].split(","),
                cast=r["cast"].split(","),overview=r["overview"],eligible=False)
    if TMDB_DATABASE.is_file():
        with closing(sqlite3.connect(TMDB_DATABASE)) as db:
            db.row_factory=sqlite3.Row
            for r in db.execute("SELECT * FROM movies WHERE tmdb_id IS NOT NULL AND visible=1"):
                tid=str(r["tmdb_id"])
                url="https://www.themoviedb.org/movie/"+tid
                countries=["India" if c.strip()=="IN" else c.strip() for c in (r["origin_countries"] or "").split(",")]
                language=r["original_language"]
                audio=[("Hindi original",url,tid)] if language=="hi" else []
                cat.add("TMDB",tid,url,r["movie_name"],r["year"],{"tmdb":tid,"imdb":r["imdb_id"]},
                    countries=countries,directors=(r["director"] or "").split(","),genres=(r["genre"] or "").split(","),
                    cast=(r["cast"] or "").split(","),overview=r["overview"],audio=audio,
                    languages=[ISO_LANG.get(language)] if ISO_LANG.get(language) else [],eligible=bool("India" in countries or audio))



def publish(cat, path, feeds=()):
    """Only commit checked identities. All readers see either the old or new snapshot."""
    if not cat.films or any(len(set(f.get("confirmed", []))) < 2 for f in cat.films):
        raise ValueError("Snapshot is empty or contains unchecked films")

    def join(values):
        return ", ".join(sorted(values))

    def terms(values):
        return "|".join(sorted({normalize(s) for s in values if s}))

    with closing(sqlite3.connect(path, timeout=60)) as db:
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA journal_mode=WAL")
        db.executescript(SCHEMA)
        before = db.execute("SELECT count(*) FROM checks").fetchone()[0]
        if before and len(cat.films) < before * 0.90:
            raise ValueError("Over 10% of checked films disappeared. Previous catalog retained.")
        if db.execute("SELECT 1 FROM sources WHERE source='Project CSV' LIMIT 1").fetchone():
            if not any(source == "Project CSV" for film in cat.films for source, _ in film["sources"]):
                raise ValueError("All local CSV matches disappeared. Check seed/original.csv. Previous catalog retained.")
        old = dict(db.execute("SELECT name,records FROM feeds"))
        for source, count, _ in feeds:
            if count < 0.85 * old.get(source, 0):
                raise ValueError(f"Unexpected drop in {source} records")
        with db:
            db.execute("BEGIN IMMEDIATE")
            for table in ("search","genres","proof","checks","feeds","titles","audio","sources","languages","movies","pending"):
                db.execute("DELETE FROM "+table)
            db.executemany("INSERT INTO feeds VALUES (?,?,?)", feeds)
            for f in cat.films:
                ids = f["ids"]
                key = next(k+":"+ids[k] for k in ("imdb","wikidata","archive","tmdb") if ids.get(k))
                db.execute("INSERT INTO movies VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (key,f["title"],f["year"],join(f["genres"]),join(f["directors"]),join(f["cast"]),f["overview"],
                     join(f["languages"]),join(f["countries"]),ids.get("imdb"),ids.get("tmdb"),ids.get("wikidata"),
                     ids.get("archive"),int(bool(f["audio"])),"Upcoming" if f["year"]>date.today().year else ""))
                db.executemany("INSERT INTO titles VALUES(?,?)",[(key,t) for t in f["titles"]])
                db.executemany("INSERT INTO sources VALUES(?,?,?,?)",[(key,s,r,url) for (s,r),url in f["sources"].items()])
                db.executemany("INSERT INTO audio VALUES(?,?,?,?)",[(key,*row) for row in f["audio"]])
                db.executemany("INSERT INTO languages VALUES(?,?)",[(key,lang) for lang in f["languages"]])
                db.executemany("INSERT INTO genres VALUES(?,?)",[(key,g) for g in f["genres"]])
                db.executemany("INSERT INTO proof VALUES(?,?,?,?,?)",
                               [(key,s,r,json.dumps(names,ensure_ascii=False),year)
                                for (s,r),(names,year) in f["claims"].items()])
                imdb = f.get("imdb", {})
                db.execute("INSERT INTO checks VALUES(?,?,?,?,?,?,?)",
                           (key,join(f["confirmed"]),len(f["confirmed"]),imdb.get("runtime"),
                            imdb.get("rating"),imdb.get("votes"),imdb.get("kind")))
                db.execute("INSERT INTO search VALUES(?,?,?,?,?)",
                           (key,normalize(f["title"]),terms(f["titles"]),terms(f["directors"]),terms(f["cast"])))
            db.executemany("INSERT INTO pending VALUES(?,?,?,?)",cat.pending.values())
            validate(db)
            db.execute("INSERT OR REPLACE INTO refresh VALUES(1,?)",
                       (datetime.now(timezone.utc).isoformat(timespec="seconds"),))


def build(mode="normal"):
    if DATABASE == TMDB_DATABASE:
        raise ValueError("FILM_CATALOG_PATH and MOVIE_DB_PATH must be different")
    # Finish large network transfers before keeping a catalog in memory.
    if mode != "offline":
        for kind in ("basics", "ratings"):
            download_imdb(kind, force=mode=="force")
    token = CACHE_MODE.set(mode)
    try:
        wd, archive, certs = wikidata_rows(), archive_rows(), certificate_rows()
    finally:
        CACHE_MODE.reset(token)
    # The normal feeds are much larger. Catch unusable responses on the first run too.
    if len(wd) < 20000 or len(archive) < 50000 or len(certs) < 3000:
        raise ValueError("Incomplete public sources. Keeping the previous snapshot.")
    wd_count, archive_count, cert_count = len(wd), len(archive), len(certs)
    cat = Catalog()
    add_wikidata(cat,wd)
    # Only undated rows need another pass after subsequent providers add identifiers.
    retry_wd = {ref:wd[ref] for (source,ref),row in cat.pending.items()
                if source=="Wikidata" and row[3]=="unknown release year"}
    del wd
    add_archive(cat,archive)
    retry_ids = {ref for (source,ref),row in cat.pending.items()
                 if source=="Indiancine.ma" and row[3]=="unknown release year"}
    retry_archive = [row for row in archive if row["id"] in retry_ids]
    del archive, retry_ids
    add_certificates(cat,certs)
    del certs
    add_wikidata(cat,retry_wd)
    add_archive(cat,retry_archive)
    del retry_wd, retry_archive
    add_local(cat)
    edition = "https://www.netflix.com/in/title/81654978"
    if ("imdb","tt9681686") in cat.external:
        cat.add("Netflix edition","81654978",edition,"Chhello Show",None,{"imdb":"tt9681686"},
                audio=[("Hindi dubbed edition",edition,"81654978")])
    # Matching is finished. Verification reads the film records themselves.
    cat.signatures.clear()
    cat.external.clear()
    refs = {f["ids"]["imdb"] for f in cat.films if f["ids"].get("imdb")}
    print(f"Checking {len(refs):,} IDs with IMDb", flush=True)
    imdb = read_films(refs, offline=True)
    if len(imdb) < len(refs)*0.80:
        raise ValueError("IMDb feed is incomplete")
    del refs
    imdb_count = len(imdb)
    ratings_count = sum("rating" in record for record in imdb.values())
    cat.films = verify(cat, imdb)
    del imdb
    if len(cat.films) < 25000:
        raise ValueError("Too few corroborated films for a full snapshot")
    feeds = []
    for source, count, file in (
            ("Wikidata", wd_count, "wikidata.json"), ("Indiancine.ma", archive_count, "archive.json"),
            ("CBFC Watch", cert_count, "certificates.json"), ("IMDb titles", imdb_count, "title.basics.tsv.gz"),
            ("IMDb ratings", ratings_count, "title.ratings.tsv.gz")):
        fetched = datetime.fromtimestamp((CACHE/file).stat().st_mtime, timezone.utc)
        feeds.append((source, count, fetched.isoformat(timespec="seconds")))
    publish(cat, DATABASE, feeds)
    print(f"Published {len(cat.films):,} cross-checked film records to {DATABASE}.", flush=True)


def run(mode="normal", after=None, before=None):
    DATABASE.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(str(DATABASE)+".lock",timeout=1)) as lock:
        lock.execute("BEGIN IMMEDIATE")
        if before:
            before()
        build(mode)
        if after:
            after()


if __name__ == "__main__":
    import argparse
    args = argparse.ArgumentParser()
    args.add_argument("--offline", action="store_true", help="Rebuild strictly from local downloads")
    run("offline" if args.parse_args().offline else "normal")
