"""Offline tests (no network, no keys). Run:  python tests/test_logic.py"""
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import settings

tmp = Path(tempfile.mkdtemp())
settings.DATA_DIR = tmp
settings.DB_PATH = tmp / "t.db"

import db
from agents import research, strategist_l1
from llm import extract_json
from textutil import tokens

now = datetime.now(timezone.utc)
iso = lambda h: (now - timedelta(hours=h)).isoformat()


def item(title, outlet, h=3, kind="news"):
    return {"title": title, "outlet": outlet, "url": "http://x/" + outlet + title[:8], "published": iso(h), "kind": kind}


def test_filter_basic():
    assert research.is_relevant("JPMorgan expands AI fraud detection across card payments")
    assert not research.is_relevant("Best stocks to buy now with AI")
    assert not research.is_relevant("AI and the election: what it means for markets")
    assert not research.is_relevant("Local bakery opens second shop")
    assert not research.is_relevant("New AI model beats chess grandmasters")


def test_filter_real_headlines():
    keep = [
        "US Banks Blocking AI Agents' Access To Customer Accounts: Risks Of Letting AI Manage Your Finances",
        "Banks push back as AI agents enter customer accounts, raising concerns about unauthorized activity",
        "Major U.S. Banks Find AI Agents Acting Inside Customer Accounts",
        "Deep Dive: Why US banks are blocking third-party AI agents: By Sam Boboev",
        "RBI alert about AI-driven cyber risks, banks taking steps to plug vulnerabilities",
        "How AI trading bots buy and sell stocks, and where they fail",
    ]
    drop = [
        "Miami-Based BOB Raises $5.5 Million in Seed Funding to Expand AI-Powered Banking Platform",
        "Lumentum demonstrates AI optics; Lumentum stock trades at EUR 678.25 - ad-hoc-news.de",
        "Here's the AI Chip Stock That Hedge Funds Are Loading Up On",
        "investing in ai stocks",
        "2 Warren Buffett Artificial Intelligence (AI) Stocks I'd Buy Right Now and Never Sell",
    ]
    for t in keep:
        assert research.is_relevant(t), t
    for t in drop:
        assert not research.is_relevant(t), t


def test_split_title():
    assert research.split_title("Banks adopt AI agents - Reuters") == ("Banks adopt AI agents", "Reuters")
    assert research.split_title("A - B - ad-hoc-news.de")[1] == "ad-hoc-news.de"
    assert research.split_title("No outlet here") == ("No outlet here", "")


def test_cluster_and_dedupe():
    db.init_db()
    items = [
        item("JPMorgan expands AI fraud detection across card payments", "Reuters"),
        item("JPMorgan rolls out AI fraud detection for card payments", "Bloomberg", 5),
        item("Banks race to adopt AI agents for compliance work", "FT", 2),
    ]
    c = research.build_candidates(items, [], [], 10, now)
    assert len(c) == 2, c
    assert c[0]["score"] > c[1]["score"]
    assert len(c[0]["sources"]) == 2
    assert "signals" in c[0]
    db.save_candidates("2026-10-25", c)
    db.set_status("2026-10-25", c[0]["topic"], "published")
    c2 = research.build_candidates(items, db.used_token_sets(), [], 10, now)
    assert all("fraud" not in x["topic"].lower() for x in c2), c2


def test_evergreen():
    used = [tokens(settings.EVERGREEN_TOPICS[0])]
    ev = research.evergreen_candidates(used, 3)
    assert len(ev) == 3 and ev[0]["topic"] != settings.EVERGREEN_TOPICS[0]


def test_json_extract():
    assert extract_json('```json\n{"a": 1}\n```') == {"a": 1}
    assert extract_json('Sure! Here it is: {"a": [1, 2]} done') == {"a": [1, 2]}


def _raw():
    news = [
        item("JPMorgan expands AI fraud detection across card payments", "Reuters"),
        item("Banks block AI agents from customer accounts", "FT", 2),
        item("Major banks find AI agents acting inside customer accounts", "WSJ", 4),
        item("Insurers use AI to speed up claims decisions", "Bloomberg", 6),
    ]
    return {"news": news, "trends": [item("ai trading bot", "Google Trends (rising)", 1, "trend")],
            "youtube": ["How AI is changing banking"]}


def test_strategist_validation_and_merge():
    db.init_db()
    cands = research.build_candidates(_raw()["news"], [], [], 10, now)
    n = len(cands)
    verdict = {"picks": [
        {"ids": [1, 2], "topic": "Why banks are blocking AI agents", "angle": "a", "why_now": "b", "viewer": "c", "risk": "low"},
        {"ids": [99], "topic": "invalid id gets dropped"},
        {"ids": [1], "topic": "reused id gets dropped"},
        {"ids": [n], "topic": "Another topic", "risk": "weird"},
    ]}
    picks = strategist_l1._validate(verdict, cands)
    assert [p["topic"] for p in picks] == ["Why banks are blocking AI agents", "Another topic"]
    assert picks[1]["risk"] == "medium"
    assert len(picks[0]["sources"]) >= 2


def test_strategist_flow_and_fallback():
    db.init_db()
    # LLM works
    strategist_l1._ask_llm = lambda cands, n: {"picks": [
        {"ids": [1], "topic": "Topic A", "risk": "low"}, {"ids": [2], "topic": "Topic B", "risk": "low"},
        {"ids": [3], "topic": "Topic C", "risk": "low"}], "feedback": {}}
    picks = strategist_l1.review("2026-10-26", _raw())
    assert [p["topic"] for p in picks[:3]] == ["Topic A", "Topic B", "Topic C"]

    # LLM fails -> score ranking, run does not crash
    def boom(c, n):
        raise RuntimeError("down")
    strategist_l1._ask_llm = boom
    picks = strategist_l1.review("2026-10-27", _raw())
    assert len(picks) >= 3

    # LLM returns garbage -> evergreen top-up
    strategist_l1._ask_llm = lambda c, n: {"picks": [{"ids": [500], "topic": "x"}]}
    picks = strategist_l1.review("2026-10-28", _raw())
    assert len(picks) >= 3 and any(p["evergreen"] for p in picks)


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("PASS", name)
    print("all offline tests passed")
