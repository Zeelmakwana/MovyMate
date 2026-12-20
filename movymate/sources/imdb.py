"""Official IMDb daily TSVs, for an individual personal catalog only."""
import gzip
import json
import os
import time
from urllib.request import Request, urlopen
from urllib.error import HTTPError

from ..paths import CACHE
from .public import AGENT

BASE = "https://datasets.imdbws.com/"


def download(kind, *, offline=False, force=False, directory=CACHE):
    """Revalidate at most twice a day. Never replace a good file with a partial download."""
    name = f"title.{kind}.tsv.gz"
    directory.mkdir(exist_ok=True, parents=True)
    dest = directory / name
    sidecar = dest.with_suffix(".json")
    previous = json.loads(sidecar.read_text()) if sidecar.is_file() and dest.is_file() else {}
    if offline or (not force and time.time() - previous.get("checked", 0) < 12 * 3600):
        if not dest.is_file():
            raise FileNotFoundError(name)
        return dest
    headers = {"User-Agent": AGENT}
    if previous.get("etag"):
        headers["If-None-Match"] = previous["etag"]
    tmp = directory / f"{name}.{os.getpid()}.part"
    try:
        try:
            with urlopen(Request(BASE + name, headers=headers), timeout=100) as response:
                if response.status != 200:
                    raise ValueError(f"Incomplete IMDb response for {name}")
                size = int(response.headers.get("Content-Length") or 0)
                with tmp.open("wb") as out:
                    while block := response.read(1024 * 1024):
                        out.write(block)
                if size and tmp.stat().st_size != size:
                    raise ValueError(f"Unexpected length of {name}")
                with gzip.open(tmp) as stream:
                    if not stream.readline().startswith(b"tconst\t"):
                        raise ValueError(f"Unexpected columns in {name}")
                    while stream.read(2**20):
                        pass  # Read through the gzip checksum before replacing the local file.
                previous = {"etag": response.headers.get("ETag"),
                            "modified": response.headers.get("Last-Modified")}
                tmp.replace(dest)
        except HTTPError as error:
            error.close()
            if error.code != 304 or not dest.exists():
                raise
        previous["checked"] = time.time()
        new_meta = tmp.with_suffix(".meta")
        new_meta.write_text(json.dumps(previous), encoding="utf-8")
        new_meta.replace(sidecar)
        return dest
    finally:
        tmp.unlink(missing_ok=True)


def rows(path, wanted, columns):
    with gzip.open(path, "rb") as stream:
        if stream.readline().decode().strip().split("\t") != columns:
            raise ValueError(f"Unexpected schema in {path.name}")
        for line in stream:
            if line.partition(b"\t")[0] in wanted:
                fields = line.decode().rstrip("\r\n").split("\t")
                if len(fields) != len(columns):
                    raise ValueError("Malformed IMDb row")
                yield ["" if v == r"\N" else v for v in fields]


def read_films(ids, *, offline=False, force=False):
    wanted = {ref.encode() for ref in ids if ref}
    basics = download("basics", offline=offline, force=force)
    ratings = download("ratings", offline=offline, force=force)
    films = {}
    for ref, kind, primary, original, adult, year, _, runtime, genres in rows(
        basics, wanted, "tconst titleType primaryTitle originalTitle isAdult startYear endYear runtimeMinutes genres".split()
    ):
        films[ref] = dict(kind=kind, primary=primary, original=original, adult=adult,
                          year=int(year) if year.isdigit() else None,
                          runtime=int(runtime) if runtime.isdigit() else None,
                          genres=genres.split(",") if genres else [])
    for ref, rating, votes in rows(ratings, wanted, ["tconst", "averageRating", "numVotes"]):
        if ref in films and rating and votes:
            films[ref].update(rating=float(rating), votes=int(votes))
    return films


if __name__ == "__main__":
    for kind in ("ratings", "basics"):
        print(download(kind), flush=True)
