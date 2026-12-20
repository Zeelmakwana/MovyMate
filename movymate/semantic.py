"""Content-addressed multilingual search over supplied film synopses."""
import hashlib
import os
import sqlite3
from contextlib import closing
from functools import lru_cache

import numpy as np

from . import models
from .paths import DATABASE

INDEX = models.HOME / "plots.npz"


def digest(text):
    return hashlib.sha256((models.MODELS["e5"][1] + text).encode("utf8")).hexdigest()


def embed(texts):
    tok, model = models.load("e5")
    inputs = tok.encode_batch(texts)
    ids = np.array([t.ids for t in inputs], dtype=np.int64)
    mask = np.array([t.attention_mask for t in inputs], dtype=np.int64)
    feed = {"input_ids": ids, "attention_mask": mask, "token_type_ids": np.zeros_like(ids)}
    states = model.run(None, {k.name: feed[k.name] for k in model.get_inputs()})[0]
    # E5 uses attention-masked mean pooling followed by unit normalization.
    pooled = (states * mask[:, :, None]).sum(axis=1)
    return (pooled / np.maximum(np.linalg.norm(pooled, axis=1, keepdims=True), 1e-9)).astype("float32")


@lru_cache(maxsize=1)
def _vectors(path, modified):
    with np.load(path, allow_pickle=False) as archive:
        return dict(zip(archive["keys"].tolist(), archive["vectors"], strict=True))


def vectors(path=INDEX):
    if not path.exists():
        return {}
    return _vectors(path, path.stat().st_mtime_ns)


def build_index(database=DATABASE, path=INDEX):
    """No API calls. Only new or edited plots need fresh embeddings."""
    if not models.installed("e5"):
        return
    with closing(sqlite3.connect(database.as_uri()+"?mode=ro", uri=True)) as db:
        plots = {digest(t):t for (t,) in db.execute("SELECT DISTINCT overview FROM movies WHERE overview<>''")}
    try:
        old = vectors(path)
    except (OSError, ValueError, KeyError):
        old = {}
    missing = sorted(plots.keys()-old.keys(), key=lambda k: len(plots[k]))
    if not missing and len(old) == len(plots):
        return
    result = {k:v for k,v in old.items() if k in plots}
    for i in range(0, len(missing), 12):
        keys = missing[i:i+12]
        batch = embed(["passage: "+plots[k] for k in keys])
        result.update(zip(keys, batch))
        if i % 240 == 0:
            print(f"Indexed {i+len(keys)}/{len(missing)} new plots", flush=True)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(f".{os.getpid()}.tmp")
    try:
        with tmp.open("wb") as f:
            np.savez(f, keys=list(result), vectors=list(result.values()))
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)
    print(f"Indexed {len(result)} distinct film plots", flush=True)


def similarities(question, films, reference=None):
    """Score only live plots whose exact text still matches the index."""
    if not models.installed("e5"):
        return {}
    index = vectors()
    usable = [(film["id"], index[key]) for film in films
              if film["overview"] and (key := digest(film["overview"])) in index]
    if not usable:
        return {}
    anchor = index.get(digest(reference["overview"])) if reference else None
    if not question:
        if anchor is None:
            return {}
        query = anchor
    else:
        query = embed(["query: "+question])[0]
        if anchor is not None:
            query = 0.7*anchor + 0.3*query
    ids, matrix = zip(*usable)
    return dict(zip(ids, (np.asarray(matrix) @ query).tolist()))


if __name__ == "__main__":
    build_index()
