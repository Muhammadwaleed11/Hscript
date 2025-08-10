import streamlit as st
import requests
from datetime import datetime, timedelta
from youtube_transcript_api import YouTubeTranscriptApi, TranscriptsDisabled, NoTranscriptFound
from duckduckgo_search import DDGSearch
from newspaper import Article

# === API KEYS ===
GEMINI_API_KEY = "AIzaSyDxOT0qyfHbf162QSfOEgHtTvzgsK90H6w"
YOUTUBE_API_KEY = "AIzaSyDf3aAnAyrmGxp2imtzM1YUyCqwEtQG8mY"
GOOGLE_CUSTOM_SEARCH_API_KEY = "AIzaSyDnPnEBzfGYJrx4LNxpHk1vsvVe6BrWE4Y"
GOOGLE_CSE_ID = "AIzaSyDBv8BRhXJZb6Ne7_PdZHls4lkQApvqCL0"

YOUTUBE_SEARCH_URL = "https://www.googleapis.com/youtube/v3/search"
YOUTUBE_VIDEO_URL = "https://www.googleapis.com/youtube/v3/videos"
CUSTOM_SEARCH_URL = "https://www.googleapis.com/customsearch/v1"
WIKIPEDIA_SUMMARY = "https://en.wikipedia.org/api/rest_v1/page/summary/{}"

# --- Streamlit UI ---
st.title("Pro YouTube Script Writing Tool")

# User Inputs
title = st.text_input("Enter Video Title / Script Topic")
keywords_input = st.text_area("Optional: Keywords or competitor channels (one per line)")

days = st.number_input("Search videos/articles published in last N days:", 1, 365, 90)
max_videos = st.slider("Max YouTube videos per keyword:", 1, 8, 4)
max_articles = st.slider("Max articles per keyword:", 1, 8, 4)
fetch_transcripts = st.checkbox("Fetch YouTube transcripts (recommended)", value=True)

def safe_get(url, params=None, timeout=10):
    try:
        r = requests.get(url, params=params, timeout=timeout)
        r.raise_for_status()
        return r
    except:
        return None

def clean_text(text, max_len=4000):
    if not text:
        return ""
    return text.replace("\n", " ").replace("\r", " ").strip()[:max_len]

def search_youtube_videos(query, max_results=5, published_after=None):
    if not YOUTUBE_API_KEY:
        return []
    params = {
        "part": "snippet",
        "q": query,
        "type": "video",
        "order": "viewCount",
        "maxResults": max_results,
        "key": YOUTUBE_API_KEY,
    }
    if published_after:
        params["publishedAfter"] = published_after
    resp = safe_get(YOUTUBE_SEARCH_URL, params)
    if not resp:
        return []
    items = resp.json().get("items", [])
    vids = []
    for item in items:
        vid_id = item.get("id", {}).get("videoId")
        if vid_id:
            vids.append({
                "id": vid_id,
                "title": item.get("snippet", {}).get("title", ""),
                "description": item.get("snippet", {}).get("description", ""),
            })
    return vids

def fetch_transcript(video_id):
    try:
        transcript = YouTubeTranscriptApi.get_transcript(video_id, languages=['en'])
        return " ".join([seg['text'] for seg in transcript])
    except (TranscriptsDisabled, NoTranscriptFound):
        return ""
    except:
        return ""

def custom_search_google(query, max_results=5):
    results = []
    if GOOGLE_CUSTOM_SEARCH_API_KEY and GOOGLE_CSE_ID:
        params = {
            "key": GOOGLE_CUSTOM_SEARCH_API_KEY,
            "cx": GOOGLE_CSE_ID,
            "q": query,
            "num": max_results,
        }
        resp = safe_get(CUSTOM_SEARCH_URL, params)
        if resp:
            for item in resp.json().get("items", []):
                results.append({
                    "title": item.get("title", ""),
                    "link": item.get("link", ""),
                    "snippet": item.get("snippet", ""),
                })
            return results
    # Fallback DuckDuckGo search
    ddg = DDGSearch()
    ddg_results = ddg.search(query, max_results=max_results)
    for r in ddg_results:
        results.append({
            "title": r.get("title", ""),
            "link": r.get("href") or r.get("url"),
            "snippet": r.get("body", ""),
        })
    return results

def fetch_article_text(url, max_len=6000):
    try:
        art = Article(url)
        art.download()
        art.parse()
        return clean_text(art.text, max_len)
    except:
        # fallback to raw html text
        r = safe_get(url)
        if r and r.text:
            return clean_text(r.text, max_len)
    return ""

def wiki_summary(title):
    try:
        url = WIKIPEDIA_SUMMARY.format(requests.utils.quote(title))
        r = safe_get(url)
        if r and r.status_code == 200:
            return r.json().get("extract", "")
    except:
        pass
    return ""

def call_gemini_api(prompt, temperature=0.75, max_tokens=4096):
    if not GEMINI_API_KEY:
        st.error("Gemini API key is missing!")
        return None, "Missing API key"
    url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-pro:generateContent?key={GEMINI_API_KEY}"
    payload = {
        "temperature": temperature,
        "maxOutputTokens": max_tokens,
        "contents": [{"type": "text", "text": prompt}]
    }
    try:
        r = requests.post(url, json=payload, timeout=120)
        if not r.ok:
            return None, f"Gemini API Error: {r.status_code} {r.text}"
        data = r.json()
        candidates = data.get("candidates", [])
        if candidates:
            return candidates[0]["content"]["parts"][0], None
        return None, "No candidates returned"
    except Exception as e:
        return None, str(e)

def build_analysis_prompt(title, snippets):
    joined = "\n\n".join(snippets)[:16000]
    return (
        f"Read the following source excerpts about the title: {title}\n\n"
        f"{joined}\n\n"
        "Provide 8 concise bullets: strongest hooks, recurring themes, contradictions, surprising facts, "
        "and 3 unique angles not commonly covered."
    )

def build_script_prompt(title, analysis_bullets, context_snippets, target_words=3300):
    return (
        "You are a combination of the world's top 100 professional YouTube scriptwriters and researchers.\n\n"
        f"TITLE: {title}\n\n"
        f"USE THE FOLLOWING ANALYSIS BULLETS (do NOT output these bullets, just use them):\n{analysis_bullets}\n\n"
        f"CONTEXT SNIPPETS:\n{context_snippets}\n\n"
        f"Task: Write a single continuous paragraph script (no headings) of approximately "
        f"{target_words} words."
    )

# --- Main Logic ---
if st.button("Generate Script"):
    if not title.strip():
        st.error("Please enter a title!")
    else:
        keywords = [k.strip() for k in (keywords_input.strip().splitlines() if keywords_input.strip() else [title]) if k]
        published_after = (datetime.utcnow() - timedelta(days=int(days))).isoformat("T") + "Z"

        all_snippets = []

        # Search YouTube videos and transcripts
        for kw in keywords:
            st.write(f"Searching YouTube videos for keyword: {kw}")
            vids = search_youtube_videos(kw, max_videos, published_after)
            for v in vids:
                all_snippets.append(clean_text(v['title'] + " " + v['description'], 1200))
                if fetch_transcripts and v.get('id'):
                    transcript = fetch_transcript(v['id'])
                    if transcript:
                        all_snippets.append(clean_text(transcript, 3000))

        # Search Articles & Google/DuckDuckGo
        for kw in keywords:
            st.write(f"Searching articles for keyword: {kw}")
            articles = custom_search_google(kw, max_articles)
            for a in articles:
                snippet = clean_text(a.get("title", "") + " " + a.get("snippet", ""), 2000)
                all_snippets.append(snippet)
                url = a.get("link")
                if url:
                    art_text = fetch_article_text(url, 4000)
                    if art_text:
                        all_snippets.append(art_text)

        # Wikipedia summary
        st.write(f"Fetching Wikipedia summary for: {title}")
        wiki_text = wiki_summary(title)
        if wiki_text:
            all_snippets.append(clean_text(wiki_text, 2500))

        if not all_snippets:
            st.warning("No sources found. Using title as primary seed.")
            all_snippets.append(f"Title: {title}")

        # Build prompt and call Gemini for analysis
        st.write("Calling Gemini API for analysis...")
        analysis_prompt = build_analysis_prompt(title, all_snippets[:12])
        analysis_result, error = call_gemini_api(analysis_prompt, temperature=0.2, max_tokens=800)
        if error or not analysis_result:
            st.warning("Gemini analysis failed or no response. Proceeding with default.")
            analysis_result = "- No sources found. Use expert simulation."

        # Build final prompt and generate script
        context_join = "\n\n".join(all_snippets)[:20000]
        final_prompt = build_script_prompt(title, analysis_result, context_join, target_words=int(days*120))

        st.write("Generating final script...")
        script, err2 = call_gemini_api(final_prompt, temperature=0.75, max_tokens=9000)
        if script:
            # Single paragraph clean output
            cleaned_script = " ".join([p.strip() for p in script.splitlines() if p.strip()])
            st.success(f"Script generated! Approx words: {len(cleaned_script.split())}")
            st.text_area("Generated Script", value=cleaned_script, height=600)
        else:
            st.error(f"Script generation failed: {err2}")
