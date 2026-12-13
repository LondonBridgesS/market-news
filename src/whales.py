"""Insider & whale tracker → Telegram alerts + dashboard feed.

Watches (free, official sources):
  • SEC Form 4   — insider open-market BUYS (always) and big SALES (≥ min_sale_usd)
  • SEC 13D/13G  — someone crossed a 5% stake
  • Unusual volume — today's volume ≥ N× the 20-day average (during US hours)

Usage:  python -m src.whales [--dry-run]
"""
from __future__ import annotations

import argparse
import datetime as dt
import os
import time
import xml.etree.ElementTree as ET_XML

import requests

from .common import ET, esc, load_config, load_json, now_sgt, save_json, send_telegram

STAKE_FORMS = {"SC 13D", "SC 13D/A", "SC 13G", "SC 13G/A",
               "SCHEDULE 13D", "SCHEDULE 13D/A", "SCHEDULE 13G", "SCHEDULE 13G/A"}
CODE_NAMES = {"P": "Bought", "S": "Sold"}


def sec_headers() -> dict:
    # SEC asks every script to identify itself with a contact email
    ua = os.environ.get("SEC_USER_AGENT", "").strip() or "market-pulse-bot contact@example.com"
    return {"User-Agent": ua, "Accept-Encoding": "gzip, deflate"}


def sec_get(url: str):
    time.sleep(0.2)  # SEC limit is 10 requests/second; stay well under
    r = requests.get(url, headers=sec_headers(), timeout=30)
    r.raise_for_status()
    return r


def ticker_to_cik() -> dict[str, int]:
    data = sec_get("https://www.sec.gov/files/company_tickers.json").json()
    return {row["ticker"].upper(): int(row["cik_str"]) for row in data.values()}


def recent_filings(cik: int) -> list[dict]:
    rec = sec_get(f"https://data.sec.gov/submissions/CIK{cik:010d}.json").json()["filings"]["recent"]
    keys = ["form", "accessionNumber", "filingDate", "primaryDocument"]
    return [dict(zip(keys, vals)) for vals in zip(*(rec[k] for k in keys))]


def filing_base(cik: int, accession: str) -> str:
    return f"https://www.sec.gov/Archives/edgar/data/{cik}/{accession.replace('-', '')}/"


# ── Form 4 parsing ──────────────────────────────────────────
def _txt(node, path: str) -> str:
    el = node.find(path)
    return (el.text or "").strip() if el is not None and el.text else ""


def parse_form4(xml_text: str) -> dict:
    root = ET_XML.fromstring(xml_text)
    owners, roles = [], set()
    for ro in root.findall("reportingOwner"):
        owners.append(_txt(ro, "reportingOwnerId/rptOwnerName").title())
        rel = ro.find("reportingOwnerRelationship")
        if rel is not None:
            if _txt(rel, "officerTitle"):
                roles.add(_txt(rel, "officerTitle"))
            if _txt(rel, "isDirector") in ("1", "true"):
                roles.add("Director")
            if _txt(rel, "isTenPercentOwner") in ("1", "true"):
                roles.add("10% owner")
    planned = _txt(root, "aff10b5One") in ("1", "true")
    if not planned:
        planned = any("10b5-1" in (fn.text or "") for fn in root.iter("footnote"))
    txns = []
    for t in root.findall("nonDerivativeTable/nonDerivativeTransaction"):
        code = _txt(t, "transactionCoding/transactionCode")
        try:
            shares = float(_txt(t, "transactionAmounts/transactionShares/value") or 0)
            price = float(_txt(t, "transactionAmounts/transactionPricePerShare/value") or 0)
        except ValueError:
            continue
        txns.append({"code": code, "shares": shares, "price": price, "value": shares * price,
                     "date": _txt(t, "transactionDate/value")})
    return {"owners": [o for o in owners if o], "roles": sorted(roles), "planned_10b5_1": planned,
            "transactions": txns}


def summarise_form4(ticker: str, f4: dict, min_sale: float) -> list[dict]:
    """Collapse a Form 4 into at most one BUY and one SALE event."""
    events = []
    for code in ("P", "S"):
        txns = [t for t in f4["transactions"] if t["code"] == code]
        if not txns:
            continue
        shares = sum(t["shares"] for t in txns)
        value = sum(t["value"] for t in txns)
        if code == "S" and value < min_sale:
            continue
        events.append({
            "type": "insider_buy" if code == "P" else "insider_sale",
            "ticker": ticker,
            "who": ", ".join(f4["owners"]) or "Insider",
            "role": ", ".join(f4["roles"]),
            "shares": round(shares),
            "avg_price": round(value / shares, 2) if shares else 0,
            "value_usd": round(value),
            "planned": f4["planned_10b5_1"] and code == "S",
            "trade_date": txns[0]["date"],
        })
    return events


def money(v: float) -> str:
    if v >= 1e9:
        return f"${v / 1e9:.2f}B"
    if v >= 1e6:
        return f"${v / 1e6:.1f}M"
    if v >= 1e3:
        return f"${v / 1e3:.0f}K"
    return f"${v:,.0f}"


def format_event(ev: dict) -> str:
    link = f'<a href="{esc(ev["url"])}">SEC filing</a>' if ev.get("url") else ""
    if ev["type"] in ("insider_buy", "insider_sale"):
        buy = ev["type"] == "insider_buy"
        head = f"{'🟢 INSIDER BUY' if buy else '🔴 INSIDER SALE'} · {esc(ev['ticker'])}"
        role = f" ({esc(ev['role'])})" if ev.get("role") else ""
        verb = "Bought" if buy else "Sold"
        lines = [f"<b>{head}</b>", f"{esc(ev['who'])}{role}",
                 f"{verb} {ev['shares']:,} sh @ ~${ev['avg_price']:,.2f} ≈ <b>{money(ev['value_usd'])}</b>"]
        if ev.get("planned"):
            lines.append("🗓 Pre-planned 10b5-1 sale (scheduled in advance, weaker signal)")
        elif buy:
            lines.append("💡 Open-market buys with their own cash are rare and closely watched")
        lines.append(f"Filed {esc(ev['filed'])} · {link}")
        return "\n".join(lines)
    if ev["type"] == "stake":
        return (f"<b>🐋 5%+ STAKE FILING · {esc(ev['ticker'])}</b>\n"
                f"Form {esc(ev['form'])}: a fund or investor reported owning 5% or more.\n"
                f"{'13D = may push for changes (activist). ' if '13D' in ev['form'] else '13G = passive holder. '}"
                f"Filed {esc(ev['filed'])} · {link}")
    if ev["type"] == "volume":
        return (f"<b>📈 UNUSUAL VOLUME · {esc(ev['ticker'])}</b>\n"
                f"{ev['ratio']:.1f}× its 20-day average volume so far today, "
                f"price {'▲' if ev['change_pct'] >= 0 else '▼'}{abs(ev['change_pct']):.2f}%.\n"
                "Big money may be moving. Check the news.")
    return ""


# ── Scanners ────────────────────────────────────────────────
def scan_sec(cfg: dict, seen: set[str]) -> list[dict]:
    w = cfg["whales"]
    cutoff = (dt.date.today() - dt.timedelta(days=w["lookback_days"])).isoformat()
    ciks = ticker_to_cik()
    events = []
    for ticker in w["insider_tickers"]:
        cik = ciks.get(ticker.upper())
        if not cik:
            print(f"[sec] no CIK for {ticker}")
            continue
        try:
            filings = recent_filings(cik)
        except Exception as e:
            print(f"[sec] {ticker} submissions failed: {e}")
            continue
        for f in filings:
            if f["filingDate"] < cutoff:
                break  # newest first
            acc = f["accessionNumber"]
            if acc in seen:
                continue
            base = filing_base(cik, acc)
            index_url = f"{base}{acc}-index.htm"
            if f["form"] == "4":
                seen.add(acc)
                doc = f["primaryDocument"].split("/")[-1]  # raw XML, not the styled view
                try:
                    f4 = parse_form4(sec_get(base + doc).text)
                except Exception as e:
                    print(f"[sec] parse {acc} failed: {e}")
                    continue
                for ev in summarise_form4(ticker, f4, w["min_sale_usd"]):
                    events.append({**ev, "filed": f["filingDate"], "url": index_url, "id": acc + ev["type"]})
            elif f["form"] in STAKE_FORMS:
                seen.add(acc)
                events.append({"type": "stake", "ticker": ticker, "form": f["form"],
                               "filed": f["filingDate"], "url": index_url, "id": acc})
    return events


def us_market_open() -> bool:
    now = dt.datetime.now(ET)
    return now.weekday() < 5 and dt.time(9, 45) <= now.time() <= dt.time(16, 0)


def scan_volume(cfg: dict, alerted_today: set[str]) -> list[dict]:
    if not us_market_open():
        return []
    from .market_data import snapshot

    w = cfg["whales"]
    events = []
    for row in snapshot({t: t for t in w["volume_tickers"]}):
        avg, vol = row.get("avg_volume_20d"), row.get("volume")
        if not avg or not vol or row["label"] in alerted_today:
            continue
        ratio = vol / avg
        if ratio >= w["volume_multiple"]:
            alerted_today.add(row["label"])
            events.append({"type": "volume", "ticker": row["label"], "ratio": round(ratio, 2),
                           "change_pct": row.get("change_pct", 0.0),
                           "filed": dt.date.today().isoformat(),
                           "id": f"vol-{row['label']}-{dt.date.today()}"})
    return events


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    cfg = load_config()
    state = load_json("whales.json", {})
    seen = set(state.get("seen", []))
    today = dt.date.today().isoformat()
    vol_alerted = set((state.get("volume_alerted") or {}).get(today, []))

    events = scan_sec(cfg, seen) + scan_volume(cfg, vol_alerted)
    print(f"{len(events)} new event(s)")

    cap = cfg["whales"]["max_alerts_per_run"]
    msgs = [format_event(e) for e in events[:cap]]
    if len(events) > cap:
        msgs.append(f"…and {len(events) - cap} more. See the dashboard.")
    send_telegram(msgs, dry_run=args.dry_run)

    stamp = now_sgt().isoformat(timespec="minutes")
    feed = [{**e, "seen_at": stamp} for e in events] + state.get("events", [])
    new_state = {"updated_at": stamp, "events": feed[:200], "seen": list(seen)[-3000:],
                 "volume_alerted": {today: sorted(vol_alerted)}}
    if not args.dry_run:
        save_json("whales.json", new_state)


if __name__ == "__main__":
    main()
