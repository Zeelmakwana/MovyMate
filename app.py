import pandas as pd
import streamlit as st
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity
import re

st.set_page_config(page_title="🎬 Indian Movie Recommender", layout="wide", initial_sidebar_state="expanded")

# ─── CSS Styling ─────────────────────────────────────────────────────────────
st.markdown("""
<style>
    .main { background-color: #0f0f0f; }
    .stApp { background: linear-gradient(135deg, #0f0f1a 0%, #1a0a2e 50%, #0d1117 100%); }
    .movie-card {
        background: linear-gradient(145deg, #1e1e2e, #2a1a3e);
        border: 1px solid #6c3fc5;
        border-radius: 16px;
        padding: 20px;
        margin: 10px 0;
        box-shadow: 0 4px 20px rgba(108, 63, 197, 0.3);
        transition: transform 0.2s;
    }
    .movie-card:hover { transform: translateY(-2px); }
    .movie-title { color: #e0aaff; font-size: 1.3rem; font-weight: 700; margin-bottom: 8px; }
    .movie-meta { color: #c77dff; font-size: 0.9rem; margin: 4px 0; }
    .movie-overview { color: #adb5bd; font-size: 0.85rem; margin-top: 10px; font-style: italic; }
    .score-badge {
        background: linear-gradient(90deg, #7b2ff7, #f107a3);
        color: white;
        padding: 4px 12px;
        border-radius: 20px;
        font-size: 0.8rem;
        font-weight: 700;
        display: inline-block;
    }
    .rank-badge {
        background: #ffd700;
        color: #000;
        padding: 4px 10px;
        border-radius: 20px;
        font-size: 0.85rem;
        font-weight: 800;
    }
    .section-header {
        color: #c77dff;
        font-size: 1.5rem;
        font-weight: 700;
        border-bottom: 2px solid #6c3fc5;
        padding-bottom: 8px;
        margin: 20px 0 15px 0;
    }
    .filter-info {
        background: rgba(108, 63, 197, 0.15);
        border-left: 4px solid #6c3fc5;
        padding: 12px 16px;
        border-radius: 8px;
        color: #c77dff;
        margin: 10px 0;
    }
    div[data-testid="stSidebar"] {
        background: linear-gradient(180deg, #1a0a2e 0%, #0d1117 100%);
        border-right: 1px solid #6c3fc5;
    }
    .stMultiSelect > div { background: #1e1e2e !important; }
    h1 { color: #e0aaff !important; }
    .stButton > button {
        background: linear-gradient(90deg, #7b2ff7, #f107a3) !important;
        color: white !important;
        border: none !important;
        border-radius: 10px !important;
        font-weight: 700 !important;
        font-size: 1rem !important;
        padding: 12px !important;
    }
    .stButton > button:hover { opacity: 0.85 !important; transform: scale(1.02); }
</style>
""", unsafe_allow_html=True)


# ─── Data Loading ─────────────────────────────────────────────────────────────
@st.cache_data
def load_data():
    df = pd.read_csv("IMDB-Movie-Dataset(2023-1951).csv")
    df = df[["movie_name", "year", "genre", "overview", "director", "cast"]].copy()
    df = df.drop_duplicates(subset="movie_name").reset_index(drop=True)
    df.fillna("", inplace=True)

    # Clean year column — extract 4-digit year
    def parse_year(y):
        y = str(y).strip()
        match = re.search(r'\b(19|20)\d{2}\b', y)
        return int(match.group()) if match else None

    df["year_int"] = df["year"].apply(parse_year)

    # Build tags for TF-IDF (genre weighted 3x, cast 2x)
    df["tags"] = (
        (df["genre"].str.replace(",", " ") + " ") * 3 +
        df["overview"] + " " +
        (df["cast"].str.replace(",", " ") + " ") * 2 +
        df["director"]
    )
    df["tags"] = df["tags"].str.lower()
    return df


@st.cache_data
def build_tfidf_matrix(tags_series):
    tfidf = TfidfVectorizer(stop_words="english", max_features=8000, ngram_range=(1, 2))
    return tfidf.fit_transform(tags_series)


def get_all_genres(df):
    genres = set()
    for g in df["genre"]:
        for item in g.split(","):
            item = item.strip()
            if item:
                genres.add(item)
    return sorted(genres)


def get_all_directors(df):
    directors = set()
    for d in df["director"]:
        for item in d.split(","):
            item = item.strip()
            if item:
                directors.add(item)
    return sorted(directors)


def get_all_cast(df):
    cast_set = set()
    for c in df["cast"]:
        for item in c.split(","):
            item = item.strip()
            if item:
                cast_set.add(item)
    return sorted(cast_set)


# ─── Core Recommendation Engine ───────────────────────────────────────────────
def recommend_by_preferences(
    df,
    tfidf_matrix,
    selected_genres,
    year_from,
    year_to,
    fav_directors,
    fav_cast,
    n_results=10,
):
    """
    Weighted scoring system:
      - Genre match:     +40 points per matched genre
      - Year in range:   +20 points (hard filter optional)
      - Director match:  +35 points per matched director
      - Cast match:      +25 points per matched cast member
      - TF-IDF content similarity bonus: up to +30 points
    """

    # Step 1: Build a query string from user preferences for TF-IDF similarity
    query_parts = []
    if selected_genres:
        query_parts += [g.lower() for g in selected_genres] * 3
    if fav_directors:
        query_parts += [d.lower() for d in fav_directors] * 2
    if fav_cast:
        query_parts += [c.lower() for c in fav_cast] * 2

    # Step 2: Compute TF-IDF similarity if query exists
    tfidf_scores = [0.0] * len(df)
    if query_parts:
        from sklearn.feature_extraction.text import TfidfVectorizer
        tfidf = TfidfVectorizer(stop_words="english", max_features=8000, ngram_range=(1, 2))
        all_tags = df["tags"].tolist() + [" ".join(query_parts)]
        matrix = tfidf.fit_transform(all_tags)
        query_vec = matrix[-1]
        movie_matrix = matrix[:-1]
        sims = cosine_similarity(query_vec, movie_matrix)[0]
        tfidf_scores = sims.tolist()

    results = []
    for idx, row in df.iterrows():
        score = 0.0
        breakdown = []

        # ── Year filter ──────────────────────────────────────────────────────
        yr = row["year_int"]
        if yr is not None:
            if year_from <= yr <= year_to:
                score += 20
                breakdown.append(f"✅ Year {yr}")
            else:
                # Hard exclude if year filter is active (not full range)
                if not (year_from == int(df["year_int"].min() or 1951) and year_to == 2024):
                    continue
        else:
            # Unknown year — skip if strict year filter applied
            if not (year_from == int(df["year_int"].min() or 1951) and year_to == 2024):
                continue

        # ── Genre match ──────────────────────────────────────────────────────
        if selected_genres:
            movie_genres = [g.strip().lower() for g in row["genre"].split(",")]
            matched = [g for g in selected_genres if g.lower() in movie_genres]
            if matched:
                score += 40 * len(matched)
                breakdown.append(f"🎭 Genre: {', '.join(matched)}")
            else:
                # If genres selected but none match, skip
                continue

        # ── Director match ───────────────────────────────────────────────────
        if fav_directors:
            movie_directors = [d.strip().lower() for d in row["director"].split(",")]
            matched_dirs = [d for d in fav_directors if d.lower() in movie_directors]
            if matched_dirs:
                score += 35 * len(matched_dirs)
                breakdown.append(f"🎬 Director: {', '.join(matched_dirs)}")

        # ── Cast match ───────────────────────────────────────────────────────
        if fav_cast:
            movie_cast = [c.strip().lower() for c in row["cast"].split(",")]
            matched_cast = [c for c in fav_cast if c.lower() in movie_cast]
            if matched_cast:
                score += 25 * len(matched_cast)
                breakdown.append(f"⭐ Cast: {', '.join(matched_cast)}")

        # ── TF-IDF content similarity bonus ──────────────────────────────────
        content_bonus = round(tfidf_scores[idx] * 30, 2)
        score += content_bonus

        results.append({
            "idx": idx,
            "movie_name": row["movie_name"],
            "year": row["year"],
            "year_int": yr,
            "genre": row["genre"],
            "director": row["director"],
            "cast": row["cast"],
            "overview": row["overview"],
            "score": round(score, 2),
            "breakdown": breakdown,
            "content_sim": round(tfidf_scores[idx] * 100, 1),
        })

    results.sort(key=lambda x: x["score"], reverse=True)
    return results[:n_results]


# ─── App Layout ───────────────────────────────────────────────────────────────
st.markdown("<h1 style='text-align:center; font-size:2.5rem;'>🎬 Indian Movie Recommendation System</h1>", unsafe_allow_html=True)
st.markdown("<p style='text-align:center; color:#9d4edd; font-size:1rem;'>Powered by Genre · Year · Director · Cast preferences + TF-IDF Content Similarity</p>", unsafe_allow_html=True)
st.markdown("---")

df = load_data()
tfidf_matrix = build_tfidf_matrix(df["tags"])

all_genres    = get_all_genres(df)
all_directors = get_all_directors(df)
all_cast      = get_all_cast(df)

valid_years = df["year_int"].dropna().astype(int)
min_year = int(valid_years.min())
max_year = int(valid_years.max())

# ─── Sidebar Filters ──────────────────────────────────────────────────────────
with st.sidebar:
    st.markdown("## 🎛️ Your Preferences")
    st.markdown("---")

    st.markdown("### 🎭 Favourite Genres")
    selected_genres = st.multiselect(
        "Select one or more genres:",
        options=all_genres,
        placeholder="e.g. Action, Drama, Comedy..."
    )

    st.markdown("### 📅 Year Range")
    year_range = st.slider(
        "Select year range:",
        min_value=min_year,
        max_value=max_year,
        value=(min_year, max_year),
        step=1
    )
    year_from, year_to = year_range

    st.markdown("### 🎬 Favourite Directors")
    fav_directors = st.multiselect(
        "Select directors you love:",
        options=all_directors,
        placeholder="e.g. Rajkumar Hirani, Anurag Kashyap..."
    )

    st.markdown("### ⭐ Favourite Cast")
    fav_cast = st.multiselect(
        "Select actors/actresses you love:",
        options=all_cast,
        placeholder="e.g. Shah Rukh Khan, Deepika Padukone..."
    )

    st.markdown("### 🔢 Results")
    n_results = st.slider("Number of recommendations:", 5, 20, 10)

    st.markdown("---")
    run_btn = st.button("🚀 Find My Movies!", use_container_width=True)

# ─── Main Panel ───────────────────────────────────────────────────────────────
if not run_btn:
    # Welcome screen
    col1, col2, col3 = st.columns(3)
    with col1:
        st.markdown("""
        <div class='movie-card'>
            <div class='movie-title'>🎭 Genre Filter</div>
            <div class='movie-meta'>Pick genres like Action, Drama, Comedy, Thriller, Romance and more from the sidebar.</div>
        </div>""", unsafe_allow_html=True)
    with col2:
        st.markdown("""
        <div class='movie-card'>
            <div class='movie-title'>📅 Year Range</div>
            <div class='movie-meta'>Slide to filter movies from any year between 1951 and 2024.</div>
        </div>""", unsafe_allow_html=True)
    with col3:
        st.markdown("""
        <div class='movie-card'>
            <div class='movie-title'>🎬 Director & Cast</div>
            <div class='movie-meta'>Choose your favourite directors and actors for highly personalised results.</div>
        </div>""", unsafe_allow_html=True)

    st.markdown("<br>", unsafe_allow_html=True)
    st.info("👈 Set your preferences in the sidebar and click **Find My Movies!**")

    st.markdown("### 📊 Dataset Overview")
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Total Movies", len(df))
    c2.metric("Year Range", f"{min_year} – {max_year}")
    c3.metric("Unique Genres", len(all_genres))
    c4.metric("Unique Directors", len(all_directors))

else:
    # Validate at least one filter
    if not selected_genres and not fav_directors and not fav_cast and year_range == (min_year, max_year):
        st.warning("⚠️ Please select at least one preference (genre, director, or cast) to get recommendations.")
        st.stop()

    with st.spinner("🔍 Analysing your preferences and finding best matches..."):
        results = recommend_by_preferences(
            df=df,
            tfidf_matrix=tfidf_matrix,
            selected_genres=selected_genres,
            year_from=year_from,
            year_to=year_to,
            fav_directors=fav_directors,
            fav_cast=fav_cast,
            n_results=n_results,
        )

    # ── Active Filters Summary ────────────────────────────────────────────────
    filter_parts = []
    if selected_genres:
        filter_parts.append(f"🎭 Genres: **{', '.join(selected_genres)}**")
    filter_parts.append(f"📅 Years: **{year_from} – {year_to}**")
    if fav_directors:
        filter_parts.append(f"🎬 Directors: **{', '.join(fav_directors)}**")
    if fav_cast:
        filter_parts.append(f"⭐ Cast: **{', '.join(fav_cast)}**")

    st.markdown(f"<div class='filter-info'>{'&nbsp;&nbsp;|&nbsp;&nbsp;'.join(filter_parts)}</div>", unsafe_allow_html=True)

    if not results:
        st.error("😔 No movies found matching your preferences. Try relaxing the filters (e.g. wider year range or fewer genres).")
        st.stop()

    st.markdown(f"<div class='section-header'>🎯 Top {len(results)} Recommendations for You</div>", unsafe_allow_html=True)

    for rank, movie in enumerate(results, 1):
        genre_tags = " ".join([f"<span style='background:#3d1a78;color:#e0aaff;padding:2px 8px;border-radius:10px;font-size:0.78rem;margin:2px;display:inline-block;'>{g.strip()}</span>" for g in movie["genre"].split(",") if g.strip()])

        breakdown_html = ""
        if movie["breakdown"]:
            breakdown_html = "<br>".join([f"<span style='color:#90e0ef;font-size:0.8rem;'>{b}</span>" for b in movie["breakdown"]])

        overview_text = movie["overview"][:220] + "..." if len(movie["overview"]) > 220 else movie["overview"]

        st.markdown(f"""
        <div class='movie-card'>
            <div style='display:flex; justify-content:space-between; align-items:flex-start; flex-wrap:wrap; gap:10px;'>
                <div style='flex:1; min-width:250px;'>
                    <span class='rank-badge'>#{rank}</span>&nbsp;&nbsp;
                    <span class='movie-title'>{movie['movie_name']}</span>
                    <div style='margin-top:8px;'>{genre_tags}</div>
                    <div class='movie-meta' style='margin-top:10px;'>📅 <b>Year:</b> {movie['year'] if movie['year'] else 'N/A'}</div>
                    <div class='movie-meta'>🎬 <b>Director:</b> {movie['director'] if movie['director'] else 'N/A'}</div>
                    <div class='movie-meta'>⭐ <b>Cast:</b> {movie['cast'] if movie['cast'] else 'N/A'}</div>
                    {f"<div class='movie-overview'>{overview_text}</div>" if overview_text else ""}
                </div>
                <div style='text-align:center; min-width:120px;'>
                    <div class='score-badge'>Score: {movie['score']}</div>
                    <br><br>
                    <div style='color:#adb5bd; font-size:0.78rem;'>Content Match<br><b style='color:#c77dff;font-size:1.1rem;'>{movie['content_sim']}%</b></div>
                    {f"<br><div style='margin-top:8px;'>{breakdown_html}</div>" if breakdown_html else ""}
                </div>
            </div>
        </div>
        """, unsafe_allow_html=True)

    st.markdown("---")
    st.markdown(f"<p style='text-align:center;color:#6c757d;font-size:0.85rem;'>🎬 Indian Movie Recommender · {len(df)} movies · 1951–2024</p>", unsafe_allow_html=True)
