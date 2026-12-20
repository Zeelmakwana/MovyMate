"""Public film metadata sources. Use only metadata, never media or plot text from archives."""
import csv
import io
import json
import time
from collections import defaultdict
from contextvars import ContextVar
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from ..paths import CACHE

AGENT = "IndianFilmCatalog/2.0 (film metadata research; https://github.com/Zeelmakwana/Movie-Recommendation-System)"
ARCHIVE = "https://indiancine.ma/api/"
WD = "https://query-next.wikidata.org/sparql"
CBFC = "https://raw.githubusercontent.com/diagram-chasing/censor-board-cuts/master/data/raw/"


def fetch(url, form=None, accept="application/json"):
    data = urlencode(form).encode() if form else None
    for attempt in range(4):
        req = Request(url, data=data, headers={"User-Agent": AGENT, "Accept": accept})
        try:
            with urlopen(req, timeout=150) as r:
                return r.read()
        except HTTPError as e:
            e.close()
            if e.code != 429 and e.code < 500:
                raise
            if attempt == 3:
                raise
            wait = e.headers.get("Retry-After", "")
            time.sleep(min(int(wait), 120) if wait.isdigit() else 2 ** (attempt + 1))
        except (URLError, TimeoutError, ConnectionError):
            if attempt == 3:
                raise
            time.sleep(2 ** (attempt + 1))


CACHE_MODE = ContextVar("source_cache_mode", default="normal")


def cached(name, hours, load):
    CACHE.mkdir(exist_ok=True)
    path = CACHE / name
    mode = CACHE_MODE.get()
    if mode == "offline" or (mode != "force" and path.exists() and time.time() - path.stat().st_mtime < hours * 3600):
        return path.read_bytes()
    content = load()
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_bytes(content)
    tmp.replace(path)
    return content


def archive_page(params):
    body = json.loads(fetch(ARCHIVE, {"action": "find", "data": json.dumps(params)}))
    if body["status"]["code"] != 200:
        raise ValueError(body["status"])
    return body["data"]["items"]


def archive_rows():
    def load():
        total = archive_page({})
        if not isinstance(total, int) or total < 1:
            raise ValueError("Empty archive response")
        found = {}
        offset = 0
        while offset < total:
            page = archive_page({"keys": ["id","title","year","country","language","imdbId","director","genre"],
                                 "sort": [{"key":"id","operator":"+"}], "range":[offset, min(offset+2000,total)]})
            if not page:
                raise ValueError("Incomplete archive pagination")
            for row in page:
                found[row["id"]] = row
            offset += len(page)
            if offset % 20000 == 0:
                print(f"Archive: {offset:,} source rows", flush=True)
        if len(found) != total:
            raise ValueError("Archive changed during pagination. Run again.")
        return json.dumps(list(found.values()), ensure_ascii=False).encode()
    return json.loads(cached("archive.json", 23, load))


def sparql(query):
    body = json.loads(fetch(WD + "?" + urlencode({"query":query, "format":"json"})))
    rows = body["results"]["bindings"]
    if body.get("meta", {}).get("result-size-total", len(rows)) > len(rows):
        raise ValueError("Truncated Wikidata response")
    return [{k: v["value"] for k,v in row.items()} for row in rows]


SCOPE = """{ { ?f wdt:P495 wd:Q668 } UNION { ?f wdt:P364 wd:Q1568 } }
           ?f wdt:P31/wdt:P279* wd:Q11424 ."""
DUBS = """SELECT DISTINCT ?f ?edition WHERE {
    ?edition wdt:P31 wd:Q26204053; wdt:P407 wd:Q1568 .
    { ?edition wdt:P629 ?f } UNION { ?f wdt:P747 ?edition }
    ?f wdt:P31/wdt:P279* wd:Q11424 . }"""


def wikidata_rows():
    # Fetch independent properties in separate queries to avoid multiplying casts,
    # directors, genres, language editions and release dates in one result set.
    def load():
        dubs = sparql(DUBS)
        extra = " ".join("wd:"+r["f"].rsplit("/",1)[-1] for r in dubs)
        scope = ("{ { " + SCOPE + " } UNION { VALUES ?f { " + extra + " } } }") if extra else SCOPE
        props = {"title":'rdfs:label ?v . FILTER(LANG(?v)="en")',
                 "native":"wdt:P1476 ?v", "year":"wdt:P577 ?v",
                 "imdb":"wdt:P345 ?v", "archive":"wdt:P5987 ?v",
                 "tmdb":"wdt:P4947 ?v",
                 "language":'wdt:P364 ?obj . ?obj rdfs:label ?v . FILTER(LANG(?v)="en")',
                 "country":'wdt:P495 ?obj . ?obj rdfs:label ?v . FILTER(LANG(?v)="en")',
                 "director":'wdt:P57 ?obj . ?obj rdfs:label ?v . FILTER(LANG(?v)="en")',
                 "genre":'wdt:P136 ?obj . ?obj rdfs:label ?v . FILTER(LANG(?v)="en")',
                 "cast":'wdt:P161 ?obj . ?obj rdfs:label ?v . FILTER(LANG(?v)="en")'}
        records = defaultdict(dict)
        for key, path in props.items():
            q = "SELECT DISTINCT ?f ?v WHERE { " + scope + " ?f " + path + " }"
            # A failed batch can resume its already finished properties.
            def download():
                results = sparql(q)
                return json.dumps(results,ensure_ascii=False).encode()
            rows = json.loads(cached("wd-prop-"+key+".json", 2, download))
            if not rows:
                raise ValueError("Empty Wikidata property: " + key)
            for row in rows:
                fid = row["f"].rsplit("/",1)[-1]
                records[fid].setdefault(key, []).append(row["v"])
            print("Wikidata:",key,len(rows),flush=True)
        for row in dubs:
            records[row["f"].rsplit("/",1)[-1]].setdefault("dubs",[]).append(row["edition"])
        if not records:
            raise ValueError("Empty Wikidata result")
        return json.dumps(records,ensure_ascii=False).encode()
    return json.loads(cached("wikidata.json", 5, load))


def certificate_rows():
    def load():
        # Both files come from the same immutable revision, so joins survive an upstream update.
        revision = json.loads(fetch("https://api.github.com/repos/diagram-chasing/censor-board-cuts/commits/master"))["sha"]
        base = CBFC.replace("/master/", "/"+revision+"/")
        def rows(filename, delimiter):
            data=fetch(base+filename, accept="text/csv")
            return csv.DictReader(io.StringIO(data.decode("utf-8-sig")), delimiter=delimiter)
        by_id = {r["original_id"]:r for r in rows("imdb.csv",";")}
        output = []
        for r in rows("metadata.csv",","):
            if r["format"].strip().lower() != "long" or r["language"].strip().lower() != "hindi":
                continue
            m = by_id.get(r["id"],{})
            output.append({k:r[k] for k in ("id","title","film_name_full","certificate_id","cert_date","cert_no","credit_director","duration")} |
                          {k:m.get(k,"") for k in ("imdb_id","year","directors","runtime","countries","languages")} |
                          {"matched_title":m.get("title",""),"revision":revision})
        if not output:
            raise ValueError("No Hindi certificates in the upstream export")
        return json.dumps(output, ensure_ascii=False).encode()
    return json.loads(cached("certificates.json", 24, load))
