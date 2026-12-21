"""Weekly forecast ("Previsioni"): the week in progress, or the next one once it has closed.

1. Direction: the Daily price model of engine/calibration.py (structure + momentum, 5 days),
   the only signal that beat gold's base rate in the backtest (research/forecast_check.py).
   The former "50% analogs + 50% macro/COT scores" did WORSE than the base rate and was dropped.
2. Volatility: weekly return dispersion of the last year, scaled to the time left until
   the target week closes (it narrows as the week goes on) and widened when market-moving
   USD data are scheduled. Backtest since 2018: 69.7% of closes inside the 68% range, 92.7% inside the 95%.
3. Historical analogs: shown as context only, they do not enter the forecast.

The site's forecast keeps updating during the week. The track record instead keeps the last
forecast made BEFORE the week opened, and checks it when the week closes: direction, range,
and Brier score of P(up) against the plain base rate.
"""
from __future__ import annotations

import math
import re
import statistics
import time
from datetime import datetime, timezone

from .calibration import BASE, daily_p_up, direction as call_direction
from .sources import now_iso

WEEK = 7 * 86400
DAY = 86400
WEEK_LEN = 4 * DAY + 21 * 3600   # Monday 00:00 -> Friday 21:00 UTC
P_CAP = (30, 70)
SHRINK = 20                 # pseudo-observations pulling analog stats to the base rate
KEY_EVENTS = re.compile(r"CPI|PCE|Non-Farm|NFP|Federal Funds Rate|Rate Decision|FOMC Statement|Press Conference", re.I)
MONTHS_IT = ["gen", "feb", "mar", "apr", "mag", "giu", "lug", "ago", "set", "ott", "nov", "dic"]
HISTORY_MAX = 300


# ---------------------------------------------------------------- time
def week_start(ts: float) -> int:
    d = datetime.fromtimestamp(ts, timezone.utc)
    midnight = int(datetime(d.year, d.month, d.day, tzinfo=timezone.utc).timestamp())
    return midnight - d.weekday() * DAY


def target_week(now: float) -> tuple[int, int]:
    """Trading week to forecast: Monday 00:00 UTC .. Friday 21:00 UTC (gold's weekly close).

    The current week until it closes; from Friday 21:00 UTC, the following one."""
    start = week_start(now)
    end = start + WEEK_LEN
    if now >= end:
        start += WEEK
        end += WEEK
    return start, end


def week_label(start: int) -> str:
    a = datetime.fromtimestamp(start, timezone.utc)
    b = datetime.fromtimestamp(start + 4 * DAY, timezone.utc)
    if a.month == b.month:
        return f"{a.day}–{b.day} {MONTHS_IT[b.month - 1]} {b.year}"
    return f"{a.day} {MONTHS_IT[a.month - 1]} – {b.day} {MONTHS_IT[b.month - 1]} {b.year}"


# ---------------------------------------------------------------- analogs
def _state(closes: list[float], opens: list[float], i: int) -> tuple[int, int, int] | None:
    if i < 20:
        return None
    sma20 = sum(closes[i - 19:i + 1]) / 20
    return (int(closes[i] > sma20), int(closes[i] > closes[i - 4]), int(closes[i] > opens[i]))


STATE_TEXT = (("sotto la media a 20 settimane", "sopra la media a 20 settimane"),
              ("momentum a 4 settimane negativo", "momentum a 4 settimane positivo"),
              ("ultima settimana ribassista", "ultima settimana rialzista"))


def analogs(weekly: list[dict]) -> dict | None:
    """weekly: candles incl. the forming one (its close = current price)."""
    if len(weekly) < 60:
        return None
    closes = [c["c"] for c in weekly]
    opens = [c["o"] for c in weekly]
    now_state = _state(closes, opens, len(weekly) - 1)
    rets_all, rets_same = [], []
    for i in range(20, len(weekly) - 2):       # -2: the last candle may still be forming
        r = closes[i + 1] / closes[i] - 1
        rets_all.append(r)
        if _state(closes, opens, i) == now_state:
            rets_same.append(r)
    if not rets_all:
        return None
    base = sum(r > 0 for r in rets_all) / len(rets_all)
    n = len(rets_same)
    ups = sum(r > 0 for r in rets_same)
    p = (ups + SHRINK * base) / (n + SHRINK)
    return {
        "p_up": round(p * 100, 1),
        "raw_up_pct": round(ups / n * 100) if n else None,
        "n": n,
        "base_rate_pct": round(base * 100),
        "median_ret_pct": round(statistics.median(rets_same) * 100, 2) if n else None,
        "state": [STATE_TEXT[k][v] for k, v in enumerate(now_state)],
        "years": round(len(weekly) / 52, 1),
    }


# ---------------------------------------------------------------- volatility
def weekly_sigma(weekly_closed: list[dict], n: int = 52) -> float | None:
    c = [x["c"] for x in weekly_closed[-(n + 1):]]
    rets = [math.log(c[i + 1] / c[i]) for i in range(len(c) - 1)]
    return statistics.pstdev(rets) if len(rets) >= 20 else None


def typical_range(weekly_closed: list[dict], n: int = 26) -> float | None:
    w = weekly_closed[-n:]
    vals = [(x["h"] - x["l"]) / x["c"] for x in w if x["c"] > 0]
    return statistics.median(vals) if len(vals) >= 10 else None


# ---------------------------------------------------------------- forecast
def _zone_pub(z: dict, tf: str) -> dict:
    return {"low": z["low"], "high": z["high"], "type": z["type"], "dir": z["dir"], "tf": tf}


def _levels(tfs: dict, price: float) -> tuple[list, list]:
    above, below = [], []
    for tf in ("W", "D"):
        a = tfs.get(tf, {}).get("analysis") or {}
        above += [_zone_pub(z, tf) for z in a.get("zones_above", [])]
        below += [_zone_pub(z, tf) for z in a.get("zones_below", [])]
    above = sorted(above, key=lambda z: z["low"])[:3]
    below = sorted(below, key=lambda z: -z["high"])[:3]
    return above, below


def _drivers(tfs: dict) -> list[dict]:
    """The two inputs of the model, with their effect on P(up) in percentage points."""
    f = {x.get("id"): x for x in tfs.get("D", {}).get("factors", [])}
    full = daily_p_up(list(f.values()))
    if full is None:
        return []
    out = []
    for fid, texts in (("structure", {-1: "Ultima rottura Daily ribassista: storicamente segue più spesso un rimbalzo",
                                      1: "Ultima rottura Daily rialzista: storicamente il rialzo rallenta"}),
                       ("momentum", {-1: "Prezzo sotto le medie Daily: frena il rialzo",
                                     1: "Prezzo sopra le medie Daily: sostiene il rialzo"})):
        v = f[fid]["vote"]
        if v:
            without = daily_p_up([{**x, "vote": 0} if x["id"] == fid else x for x in f.values() if x.get("id")])
            out.append({"tf": "D", "label": f[fid]["label"], "effect": round(full - without, 1),
                        "why": f"{texts[1 if v > 0 else -1]}. {f[fid]['why']}"})
    return sorted(out, key=lambda d: -abs(d["effect"]))


def _fmt(p: float) -> str:
    return f"{p:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def build(weekly_all: list[dict], weekly_closed: list[dict], tfs: dict, calendar: list | None,
          price: float, now: float | None = None) -> dict | None:
    now = now or time.time()
    if not weekly_closed or not price:
        return None
    start, end = target_week(now)
    # The set-up is the one at the last week BEFORE the target: the target week's own
    # forming candle must not count as "last week". (+DAY: a bar may be stamped on Sunday.)
    an = analogs([c for c in weekly_all if week_start(c["t"] + DAY) < start])
    horizon = max(0.02, min(1.0, (end - now) / WEEK_LEN))        # share of the week still to trade
    fade = math.sqrt(horizon)                                    # less time left -> closer to 50/50
    p_model = daily_p_up(tfs.get("D", {}).get("factors", []))
    base_up = round(50 + (BASE["D"] - 50) * fade)
    p_up = 50 + ((p_model if p_model is not None else BASE["D"]) - 50) * fade
    p_up = round(max(P_CAP[0], min(P_CAP[1], p_up)))
    direction = call_direction(p_up) if p_model is not None else "neutral"
    prob = p_up if direction == "bullish" else 100 - p_up if direction == "bearish" else max(p_up, 100 - p_up)

    events = [{"t": e["t"], "title": e["title"]} for e in (calendar or []) if now < e["t"] <= end]
    key = [e["title"] for e in events if KEY_EVENTS.search(e["title"])]
    boost = 1.15 if key else 1.0

    vol = None
    sig = weekly_sigma(weekly_closed)
    if sig:
        sh = sig * math.sqrt(horizon) * boost
        vol = {"sigma_week_pct": round(sig * 100, 2), "horizon_weeks": round(horizon, 2),
               "event_boost": boost > 1,
               "range68": [round(price * math.exp(-sh), 2), round(price * math.exp(sh), 2)],
               "range95": [round(price * math.exp(-1.96 * sh), 2), round(price * math.exp(1.96 * sh), 2)]}
        tr = typical_range(weekly_closed)
        if tr:
            vol["typical_range_pct"] = round(tr * 100, 2)
            vol["typical_range_usd"] = round(tr * price, 2)

    above, below = _levels(tfs, price)
    scenarios = []
    if vol:
        lo68, hi68 = vol["range68"]
        if direction == "neutral":
            scenarios.append({"kind": "main", "dir": "neutral", "prob": 68,
                              "text": f"Nessun vantaggio in una direzione: chiusura probabile tra {_fmt(lo68)} e {_fmt(hi68)}."})
            if below:
                scenarios.append({"kind": "alt", "dir": "bearish", "prob": None,
                                  "text": f"Rottura sotto {_fmt(below[0]['low'])} ({below[0]['type']} {below[0]['tf']}): "
                                          f"spazio verso {_fmt(lo68)}."})
            if above:
                scenarios.append({"kind": "alt", "dir": "bullish", "prob": None,
                                  "text": f"Recupero sopra {_fmt(above[0]['high'])} ({above[0]['type']} {above[0]['tf']}): "
                                          f"spazio verso {_fmt(hi68)}."})
        else:
            bull = direction == "bullish"
            lo95, hi95 = vol["range95"]
            # target: nearest zone in the direction of the forecast, if reachable within the 95% range
            tgt_zone = [z for z in (above if bull else below)
                        if (z["low"] <= hi95 if bull else z["high"] >= lo95)][:1]
            inv_zone = (below if bull else above)[:1]
            tgt = (tgt_zone[0]["low"] if bull else tgt_zone[0]["high"]) if tgt_zone else (hi68 if bull else lo68)
            inv = (inv_zone[0]["high"] if bull else inv_zone[0]["low"]) if inv_zone else (lo68 if bull else hi68)
            word, opp = ("rialzo", "ribasso") if bull else ("ribasso", "rialzo")
            scenarios.append({"kind": "main", "dir": direction, "prob": prob,
                              "text": f"Chiusura in {word}, spazio verso {_fmt(tgt)}"
                                      + (f" ({tgt_zone[0]['type']} {tgt_zone[0]['tf']})" if tgt_zone else " (limite del range 68%)") + "."})
            scenarios.append({"kind": "alt", "dir": "bearish" if bull else "bullish", "prob": 100 - prob,
                              "text": f"Se il prezzo chiude {'sotto' if bull else 'sopra'} {_fmt(inv)} lo scenario cambia: "
                                      f"probabile {opp} verso {_fmt(lo68 if bull else hi68)}."})

    return {
        "week_start": start, "week_end": end, "label": week_label(start),
        "made_at": now_iso(), "ref_price": round(price, 2), "in_progress": now >= start,
        "direction": direction, "p_up": p_up, "probability": prob, "base_up": base_up,
        "components": {"analogs": an, "model": {"p_up": round(p_model, 1)} if p_model is not None else None},
        "volatility": vol,
        "levels": {"resistance": above, "support": below},
        "scenarios": scenarios,
        "drivers": _drivers(tfs),
        "events": events[:12],
        "key_events": key[:6],
    }


# ---------------------------------------------------------------- track record
def update_history(history, forecast: dict | None, weekly_closed: list[dict]) -> dict:
    entries = history.get("entries") if isinstance(history, dict) else None
    entries = [e for e in (entries if isinstance(entries, list) else [])
               if isinstance(e, dict) and isinstance(e.get("week_start"), int)]
    by_week = {e["week_start"]: e for e in entries}
    if forecast and not forecast.get("in_progress"):
        # Overwritten until the target week starts, then frozen (the forecast made over the weekend).
        prev = by_week.get(forecast["week_start"])
        if prev is None or prev.get("outcome") is None:
            by_week[forecast["week_start"]] = {
                "week_start": forecast["week_start"], "label": forecast["label"], "made_at": forecast["made_at"],
                "ref_price": forecast["ref_price"], "direction": forecast["direction"],
                "probability": forecast["probability"], "p_up": forecast["p_up"], "base_up": forecast["base_up"],
                "range68": (forecast.get("volatility") or {}).get("range68"), "outcome": None}
    for e in by_week.values():
        if e.get("outcome") is not None:
            continue
        wk = [c for c in weekly_closed if abs(c["t"] - e["week_start"]) <= 3 * DAY]
        if not wk:
            continue
        close = wk[-1]["c"]
        e["close"] = round(close, 2)
        ref = e.get("ref_price") or 0
        if ref and isinstance(e.get("p_up"), (int, float)) and isinstance(e.get("base_up"), (int, float)):
            y = 100 if close > ref else 0
            e["brier"] = [round(((p - y) / 100) ** 2, 4) for p in (e["p_up"], e["base_up"])]
        if e["direction"] == "neutral" or not ref:
            e["outcome"] = "skip"
        else:
            e["outcome"] = "hit" if (close > ref) == (e["direction"] == "bullish") else "miss"
        r = e.get("range68")
        if isinstance(r, list) and len(r) == 2:
            e["in_range68"] = r[0] <= close <= r[1]
    entries = sorted(by_week.values(), key=lambda e: e["week_start"])[-HISTORY_MAX:]
    ev = [e for e in entries if e.get("outcome") in ("hit", "miss")]
    rg = [e for e in entries if isinstance(e.get("in_range68"), bool)]
    br = [e["brier"] for e in entries if isinstance(e.get("brier"), list) and len(e["brier"]) == 2]
    ref_b = sum(b for _, b in br)
    stats = {"evaluated": len(ev),
             "prob_checked": len(br),
             "skill_pct": round(100 * (1 - sum(a for a, _ in br) / ref_b), 1) if ref_b else None,
             "accuracy": round(sum(e["outcome"] == "hit" for e in ev) / len(ev) * 100) if ev else None,
             "range_checked": len(rg),
             "in_range68_pct": round(sum(e["in_range68"] for e in rg) / len(rg) * 100) if rg else None}
    recent = [e for e in entries if e.get("outcome") is not None][-8:]
    return {"entries": entries, "stats": stats, "recent": recent, "updated_at": now_iso()}
