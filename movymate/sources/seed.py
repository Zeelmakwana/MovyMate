"""Optional local metadata shared by the catalog and TMDB importer."""
import csv


def seed_rows(path):
    try:
        file = path.open(encoding="utf-8-sig", newline="")
    except FileNotFoundError:
        return
    with file:
        rows = csv.DictReader(file)
        required = {"movie_id", "movie_name", "year", "genre", "overview", "director", "cast"}
        missing = required.difference(rows.fieldnames or ())
        if missing:
            raise ValueError(f"{path.name} is missing columns: {', '.join(sorted(missing))}")
        for row in rows:
            if any(row[key] is None for key in required):
                raise ValueError(f"Incomplete record in {path.name} at line {rows.line_num}")
            yield row
