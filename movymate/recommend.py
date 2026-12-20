"""Per-snapshot recommendation index. Typed preferences must match at least once."""
import math
import threading
from collections import Counter, defaultdict

from .verification import normalize

_cache = None
_lock = threading.Lock()


class PreferenceIndex:
    def __init__(self, db):
        self.matches = defaultdict(set)
        self.rows = {}
        text = []
        for row in db.execute("""SELECT m.id,m.genre,m.director,m."cast",m.overview,c.rating,c.votes
                               FROM movies m JOIN checks c ON c.movie_id=m.id"""):
            mid = row["id"]
            self.rows[mid] = (row["rating"] or 0, row["votes"] or 0, len(text))
            tags = []
            for field, boost in (("genre", 3), ("director", 1), ("cast", 2)):
                for value in row[field].split(", "):
                    if value:
                        self.matches[field, normalize(value)].add(mid)
                        tags.extend([value] * boost)
            text.append(" ".join(tags) + " " + row["overview"])
        from sklearn.feature_extraction.text import TfidfVectorizer
        self.model = TfidfVectorizer(stop_words="english", max_features=12000, ngram_range=(1, 2))
        try:
            self.matrix = self.model.fit_transform(text)
        except ValueError as error:
            if "empty vocabulary" not in str(error):
                raise
            self.matrix = None

    def rank(self, allowed, preferences):
        points, reasons = Counter(), defaultdict(list)
        weights = {"genre":40, "director":35, "cast":25}
        seen, query = set(), []
        for field, label in preferences:
            key = (field, normalize(label))
            if key in seen or not key[1]:
                continue
            seen.add(key)
            query.extend([label] * (3 if field == "genre" else 2))
            for mid in self.matches.get(key, ()):
                if mid in allowed:
                    points[mid] += weights[field]
                    reasons[mid].append(label)
        if not points:
            return []
        similarity = None
        if self.matrix is not None:
            similarity = (self.matrix @ self.model.transform([" ".join(query)]).T).toarray().ravel()

        def score(mid):
            rating, votes, position = self.rows[mid]
            bonus = 30 * similarity[position] if similarity is not None else 0
            return (-round(points[mid] + bonus, 4), -math.log1p(votes), -rating, mid)
        return [(mid, reasons[mid]) for mid in sorted(points, key=score)]


def index(db):
    global _cache
    stamp = (db.execute("PRAGMA database_list").fetchone()[2],
             db.execute("SELECT synced_utc FROM refresh").fetchone()[0])
    with _lock:
        if not _cache or _cache[0] != stamp:
            _cache = (stamp, PreferenceIndex(db))
        return _cache[1]
