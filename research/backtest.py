"""Walk-forward backtest of Overmind's factors (run by hand, never by the Action).

    python -m research.fetch_history
    python -m research.backtest

Rules that keep it honest:
- It calls the engine's own vote functions: what is tested is what the site shows.
- No look-ahead: at each candle close only data already PUBLISHED is visible
  (yields: next business day; broad dollar index: the following Monday; COT: Friday evening).
- Period split fixed in advance: "dev" to look at, "test" to confirm. H4 has only ~2 years.
- Results are compared with the base rate (gold rises more often than it falls), never with 50%.
- Overlapping horizons are not independent: t-statistics use Newey-West (lag = horizon - 1).
- Probabilities are refitted once a year on past, already closed outcomes only.

Not testable: the "event" factor (no free archive of past calendars).
"""
from __future__ import annotations

import json
import math
import time
from bisect import bisect_right
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timedelta, timezone

from engine import scoring, structure
from engine.run import HORIZON, ROOT
from engine.sources import TF_SECONDS

HISTORY = ROOT / "data" / "research" / "history.json"
REPORT = ROOT / "data" / "research" / "report.json"
WINDOW = 400
FACTORS = ("real_yields", "dollar", "fed", "cot", "structure", "momentum")
SPLIT = {"W": ("2009-01-01", "2018-01-01"), "D": ("2009-01-01", "2018-01-01"), "H4": ("2025-01-15", "2026-01-01")}


def ts(day: str) -> float:
    return datetime.strptime(day, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp()


def published(day: str, kind: str) -> float:
    d = datetime.strptime(day, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    if kind == "yield":
        d += timedelta(days={4: 3, 5: 2}.get(d.weekday(), 1))
    elif kind == "dollar":
        d += timedelta(days=7 - d.weekday())
    else:
        d += timedelta(days=3)
    return d.timestamp() + 22 * 3600


def rows_for(tf: str) -> list[dict]:
    data = json.loads(HISTORY.read_text(encoding="utf-8"))
    c, h = data["candles"][tf], HORIZON[tf]
    fred = {k: [tuple(x) for x in v] for k, v in data["fred"].items()}
    pub = {k: [published(d, "dollar" if k == "DTWEXBGS" else "yield") for d, _ in v] for k, v in fred.items()}
    cot, cot_pub = data["cot"], [published(r["date"], "cot") for r in data["cot"]]
    start, out = ts(SPLIT[tf][0]), []
    for i in range(60, len(c) - 1):                    # the last candle may still be forming
        if c[i]["t"] < start:
            continue
        now = c[i]["t"] + TF_SECONDS[tf]
        w = c[max(0, i - WINDOW + 1):i + 1]
        ms = structure.market_structure(w)
        ev = ms["events"][-1] if ms["events"] else None
        cl = [x["c"] for x in w]
        tfa = {"trend": ms["trend"], "last_event": ev and {**ev, "bars_ago": 0}, "price": cl[-1],
               "ema20": structure.ema(cl, 20)[-1], "ema50": structure.ema(cl, 50)[-1]}
        f = {k: v[max(0, bisect_right(pub[k], now) - 80):bisect_right(pub[k], now)] for k, v in fred.items()}
        n = bisect_right(cot_pub, now)
        res = scoring.score_tf(tf, tfa, f, scoring.cot_vote(cot[max(0, n - 170):n]))
        closed = i + h < len(c) - 1
        out.append({"t": c[i]["t"], "S": res["score"], "conf": res["confidence"], "bias": res["bias"],
                    "ev": f"{ev['type']}_{ev['dir']}" if ev else None,
                    "r": math.log(c[i + h]["c"] / c[i]["c"]) if closed else None,
                    **{x["id"]: x["vote"] or 0 for x in res["factors"]}})
    return out


# ---------------------------------------------------------------- statistics
def nw_t(x: list[float], lag: int) -> float:
    n = len(x)
    if n < 20:
        return 0.0
    m = sum(x) / n
    d = [v - m for v in x]
    var = sum(v * v for v in d) / n
    for k in range(1, lag + 1):
        var += 2 * (1 - k / (lag + 1)) * sum(d[i] * d[i - k] for i in range(k, n)) / n
    return m / math.sqrt(var / n) if var > 0 else 0.0


def edge(rows: list[dict], signal, h: int) -> dict:
    """Return of following the signal, in excess of the average drift of the same period."""
    mean = sum(r["r"] for r in rows) / len(rows)
    base = sum(r["r"] > 0 for r in rows) / len(rows)
    s = [(1 if v > 0 else -1 if v < 0 else 0) for v in map(signal, rows)]
    pnl = [k * (r["r"] - mean) for k, r in zip(s, rows)]
    act = [(k, r) for k, r in zip(s, rows) if k]
    if not act:
        return {"n": 0}
    exp = sum(base if k > 0 else 1 - base for k, _ in act) / len(act)
    return {"n": len(act), "hit": round(100 * sum((r["r"] > 0) == (k > 0) for k, r in act) / len(act), 1),
            "expected": round(100 * exp, 1), "bp": round(1e4 * sum(pnl) / len(act), 1), "t": round(nw_t(pnl, h - 1), 2)}


def fit_logit(X: list[list[float]], y: list[int], ridge: float) -> list[float]:
    """Ridge logistic regression by Newton steps; X has no intercept (never penalised)."""
    k = len(X[0]) + 1
    b = [0.0] * k
    for _ in range(12):
        g, H = [0.0] * k, [[0.0] * k for _ in range(k)]
        for xi, yi in zip(X, y):
            v = [1.0] + xi
            p = 1 / (1 + math.exp(-max(-30, min(30, sum(a * c for a, c in zip(b, v))))))
            w = p * (1 - p)
            for a in range(k):
                g[a] += (yi - p) * v[a]
                for c in range(a, k):
                    H[a][c] += w * v[a] * v[c]
        for a in range(k):
            for c in range(a):
                H[a][c] = H[c][a]
            if a:
                g[a] -= ridge * b[a]; H[a][a] += ridge
        M = [row[:] + [gv] for row, gv in zip(H, g)]
        for a in range(k):
            piv = max(range(a, k), key=lambda q: abs(M[q][a])); M[a], M[piv] = M[piv], M[a]
            for q in range(k):
                if q != a:
                    fct = M[q][a] / M[a][a]
                    M[q] = [u - fct * z for u, z in zip(M[q], M[a])]
        step = [M[a][k] / M[a][a] for a in range(k)]
        b = [u + s for u, s in zip(b, step)]
        if max(map(abs, step)) < 1e-6:
            break
    return b


def walk_forward(rows: list[dict], feats, tf: str, split: float) -> dict:
    """Out-of-sample probabilities, refitted yearly (H4: monthly); skill vs the past base rate."""
    h, sec = HORIZON[tf], TF_SECONDS[tf]
    every = (30 if tf == "H4" else 365) * 86400
    preds, b, base, next_fit = [], None, 0.5, split
    for r in rows:
        if r["t"] < split:
            continue
        if r["t"] >= next_fit:
            # embargo: only outcomes already known (1.6 = weekends and holidays inside the horizon)
            past = [q for q in rows if q["t"] + (h + 1) * sec * 1.6 <= r["t"]]
            y = [int(q["r"] > 0) for q in past]
            base = sum(y) / len(y)
            b = fit_logit([feats(q) for q in past], y, ridge=len(past) / h * 0.05 + 5)
            next_fit = r["t"] + every
        p = 1 / (1 + math.exp(-sum(a * c for a, c in zip(b, [1.0] + feats(r)))))
        preds.append((p, base, int(r["r"] > 0)))
    d = [(q - y) ** 2 - (p - y) ** 2 for p, q, y in preds]     # > 0: better than the base rate
    ref = sum((q - y) ** 2 for _, q, y in preds)
    lo = sorted(p for p, _, _ in preds)
    return {"n": len(preds), "skill_pct": round(100 * sum(d) / ref, 2), "t": round(nw_t(d, h - 1), 2),
            "p_range": [round(lo[len(lo) // 20] * 100), round(lo[-len(lo) // 20] * 100)]}


MODELS = {
    "punteggio attuale": lambda r: [r["S"]],
    "tutti i fattori": lambda r: [r[f] / 2 for f in FACTORS],
    "macro (media)": lambda r: [(r["real_yields"] + r["dollar"] + r["fed"]) / 6],
    "struttura + momentum": lambda r: [r["structure"] / 2, r["momentum"]],
    "cot": lambda r: [r["cot"] / 2],
}


def analyse(tf: str) -> dict:
    allrows = rows_for(tf)
    rows = [r for r in allrows if r["r"] is not None]
    h, cut = HORIZON[tf], ts(SPLIT[tf][1])
    out = {"tf": tf, "from": SPLIT[tf][0], "split": SPLIT[tf][1], "factors": {}, "confidence": {}, "breaks": {}, "models": {}}
    parts = {"dev": [r for r in rows if r["t"] < cut], "test": [r for r in rows if r["t"] >= cut], "all": rows}
    for name, part in parts.items():
        out[f"base_{name}"] = {"n": len(part), "up": round(100 * sum(r["r"] > 0 for r in part) / len(part), 1)}
        for f in FACTORS:
            out["factors"].setdefault(f, {})[name] = edge(part, lambda r, f=f: r[f], h)
        out["factors"].setdefault("BIAS", {})[name] = edge(
            part, lambda r: {"bullish": 1, "bearish": -1}.get(r["bias"], 0), h)
        for lo, hi in ((0, 40), (40, 60), (60, 80), (80, 101)):
            out["confidence"].setdefault(f"{lo}-{min(hi, 100)}", {})[name] = edge(
                part, lambda r, lo=lo, hi=hi: {"bullish": 1, "bearish": -1}.get(r["bias"], 0) if lo <= r["conf"] < hi else 0, h)
        for e in ("BOS_up", "CHoCH_up", "BOS_down", "CHoCH_down"):
            out["breaks"].setdefault(e, {})[name] = edge(
                part, lambda r, e=e: (1 if e.endswith("up") else -1) if r["ev"] == e else 0, h)
    for name, fx in MODELS.items():
        out["models"][name] = walk_forward(rows, fx, tf, cut)

    def corr(a, b):
        x, y = [r[a] for r in rows], [r[b] for r in rows]
        mx, my = sum(x) / len(x), sum(y) / len(y)
        sx, sy = math.sqrt(sum((v - mx) ** 2 for v in x)), math.sqrt(sum((v - my) ** 2 for v in y))
        return round(sum((u - mx) * (v - my) for u, v in zip(x, y)) / (sx * sy), 2) if sx and sy else 0.0
    out["corr"] = {f"{a}/{b}": corr(a, b) for a, b in
                   (("real_yields", "fed"), ("real_yields", "dollar"), ("fed", "dollar"), ("structure", "momentum"))}
    return out


def show(o: dict) -> None:
    fmt = lambda e: f"{e['n']:>5} {e['hit']:>5}% (att. {e['expected']:>4}%) {e['bp']:>+7}bp t={e['t']:>+5}" if e.get("n") else " " * 44
    print(f"\n===== {o['tf']}  dev {o['from']}..{o['split']} | test da {o['split']}  | base rialzo "
          f"dev {o['base_dev']['up']}% test {o['base_test']['up']}%")
    for sec in ("factors", "confidence", "breaks"):
        print(f"-- {sec}")
        for k, v in o[sec].items():
            print(f"{k:>12} | {fmt(v['dev'])} | {fmt(v['test'])}")
    print("-- modelli fuori campione (skill > 0 = meglio della sola frequenza storica)")
    for k, v in o["models"].items():
        print(f"{k:>22} | n={v['n']} skill {v['skill_pct']:+}% t={v['t']:+} prob {v['p_range']}")
    print("-- correlazioni", o["corr"])


def main() -> None:
    t0 = time.time()
    with ProcessPoolExecutor(3) as ex:
        res = list(ex.map(analyse, ("W", "D", "H4")))
    for o in res:
        show(o)
    REPORT.write_text(json.dumps({o["tf"]: o for o in res}, indent=1), encoding="utf-8")
    print(f"\n{time.time() - t0:.0f}s")


if __name__ == "__main__":
    main()
