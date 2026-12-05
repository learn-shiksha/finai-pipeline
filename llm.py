"""
One interface for every LLM call, with a fallback chain and a disk cache.

    from llm import ask, ask_json
    text = ask("writer", "prompt...", system="...")
    data = ask_json("supervisor", "prompt...", system="...")

CLI:
    python llm.py --list [--filter text]   show real model names for your keys
    python llm.py --test                   send a tiny ping through every role
"""
import net_ipv4  # noqa: F401

import argparse
import hashlib
import json
import os
import re
import time

from dotenv import load_dotenv

import settings

load_dotenv(settings.BASE_DIR / ".env")
CACHE_DIR = settings.DATA_DIR / "llm_cache"
NVIDIA_URL = "https://integrate.api.nvidia.com/v1"
GROQ_URL = "https://api.groq.com/openai/v1"


def _gemini(model, system, prompt, json_mode, temperature, role):
    from google import genai
    from google.genai import types
    client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
    cfg = {"temperature": temperature}
    if system:
        cfg["system_instruction"] = system
    if json_mode:
        cfg["response_mime_type"] = "application/json"
    r = client.models.generate_content(model=model, contents=prompt,
                                       config=types.GenerateContentConfig(**cfg))
    return r.text or ""


def _openai_compat(base_url, key_env, model, system, prompt, temperature, extra_body=None, timeout=90):
    from openai import OpenAI
    client = OpenAI(base_url=base_url, api_key=os.environ[key_env], timeout=timeout, max_retries=0)
    messages = ([{"role": "system", "content": system}] if system else []) + \
               [{"role": "user", "content": prompt}]
    kwargs = {"model": model, "messages": messages, "temperature": temperature}
    if extra_body:
        kwargs["extra_body"] = extra_body
    r = client.chat.completions.create(**kwargs)
    return r.choices[0].message.content or ""


def _call(provider, model, system, prompt, json_mode, temperature, role):
    timeout = settings.ROLE_TIMEOUT.get(role, 90)
    if provider == "gemini":
        return _gemini(model, system, prompt, json_mode, temperature, role)
    if provider == "nvidia":
        body = None
        if model.startswith("nvidia/nemotron"):
            body = {"chat_template_kwargs":
                    {"enable_thinking": settings.NVIDIA_THINKING.get(role, False)}}
        return _openai_compat(NVIDIA_URL, "NVIDIA_API_KEY", model, system, prompt,
                              temperature, body, timeout)
    if provider == "groq":
        return _openai_compat(GROQ_URL, "GROQ_API_KEY", model, system, prompt,
                              temperature, None, timeout)
    raise ValueError(f"unknown provider {provider}")


def _clean(text):
    return re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()


def ask(role, prompt, system="", json_mode=False, temperature=0.4, use_cache=True, attempts=2):
    """Try each (provider, model) for the role in order. Returns text."""
    key = hashlib.sha256(json.dumps([role, system, prompt, json_mode, temperature]).encode()).hexdigest()
    cache_file = CACHE_DIR / f"{key}.txt"
    if use_cache and cache_file.exists():
        return cache_file.read_text(encoding="utf-8")

    secrets = [os.environ.get(k) for k in ("GEMINI_API_KEY", "NVIDIA_API_KEY", "GROQ_API_KEY")]
    last = None
    for provider, model in settings.ROLE_MODELS[role]:
        for n in range(1, attempts + 1):
            try:
                text = _clean(_call(provider, model, system, prompt, json_mode, temperature, role))
                if not text:
                    raise ValueError("empty response")
                print(f"  [llm] {role} via {provider}:{model}")
                if use_cache:
                    CACHE_DIR.mkdir(parents=True, exist_ok=True)
                    cache_file.write_text(text, encoding="utf-8")
                return text
            except Exception as e:
                last = e
                code = getattr(e, "code", None) or getattr(e, "status_code", None)
                msg = str(e)[:160]
                for secret in secrets:
                    if secret:
                        msg = msg.replace(secret, "***")
                print(f"  [llm] {role} {provider}:{model} attempt {n} failed: "
                      f"{type(e).__name__} code={code} {msg}")
                # Retrying the same model will not help for these: go to the next model.
                if "Timeout" in type(e).__name__ or code in (400, 401, 404, 429):
                    break
                time.sleep(3 * n)
    raise RuntimeError(f"all models failed for role '{role}' "
                       f"(last error: {type(last).__name__})")


def extract_json(text):
    t = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.M).strip()
    try:
        return json.loads(t)
    except json.JSONDecodeError:
        pass
    starts = [i for i in (t.find("{"), t.find("[")) if i != -1]
    if not starts:
        raise ValueError("no JSON found in response")
    s = min(starts)
    e = max(t.rfind("}"), t.rfind("]"))
    return json.loads(t[s:e + 1])


def ask_json(role, prompt, system="", temperature=0.3, **kw):
    text = ask(role, prompt, system, json_mode=True, temperature=temperature, **kw)
    try:
        return extract_json(text)
    except Exception:
        text = ask(role, prompt + "\n\nReturn ONLY valid JSON, nothing else.", system,
                   json_mode=True, temperature=0.0, use_cache=False, **kw)
        return extract_json(text)


# ------------------------------------------------------------------ CLI
def _list(filt):
    import requests
    f = (filt or "").lower()
    print("--- Gemini")
    try:
        from google import genai
        client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
        for m in client.models.list():
            name = m.name.replace("models/", "")
            if "gemini" in name and f in name.lower():
                print("  ", name)
    except Exception as e:
        print("   failed:", type(e).__name__)
    for label, url, env in (("NVIDIA", NVIDIA_URL + "/models", "NVIDIA_API_KEY"),
                            ("Groq", GROQ_URL + "/models", "GROQ_API_KEY")):
        print("---", label)
        try:
            r = requests.get(url, headers={"Authorization": f"Bearer {os.environ[env]}"}, timeout=30)
            for m in sorted(x["id"] for x in r.json().get("data", [])):
                if f in m.lower():
                    print("  ", m)
        except Exception as e:
            print("   failed:", type(e).__name__)


def _test():
    for role in settings.ROLE_MODELS:
        t = time.time()
        try:
            out = ask(role, "Reply with the single word OK.", use_cache=False, attempts=1)
            print(f"{role}: reply={out[:30]!r} in {time.time() - t:.1f}s")
        except Exception as e:
            print(f"{role}: FAILED ({e})")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--filter", default="")
    ap.add_argument("--test", action="store_true")
    a = ap.parse_args()
    if a.list:
        _list(a.filter)
    elif a.test:
        _test()
    else:
        ap.print_help()
