"""Morning / evening market brief → short Telegram messages + dashboard data.

Usage:
    python -m src.brief                    # auto-pick edition by SGT time
    python -m src.brief --edition evening  # force an edition
    python -m src.brief --dry-run          # print instead of sending
"""
from __future__ import annotations

import argparse
import datetime as dt
import json

from . import market_data, news
from .common import esc, gemini_json, load_config, load_json, now_sgt, save_json, send_telegram

PROMPT = """You write a short market brief for a Singapore-based student who day-trades US index
futures (mainly NQ) and invests long-term in US ETFs and tech/cyber/biotech stocks.

EDITION: {edition_desc}
NOW (Singapore time): {now}

RULES
- Use ONLY the facts in the DATA below. Never invent prices, numbers, quotes or events.
  If a headline is unclear, say so or leave it out.
- Plain English, short sentences, no jargon without a 3-word explanation.
- Plain text only (no markdown, no asterisks). Emojis are fine but sparing.
- No buy/sell recommendations. Describe what happened and why it might matter.
- Politics and world events: be neutral. Present the main sides fairly; don't take a side.
- Each text field: max ~450 characters. If a sector has nothing notable, return "" for it.

DATA
Market snapshot (last vs previous close):
{market}

Economic calendar (USD, next ~30h, Singapore time):
{calendar}

Sector headlines:
{sector_news}

Watchlist headlines:
{watch_news}

World headlines:
{world_news}
{coffee_context}

Return JSON exactly in this shape:
{{
  "pulse": "3-4 short lines on overall mood and what drove index futures; mention the key calendar events and why they matter for NQ",
  "sectors": {{ {sector_keys} }},
  "watchlist": "notable news/moves for the watchlist tickers, or empty string",
  "world": "2-4 short lines on world events that could move markets",
  "coffee": {{
    "topic": "short title of ONE big world issue (economics, tech, geopolitics, society)",
    "whats_happening": "plain-words explanation, 2-3 sentences",
    "perspectives": ["view held by one side, 1 sentence", "view held by another side, 1 sentence", "optional third view"],
    "question": "one open, thought-provoking question to think about through the day",
    "watch_for": "one concrete thing to watch as the story develops"
  }}
}}
"""

MORNING = "MORNING brief (~8am SGT): recap of the US session that just closed overnight."
EVENING = ("EVENING brief (~9pm SGT): pre-US-open. Focus on pre-market/futures moves, "
           "today's US economic data and what to expect at the 10:30pm SGT open (9:30pm during US summer time).")


def pick_edition(arg: str, cron: str = "") -> str:
    if arg in ("morning", "evening"):
        return arg
    if cron:  # a scheduled run knows which timer fired, even if GitHub starts it late
        return "morning" if cron.split()[1] == "23" else "evening"
    return "morning" if now_sgt().hour < 15 else "evening"


def minutes_late(cron: str) -> float:
    """How long after its scheduled UTC time this run actually started."""
    minute, hour = (int(x) for x in cron.split()[:2])
    now = dt.datetime.now(dt.timezone.utc)
    due = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if due > now:
        due -= dt.timedelta(days=1)
    return (now - due).total_seconds() / 60


def already_sent(history: list, edition: str) -> bool:
    today = now_sgt().date().isoformat()
    return any(b.get("edition") == edition and str(b.get("generated_at", "")).startswith(today)
               for b in history)


def _headlines(items: list[dict], limit: int = 12) -> str:
    if not items:
        return "  (none)"
    return "\n".join(f"  - {i['title']}" + (f" ({i['source']})" if i.get("source") else "")
                     for i in items[:limit])


def gather_data(cfg: dict) -> dict:
    mk = cfg["markets"]
    market = {
        "futures": market_data.snapshot(mk["futures"]),
        "macro": market_data.snapshot(mk["macro"]),
        "watchlist": market_data.snapshot(mk["watchlist"]),
    }
    sector_news = {k: news.gather(s["news"], 4) for k, s in cfg["sectors"].items()}
    watch_news = []
    for t in mk["watchlist"]:
        watch_news += [{**i, "title": f"[{t}] {i['title']}"} for i in news.ticker_news(t, 3)]
    return {
        "market": market,
        "calendar": news.econ_calendar(),
        "sector_news": sector_news,
        "watch_news": watch_news,
        "world_news": news.gather(cfg["world_news"], 5),
    }


def build_prompt(cfg: dict, edition: str, data: dict, morning_coffee: dict | None) -> str:
    rows = data["market"]["futures"] + data["market"]["macro"] + data["market"]["watchlist"]
    market_txt = "\n".join(f"  {r['label']}: {r['last']} ({market_data.format_change(r)})" for r in rows) or "  (unavailable)"
    cal_txt = "\n".join(
        f"  {e['time_sgt']} {e['title']} [{e['impact']}] forecast {e['forecast'] or '-'} / previous {e['previous'] or '-'}"
        for e in data["calendar"]) or "  (no major events found)"
    sector_txt = "\n".join(
        f" {cfg['sectors'][k]['title']} (key: {k}):\n{_headlines(v, 8)}" for k, v in data["sector_news"].items())
    coffee_ctx = ""
    if edition == "evening" and morning_coffee and morning_coffee.get("topic"):
        coffee_ctx = (f"\nThis morning's coffee-time topic was: \"{morning_coffee['topic']}\" with the question "
                      f"\"{morning_coffee.get('question', '')}\". For the coffee section tonight, follow up on the SAME "
                      "topic: put what changed today in whats_happening (or a fresh angle if nothing changed), "
                      "and ask a sharper follow-up question.\n")
    sector_keys = ", ".join(f'"{k}": "text or empty string"' for k in cfg["sectors"])
    return PROMPT.format(
        edition_desc=MORNING if edition == "morning" else EVENING,
        now=now_sgt().strftime("%a %d %b %Y %H:%M"),
        market=market_txt, calendar=cal_txt, sector_news=sector_txt,
        watch_news=_headlines(data["watch_news"], 20), world_news=_headlines(data["world_news"], 15),
        coffee_context=coffee_ctx, sector_keys=sector_keys,
    )


def build_messages(cfg: dict, edition: str, data: dict, brief: dict | None) -> list[str]:
    icon = "☀️" if edition == "morning" else "🌙"
    name = "Morning Brief" if edition == "morning" else "Pre-Open Brief"
    date = now_sgt().strftime("%a %d %b")
    m = data["market"]
    msgs = []

    # 1. Market pulse — numbers come from code, not the AI
    pulse = [f"{icon} <b>{name}</b> · {date}", "", "<b>📊 Market pulse</b>"]
    table = market_data.format_table(m["futures"] + m["macro"])
    if table:
        pulse.append(f"<pre>{esc(table)}</pre>")
    if brief and brief.get("pulse"):
        pulse.append(esc(brief["pulse"]))
    if data["calendar"]:
        pulse += ["", "<b>🗓 Coming up (SGT)</b>"]
        for e in data["calendar"][:6]:
            dot = "🔴" if e["impact"] == "High" else "🟠"
            extra = f" · f {e['forecast']}" if e["forecast"] else ""
            pulse.append(f"{dot} {esc(e['time_sgt'])} {esc(e['title'])}{esc(extra)}")
    msgs.append("\n".join(pulse))

    if brief is None:  # AI unavailable → still send useful raw headlines
        for k, items in data["sector_news"].items():
            if items:
                lines = [f"<b>{esc(cfg['sectors'][k]['title'])}</b>"] + [f"• {esc(i['title'])}" for i in items[:4]]
                msgs.append("\n".join(lines))
        msgs.append("⚠️ AI summary unavailable this run, so these are raw headlines.")
        return msgs

    # 2. Sectors — one short message each, skipped if quiet
    for k, s in cfg["sectors"].items():
        text = (brief.get("sectors") or {}).get(k, "").strip()
        if text:
            msgs.append(f"<b>{esc(s['title'])}</b>\n{esc(text)}")

    # 3. Watchlist
    wl = market_data.format_table(m["watchlist"])
    if wl or brief.get("watchlist"):
        parts = ["<b>👀 Your watchlist</b>"]
        if wl:
            parts.append(f"<pre>{esc(wl)}</pre>")
        if brief.get("watchlist"):
            parts.append(esc(brief["watchlist"]))
        msgs.append("\n".join(parts))

    # 4. World
    if brief.get("world"):
        msgs.append(f"<b>🌍 World situation</b>\n{esc(brief['world'])}")

    # 5. Coffee time
    c = brief.get("coffee") or {}
    if c.get("topic"):
        title = "☕ Thoughts during coffee time" if edition == "morning" else "☕ Coffee follow-up"
        parts = [f"<b>{title}</b>", f"<b>{esc(c['topic'])}</b>", "", esc(c.get("whats_happening", ""))]
        views = [v for v in (c.get("perspectives") or []) if v]
        if views:
            parts += ["", "<b>Different views</b>"] + [f"• {esc(v)}" for v in views]
        if c.get("question"):
            parts += ["", "<b>🤔 Think about this today</b>", f"<i>{esc(c['question'])}</i>"]
        if c.get("watch_for"):
            parts += ["", f"<b>🔭 Watch for:</b> {esc(c['watch_for'])}"]
        msgs.append("\n".join(parts))
    return msgs


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--edition", default="auto", choices=["auto", "morning", "evening"])
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--cron", default="", help="cron line that triggered this run (set by GitHub)")
    ap.add_argument("--max-late", type=int, default=180, help="skip scheduled runs later than this (min)")
    ap.add_argument("--dedupe", action="store_true", help="skip if this edition was already sent today")
    args = ap.parse_args()

    cfg = load_config()
    edition = pick_edition(args.edition, args.cron)
    print(f"Edition: {edition}")
    if args.cron:
        late = minutes_late(args.cron)
        print(f"Scheduled run started {late:.0f} min late")
        if late > args.max_late:
            print("Too late to be useful, skipping this brief.")
            return

    data = gather_data(cfg)
    history = load_json("briefs.json", [])
    if (args.dedupe or args.cron) and already_sent(history, edition):
        print(f"{edition} brief already sent today, skipping.")
        return
    morning_coffee = next((b["brief"].get("coffee") for b in reversed(history)
                           if b.get("edition") == "morning" and b.get("brief")), None)

    brief = None
    try:
        brief = gemini_json(build_prompt(cfg, edition, data, morning_coffee), cfg["gemini_model"])
    except Exception as e:
        print(f"[gemini] failed: {e}")

    send_telegram(build_messages(cfg, edition, data, brief), dry_run=args.dry_run)

    record = {"edition": edition, "generated_at": now_sgt().isoformat(timespec="minutes"),
              "market": data["market"], "calendar": data["calendar"], "brief": brief,
              "sector_titles": {k: s["title"] for k, s in cfg["sectors"].items()}}
    if not args.dry_run:
        save_json("latest.json", record)
        history.append({k: record[k] for k in ("edition", "generated_at", "brief", "sector_titles")})
        save_json("briefs.json", history[-60:])
    else:
        print(json.dumps(brief, indent=2)[:2000] if brief else "(no AI brief)")


if __name__ == "__main__":
    main()
