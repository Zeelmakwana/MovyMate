# 🎬 Indian Movie Recommendation System

A content-based movie recommendation system built with **Python**, **Streamlit**, and **Scikit-learn** — trained on 700+ Indian movies from 1951 to 2024.

## 🚀 Features

- 🎭 **Genre Filter** — Select one or more genres (Action, Drama, Thriller, etc.)
- 📅 **Year Range Slider** — Filter movies from any year between 1951–2024
- 🎬 **Favourite Directors** — Get recommendations based on directors you love
- ⭐ **Favourite Cast** — Pick your favourite actors/actresses
- 🧠 **Smart Scoring Engine** — Weighted scoring using Genre + Year + Director + Cast + TF-IDF Content Similarity
- 🎨 **Beautiful Dark UI** — Custom styled cards with match scores and breakdown

## 🧠 How It Works

| Signal | Score |
|---|---|
| Genre match | +40 per genre |
| Year in range | +20 |
| Director match | +35 per director |
| Cast match | +25 per actor |
| TF-IDF content similarity | up to +30 |

Each recommendation shows **why** it was recommended — genre match, director match, cast match, and content similarity %.

## 📦 Installation

```bash
git clone https://github.com/Zeelmakwana/Movie-Recommendation-System.git
cd Movie-Recommendation-System
pip install -r requirements.txt
streamlit run app.py
```

## 🗂️ Dataset

- **File:** `IMDB-Movie-Dataset(2023-1951).csv`
- **Movies:** 700+ Indian films
- **Columns:** movie_name, year, genre, overview, director, cast

## 🛠️ Tech Stack

- Python
- Streamlit
- Scikit-learn (TF-IDF + Cosine Similarity)
- Pandas

## 👤 Author

**Zeel Makwana**
