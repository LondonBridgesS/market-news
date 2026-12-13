"""Price snapshots from Yahoo Finance (via yfinance). Free, slightly delayed."""
from __future__ import annotations

YIELD_SYMBOLS = {"^TNX", "^FVX", "^TYX", "^IRX"}


def snapshot(symbols: dict[str, str]) -> list[dict]:
    import yfinance as yf

    rows = []
    for label, sym in symbols.items():
        try:
            hist = yf.Ticker(sym).history(period="1mo", interval="1d", auto_adjust=False)
            hist = hist.dropna(subset=["Close"])
            if len(hist) < 2:
                continue
            last = float(hist["Close"].iloc[-1])
            prev = float(hist["Close"].iloc[-2])
            row = {
                "label": label,
                "symbol": sym,
                "last": round(last, 2),
                "as_of": str(hist.index[-1].date()),
                "closes": [round(float(x), 2) for x in hist["Close"].tail(20)],
            }
            if sym in YIELD_SYMBOLS:
                row["change_bp"] = round((last - prev) * 100, 1)
            else:
                row["change_pct"] = round((last / prev - 1) * 100, 2)
            vols = hist["Volume"] if "Volume" in hist else None
            if vols is not None and len(vols) >= 21 and float(vols.iloc[:-1].tail(20).mean()) > 0:
                row["volume"] = int(vols.iloc[-1])
                row["avg_volume_20d"] = int(vols.iloc[:-1].tail(20).mean())
            rows.append(row)
        except Exception as e:  # one bad symbol shouldn't kill the brief
            print(f"[market] {label} ({sym}) failed: {e}")
    return rows


def format_change(row: dict) -> str:
    if "change_bp" in row:
        v = row["change_bp"]
        return f"{'▲' if v > 0 else '▼' if v < 0 else '•'}{abs(v):.1f}bp"
    v = row.get("change_pct", 0.0)
    return f"{'▲' if v > 0 else '▼' if v < 0 else '•'}{abs(v):.2f}%"


def format_table(rows: list[dict]) -> str:
    """Monospace block for Telegram <pre>."""
    lines = []
    for r in rows:
        last = f"{r['last']:,.2f}"
        lines.append(f"{r['label']:<7}{last:>11}  {format_change(r)}")
    return "\n".join(lines)
