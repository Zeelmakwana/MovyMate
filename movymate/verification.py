"""Cross-check film identity separately from supporting facts like cast and audio."""
import re
import unicodedata
from html import unescape
from collections import defaultdict

PRIMARY = {"Indiancine.ma", "Wikidata", "TMDB", "IMDb"}
ISO_LANG = dict(hi="Hindi", gu="Gujarati", en="English", mr="Marathi", ta="Tamil",
                te="Telugu", kn="Kannada", ml="Malayalam", bn="Bengali", pa="Punjabi",
                or_="Odia", ur="Urdu", as_="Assamese", bho="Bhojpuri", sa="Sanskrit",
                ne="Nepali", sd="Sindhi", ks="Kashmiri", fr="French", es="Spanish",
                de="German", ja="Japanese", ko="Korean", zh="Chinese", ru="Russian")
ISO_LANG["or"] = ISO_LANG.pop("or_")
ISO_LANG["as"] = ISO_LANG.pop("as_")
LANG_ALIASES = {"oriya":"Odia", "odiya":"Odia", "panjabi":"Punjabi", "bangla":"Bengali",
                "gujrati":"Gujarati", "malayali":"Malayalam", "hindi language":"Hindi",
                "modern standard hindi":"Hindi", "standard hindi":"Hindi",
                **{name.lower():name for name in ISO_LANG.values()}}
INVALID_LANGUAGE = {"music","nocom","sound not available","hinid","arabic script",
                    "chhota bheem and the curse of damyaan","silent","silent film",
                    "no linguistic content","wordless","unknown","none","null","-"}


def year_of(value):
    match = re.search(r"(?<!\d)(?:18|19|20)\d{2}(?!\d)", str(value or ""))
    return int(match.group()) if match else None


def plot(value):
    value = (value or "").strip()
    return "" if value.lower() in {"add a plot", "plot under wraps."} else value


def normalize(text):
    # Indic vowel signs and viramas carry meaning. Preserve combining marks.
    return "".join(c for c in unicodedata.normalize("NFKC", unescape(str(text))).casefold()
                   if c.isalnum() or unicodedata.category(c).startswith("M"))


def language_names(values):
    result = set()
    for value in ([values] if isinstance(values, str) else values or []):
        for part in re.split(r"[,/]", str(value or "")):
            name = part.strip()
            if not name or name.lower() in INVALID_LANGUAGE or "(" in name:
                continue
            result.add(LANG_ALIASES.get(name.casefold(), name))
    return sorted(result)


def genres(values):
    result = set()
    for raw in values:
        key = re.sub(r"\s+films?$", "", raw.strip().lower())
        key = {"science fiction":"sci-fi", "sci fi":"sci-fi", "romantic":"romance",
               "biographical":"biography", "animated":"animation", "adventures":"adventure",
               "comedy drama":"comedy-drama", "historical":"history"}.get(key, key)
        if key and key not in ("film", "movie", "feature", "short", "television", "tv movie"):
            result.add({"coming-of-age":"Coming-of-age", "lgbtq-related":"LGBTQ-related"}.get(
                key, key.title().replace("'S", "'s")))
    return result


def duration_minutes(raw):
    match = re.fullmatch(r"(\d+)(?:\.(\d{1,2}))?\s+MM\.SS", raw.strip(), re.I)
    if not match:
        raise ValueError("Unsupported certificate duration")
    seconds = int((match[2] or "0").ljust(2, "0"))
    if seconds > 59:
        raise ValueError("Invalid seconds")
    return int(match[1]) + seconds / 60


def assess(film, imdb):
    """Two distinct publishers must report a common title and the same year."""
    claims = film["claims"]
    ref = film["ids"].get("imdb")
    if ref:
        record = imdb.get(ref)
        if not record:
            return "IMDb ID absent from official feed"
        if record["adult"] != "0" or record["kind"] not in {"movie", "short", "tvMovie"}:
            return "excluded IMDb format or audience"
        if not record["year"]:
            return "IMDb release year unknown"
        film["imdb"] = record
        film["sources"]["IMDb", ref] = "https://www.imdb.com/title/" + ref + "/"
        claims["IMDb", ref] = ([record["primary"], record["original"]], record["year"])

    names = {}
    for (source, _), (titles, year) in claims.items():
        if source not in PRIMARY:
            continue
        if year and year != film["year"]:
            return "release years disagree"
        if year:
            names[source] = {normalize(s) for s in titles if normalize(s)}
    if len(names) < 2:
        return "waiting for a second title and year"
    common = set.intersection(*names.values())
    if not common:
        return "source titles disagree"
    if not film.get("scope"):
        return "no direct origin or Hindi evidence"
    if normalize(film["title"]) not in common:
        # Prefer a confirmed alias when two providers use the native title.
        film["title"] = next(t for titles, _ in claims.values() for t in titles
                             if normalize(t) in common)
    film["confirmed"] = sorted(names)
    if ref:
        film["titles"].update(t for t in (record["primary"], record["original"]) if t)
        film["genres"].update(record["genres"])
    # Decode display names only. Keep the original source claims for the audit.
    film["title"] = unescape(film["title"])
    film["titles"] = {unescape(name) for name in film["titles"]} | {film["title"]}
    film["genres"] = genres(film["genres"])
    for field in ("directors", "cast"):
        clean = {}
        for name in sorted(film[field], key=lambda x: (len(x), x)):
            name = unescape(name.strip())
            if normalize(name):
                clean[normalize(name)] = name
        film[field] = set(clean.values())
    return None


def verify(cat, imdb):
    accepted = []
    identity_groups = defaultdict(list)
    for film in cat.films:
        reason = assess(film, imdb)
        if reason:
            for source, ref in film["sources"]:
                titles, _ = film["claims"].get((source, ref), ([film["title"]], None))
                cat.hold(source, ref, titles[0], reason)
        elif film["directors"] and film["languages"]:
            # Do not combine the credits of different external IDs. Hold ambiguous
            # same-language records together until the source conflict is resolved.
            key = (normalize(film["title"]), film["year"],
                   tuple(sorted(normalize(d) for d in film["directors"])),
                   tuple(sorted(film["languages"])))
            identity_groups[key].append(film)
        else:
            accepted.append(film)
    for group in identity_groups.values():
        if len(group) == 1:
            accepted.append(group[0])
        else:
            for film in group:
                for source, ref in film["sources"]:
                    cat.hold(source, ref, film["title"], "possible duplicate with different identifiers")
    return accepted
