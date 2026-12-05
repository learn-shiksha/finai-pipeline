"""One entry point for the whole pipeline. Stages are added step by step."""
import net_ipv4  # noqa: F401  (must be first: forces IPv4)

import argparse
from datetime import date

import db
from agents import research, strategist_l1


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--date", default=date.today().isoformat())
    p.add_argument("--reuse", action="store_true", help="reuse today's saved researcher output (no new fetching)")
    p.add_argument("--no-llm", action="store_true", help="skip the LLM review (score ranking only)")
    a = p.parse_args()

    db.init_db()
    print(f"=== FinAI daily run {a.date} ===")

    print("Base researchers")
    raw = research.load_raw(a.date) if a.reuse else None
    if raw:
        print("  (reusing saved researcher output)")
    else:
        raw = research.collect(a.date)

    print("Level 1 strategist")
    picks = strategist_l1.review(a.date, raw, use_llm=not a.no_llm)

    print(f"\nShortlist ({len(picks)} topics):")
    for i, c in enumerate(picks, 1):
        tag = "evergreen" if c.get("evergreen") else f"{len(c['sources'])} sources"
        print(f"{i:>2}. [{c['score']:>2}] ({c.get('risk', '?')}) {c['topic']}  [{tag}]")
        if c.get("angle"):
            print(f"      angle: {c['angle']}")
    print(f"\nSaved to data/runs/{a.date}/strategist_l1.json")
    print("Next: Lead Strategist, source fetcher, writer ... (not built yet)")


if __name__ == "__main__":
    main()
