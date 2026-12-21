"""Backtest of the weekly forecast: old formula vs candidates, and coverage of the ranges.

    python -m research.forecast_check
"""
from __future__ import annotations

import json
import math
from bisect import bisect_right
from concurrent.futures import ProcessPoolExecutor

from engine import forecast as fc
from research import backtest as bt

CUT = bt.ts("2018-01-01")
PRICE = lambda r: [r["structure"] / 2, r["momentum"]]


def main() -> None:
    with ProcessPoolExecutor(2) as ex:
        d, w = ex.map(bt.rows_for, ("D", "W"))
    raw = json.loads(bt.HISTORY.read_text(encoding="utf-8"))["candles"]
    dc, wc = raw["D"], raw["W"]
    week = lambda t: fc.week_start(t + fc.DAY)
    last = {}
    for r in d:
        last[week(r["t"])] = r                         # last daily close of each week
    close = {c["t"]: c["c"] for c in dc}
    weeks = sorted(last)
    ws, wk = {week(r["t"]): r["S"] for r in w}, [week(c["t"]) for c in wc]
    res, cover = {}, {"68": [], "95": []}
    ups, b, year = [], None, None
    for a, nxt in zip(weeks, weeks[1:]):
        if nxt - a > 8 * fc.DAY:
            continue
        r = last[a]
        ret = math.log(close[last[nxt]["t"]] / close[r["t"]])
        y = int(ret > 0)
        if a >= CUT and a in ws and nxt < weeks[-1]:
            if (a - CUT) // (365 * fc.DAY) != year:
                year = (a - CUT) // (365 * fc.DAY)
                past = [q for q in d if q["r"] is not None and q["t"] < r["t"] - 12 * fc.DAY]
                b = bt.fit_logit([PRICE(q) for q in past], [int(q["r"] > 0) for q in past], len(past) / 5 * .05 + 5)
            base = sum(ups) / len(ups)
            hist = wc[:bisect_right(wk, a)]
            an = fc.analogs(hist[-520:])["p_up"] / 100
            model = .5 + .2 * (.6 * ws[a] + .4 * r["S"])
            price = 1 / (1 + math.exp(-sum(u * v for u, v in zip(b, [1.0] + PRICE(r)))))
            for k, p in (("formula attuale", max(.3, min(.7, .5 * an + .5 * model))), ("solo analoghi", an),
                         ("solo punteggi", model), ("modello prezzo Daily", price)):
                res.setdefault(k, []).append((p, base, y))
            sg = fc.weekly_sigma(hist)
            cover["68"].append(abs(ret) <= sg); cover["95"].append(abs(ret) <= 1.96 * sg)
        ups.append(y)
    for k, v in res.items():
        dd = [(q - y) ** 2 - (p - y) ** 2 for p, q, y in v]
        s = 100 * sum(dd) / sum((q - y) ** 2 for _, q, y in v)
        up, dn = [y for p, _, y in v if p >= .55], [y for p, _, y in v if p <= .45]
        print(f"{k:>22} n={len(v)} skill {s:+.2f}% t={bt.nw_t(dd, 1):+.2f} | >=55%: {len(up)} settimane, "
              f"salite {100 * sum(up) / max(1, len(up)):.0f}% | <=45%: {len(dn)}, scese {100 - 100 * sum(dn) / max(1, len(dn)):.0f}%")
    v = res["modello prezzo Daily"]
    for lo, hi in ((0, .5), (.5, .55), (.55, .6), (.6, 1)):
        q = [y for p, _, y in v if lo <= p < hi]
        if q:
            print(f"   previsto {lo:.2f}-{hi:.2f}: {len(q)} settimane, salite {100 * sum(q) / len(q):.0f}%")
    print("frequenza di rialzo:", round(100 * sum(y for *_, y in v) / len(v), 1), "%")
    for k, c in cover.items():
        print(f"range {k}%: dentro {100 * sum(c) / len(c):.1f}%  (ultimi 3 anni {100 * sum(c[-156:]) / 156:.1f}%)")
    # final fit on everything: the constants used by the engine
    past = [q for q in d if q["r"] is not None]
    print("coefficienti Daily (tutto lo storico):", [round(x, 4) for x in bt.fit_logit(
        [PRICE(q) for q in past], [int(q["r"] > 0) for q in past], len(past) / 5 * .05 + 5)],
        "base", round(100 * sum(q["r"] > 0 for q in past) / len(past), 1))
    for tf, rows in (("W", w), ("D", d)):
        z = [q for q in rows if q["r"] is not None]
        print("base", tf, len(z), round(100 * sum(q["r"] > 0 for q in z) / len(z), 1))
    from collections import defaultdict
    g = defaultdict(list)
    for q in past:
        g[(q["structure"], q["momentum"])].append(q["r"] > 0)
    print({k: (len(x), round(100 * sum(x) / len(x))) for k, x in sorted(g.items())})


if __name__ == "__main__":
    main()
