"""Backtest of our Hong Kong projections against results (docs/HK_BACKTEST.md).

Data in ``v2/hkjc/backtest/``:
  projections.csv  one row per runner we projected: Racing Post forecast (odds-to-1),
                   v2 form model, the chance we bet off ("final"), capper points,
                   finishing position and final tote odds (Racing Post SP)
  dividends.csv    tierce dividend per 1 unit staked (HKJC per HK$10 / 10, TwinSpires per $2 / 2)
  picks.csv        the trifecta tickets we recommended for the 50/50-blend meetings
  YYYY-MM-DD_XX.csv  full finishing orders with final odds, from racingpost.com results

Run: ``python -m edge.hk_backtest``.
"""
from __future__ import annotations

import collections
import csv
import math
from pathlib import Path

from . import hk_blend as hb

DIR = Path(__file__).resolve().parents[2] / "hkjc" / "backtest"


def load(dir_: Path = DIR):
    races: dict[tuple[str, int], list[dict]] = collections.defaultdict(list)
    for x in csv.DictReader(open(dir_ / "projections.csv")):
        if x["pos"] in ("NR", ""):
            continue
        for k in ("fc", "sp", "model", "final", "cap"):
            x[k] = float(x[k]) if x[k] not in ("", "None") else None
        x["pos"], x["no"] = int(x["pos"]), int(x["no"])
        races[(x["date"], int(x["race"]))].append(x)
    div = {(r["date"], int(r["race"])): float(r["tierce_per_unit"]) for r in csv.DictReader(open(dir_ / "dividends.csv"))}
    return dict(races), div


def probs(rs: list[dict], src: str, capper_weight: float | None = None) -> dict[int, float] | None:
    if src == "fc":
        return hb.market({x["no"]: x["fc"] for x in rs})
    if src == "sp":
        return hb.market({x["no"]: x["sp"] for x in rs})
    if src == "blend":   # today's hk_blend on the forecast + capper points we had
        return hb.blend(probs(rs, "fc"), {x["no"]: x["cap"] or 0 for x in rs},
                        hb.CAPPER_W_FORECAST if capper_weight is None else capper_weight)
    if rs[0][src] is None:
        return None
    s = sum(x[src] for x in rs)
    return {x["no"]: x[src] / s for x in rs}


def finish(rs: list[dict]) -> tuple[int, int, int]:
    by = {x["pos"]: x["no"] for x in rs}
    return by[1], by[2], by[3]


def dividend(key, rs, div) -> float:
    """Actual tierce per unit, else estimated from final odds (Harville, 25% take)."""
    if key in div:
        return div[key]
    p = probs(rs, "sp")
    a, b, c = finish(rs)
    return 0.75 / hb.OrderModel(p, 1.0, 1.0)(a, b, c)


def winner_logloss(races, src: str, keys) -> tuple[int, float]:
    ll = []
    for k in keys:
        p = probs(races[k], src)
        if p is not None:
            ll.append(-math.log(max(p[finish(races[k])[0]], 1e-4)))
    return len(ll), sum(ll) / max(len(ll), 1)


def order_logloss(races, src: str, lam2: float, lam3: float) -> float:
    ll = []
    for rs in races.values():
        p = probs(rs, src)
        if p is not None:
            ll.append(-math.log(hb.OrderModel(p, lam2, lam3)(*finish(rs))))
    return sum(ll) / len(ll)


def ticket_run(races, div, src: str, cap: float, lam2: float, lam3: float, min_top: int = 2):
    cost = ret = hits = 0.0
    for k, rs in races.items():
        p = probs(rs, src)
        if p is None:
            continue
        t = hb.nested_tickets(p, (cap,), min_top=min_top, lam2=lam2, lam3=lam3)[0]
        cost += t.cost
        a, b, c = finish(rs)
        if a in t.legs[0] and b in t.legs[1] and c in t.legs[2]:
            hits += 1
            ret += hb.BASE * dividend(k, rs, div)
    return cost, ret, int(hits)


def main() -> int:
    races, div = load()
    keys = sorted(races)
    eras = {"all": keys, "blend era (11-25..12-09)": [k for k in keys if k[0] >= "2026-11-25"]}
    names = {"fc": "Racing Post forecast", "model": "v2 form model", "final": "what we bet off",
             "blend": "hk_blend (forecast + cappers)", "sp": "final tote odds (hindsight)"}
    print(f"{len(keys)} races\n\nWinner log-loss (lower is better):")
    for era, ks in eras.items():
        for s, name in names.items():
            n, ll = winner_logloss(races, s, ks)
            if n:
                print(f"  {era:<26} {name:<32} n={n:<3} {ll:.3f}")
    print("\nExact 1-2-3 log-loss, plain vs discounted Harville (what we bet off):")
    for lam in ((1.0, 1.0), (0.81, 0.65), (hb.LAM2, hb.LAM3)):
        print(f"  lam2={lam[0]} lam3={lam[1]}: {order_logloss(races, 'final', *lam):.3f}")
    print("\nBest nested ticket under each cap, all races (what we bet off):")
    for cap in hb.COST_CAPS:
        for lam in ((1.0, 1.0), (hb.LAM2, hb.LAM3)):
            c, r, h = ticket_run(races, div, "final", cap, *lam)
            print(f"  <= ${cap:g} lam {lam[0]}/{lam[1]}: staked ${c:.0f} returned ${r:.0f} ROI {100 * (r / c - 1):+.0f}% hits {h}")
    print("\nTickets we recommended (blend era):")
    tc = tr = 0.0
    for row in csv.DictReader(open(DIR / "picks.csv")):
        k = (row["date"], int(row["race"]))
        legs = [[int(n) for n in leg.split(",")] for leg in row["ticket"].split("/")]
        legs = legs * 3 if len(legs) == 1 else legs
        n, _ = hb.OrderModel(probs(races[k], "fc")).ticket(legs)
        a, b, c = finish(races[k])
        hit = a in legs[0] and b in legs[1] and c in legs[2]
        r = hb.BASE * dividend(k, races[k], div) if hit else 0.0
        tc += n * hb.BASE
        tr += r
        print(f"  {k[0]} R{k[1]} {row['ticket']:<34} ${n * hb.BASE:5.2f}  {a}-{b}-{c}  {'HIT $%.2f' % r if hit else 'miss'}")
    print(f"  staked ${tc:.2f} returned ${tr:.2f} ROI {100 * (tr / tc - 1):+.0f}%")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
