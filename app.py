"""MovyMate desktop web app. Run python app.py and open http://127.0.0.1:8501."""
import json
import subprocess
import sys
import time
from threading import Lock
import sqlite3
from contextlib import contextmanager, closing
from functools import lru_cache
from typing import Literal

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from movymate import ask
from movymate.exports import IMDB_CSV, targets
from movymate.paths import DATABASE, ROOT, WEB
from movymate.recommend import index
from movymate.verification import normalize

app = FastAPI(title="MovyMate", docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "testserver"])
app.mount("/assets", StaticFiles(directory=WEB), name="assets")
PAGE = 24
COLUMNS = """m.id, m.movie_name, m.year, m.director, m.genre, m.languages, m.hindi_audio,
             m.status, c.source_count,c.rating,c.votes,c.runtime,c.format"""
BASE = " FROM movies m JOIN checks c ON c.movie_id=m.id "
SORT = {"popular":"c.votes DESC, c.rating DESC", "new":"m.year DESC, c.votes DESC",
        "rating":"c.rating DESC,c.votes DESC", "az":"m.movie_name COLLATE NOCASE, m.year"}


@app.middleware("http")
async def response_headers(request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; img-src 'self' data:; object-src 'none'; frame-ancestors 'none'; base-uri 'none'")
    response.headers["Cache-Control"] = ("public, max-age=3600" if request.url.path.endswith(".png")
                                         else "no-store")
    return response


@app.get("/")
def homepage():
    return FileResponse(WEB/"index.html")


@contextmanager
def snapshot():
    try:
        with closing(sqlite3.connect(DATABASE.as_uri()+"?mode=ro", uri=True, timeout=5)) as db:
            db.row_factory = sqlite3.Row
            db.execute("BEGIN")
            version = db.execute("SELECT synced_utc FROM refresh WHERE id=1").fetchone()
            if not version or not db.execute("SELECT 1 FROM checks LIMIT 1").fetchone():
                raise sqlite3.DatabaseError("No checked snapshot")
            yield db, version[0]
    except sqlite3.Error as exc:
        raise HTTPException(503, "No readable catalog. Run update_project.py to build it.") from exc


def health():
    try:
        return json.loads(DATABASE.with_suffix(".status.json").read_text(encoding="utf8"))
    except (OSError, ValueError):
        return {"state":"unknown"}


@app.get("/api/status")
def status():
    with snapshot() as (_, stamp):
        return {"version": stamp, "update": health()}


_manual_lock = Lock()
_last_request = None
_worker = None


@app.post("/api/refresh", status_code=202)
def refresh(request: Request):
    """Start one fixed local job. Do not accept commands or paths from clients."""
    global _last_request, _worker
    if request.headers.get("x-movymate") != "refresh" or request.headers.get("origin") != str(request.base_url).rstrip("/"):
        raise HTTPException(403, "Refresh is only available in the local app.")
    with _manual_lock:
        if _worker is not None and _worker.poll() is None:
            raise HTTPException(409, "A refresh is already running.")
        if _last_request is not None and time.monotonic() - _last_request < 900:
            raise HTTPException(429, "Please wait 15 minutes between manual checks.")
        try:
            with closing(sqlite3.connect(str(DATABASE)+".lock", timeout=0)) as lock:
                lock.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError as exc:
            raise HTTPException(409, "Another update is already running.") from exc
        _worker = subprocess.Popen(
            [sys.executable, "-B", str(ROOT / "update_project.py"), "--force"],
            cwd=ROOT, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, creationflags=(getattr(subprocess,"CREATE_NO_WINDOW",0)
                                                       | getattr(subprocess,"IDLE_PRIORITY_CLASS",0)),
        )
        _last_request = time.monotonic()
    return {"state": "starting"}


@app.get("/api/catalog")
def catalog():
    with snapshot() as (db, stamp):
        row = db.execute("""SELECT count(*) total, sum(hindi_audio) hindi, min(year) earliest,
                            max(year) latest, sum(c.source_count>=3) triple"""+BASE).fetchone()
        return {**dict(row), "version":stamp, "update":health(),
                "languages":[r[0] for r in db.execute("SELECT language FROM languages GROUP BY language ORDER BY count(*) DESC,language")],
                "genres":[r[0] for r in db.execute("SELECT genre FROM genres GROUP BY genre ORDER BY count(*) DESC,genre")],
                "feeds":[dict(r) for r in db.execute("SELECT * FROM feeds ORDER BY name")],
                "coverage":[list(r) for r in db.execute("SELECT * FROM coverage ORDER BY year DESC,language")],
                "review":[dict(r) for r in db.execute("SELECT reason,count(*) n FROM pending GROUP BY reason ORDER BY n DESC")]}


class Question(BaseModel):
    question: str = Field(min_length=1, max_length=300)


@app.post("/api/ask")
def ask_catalog(body: Question):
    # Serialize model work on low-memory machines. Normal browsing stays independent.
    with ask.lock, snapshot() as (db, stamp):
        result = ask.ask(db, DATABASE, stamp, body.question)
        for film in result["items"]:
            film["sources"] = [dict(row) for row in db.execute(
                "SELECT source,url FROM sources WHERE movie_id=? AND url<>'' ORDER BY source", (film["id"],)
            ) if row["source"] in film["confirmed_by"].split(", ")]
        return {"version":stamp, **result}


@app.get("/api/movies")
def movies(q: str = Query("", max_length=120), language: str = "", genre: str = "", hindi: bool = False,
           first: int = 1951, last: int = 2200, order: Literal["popular","rating","new","az"]="popular",
           page: int = Query(1, ge=1, le=10000), saved: str | None = Query(None, max_length=6000),
           preferences: list[str] = Query(default=[]), director: list[str] = Query(default=[]), actor: list[str] = Query(default=[])):
    with snapshot() as (db, stamp):
        params = {"first":first, "last":last}
        clauses = ["m.year BETWEEN :first AND :last"]
        base = BASE
        sort = SORT[order]
        term = normalize(q)
        if term:
            params["q"] = term
            base += " JOIN search s ON s.movie_id=m.id "
            clauses.append("(instr(s.names,:q)>0 OR instr(s.actors,:q)>0 OR instr(s.directors,:q)>0)")
            sort = """CASE WHEN s.main=:q OR instr('|'||s.names||'|','|'||:q||'|')>0 THEN 0
                       WHEN instr(s.names,:q)>0 THEN 1 ELSE 2 END, """ + sort
        if language:
            params["lang"] = language
            clauses.append("m.id IN (SELECT movie_id FROM languages WHERE language=:lang)")
        if genre:
            params["genre"] = genre
            clauses.append("m.id IN (SELECT movie_id FROM genres WHERE genre=:genre)")
        if hindi:
            clauses.append("m.hindi_audio=1")
        if saved is not None:
            params["saved"] = json.dumps(saved.split(",")[:250])
            clauses.append("m.id IN (SELECT value FROM json_each(:saved))")
        if order == "rating":
            clauses.append("c.votes>=1000")
        where = base + " WHERE " + " AND ".join(clauses)
        offset = PAGE*(page-1)
        if preferences or director or actor:
            wanted = [(field, value) for field, names in (("genre", preferences), ("director", director),
                                                           ("cast", actor)) for value in names[:5]]
            allowed = {r[0] for r in db.execute("SELECT m.id"+where,params)}
            ranked = index(db).rank(allowed, wanted)
            count = len(ranked)
            chosen = dict(ranked[offset:offset+PAGE])
            rows = db.execute("SELECT "+COLUMNS+BASE+" WHERE m.id IN (SELECT value FROM json_each(?))",
                              (json.dumps(list(chosen)),))
            found = {r["id"]:dict(r) for r in rows}
            items = [dict(found[mid], reasons=why) for mid,why in chosen.items()]
        else:
            count = db.execute("SELECT count(*)"+where,params).fetchone()[0]
            sql = "SELECT "+COLUMNS+where+" ORDER BY "+sort+", m.id LIMIT :limit OFFSET :offset"
            items = [dict(r) for r in db.execute(sql,dict(params,limit=PAGE,offset=offset))]
        return {"version":stamp, "total":count, "page":page, "size":PAGE, "items":items}


@app.get("/api/film/{movie_id}")
def details(movie_id: str):
    with snapshot() as (db, _):
        row = db.execute("SELECT m.*,c.*"+BASE+" WHERE m.id=?", (movie_id,)).fetchone()
        if not row:
            raise HTTPException(404,"This film is no longer in the current catalog.")
        def query(sql):
            return [dict(r) for r in db.execute(sql,(movie_id,))]
        evidence = query("""SELECT s.source,s.source_id,s.url,p.names,p.year FROM sources s
                            LEFT JOIN proof p USING(movie_id,source,source_id)
                            WHERE s.movie_id=? ORDER BY s.source""")
        for rec in evidence:
            rec["names"] = list(dict.fromkeys(s for s in json.loads(rec["names"] or "[]") if s))
        return {**dict(row), "sources":evidence,
                "titles":[r[0] for r in db.execute("SELECT title FROM titles WHERE movie_id=? ORDER BY title",(movie_id,))],
                "audio":query("SELECT kind,url,edition_id FROM audio WHERE movie_id=?")}


@lru_cache(maxsize=4)
def people(path, version, role):
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro", uri=True)) as db:
        column = "director" if role == "director" else '"cast"'
        names = {v.strip() for r in db.execute(f"SELECT {column} FROM movies") for v in r[0].split(",") if v.strip()}
        return sorted((normalize(n), n) for n in names)


@app.get("/api/people")
def suggest(role: Literal["director","cast"], q: str = Query(max_length=80)):
    key = normalize(q)
    with snapshot() as (_, stamp):
        candidates = people(DATABASE, stamp, role)
        matches = [(not k.startswith(key), name) for k, name in candidates if key and key in k]
        return [name for _, name in sorted(matches)[:16]]


@app.get("/download/{name}")
def download(name: Literal["movies", "coverage", "legacy"]):
    filename = IMDB_CSV if name == "legacy" else name+".csv"
    path = targets(DATABASE)[filename]
    with snapshot() as (_, stamp):
        info = health()
        if (not path.exists() or info.get("state")=="running"
                or (info.get("state")=="failed" and info.get("stage")=="export")):
            raise HTTPException(503,"Exports unavailable during an update. Check sync status.")
        return FileResponse(path, filename=filename, media_type="text/csv")


if __name__ == "__main__":
    import uvicorn
    if "--open" in sys.argv:
        import webbrowser
        from threading import Timer
        Timer(1.5, webbrowser.open, args=["http://127.0.0.1:8501/"]).start()
    uvicorn.run(app, host="127.0.0.1", port=8501, log_level="warning")
