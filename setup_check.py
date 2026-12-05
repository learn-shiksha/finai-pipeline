"""
setup_check.py - verifies your environment WITHOUT printing any secret.
Run from C:\\finai-pipeline with the venv active:  python setup_check.py
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

import net_ipv4  # noqa: F401  (forces IPv4)

HERE = Path(__file__).resolve().parent
OK, BAD, WARN = "[ OK ]", "[FAIL]", "[WARN]"


def line(tag, msg):
    print(f"{tag} {msg}")


def check_python():
    v = sys.version_info
    ok = (v.major, v.minor) >= (3, 11)
    line(OK if ok else BAD, f"Python {v.major}.{v.minor}.{v.micro}" + ("" if ok else " (need 3.11+)"))


def check_binary(name, arg="-version"):
    path = shutil.which(name)
    if not path:
        line(BAD, f"{name} not found on PATH (open a NEW terminal after installing)")
        return
    try:
        out = subprocess.run([name, arg], capture_output=True, text=True, timeout=20)
        first = (out.stdout or out.stderr).splitlines()[0]
        line(OK, first[:80])
    except Exception as e:
        line(BAD, f"{name} failed to run: {type(e).__name__}")


def check_imports():
    mods = ["dotenv", "requests", "openai", "google.genai", "googleapiclient",
            "google_auth_oauthlib", "pytrends", "feedparser", "yfinance", "pandas",
            "matplotlib", "PIL", "edge_tts", "faster_whisper", "moviepy", "tqdm"]
    missing = []
    for m in mods:
        try:
            __import__(m)
        except Exception:
            missing.append(m)
    if missing:
        line(BAD, "Missing packages: " + ", ".join(missing) + "  -> run: pip install -r requirements.txt")
    else:
        line(OK, "All Python packages import correctly")


def load_env():
    try:
        from dotenv import load_dotenv
    except Exception:
        line(BAD, "python-dotenv not installed")
        return False
    env_path = HERE / ".env"
    if not env_path.exists():
        line(BAD, f".env not found in {HERE}")
        return False
    load_dotenv(env_path)
    line(OK, ".env loaded")
    return True


def key(name):
    return (os.getenv(name) or "").strip()


def http_check(label, url, headers=None, params=None, required=True):
    import requests
    try:
        r = requests.get(url, headers=headers, params=params, timeout=25)
        if r.status_code == 200:
            line(OK, f"{label}: key works")
        else:
            line(BAD if required else WARN, f"{label}: HTTP {r.status_code} (key rejected or service blocked)")
    except Exception as e:
        line(BAD if required else WARN, f"{label}: request error ({type(e).__name__})")


def check_keys():
    # Never print key values - only whether they are present.
    k = key("GEMINI_API_KEY")
    if not k:
        line(BAD, "GEMINI_API_KEY missing in .env")
    else:
        try:
            from google import genai
            client = genai.Client(api_key=k)
            models = list(client.models.list())
            line(OK, f"Gemini: key works ({len(models)} models visible)")
        except Exception as e:
            line(BAD, f"Gemini: failed ({type(e).__name__}) - create a fresh key at aistudio.google.com/apikey")

    k = key("NVIDIA_API_KEY")
    if not k:
        line(BAD, "NVIDIA_API_KEY missing in .env")
    else:
        http_check("NVIDIA", "https://integrate.api.nvidia.com/v1/models",
                   headers={"Authorization": f"Bearer {k}"})

    k = key("FRED_API_KEY")
    if not k:
        line(BAD, "FRED_API_KEY missing in .env")
    else:
        http_check("FRED", "https://api.stlouisfed.org/fred/series",
                   params={"series_id": "GDP", "api_key": k, "file_type": "json"})

    k = key("GROQ_API_KEY")
    if k:
        http_check("Groq (optional)", "https://api.groq.com/openai/v1/models",
                   headers={"Authorization": f"Bearer {k}"}, required=False)

    k = key("PIXABAY_API_KEY")
    if k:
        http_check("Pixabay (optional)", "https://pixabay.com/api/",
                   params={"key": k, "q": "finance", "per_page": 3}, required=False)

    if key("PEXELS_API_KEY"):
        line(WARN, "Pexels key present but not tested (new keys were paused)")


def check_youtube():
    token = HERE / "token.json"
    secret = HERE / "client_secret.json"
    if not secret.exists():
        line(BAD, "client_secret.json missing")
    else:
        line(OK, "client_secret.json found")
    if not token.exists():
        line(BAD, "token.json missing -> run auth_test.py first")
        return
    SCOPES = ["https://www.googleapis.com/auth/youtube.upload",
              "https://www.googleapis.com/auth/youtube"]
    try:
        from google.oauth2.credentials import Credentials
        from google.auth.transport.requests import Request
        from googleapiclient.discovery import build
        creds = Credentials.from_authorized_user_file(str(token), SCOPES)
        if not creds.valid:
            creds.refresh(Request())
            token.write_text(creds.to_json())
        yt = build("youtube", "v3", credentials=creds)
        me = yt.channels().list(part="snippet", mine=True).execute()
        title = me["items"][0]["snippet"]["title"]
        line(OK, f"YouTube login valid (channel: {title})")
    except (TimeoutError, ConnectionError) as e:
        line(WARN, f"YouTube: network timeout ({type(e).__name__}) - check internet/VPN and re-run")
    except Exception as e:
        line(BAD, f"YouTube token problem ({type(e).__name__}) -> delete token.json and run auth_test.py again")


def check_disk():
    free_gb = shutil.disk_usage(HERE).free / 1e9
    line(OK if free_gb > 20 else WARN, f"Free disk space: {free_gb:.0f} GB")


if __name__ == "__main__":
    print("=== FinAI pipeline setup check ===")
    check_python()
    check_binary("ffmpeg")
    check_binary("git", "--version")
    check_imports()
    if load_env():
        check_keys()
    check_youtube()
    check_disk()
    print("=== done ===")
