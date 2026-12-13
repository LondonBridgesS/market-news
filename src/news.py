"""Free news headlines (RSS) and the US economic calendar."""
from __future__ import annotations

import datetime as dt
import urllib.parse

import requests

from .common import BROWSER_UA, SGT


def _rss(url: str, max_items: int) -> list[dict]:
    import feedparser

    try:
        r = requests.get(url, headers=BROWSER_UA, timeout=20)
        r.raise_for_status()
        feed = feedparser.parse(r.content)
    except Exception as e:
        print(f"[news] {url[:80]} failed: {e}")
        return []
    items = []
    for e in feed.entries[:max_items]:
        title = (e.get("title") or "").strip()
        source = ""
        if e.get("source"):
            source = e.source.get("title", "")
        # Google News appends " - Source" to titles
        if source and title.endswith(f" - {source}"):
            title = title[: -len(source) - 3]
        if title:
            items.append({"title": title, "source": source, "link": e.get("link", "")})
    return items


def google_news(query: str, max_items: int = 6) -> list[dict]:
    q = urllib.parse.quote(f"{query} when:1d")
    return _rss(f"https://news.google.com/rss/search?q={q}&hl=en-US&gl=US&ceid=US:en", max_items)


def ticker_news(ticker: str, max_items: int = 4) -> list[dict]:
    t = urllib.parse.quote(ticker)
    return _rss(f"https://feeds.finance.yahoo.com/rss/2.0/headline?s={t}&region=US&lang=en-US", max_items)


def gather(queries: list[str], per_query: int = 5) -> list[dict]:
    seen, out = set(), []
    for q in queries:
        for item in google_news(q, per_query):
            key = item["title"].lower()[:90]
            if key not in seen:
                seen.add(key)
                out.append(item)
    return out


def econ_calendar(hours_ahead: int = 30) -> list[dict]:
    """High/medium-impact USD events in the next N hours, times in SGT."""
    try:
        r = requests.get("https://nfs.faireconomy.media/ff_calendar_thisweek.json",
                         headers=BROWSER_UA, timeout=20)
        r.raise_for_status()
        events = r.json()
    except Exception as e:
        print(f"[calendar] failed: {e}")
        return []
    now = dt.datetime.now(SGT)
    out = []
    for ev in events:
        if ev.get("country") != "USD" or ev.get("impact") not in ("High", "Medium"):
            continue
        try:
            when = dt.datetime.fromisoformat(ev["date"]).astimezone(SGT)
        except Exception:
            continue
        if now - dt.timedelta(hours=1) <= when <= now + dt.timedelta(hours=hours_ahead):
            out.append({
                "time_sgt": when.strftime("%a %-I:%M%p").replace("AM", "am").replace("PM", "pm"),
                "title": ev.get("title", ""),
                "impact": ev.get("impact", ""),
                "forecast": ev.get("forecast", ""),
                "previous": ev.get("previous", ""),
            })
    return out
