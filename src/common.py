"""Shared helpers: config, JSON storage, Telegram, Gemini."""
from __future__ import annotations

import datetime as dt
import html
import json
import os
import re
import time
from pathlib import Path
from zoneinfo import ZoneInfo

import requests
import yaml

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "docs" / "data"
SGT = ZoneInfo("Asia/Singapore")
ET = ZoneInfo("America/New_York")
BROWSER_UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) market-pulse-bot"}


def load_config() -> dict:
    with open(ROOT / "config.yaml", encoding="utf-8") as f:
        return yaml.safe_load(f)


def load_json(name: str, default):
    path = DATA / name
    if not path.exists():
        return default
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return default
    # Sample files shipped with the repo are replaced on the first real run
    if isinstance(obj, dict) and obj.get("sample"):
        return default
    return obj


def save_json(name: str, obj) -> None:
    DATA.mkdir(parents=True, exist_ok=True)
    (DATA / name).write_text(json.dumps(obj, indent=2, ensure_ascii=False), encoding="utf-8")


def now_sgt() -> dt.datetime:
    return dt.datetime.now(SGT)


def esc(text) -> str:
    """Escape text for Telegram HTML mode."""
    return html.escape(str(text or ""), quote=False)


# ── Telegram ────────────────────────────────────────────────
def send_telegram(messages: list[str], dry_run: bool = False) -> None:
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    for msg in messages:
        if not msg.strip():
            continue
        if dry_run or not token or not chat_id:
            print("─" * 50 + "\n" + msg)
            continue
        for chunk in _split(msg, 3900):
            for attempt in range(3):
                try:
                    r = requests.post(
                        f"https://api.telegram.org/bot{token}/sendMessage",
                        json={"chat_id": chat_id, "text": chunk, "parse_mode": "HTML",
                              "disable_web_page_preview": True},
                        timeout=20,
                    )
                except requests.RequestException as e:
                    # The token is part of the URL, so never print the raw exception.
                    print(f"Telegram network error ({type(e).__name__}), retrying")
                    time.sleep(5)
                    continue
                if r.status_code == 429:
                    time.sleep(int(r.json().get("parameters", {}).get("retry_after", 5)))
                    continue
                if not r.ok:
                    print(f"Telegram error {r.status_code}: {r.text[:300]}")
                break
            time.sleep(1.2)  # keep messages in order, stay under rate limits


def _split(text: str, limit: int) -> list[str]:
    if len(text) <= limit:
        return [text]
    parts, cur = [], ""
    for line in text.split("\n"):
        if len(cur) + len(line) + 1 > limit and cur:
            parts.append(cur)
            cur = ""
        cur += line + "\n"
    if cur:
        parts.append(cur)
    return parts


# ── Gemini ──────────────────────────────────────────────────
GEMINI_BASE = "https://generativelanguage.googleapis.com/v1beta"


def _version_key(name: str):
    nums = re.findall(r"\d+(?:\.\d+)?", name)
    return float(nums[0]) if nums else 0.0


def list_models(key: str) -> list[str]:
    r = requests.get(f"{GEMINI_BASE}/models", headers={"x-goog-api-key": key},
                     params={"pageSize": 1000}, timeout=30)
    r.raise_for_status()
    return [m["name"].removeprefix("models/") for m in r.json().get("models", [])
            if "generateContent" in m.get("supportedGenerationMethods", [])]


def pick_flash_model(key: str, lite: bool = False) -> str | None:
    """Pick the newest stable 'Flash' (or 'Flash-Lite') text model Google offers."""
    skip = ("image", "tts", "audio", "live", "embedding", "thinking", "exp", "8b")
    names = [n for n in list_models(key) if "flash" in n and not any(s in n for s in skip)]
    names = [n for n in names if ("lite" in n) == lite]
    if not names:
        return None
    stable = [n for n in names if "preview" not in n] or names
    return max(stable, key=lambda n: (_version_key(n), "latest" not in n, -len(n)))


def gemini_json(prompt: str, model: str) -> dict:
    """Try the configured model, then every other Flash model (newest first) until one answers."""
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not key:
        raise RuntimeError("GEMINI_API_KEY is not set")
    order = [model]
    try:
        skip = ("image", "tts", "audio", "live", "embedding", "exp", "8b")
        flash = [n for n in list_models(key) if "flash" in n and not any(x in n for x in skip)]
        # stable before preview, full Flash before Lite, newest first
        flash.sort(key=lambda n: ("preview" in n, "lite" in n, -_version_key(n), "latest" in n))
        order += flash
    except Exception as e:
        print(f"[gemini] could not list models: {e}")
    tried, last_err = [], None
    for name in order:
        if name in tried or len(tried) >= 6:
            continue
        tried.append(name)
        try:
            result = _gemini_call(prompt, name, key)
            print(f"[gemini] ok with {name}")
            return result
        except Exception as e:
            last_err = e
            print(f"[gemini] {name} failed: {str(e)[:300]}")
    raise RuntimeError(f"all Gemini models failed, tried {tried} ({last_err})")


def _gemini_call(prompt: str, model: str, key: str) -> dict:
    url = f"{GEMINI_BASE}/models/{model}:generateContent"
    config = {"responseMimeType": "application/json", "temperature": 0.6,
              # A news summary doesn't need long "thinking"; this keeps replies fast.
              "thinkingConfig": {"thinkingBudget": 0}}
    body = {"contents": [{"role": "user", "parts": [{"text": prompt}]}], "generationConfig": config}
    for attempt in range(3):
        try:
            r = requests.post(url, json=body, headers={"x-goog-api-key": key}, timeout=(10, 75))
        except (requests.Timeout, requests.ConnectionError) as e:
            print(f"[gemini] {model} attempt {attempt + 1}: {type(e).__name__}")
            continue
        if r.ok:
            parts = r.json()["candidates"][0]["content"]["parts"]
            text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
            return json.loads(text)
        detail = r.text[:250].replace("\n", " ")
        print(f"[gemini] {model} attempt {attempt + 1}: HTTP {r.status_code} {detail}")
        if r.status_code == 400 and "thinkingConfig" in config:
            config.pop("thinkingConfig")  # this model rejects the setting; retry without it
            continue
        if r.status_code in (429, 500, 502, 503, 504):
            if attempt < 2:
                time.sleep(10 * (attempt + 1))
            continue
        raise RuntimeError(f"HTTP {r.status_code}")
    raise RuntimeError("no answer after 3 attempts")
