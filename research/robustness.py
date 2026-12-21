"""Stress test of the only candidate the backtest left: the Daily price model.

    python -m research.robustness

1) nearby horizons, 2) year by year, 3) circular shifts: the same signals attached to the
wrong dates, to see how often luck alone gives a result this good when 5 models are tried.
"""
from __future__ import annotations

import random
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timezone

from engine import run
from research import backtest as bt

SHIFTS_PER_JOB, JOBS = 20, 6


def horizon_job(h: int) -> str:
    run.HORIZON["D"] = h                      # same dict object used by the backtest
    rows = [r for r in bt.rows_for("D") if r["r"] is not None]
    cut = bt.ts(bt.SPLIT["D"][1])
    out = [f"orizzonte {h:>2} giorni:"]
    for m in ("punteggio attuale", "struttura + momentum", "tutti i fattori"):
        w = bt.walk_forward(rows, bt.MODELS[m], "D", cut)
        out.append(f"{m} {w['skill_pct']:+}% (t={w['t']:+})")
    st = [bt.edge([r for r in rows if (r["t"] >= cut) == k], lambda r: r["structure"], h) for k in (False, True)]
    out.append(f"struttura dev {st[0]['bp']:+}bp t={st[0]['t']:+} / test {st[1]['bp']:+}bp t={st[1]['t']:+}")
    return "  ".join(out)


def years_job(_: int) -> str:
    rows = [r for r in bt.rows_for("D") if r["r"] is not None]
    by = {}
    for r in rows:
        by.setdefault(datetime.fromtimestamp(r["t"], timezone.utc).year, []).append(r)
    e = {y: bt.edge(v, lambda r: r["structure"], 5) for y, v in by.items()}
    return "struttura Daily, vantaggio per anno (bp): " + "  ".join(f"{y}:{v['bp']:+.0f}" for y, v in sorted(e.items()))


def shift_job(seed: int) -> list[float]:
    """Best skill among the 5 models when signals and outcomes are misaligned."""
    rnd = random.Random(seed)
    rows = [r for r in bt.rows_for("D") if r["r"] is not None]
    cut, n, best = bt.ts(bt.SPLIT["D"][1]), len(rows), []
    for _ in range(SHIFTS_PER_JOB):
        k = rnd.randrange(250, n - 250)
        fake = [{**r, "r": rows[(i + k) % n]["r"]} for i, r in enumerate(rows)]
        best.append(max(bt.walk_forward(fake, fx, "D", cut)["t"] for fx in bt.MODELS.values()))
    return best


def main() -> None:
    with ProcessPoolExecutor(6) as ex:
        hz = [ex.submit(horizon_job, h) for h in (1, 3, 5, 10, 20)]
        yr = ex.submit(years_job, 0)
        sh = [ex.submit(shift_job, s) for s in range(JOBS)]
        for f in hz + [yr]:
            print(f.result(), flush=True)
        t = [x for f in sh for x in f.result()]
    beat = sum(x >= 2.06 for x in t)
    print(f"date sbagliate: {beat} volte su {len(t)} il caso fa almeno altrettanto bene (t >= 2.06)")


if __name__ == "__main__":
    main()
