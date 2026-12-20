"""Windows task entry point. Keep the last working data available during updates."""
import argparse
import json
import logging
import os
import sqlite3
import sys
from contextlib import closing
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler

from movymate.exports import export
from movymate.paths import DATABASE
from movymate.pipeline import run

STATUS = DATABASE.with_suffix(".status.json")


def status(state, **details):
    tmp = STATUS.with_suffix(".tmp")
    tmp.write_text(json.dumps(dict(state=state, at=datetime.now(timezone.utc).isoformat(), **details)),
                   encoding="utf-8")
    tmp.replace(STATUS)


def main():
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--offline", action="store_true", help="Rebuild from local cache")
    mode.add_argument("--force", action="store_true", help="Recheck remote sources now")
    args = parser.parse_args()
    mode = "offline" if args.offline else "force" if args.force else "normal"
    DATABASE.parent.mkdir(parents=True, exist_ok=True)
    # pythonw has no console streams. Keep failures in the rotating log on disk.
    handlers = [RotatingFileHandler(DATABASE.with_suffix(".log"), maxBytes=1000000,
                                    backupCount=3, encoding="utf-8")]
    if sys.stderr is not None:
        handlers.append(logging.StreamHandler())
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
                        handlers=handlers)
    acquired = False
    stage = "refresh"
    warning = None

    def start():
        nonlocal acquired, warning
        acquired = True
        status("running", mode=mode)
        logging.info("Starting %s update", mode)
        if mode != "offline" and (token := os.environ.get("TMDB_READ_TOKEN","").strip()):
            from movymate.sources.tmdb_cache import connect, initialize
            from movymate.sources.tmdb import TMDB, daily
            try:
                initialize()
                with closing(connect()) as db:
                    daily(db, TMDB(token), datetime.now(timezone.utc))
            except Exception:
                warning = "TMDB sync failed. Used the last available TMDB cache."
                logging.exception(warning)

    def finish():
        nonlocal stage, warning
        stage = "export"
        export()
        try:
            from movymate.models import installed
            if installed("e5"):
                from movymate.semantic import build_index
                build_index()
        except Exception:
            logging.exception("Could not update the optional plot index")
            warning = " ".join(filter(None, (warning, "Some plots may be missing from AI search.")))
        status("complete", mode=mode, warning=warning)
        logging.info("Finished %s update", mode)

    try:
        run(mode, after=finish, before=start)
    except Exception as error:
        if not acquired and isinstance(error, sqlite3.OperationalError) and "locked" in str(error):
            logging.info("Another refresh is active. Skipping overlapping run.")
            return
        if acquired:
            status("failed", stage=stage, error=type(error).__name__, mode=mode)
        logging.exception("Catalog %s failed", stage)
        raise


if __name__ == "__main__":
    main()
