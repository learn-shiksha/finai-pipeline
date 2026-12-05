"""Tiny text helpers shared by the database and the Research agent (stdlib only)."""
import html
import re

STOP = {
    "the", "and", "for", "with", "from", "that", "this", "into", "over", "about", "after",
    "are", "was", "its", "has", "have", "had", "but", "not", "you", "your", "can", "will",
    "who", "what", "why", "how", "when", "where", "new", "says", "said", "could", "may",
    "more", "than", "using", "use", "uses", "gets", "get", "now", "just", "out", "all",
}
GENERIC = {"ai", "artificial", "intelligence", "report", "reports", "2025", "2026", "2027"}


def tokens(title: str) -> frozenset:
    t = html.unescape(title or "").lower()
    t = re.sub(r"[^a-z0-9\s]", " ", t)
    return frozenset(w for w in t.split() if len(w) > 2 and w not in STOP and w not in GENERIC)


def similar(a: frozenset, b: frozenset, jaccard_min: float = 0.35) -> bool:
    inter = len(a & b)
    if not inter:
        return False
    jac = inter / len(a | b)
    overlap = inter / min(len(a), len(b))
    return jac >= jaccard_min or (inter >= 3 and overlap >= 0.6)
