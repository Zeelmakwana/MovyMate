"""Local movie questions. User text and model output never become SQL."""
import logging
import math
import re
import threading
import unicodedata
from collections import Counter
from functools import lru_cache

from .verification import normalize

log = logging.getLogger(__name__)
lock = threading.Lock()

GENRES = {
    "Comedy": "comedy|comedies|funny|hasya|कॉमेडी|हास्य|મજેદાર|કોમેડી|હાસ્ય",
    "Thriller": "thriller|thrillers|थ्रिलर|થ્રિલર", "Drama":"drama|dramas|ड्रामा|ડ્રામા",
    "Romance":"romance|romantic|रोमांटिक|રોમેન્ટિક", "Action":"action|एक्शन|એક્શન",
    "Horror":"horror|scary|डरावनी|हॉरर|હોરર", "Mystery":"mystery|mysteries|रहस्य|રહસ્ય",
    "Crime":"crime|क्राइम|ક્રાઇમ", "Family":"family|पारिवारिक|ફેમિલી",
    "Sci-Fi":"sci fi|sci-fi|science fiction", "Animation":"animation|animated",
    "Adventure":"adventure|adventures", "Documentary":"documentary|documentaries",
    "Biography":"biopic|biography", "Sport":"sports|sport", "Fantasy":"fantasy",
}
LANGUAGES = {
    "Gujarati":"gujarati|gujrati|ગુજરાતી|गुजराती", "Hindi":"hindi|हिन्दी|हिंदी|હિન્દી|હિંદી",
    "Tamil":"tamil|तमिल|தமிழ்|તમિલ", "Telugu":"telugu|तेलुगु|తెలుగు|તેલુગુ",
    "Marathi":"marathi|मराठी|મરાઠી", "Bengali":"bengali|bangla|बंगाली|બંગાળી",
    "Malayalam":"malayalam|मलयालम|മലയാളം|મલયાલમ", "Punjabi":"punjabi|पंजाबी|પંજાબી",
    "Kannada":"kannada|कन्नड़|ಕನ್ನಡ|કન્નડ", "English":"english|अंग्रेजी|અંગ્રેજી",
    "Odia":"odia|oriya", "Bhojpuri":"bhojpuri|भोजपुरी|ભોજપુરી",
}
THEMES = {
    "college":"college|campus|कॉलेज|કોલેજ", "friendship":"friendship|friends|dosti|dost|दोस्त|दोस्ती|મિત્રો|મિત્રતા|દોસ્તી",
    "emotional":"emotional|heartfelt|भावुक|ભાવુક", "inspiring":"inspiring|motivational|प्रेरणादायक|પ્રેરણાદાયક",
    "road trip":"road trip|travel|journey|safar|सफर|મુસાફરી",
    "feel good":"feel good|feel-good|light hearted", "love":"pyaar|pyar|प्यार|પ્રેમ",
}
SIMILAR = r"(?:similar to|like|jaisi|jaise|jaisa|jesi|jese|जैसी|जैसे|जैसा|જેવી|જેવા)"
AFTER = r"(?:ke baad|se baad|baad|के बाद|बाद|પછી(?:ની|ના)?|pachhi|pachi)"
BEFORE = r"(?:se pehle|ke pehle|पहले|से पहले|પહેલાં|પહેલા|pehla)"
YEAR = r"(?<!\d)((?:19|20)\d{2})(?!\d)"
RATING = r"(?<![\d.])(10(?:\.0)?|[0-9](?:\.[0-9])?)(?![\d.])"
ABOVE = r"(?:above|over|more than|higher than|greater than|>)"
UP = r"(?:se (?:upar|uper|zyada|jyada|zada|adhik)|से (?:ऊपर|ज्यादा|अधिक|ज़्यादा)|થી (?:ઉપર|વધુ)|thi (?:upar|vadhu))"
FACTS = {
    "director":r"director|directed|निर्देशक|डायरेक्टर|દિગ્દર્શક|ડિરેક્ટર",
    "cast":r"actors?|actress|cast|starring|acted|कलाकार|अभिनेता|કલાકારો|અભિનેતા",
    "rating":r"ratings?|imdb|रेटिंग|રેટિંગ", "year":r"year|released|release date|kab|कब|किस साल|ક્યારે|વર્ષ",
    "overview":r"plot|story|overview|kahani|कहानी|વાર્તા", "languages":r"languages?|भाषा|ભાષા",
    "runtime":r"runtime|how long|duration|कितनी लंबी|કેટલી લાંબી",
    "audio":r"hindi audio|hindi dub(?:bed)?|हिंदी ऑडियो|હિન્દી ઓડિયો",
}
SELECT = """SELECT m.*,c.source_count,c.confirmed_by,c.runtime,c.rating,c.votes
            FROM movies m JOIN checks c ON c.movie_id=m.id JOIN search s ON s.movie_id=m.id """


def clean(text):
    return " ".join("".join(str(unicodedata.decimal(ch)) if ch.isdecimal() else ch
                            for ch in unicodedata.normalize("NFKC",text).casefold()).split()).strip(" ?!।")


def find(pattern, text):
    # Python word boundaries can split Indic combining marks.
    return re.search(r"(?:^|[\s,;:(])(?:"+pattern+r")(?=$|[\s,.;:)?!])", text)


def matches(options, text):
    return [label for label, pattern in options.items() if find(pattern, text)]


def number(pattern, text):
    match = re.search(pattern, text)
    return match[1] if match else None


def numeric_filters(text):
    """Return whitelisted comparisons. Distinguish strict 'above' from inclusive '7+'."""
    result = []
    duration = re.search(r"\b(under|below|less than|at most|over|above|at least|more than)\s+"
                         r"(\d{1,3}(?:\.\d+)?)\s*(min(?:ute)?s?|hours?|hrs?)\b", text)
    if duration:
        op = {"under":"<","below":"<","less than":"<","at most":"<=","at least":">="}.get(duration[1],">")
        minutes = float(duration[2]) * (60 if duration[3].startswith("h") else 1)
        result.append(("runtime", op, minutes))
        text = text.replace(duration[0], " ")
    years = re.findall(YEAR, text)
    if len(years) >= 2:
        result.extend([("year", ">=", int(years[0])), ("year", "<=", int(years[1]))])
    elif years:
        op = "="
        if re.search(r"after\s+"+YEAR+"|"+YEAR+r"\s*"+AFTER, text):
            op = ">"
        elif re.search(r"before\s+"+YEAR+"|"+YEAR+r"\s*"+BEFORE, text):
            op = "<"
        elif re.search(r"(?:since|from)\s+"+YEAR+"|"+YEAR+r"\s*\+",text):
            op = ">="
        result.append(("year",op,int(years[0])))
    for op, pattern in [
        (">=", RATING+r"\s*\+"), (">=",r"(?:at least|minimum|>=)\s*"+RATING),
        ("<=",r"(?:at most|<=)\s*"+RATING), (">",RATING+r"\s*"+UP),
        (">",ABOVE+r"\s*"+RATING), ("<",r"(?:under|below|less than|<)\s*"+RATING),
        ("<",RATING+r"\s*(?:se kam|से कम|થી ઓછી)"),
        (">=",r"(?:imdb(?: rating)?|rating)\s*[:=]?\s*"+RATING),
    ]:
        rating = number(pattern,text)
        if rating is not None:
            result.append(("rating",op,float(rating)))
            break
    return result


def phrases(text, max_words=6):
    parts = re.split(r"[\s,!?;:]+",text.strip())
    for size in range(min(len(parts),max_words),0,-1):
        for start in range(len(parts)-size+1):
            yield " ".join(parts[start:start+size])


@lru_cache(maxsize=1)
def vocabulary(path, stamp):
    import sqlite3
    from contextlib import closing
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True)) as db:
        titles = {normalize(r[0]) for r in db.execute("SELECT title FROM titles")}
        people = {}
        for row in db.execute('SELECT director,"cast" FROM movies'):
            for names in row:
                for name in names.split(", "):
                    if " " in name:
                        people[normalize(name)] = name
    return titles, people


def resolve_title(db, titles, phrase, *, partial=False, fact=False):
    key = normalize(phrase)
    if partial:
        # Do not silently turn the question words "Who" or "Ka" into film titles.
        ignore = {"who","what","is","when","where","did","the","tell","me","ka","ki","ke","of",
                  "hai","kya","movie","film","movies","please","show","my","want","koi","a",
                  "in","on","and","can","you","was","which","called","kaun","kon","batao","bata","do",
                  "mujhe","muje","kisne","kya","tha","hui","huwa","huyi","ho","हुई","हैं","बताओ","કોણ",
                  "का","की","के","है","कौन","क्या","मुझे","ના","ની","શું","છે","મને"}
        key = ""
        phrase = re.sub(r'[\s,!?;:()“”"]+', ' ', phrase).strip()
        for s in phrases(phrase, max_words=12):
            candidate = normalize(s)
            if s in ignore or len(candidate) < 2 or candidate not in titles or s.isdecimal():
                continue
            if " " not in s and (matches(FACTS,s) or matches(GENRES,s) or matches(LANGUAGES,s)):
                continue
            if fact:
                # Reject partial guesses when the question still contains unexplained words.
                rest = (" "+phrase+" ").replace(" "+s+" ", " ", 1)
                rest = re.sub(r"\b(?:how long|release date|hindi audio|hindi dubbed|hindi dub)\b", " ", rest)
                if any(w not in ignore and not matches(FACTS,w) for w in rest.split()):
                    continue
            key = candidate
            break
    if not key or key not in titles:
        return []
    return [dict(r) for r in db.execute(SELECT + """
        WHERE s.main=? OR instr('|'||s.names||'|','|'||?||'|')>0
        ORDER BY c.votes DESC,m.year DESC LIMIT 8""", (key,key))]


def factual(film, field):
    name = f"{film['movie_name']} ({film['year']})"
    if field == "rating":
        value = f"IMDb {film['rating']:.1f}/10 · {film['votes']:,} votes" if film["rating"] is not None else ""
    elif field == "audio":
        value = "Hindi audio documented" if film["hindi_audio"] else "Hindi audio unconfirmed"
    elif field == "runtime":
        value = f"{film['runtime']} min" if film["runtime"] else ""
    elif field == "overview":
        value = film["overview"]
    elif field == "year":
        return name
    elif field:
        value = f"{field.title()} · {film[field]}" if film[field] else ""
    else:
        value = " · ".join(v for v in (film["director"],film["languages"]) if v)
    return name + " — " + (value or "That detail is missing in the catalog.")


def response(message, rows=(), filters=(), mode="Catalog", focus=None):
    return dict(answer=message, filters=list(filters), items=list(rows), mode=mode, focus=focus)


def ask(db, path, stamp, raw):
    text = clean(raw)
    if len(normalize(text)) < 2:
        return response("Try a film title, language, genre or story idea.")
    titles, people = vocabulary(path, stamp)
    text = re.sub(r"(?:3|थ्री|થ્રી)\s*(?:[इई]डियट्स|ઇડિયટ્સ)", "3 idiots", text)
    similar = find(SIMILAR,text)
    anchor = None
    # Film details supply the complete title and year. Names can contain filter words.
    direct = re.fullmatch(r"movies like (.+) \((\d{4})\)", text)
    if direct:
        rows = [dict(r) for r in db.execute(SELECT+" WHERE s.main=? AND m.year=?",
                                            (normalize(direct[1]),int(direct[2])))]
        if len(rows) != 1:
            return response("I couldn't identify a unique film with that title and year.", rows)
        anchor = rows[0]
        text = "movies"
    elif find("streaming|netflix|prime video|hotstar|ott|showtimes", text):
        return response("I don't track live streaming availability or showtimes. Try a title or genre.")
    elif similar:
        phrase = text[similar.end():] if similar[0].strip() in ("like","similar to") else text[:similar.start()]
        found = resolve_title(db,titles,phrase,partial=True)
        for row in found:
            dated = re.search(r"\b"+re.escape(clean(row["movie_name"]))+r"\s+\(?"+str(row["year"])+r"\)?(?!\d)",text)
            if dated and not re.match(r"\s*"+AFTER+"|"+r"\s*"+BEFORE, text[dated.end():]):
                found = [row]
                text = text.replace(dated[0], " ")
                break
        if not found:
            return response("I couldn't identify that film. Try its full title, for example “like 3 Idiots”.")
        anchor = found[0]
        text = text.replace(clean(anchor["movie_name"]), " ")
    filters = numeric_filters(text)
    genres = matches(GENRES,text)
    audio = bool(find(FACTS["audio"],text))
    dub = bool(find(r"hindi dubbed|hindi dub|हिंदी डब|હિન્દી ડબ",text))
    languages = matches(LANGUAGES,text)
    if audio and "Hindi" in languages:
        languages.remove("Hindi")
    person = next((people[k] for name in phrases(text,4) if " " in name and (k:=normalize(name)) in people), None)
    field = next(iter(matches(FACTS,text)),None)
    if not anchor:
        exact = resolve_title(db,titles,text)
        if exact and (not (languages or genres or person) or field):
            return response(factual(exact[0],None),exact,focus=exact[0]["id"])
        year = next((str(v) for k,op,v in filters if k=="year" and op=="="),None)
        if (field or year) and not any(k in ("rating","runtime") for k,_,_ in filters):
            # Keep words like "rating" when they are part of the film's name.
            stripped = text
            if year:
                stripped=stripped.replace(year," ")
            found = resolve_title(db,titles,stripped,partial=True,fact=True)
            if year:
                found = [f for f in found if str(f["year"])==year]
            if len(found)>1:
                return response("Several films share this title. Add the year or open a film below.",found)
            if found:
                return response(factual(found[0],field),found,focus=found[0]["id"])
            if field and field != "audio" and not (genres or person) and (field != "overview" or not find("about|on|વિશે",text)):
                return response("Which film do you mean? Try “Who directed 3 Idiots?”")
    where, args, labels = [], [], []
    if anchor:
        where.append("m.id<>?")
        args.append(anchor["id"])
        labels.append(f"Like {anchor['movie_name']} ({anchor['year']})")
    for key, op, value in filters:
        column, label = {"year":("m.year","Year"),"rating":("c.rating","IMDb"),"runtime":("c.runtime","Minutes")}[key]
        where.append(f"{column} {op} ?")
        args.append(value)
        labels.append(f"{label} {op} {value:g}")
    for tbl, column, values in (("languages","language",languages),("genres","genre",genres)):
        for val in values:
            where.append(f"m.id IN (SELECT movie_id FROM {tbl} WHERE {column}=?)")
            args.append(val)
            labels.append(val)
    if audio:
        where.append("m.id IN (SELECT movie_id FROM audio WHERE kind='Hindi dubbed edition')" if dub else "m.hindi_audio=1")
        labels.append("Hindi dub" if dub else "Hindi audio")
    if person:
        where.append("(instr('|'||s.actors||'|',?)>0 OR instr('|'||s.directors||'|',?)>0)")
        args.extend(["|"+normalize(person)+"|"]*2)
        labels.append(person)
    themes = matches(THEMES,text)
    latest = bool(find("latest|recent|newest|नई|नवीनतम|નવી",text))
    top = bool(find("best|top|top rated|highest rated|सबसे अच्छी|શ્રેષ્ઠ",text))
    story = bool(themes or find(r"about|story of|story about|कहानी|વિશે",text)
                 or not (where or latest or top))
    order = "c.votes DESC, m.id"
    if story:
        where.append("m.overview<>''")
    elif anchor and anchor["overview"]:
        # Prefer actual plots. Fall back to shared genres if plot coverage is insufficient.
        query = SELECT+" WHERE "+" AND ".join(where)+" AND m.overview<>'' ORDER BY "+order
        plots = [dict(row) for row in db.execute(query,args)]
        if plots:
            result = rank(text, plots, anchor, themes, labels.copy(), True)
            if result["items"]:
                return result
    elif latest:
        order = "m.year DESC, "+order
        labels.append("Newest first")
    elif top:
        where.append("c.votes>=1000 AND c.rating IS NOT NULL")
        order = "c.rating DESC, "+order
        labels.append("Top rated · 1,000+ votes")
    if anchor and not story:
        # Only return rows with an actual genre match for titles without a usable plot.
        if not anchor["genre"]:
            return response("There isn't enough plot or genre information to find similar films.", filters=labels)
        where.append("""m.id IN (SELECT movie_id FROM genres WHERE genre IN
                       (SELECT genre FROM genres WHERE movie_id=?))""")
        args.append(anchor["id"])
        labels.append("Shared genres")
    query = SELECT + (" WHERE "+" AND ".join(where) if where else "") + " ORDER BY "+order
    if not (story or anchor):
        query += " LIMIT 8"
    rows = [dict(row) for row in db.execute(query,args)]
    if not rows:
        return response("No confirmed matches. Try a wider year range or fewer filters.",filters=labels)
    return rank(text, rows, anchor, themes, labels, story)


def roots(text):
    def stem(word):
        if word.startswith("friend"):
            return "friend"
        if word.startswith("wrestl"):
            return "wrestle"
        if word.startswith("colleg"):
            return "college"
        return re.sub(r"(?:ing|ed|s)$","",word) if len(word)>5 else word
    return {stem(w) for w in re.findall(r"[a-z]{4,}",text.casefold())}


def rank(text, rows, anchor, themes, labels, story):
    from .models import installed, choose_evidence
    words = set(re.findall(r"[a-z]{4,}",text+" "+" ".join(themes))) - {
        "movies","movie","films","film","find","recommend","show","about","watch","want","please",
        "something","like","similar","story","best","rating","imdb","after","before","above","where",
        "with","these","that","they","their","jaisi","batao","muje","mujhe","chahiye","hindi","english",
        "release","released","baad","upar","karo","dekhni","konsi","looking","plot","which",
    }
    words = roots(" ".join(words))
    if not anchor and not labels and not themes and not find(
            r"film|films|movie|movies|cinema|plot|kahani|फिल्में|फिल्म|फ़िल्म|कहानी|ફિલ્મ|ફિલ્મો|વાર્તા",text):
        return response("Please ask about a movie, for example “films about friends on a road trip”.")
    scores = {}
    if story:
        try:
            from .semantic import similarities
            # Reuse the saved vector for a pure "like this film" request.
            prompt = " ".join(themes)+" "+text
            if anchor and not themes and not find("about|વિશે|कहानी",text):
                prompt = ""
            scores = similarities(prompt,rows,anchor)
        except Exception:
            log.exception("Using text matching because semantic search is unavailable")
    reference = set(anchor["genre"].split(", ")) - {""} if anchor else set()
    best = max(scores.values(),default=0)
    if scores:
        labels.append("Plots compared")
    # Unusual plot clues carry more weight than "father" or "friends".
    # Leave personal names out of the plot clues. A common surname can otherwise
    # outweigh a shared subject such as wrestling or a college friendship.
    reference_words = roots(re.sub(r"\b[A-Z][a-z]+\b", " ", anchor["overview"])) - {
        "this","that","their","they","have","from","into","with","about","them","then","were","when",
        "will","what","only","other","world","life","love","young","woman","after","himself",
        "former","toward","even","call","lost","long","there","like","face",
    } if anchor else set()
    clues = {f["id"]: (words | reference_words) & roots(f["overview"]) for f in rows} if story else {}
    counts = Counter(word for hit in clues.values() for word in hit)
    weights = {word: min(1.8, math.log((1+len(rows))/(1+count))/4 + 0.25)
               for word, count in counts.items()}
    ranked = []
    for pos, film in enumerate(rows):
        genres = set(film["genre"].split(", "))-{""}
        common = sorted(genres & reference)
        overlap = len(common)/max(1,len(genres | reference))
        keywords = clues.get(film["id"], set())
        sim = scores.get(film["id"])
        if story and not (anchor or themes) and len(words) >= 4 and len(keywords) < 2 and (sim or 0) < 0.84:
            continue
        if story and not keywords and (sim is None or sim < max(0.82 if not anchor and not themes else 0.75, best-0.045)):
            continue
        if anchor and not story and not common and (sim is None or sim < best-0.05):
            continue
        if not (story or anchor):
            score = -pos
        else:
            # An explicit similarity reference carries more weight than popularity.
            meaning = max(0, (sim-best+0.12)*8) if sim is not None else 0
            clue_score = min(4, sum(weights[k] for k in keywords & words)) * (0.06 if anchor else 0.28)
            shared = keywords & reference_words
            if shared:
                # Give most weight to the rarest shared clue, then reward corroborating words.
                rarity = max(weights[k] for k in shared) / 1.8
                clue_score += rarity**4 * min(1, 0.4+1.5*overlap) + 0.18 * min(2, len(shared)-1)
            score = meaning + 0.55*overlap + clue_score + 0.009*math.log1p(film["votes"] or 0)
        why = common[:2] if common else []
        if sim is not None:
            why.append("Similar story" if anchor else "Plot match")
        elif keywords:
            why.append("Plot keywords")
        if why:
            film["reasons"] = why
        ranked.append((score, film))
    if not ranked:
        return response("No matching plot found. Try a shorter theme or remove a filter.",filters=labels)
    ranked.sort(key=lambda pair:pair[0], reverse=True)
    limit = int(number(r"(?:top|suggest|recommend|show me)\s+([1-8])\b",text) or 5)
    picks = [row for _,row in ranked[:limit]]
    lead = picks[0]
    mode = "Semantic search" if scores else "Catalog"
    # Only use the language model for closely matched suggestions, never facts.
    choices = [r for score,r in ranked[:min(limit,3)] if score>=ranked[0][0]-0.14]
    if not (story or anchor) and not find("top|best|latest|newest|highest rated",text):
        choices = picks[:3]
    if len(choices)>1 and installed("smol"):
        try:
            lead = choices[choose_evidence(text,choices)]
            mode = "Local AI · catalog sources"
        except Exception:
            log.exception("Using the first retrieved film because the local language model is unavailable")
    elif not scores and story:
        mode = "Text matching"
    name = f"{lead['movie_name']} ({lead['year']})"
    if re.search(r"[\u0a80-\u0aff]",text):
        message = f"{name} અજમાવી જુઓ."
    elif re.search(r"[\u0900-\u097f]",text):
        message = f"{name} देख सकते हैं।"
    elif find("jaisi|jaise|ke baad|mujhe|muje|batao|wali|chahiye|se upar|dosti|pachi",text):
        message = f"{name} try karein."
    else:
        message = f"Try {name}."
    if lead["overview"]:
        message += " " + lead["overview"][:320] + ("…" if len(lead["overview"])>320 else "")
    else:
        message += " " + " · ".join(x for x in [lead["genre"],lead["languages"],lead["director"]] if x)
    return response(message,picks,labels,mode,lead["id"])
