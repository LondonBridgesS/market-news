"""Shared helpers: config, JSON storage, Telegram, Gemini."""
from __future__ import annotations

import datetime as dt
import html
import json
import os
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
                r = requests.post(
                    f"https://api.telegram.org/bot{token}/sendMessage",
                    json={"chat_id": chat_id, "text": chunk, "parse_mode": "HTML",
                          "disable_web_page_preview": True},
                    timeout=20,
                )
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
def gemini_json(prompt: str, model: str) -> dict:
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not key:
        raise RuntimeError("GEMINI_API_KEY is not set")
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    body = {
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {"responseMimeType": "application/json", "temperature": 0.6},
    }
    last_err = None
    for attempt in range(4):
        r = requests.post(url, json=body, headers={"x-goog-api-key": key}, timeout=120)
        if r.status_code in (429, 500, 502, 503, 504):
            last_err = f"{r.status_code}: {r.text[:200]}"
            time.sleep(15 * (attempt + 1))
            continue
        r.raise_for_status()
        text = r.json()["candidates"][0]["content"]["parts"][0]["text"]
        return json.loads(text)
    raise RuntimeError(f"Gemini failed after retries ({last_err})")
