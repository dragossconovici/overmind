"""Download the long history used by the backtest (run by hand, never by the Action).

    python -m research.fetch_history

Raw data goes to data/research/ (git-ignored). Same hardened HTTP client as the engine.
"""
from __future__ import annotations

import json
import os
import time

from engine.http import FetchError, register_secret, request_json
from engine.run import ROOT, load_dotenv
from engine.sources import FRED_SERIES, TF_SECONDS, _num, clean_candles, resample

OUT = ROOT / "data" / "research"


def yahoo(interval: str, start: int) -> list[dict]:
    js = request_json("https://query1.finance.yahoo.com/v8/finance/chart/GC=F",
                      params={"interval": interval, "period1": start, "period2": int(time.time())}, timeout=60)
    res = js["chart"]["result"][0]
    q = res["indicators"]["quote"][0]
    return clean_candles([{"t": t, "o": _num(o), "h": _num(h), "l": _num(l), "c": _num(c)}
                          for t, o, h, l, c in zip(res["timestamp"], q["open"], q["high"], q["low"], q["close"])])


def main() -> None:
    load_dotenv(ROOT / ".env")
    key = os.environ.get("FRED_API_KEY", "").strip()
    register_secret(key)
    if not key:
        raise SystemExit("Serve FRED_API_KEY nel file .env")
    now = int(time.time())
    h1 = yahoo("60m", now - 725 * 86400)
    data = {"candles": {"W": yahoo("1wk", 946684800), "D": yahoo("1d", 946684800),
                        "H4": resample(h1, TF_SECONDS["H4"])}, "fred": {}}
    for sid in FRED_SERIES:
        js = request_json("https://api.stlouisfed.org/fred/series/observations", params={
            "series_id": sid, "api_key": key, "file_type": "json", "observation_start": "2003-01-01"}, timeout=60)
        data["fred"][sid] = [(o["date"], _num(o["value"])) for o in js["observations"] if _num(o["value"]) is not None]
    rows = request_json("https://publicreporting.cftc.gov/resource/72hh-3qpy.json", params={
        "cftc_contract_market_code": "088691",
        "$select": "report_date_as_yyyy_mm_dd,open_interest_all,m_money_positions_long_all,m_money_positions_short_all",
        "$order": "report_date_as_yyyy_mm_dd ASC", "$limit": 5000}, timeout=60)
    data["cot"] = [{"date": r["report_date_as_yyyy_mm_dd"][:10], "oi": _num(r["open_interest_all"]),
                    "long": _num(r["m_money_positions_long_all"]), "short": _num(r["m_money_positions_short_all"])}
                   for r in rows]
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "history.json").write_text(json.dumps(data), encoding="utf-8")
    day = lambda t: time.strftime("%Y-%m-%d", time.gmtime(t))
    for tf, c in data["candles"].items():
        print(f"{tf}: {len(c)} candele {day(c[0]['t'])} -> {day(c[-1]['t'])}")
    for sid, s in data["fred"].items():
        print(f"{sid}: {len(s)} valori {s[0][0]} -> {s[-1][0]}")
    print(f"COT: {len(data['cot'])} report {data['cot'][0]['date']} -> {data['cot'][-1]['date']}")


if __name__ == "__main__":
    try:
        main()
    except FetchError as e:
        raise SystemExit(f"Errore: {e}")
