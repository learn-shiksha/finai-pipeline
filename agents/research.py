"""
Research agent (no LLM tokens used).
Collects today's AI-in-finance topics from Google News RSS, Google Trends (rising
queries) and YouTube (as a demand signal), filters, groups duplicates, removes
topics already used, scores, and returns the top candidates with their sources.
"""
import html
import json
import re
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

import db
import settings
from textutil import similar, tokens

AI_RE = re.compile(
    r"\b(ai|a\.i\.|artificial intelligence|machine learning|generative|genai|llms?|chatgpt|openai|"
    r"agentic|robo\w*|algorithm\w*|neural|copilot|gemini|claude)\b", re.I)
FIN_RE = re.compile(
    r"\b(bank\w*|financ\w*|fintech|invest\w*|trad(?:e|es|ing|er|ers)|stocks?|markets?|wall street|"
    r"credit|loans?|lend\w*|insur\w*|payments?|fraud|wealth|assets?|hedge funds?|portfolios?|"
    r"tax(?:es)?|account(?:ing|ants?)|audit\w*|mortgages?|budget\w*|advis[eo]rs?|economy|economic|"
    r"retirement|savings?)\b", re.I)
BLOCK_RE = re.compile("|".join(settings.BLOCKLIST_PATTERNS), re.I)


def _log(msg):
    print(f"  [research] {msg}")


def split_title(title, source=""):
    """Google News titles look like 'Headline - Outlet'."""
    title = html.unescape(title or "").strip()
    if " - " in title:
        head, tail = title.rsplit(" - ", 1)
        if len(tail) <= 40:
            return head.strip(), (source or tail).strip()
    return title, source


# ---------------------------------------------------------------- collectors
def fetch_news(queries, max_age_hours):
    import feedparser
    import requests
    out, cutoff = [], datetime.now(timezone.utc) - timedelta(hours=max_age_hours)
    for q in queries:
        url = (f"https://news.google.com/rss/search?q={quote(q + ' when:2d')}"
               "&hl=en-US&gl=US&ceid=US:en")
        try:
            r = requests.get(url, timeout=20, headers={"User-Agent": "Mozilla/5.0"})
            r.raise_for_status()
            feed = feedparser.parse(r.content)
        except Exception as e:
            _log(f"news query failed '{q}': {type(e).__name__}")
            continue
        for e in feed.entries:
            title, outlet = split_title(e.get("title", ""), (e.get("source") or {}).get("title", ""))
            pub = None
            if e.get("published_parsed"):
                pub = datetime(*e.published_parsed[:6], tzinfo=timezone.utc)
                if pub < cutoff:
                    continue
            out.append({"title": title, "outlet": outlet, "url": e.get("link", ""),
                        "published": pub.isoformat() if pub else None, "kind": "news"})
    return out


def fetch_trends(seeds):
    """Rising related queries from Google Trends. Often rate-limited, so optional."""
    out = []
    try:
        from pytrends.request import TrendReq
        pt = TrendReq(hl="en-US", tz=300, timeout=(10, 25))
    except Exception as e:
        _log(f"pytrends unavailable: {type(e).__name__}")
        return out
    for seed in seeds:
        try:
            pt.build_payload([seed], timeframe="now 7-d", geo="US")
            rising = pt.related_queries().get(seed, {}).get("rising")
            if rising is not None:
                for q in rising["query"].tolist()[:8]:
                    out.append({"title": q, "outlet": "Google Trends (rising)",
                                "url": f"https://trends.google.com/trends/explore?q={quote(q)}&geo=US",
                                "published": None, "kind": "trend"})
            time.sleep(2)
        except Exception as e:
            _log(f"trends failed for '{seed}': {type(e).__name__} (skipping)")
            break
    return out


def fetch_youtube_titles(queries):
    """Most-viewed recent videos in the niche, used only as a demand signal."""
    titles = []
    try:
        import youtube_auth
        session = youtube_auth.get_session()
    except Exception as e:
        _log(f"YouTube signal skipped: {type(e).__name__}: {str(e)[:80]}")
        return titles
    after = (datetime.now(timezone.utc) - timedelta(days=7)).strftime("%Y-%m-%dT%H:%M:%SZ")
    for q in queries:
        try:
            r = session.get("https://www.googleapis.com/youtube/v3/search", timeout=40, params={
                "part": "snippet", "q": q, "type": "video", "order": "viewCount",
                "publishedAfter": after, "maxResults": 10, "regionCode": "US",
                "relevanceLanguage": "en"})
            if r.status_code != 200:
                _log(f"YouTube search HTTP {r.status_code} for '{q}'")
                continue
            titles += [html.unescape(i["snippet"]["title"]) for i in r.json().get("items", [])]
        except Exception as e:
            _log(f"YouTube search failed '{q}': {type(e).__name__}")
    return titles


# ------------------------------------------------------------------ pipeline
def is_relevant(title):
    return bool(AI_RE.search(title) and FIN_RE.search(title)) and not BLOCK_RE.search(title)


def cluster(items):
    """Group items that are about the same story."""
    clusters = []
    for it in sorted(items, key=lambda x: x["published"] or "", reverse=True):
        tk = tokens(it["title"])
        if not tk:
            continue
        for c in clusters:
            if similar(tk, c["tokens"]):
                c["items"].append(it)
                break
        else:
            clusters.append({"tokens": tk, "items": [it]})
    return clusters


def score_cluster(c, yt_token_sets, now):
    outlets = {i["outlet"] or i["title"] for i in c["items"]}
    score = 2 * len(outlets) + len(c["items"])
    newest = max((i["published"] for i in c["items"] if i["published"]), default=None)
    if newest and datetime.fromisoformat(newest) > now - timedelta(hours=12):
        score += 1
    trend = any(i["kind"] == "trend" for i in c["items"])
    if trend:
        score += 2
    yt = any(similar(c["tokens"], y, 0.25) for y in yt_token_sets)
    if yt:
        score += 3
    return score, trend, yt


def build_candidates(items, used_sets, yt_titles, top_n, now=None):
    """Pure function (no network) so it can be tested offline."""
    now = now or datetime.now(timezone.utc)
    items = [i for i in items if is_relevant(i["title"])]
    yt_sets = [tokens(t) for t in yt_titles]
    out = []
    for c in cluster(items):
        if any(similar(c["tokens"], u, 0.5) for u in used_sets):
            continue
        rep = c["items"][0]
        score, trend, yt = score_cluster(c, yt_sets, now)
        out.append({
            "topic": rep["title"],
            "score": score,
            "evergreen": False,
            "signals": {"trend": trend, "youtube": yt},
            "sources": [{"title": i["title"], "outlet": i["outlet"], "url": i["url"],
                         "published": i["published"]} for i in c["items"][:6]],
        })
    out.sort(key=lambda x: x["score"], reverse=True)
    return out[:top_n]


def evergreen_candidates(used_sets, need):
    out = []
    for t in settings.EVERGREEN_TOPICS:
        if any(similar(tokens(t), u, 0.5) for u in used_sets):
            continue
        out.append({"topic": t, "score": 0, "evergreen": True, "signals": {}, "sources": []})
        if len(out) >= need:
            break
    return out


def collect(run_date, extra_news_queries=None):
    """The three base researchers. Saves the raw results so later stages can reuse them."""
    _log("news researcher...")
    news = fetch_news(settings.NEWS_QUERIES + list(extra_news_queries or []), settings.MAX_AGE_HOURS)
    _log(f"{len(news)} headlines")
    _log("trends researcher...")
    trends = fetch_trends(settings.TRENDS_SEEDS)
    _log(f"{len(trends)} rising queries")
    _log("YouTube researcher...")
    yt = fetch_youtube_titles(settings.YOUTUBE_QUERIES)
    _log(f"{len(yt)} YouTube titles")
    raw = {"news": news, "trends": trends, "youtube": yt}
    save_raw(run_date, raw)
    return raw


def save_raw(run_date, raw):
    out_dir = settings.DATA_DIR / "runs" / run_date
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "raw.json").write_text(json.dumps(raw, indent=1, ensure_ascii=False), encoding="utf-8")


def load_raw(run_date):
    p = settings.DATA_DIR / "runs" / run_date / "raw.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None
