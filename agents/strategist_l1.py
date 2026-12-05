"""
Level 1 Strategist.
Reviews everything the three base researchers returned:
  1. code checks (did a researcher come back empty or suspiciously thin?)  -> sends it back once
  2. ONE LLM call that merges same-story items, rejects press releases / stock tips /
     off-topic items, picks up to L1_PICKS_MAX explainable topics, and gives the
     researchers feedback
  3. if too few topics survive, it asks the news researcher for extra searches (one retry)
Falls back to the plain score ranking if the LLM is unavailable, so the run never stops here.
"""
import json
import time

import db
import settings
from agents import research

SYSTEM = f"""You are the Level 1 Strategist for a YouTube channel called "{settings.CHANNEL_NAME}" about {settings.NICHE}.
Audience: adults in the US, UK, Canada and Australia who want to understand how AI is used in banking, investing, insurance and payments.
Channel rules: educational explainers only. Never recommend specific stocks or crypto, never predict returns, avoid politics.

You receive numbered research items from three researchers (news, Google Trends, YouTube demand).
Your tasks:
1. Merge items that are about the same story or theme.
2. Reject items that are press releases, funding announcements, stock tips or price chatter, politics, off-topic, or too narrow or local for a general audience.
3. Pick the best topics (at most the number requested) that can become a 6-9 minute explainer. Prefer topics with a clear mechanism to explain, broad interest, several independent sources and a demand signal.
4. If the research looks weak or suspicious, say what each researcher should do differently.

Return ONLY JSON in exactly this shape:
{{"picks":[{{"ids":[1,4],"topic":"clean working title","angle":"what the video explains, one sentence","why_now":"one sentence","viewer":"who cares","risk":"low|medium|high","risk_note":"short or empty"}}],
 "rejected":[{{"id":2,"reason":"short"}}],
 "feedback":{{"news":"","trends":"","youtube":"","extra_news_queries":[]}}}}"""


def _log(msg):
    print(f"  [strategist-L1] {msg}")


# ------------------------------------------------------------ code-level QC
def _ensure_quality(raw):
    """Send a base researcher back once if it returned nothing."""
    if not raw["news"]:
        _log("news researcher returned nothing - sending it back once")
        time.sleep(3)
        raw["news"] = research.fetch_news(settings.NEWS_QUERIES, settings.MAX_AGE_HOURS)
    if not raw["youtube"]:
        _log("YouTube researcher returned nothing - sending it back once")
        raw["youtube"] = research.fetch_youtube_titles(settings.YOUTUBE_QUERIES)
    if not raw["trends"]:
        _log("trends researcher returned nothing (common when rate-limited) - continuing without it")
    return raw


# -------------------------------------------------------------- LLM review
def _render(cands):
    lines = []
    for i, c in enumerate(cands, 1):
        outlets = ", ".join(sorted({s["outlet"] for s in c["sources"] if s["outlet"]})[:3])
        sig = ",".join(k for k, v in c.get("signals", {}).items() if v) or "-"
        lines.append(f"{i} | {c['topic'][:140]} | sources={len(c['sources'])} ({outlets}) | signals={sig}")
    return "\n".join(lines)


def _ask_llm(cands, n_picks):
    from llm import ask_json
    prompt = f"Pick at most {n_picks} topics.\n\nResearch items:\n{_render(cands)}"
    return ask_json("strategist", prompt, system=SYSTEM)


def _validate(verdict, cands):
    """Never trust model output blindly: check ids, shapes and duplicates."""
    picks, used_ids = [], set()
    for p in (verdict or {}).get("picks", []):
        ids = [i for i in p.get("ids", []) if isinstance(i, int) and 1 <= i <= len(cands) and i not in used_ids]
        topic = str(p.get("topic", "")).strip()
        if not ids or not topic:
            continue
        used_ids.update(ids)
        sources, seen = [], set()
        for i in ids:
            for s in cands[i - 1]["sources"]:
                if s["url"] not in seen:
                    seen.add(s["url"])
                    sources.append(s)
        risk = p.get("risk") if p.get("risk") in ("low", "medium", "high") else "medium"
        picks.append({
            "topic": topic[:160],
            "angle": str(p.get("angle", ""))[:300],
            "why_now": str(p.get("why_now", ""))[:300],
            "viewer": str(p.get("viewer", ""))[:200],
            "risk": risk,
            "risk_note": str(p.get("risk_note", ""))[:200],
            "score": max(cands[i - 1]["score"] for i in ids),
            "signals": {"trend": any(cands[i - 1]["signals"].get("trend") for i in ids),
                        "youtube": any(cands[i - 1]["signals"].get("youtube") for i in ids)},
            "evergreen": False,
            "sources": sources[:8],
        })
        if len(picks) >= settings.L1_PICKS_MAX:
            break
    return picks


def _fallback(cands):
    _log("using plain score ranking instead of the LLM review")
    return [{**c, "angle": "", "why_now": "", "viewer": "", "risk": "medium", "risk_note": ""}
            for c in cands[:settings.L1_PICKS_MAX]]


# ------------------------------------------------------------------- main
def review(run_date, raw, use_llm=True):
    used = db.used_token_sets()
    raw = _ensure_quality(raw)

    def candidates():
        return research.build_candidates(raw["news"] + raw["trends"], used, raw["youtube"],
                                         settings.L1_CANDIDATES_IN)

    cands = candidates()
    _log(f"{len(cands)} candidate stories after filtering")
    picks, verdict = [], None
    if cands and use_llm:
        for round_no in (0, 1):
            try:
                verdict = _ask_llm(cands, settings.L1_PICKS_MAX)
                picks = _validate(verdict, cands)
            except Exception as e:
                _log(f"LLM review failed ({type(e).__name__}: {str(e)[:80]})")
                picks = _fallback(cands)
                break
            extra = [q for q in (verdict.get("feedback", {}) or {}).get("extra_news_queries", [])
                     if isinstance(q, str)][:4]
            if len(picks) >= 3 or round_no == 1 or not extra:
                break
            _log(f"only {len(picks)} usable topics - news researcher sent back with {len(extra)} extra searches")
            raw["news"] += research.fetch_news(extra, settings.MAX_AGE_HOURS)
            research.save_raw(run_date, raw)
            cands = candidates()
    elif cands:
        picks = _fallback(cands)

    if len(picks) < 3:
        _log("adding evergreen topics to reach 3")
        picks += research.evergreen_candidates(used, 3 - len(picks))

    out_dir = settings.DATA_DIR / "runs" / run_date
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "strategist_l1.json").write_text(
        json.dumps({"picks": picks, "verdict": verdict}, indent=2, ensure_ascii=False), encoding="utf-8")
    db.save_candidates(run_date, picks)
    db.log_stage(run_date, "strategist_l1", "ok", f"{len(picks)} picks")
    return picks
