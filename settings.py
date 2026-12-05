"""
settings.py - the ONE place to change how the pipeline behaves.
Nothing secret lives here (keys stay in .env).
"""
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
DB_PATH = DATA_DIR / "pipeline.db"

# ---- channel ---------------------------------------------------------------
CHANNEL_NAME = "FinAI Explained"
NICHE = "AI in Finance"
VIDEOS_PER_DAY = 2            # final videos published
CANDIDATES_PER_DAY = 3        # scripts written and reviewed; only approved ones get rendered
PUBLISH_TIME_ET = "09:00"     # US Eastern (used by the publisher later)

# ---- research: where topics come from --------------------------------------
NEWS_QUERIES = [
    "AI banking", "AI trading", "AI investing", "generative AI finance",
    "AI fraud detection", "fintech AI", "robo-advisor", "AI insurance",
    "AI credit scoring", "AI hedge fund", "AI accounting tax",
]
YOUTUBE_QUERIES = ["AI in finance", "AI trading", "AI investing tools"]   # 100 quota units each
TRENDS_SEEDS = ["AI trading", "AI investing", "robo advisor"]
MAX_AGE_HOURS = 48

# topics must mention BOTH an AI term and a finance term (regex in agents/research.py)
# anything matching these patterns is dropped (your "topics to avoid")
BLOCKLIST_PATTERNS = [
    # specific stock picks / price chatter
    r"stocks? to buy", r"best stocks?", r"buy now", r"buy right now", r"top picks?", r"price prediction",
    r"should you buy", r"\bto buy\b", r"guaranteed", r"get rich", r"stocks? (i'?d|you'?d) (buy|sell|own)",
    r"loading up", r"never sell", r"\binvesting in (ai )?stocks?", r"\b(best|top) (ai )?stocks?",
    r"stock trades", r"price target", r"\bshares? (jump|surge|soar|fall|drop|slide|rise|rally)",
    r"ad-hoc-news", r"\b(nasdaq|nyse):",
    # press releases / funding announcements
    r"\braises? \$\d", r"\bsecures? \$\d", r"seed funding", r"funding round",
    r"series [a-e] (funding|round)", r"press release",
    # crypto hype
    r"meme ?coin", r"\bpump", r"moonshot", r"\b100x\b", r"dogecoin", r"shiba",
    # politics
    r"election", r"trump", r"biden", r"democrat", r"republican", r"\bsenate\b", r"white house",
]

# used only if fewer than 3 real candidates survive filtering
EVERGREEN_TOPICS = [
    "How banks use AI for fraud detection",
    "Robo-advisors vs human financial advisors",
    "AI budgeting apps compared: what they can and cannot do",
    "How AI credit scoring works and where it can go wrong",
    "What AI trading bots can and cannot do",
    "How insurers use AI to price risk and handle claims",
    "AI tools that help with taxes: what to know",
    "How hedge funds use machine learning",
    "Can ChatGPT-style tools give financial advice? The limits",
    "How AI is changing the work of accountants and auditors",
    "AI in lending: faster loan decisions and the fairness debate",
    "How payment companies use AI to stop scams",
]

# ---- LLM roles: ordered fallback chain of (provider, model) ----------------
_BIG     = ("nvidia", "nvidia/nemotron-3-ultra-550b-a55b")
_SUPER   = ("nvidia", "nvidia/nemotron-3-super-120b-a12b")
_SUPER35 = ("nvidia", "nvidia/nemotron-3.5-super-vl-120b-a12b")
_LIGHT   = ("nvidia", "nvidia/nemotron-3.5-lightning-30b-a3b")
_BOLT    = ("nvidia", "nvidia/nemotron-3.5-bolt-e4b")
_OMNI    = ("nvidia", "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning")
_KIMI    = ("nvidia", "moonshotai/kimi-k2.6")
_GPT120  = ("groq", "openai/gpt-oss-120b")
_GPT20   = ("groq", "openai/gpt-oss-20b")

ROLE_MODELS = {
    "strategist":  [_SUPER35, _SUPER, _GPT120],
    "writer":      [_GPT120, _SUPER, _KIMI],     # final order comes from the bake-off
    "factchecker": [_BIG, _SUPER, _GPT120],
    "supervisor":  [_BIG, _SUPER, _GPT120],
    "manager":     [_BIG, _SUPER, _GPT120],
    "cheap":       [_BOLT, _LIGHT, _GPT20],
    "vision":      [_OMNI],
}
NVIDIA_THINKING = {"factchecker": True, "supervisor": True, "manager": True}
ROLE_TIMEOUT = {"factchecker": 300, "supervisor": 300, "manager": 300}   # seconds; others use 90
EMBED_MODEL = "nvidia/nemotron-3-embed-1b"

# ---- Level 1 strategist -----------------------------------------------------
L1_CANDIDATES_IN = 25    # research items shown to the strategist
L1_PICKS_MAX = 8         # shortlist passed up to the Lead Strategist
