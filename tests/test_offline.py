"""Offline checks (no network). Run: python -m tests.test_offline"""
from src import brief, whales
from src.common import load_config

FORM4 = """<?xml version="1.0"?>
<ownershipDocument>
  <aff10b5One>1</aff10b5One>
  <issuer><issuerTradingSymbol>CRWD</issuerTradingSymbol></issuer>
  <reportingOwner>
    <reportingOwnerId><rptOwnerName>KURTZ GEORGE</rptOwnerName></reportingOwnerId>
    <reportingOwnerRelationship><isDirector>1</isDirector><isOfficer>1</isOfficer>
      <officerTitle>CEO</officerTitle></reportingOwnerRelationship>
  </reportingOwner>
  <nonDerivativeTable>
    <nonDerivativeTransaction>
      <transactionDate><value>2026-12-10</value></transactionDate>
      <transactionCoding><transactionCode>S</transactionCode></transactionCoding>
      <transactionAmounts><transactionShares><value>4000</value></transactionShares>
        <transactionPricePerShare><value>400.50</value></transactionPricePerShare></transactionAmounts>
    </nonDerivativeTransaction>
    <nonDerivativeTransaction>
      <transactionDate><value>2026-12-10</value></transactionDate>
      <transactionCoding><transactionCode>S</transactionCode></transactionCoding>
      <transactionAmounts><transactionShares><value>1000</value></transactionShares>
        <transactionPricePerShare><value>402.00</value></transactionPricePerShare></transactionAmounts>
    </nonDerivativeTransaction>
    <nonDerivativeTransaction>
      <transactionDate><value>2026-12-10</value></transactionDate>
      <transactionCoding><transactionCode>F</transactionCode></transactionCoding>
      <transactionAmounts><transactionShares><value>999</value></transactionShares>
        <transactionPricePerShare><value>400</value></transactionPricePerShare></transactionAmounts>
    </nonDerivativeTransaction>
  </nonDerivativeTable>
</ownershipDocument>"""

cfg = load_config()

f4 = whales.parse_form4(FORM4)
assert f4["owners"] == ["Kurtz George"] and f4["planned_10b5_1"]
evs = whales.summarise_form4("CRWD", f4, 1_000_000)
assert len(evs) == 1 and evs[0]["type"] == "insider_sale" and evs[0]["shares"] == 5000
assert evs[0]["value_usd"] == 4000 * 400.5 + 1000 * 402
print(whales.format_event({**evs[0], "filed": "2026-12-11", "url": "https://sec.gov/x"}))
assert whales.summarise_form4("CRWD", f4, 5_000_000) == []  # under threshold → no alert

mock_rows = lambda labels: [{"label": l, "symbol": l, "last": 21000.5 + i, "change_pct": 0.8 - i}
                            for i, l in enumerate(labels)]
data = {
    "market": {"futures": mock_rows(["NQ", "ES"]),
               "macro": [{"label": "US10Y", "symbol": "^TNX", "last": 4.21, "change_bp": -3.2}],
               "watchlist": mock_rows(["CRWD", "NET"])},
    "calendar": [{"time_sgt": "Tue 9:30pm", "title": "CPI m/m", "impact": "High", "forecast": "0.3%", "previous": "0.2%"}],
    "sector_news": {k: [{"title": f"Headline about {k} <&>", "source": "X"}] for k in cfg["sectors"]},
    "watch_news": [], "world_news": [],
}
prompt = brief.build_prompt(cfg, "evening", data, {"topic": "AI & jobs", "question": "Who pays?"})
assert "AI & jobs" in prompt and "tech_ai" in prompt
fake = {"pulse": "Futures firm ahead of CPI.", "sectors": {"tech_ai": "Chips up <3", "cyber": ""},
        "watchlist": "CRWD flat.", "world": "Trade talks resume.",
        "coffee": {"topic": "AI & jobs", "whats_happening": "...", "perspectives": ["a", "b"],
                   "question": "Who pays?", "watch_for": "Payrolls"}}
msgs = brief.build_messages(cfg, "morning", data, fake)
assert len(msgs) == 5, len(msgs)  # pulse, tech_ai, watchlist, world, coffee (empty cyber skipped)
assert "&lt;3" in msgs[1]
fallback = brief.build_messages(cfg, "morning", data, None)
assert "raw headlines" in fallback[-1] and "&lt;&amp;&gt;" in fallback[1]
for m in msgs:
    print("─" * 40); print(m)
print("\nALL OFFLINE TESTS PASSED")
