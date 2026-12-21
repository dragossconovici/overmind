"""Measured probabilities, from the walk-forward backtest in research/ (December 2026).

What the backtest found, with no look-ahead and against gold's base rate of rising weeks:
- the overall factor score (macro + COT + structure + momentum) predicts nothing on W, D or H4;
- the only signal that held in both periods is Daily and CONTRARIAN: after bearish structure
  breaks gold tends to rebound over the next 5 days, after bullish ones to slow down.
  Out-of-sample skill +1% (Brier) since 2018: real but small.
So D gets a fitted probability, W and H4 only their historical frequency (edge = False).
Refresh the constants with `python -m research.forecast_check`.
"""
from __future__ import annotations

import math

BASE = {"W": 55, "D": 55, "H4": 53}            # % of times gold was higher after HORIZON candles
D_LOGIT = (0.2003, -0.2858, 0.1796)            # intercept, structure vote / 2, momentum vote
UP_MIN, DOWN_MAX = 57, 45                      # P(up) needed to call a direction (base rate is 55)

NOTE_EDGE = ("Backtest 2009–2026: finché l'ultima rottura Daily è ribassista l'oro tende a rimbalzare nei 5 giorni "
             "successivi, dopo quelle rialziste tende a rallentare. Effetto costante ma piccolo.")
NOTE_NONE = ("Nel backtest questi fattori non prevedono meglio della frequenza storica: "
             "la percentuale è la frequenza normale dei rialzi, non un segnale.")


def direction(p_up: float) -> str:
    return "bullish" if p_up >= UP_MIN else "bearish" if p_up <= DOWN_MAX else "neutral"


def daily_p_up(factors: list[dict]) -> float | None:
    v = {f.get("id"): f.get("vote") for f in factors}
    if v.get("structure") is None or v.get("momentum") is None:
        return None
    a, b, c = D_LOGIT
    return 100 / (1 + math.exp(-(a + b * v["structure"] / 2 + c * v["momentum"])))


def probability(tf: str, factors: list[dict], horizon: int) -> dict:
    p = daily_p_up(factors) if tf == "D" else None
    edge = p is not None
    p_up = round(p) if edge else BASE[tf]
    return {"p_up": p_up, "base": BASE[tf], "edge": edge, "horizon": horizon,
            "direction": direction(p_up) if edge else "neutral", "note": NOTE_EDGE if edge else NOTE_NONE}
