"""Hong Kong race-day blend: market + capper points -> win chances -> nested trifecta tickets.

This replaces the per-meeting ``blend.py`` copies used for Happy Valley on
2026-11-25, 12-02 and 12-09. The numbers below come from the 48-race backtest
in ``docs/HK_BACKTEST.md`` (``edge.hk_backtest``):

* Trifecta chances use a *discounted* Harville model. Plain Harville
  (each later place chosen in proportion to win chance) overrated favourites
  for 2nd and 3rd: the 3rd-place horse was ranked 7th or worse by our blend in
  17 of 48 races. Raising the win chances to ``LAM2`` / ``LAM3`` (< 1) for the
  2nd / 3rd legs flattens those legs and fitted the exact 1-2-3 better.
* Ticket search keeps DJ's rules (legs nest: every leg-1 horse is also in legs
  2 and 3, every leg-2 horse is in leg 3; at least 10 combinations; 20c base),
  and by default puts at least two horses on top.
* With the Racing Post morning forecast as the market, the capper weight stays
  at 50% (a 25-50% weight scored the same on the backtest). When live tote
  odds are supplied, use ``CAPPER_W_LIVE``: final tote odds beat every other
  source, and cappers added nothing on top of them.
"""
from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from typing import Iterable, Mapping, Sequence

LAM2 = 0.75
LAM3 = 0.6
CAPPER_W_FORECAST = 0.5
CAPPER_W_LIVE = 0.25
CAP_FLOOR = 0.4          # points every horse gets, so unpicked runners keep a chance
BASE = 0.20              # dollars per trifecta combination
MIN_COMBOS = 10          # DJ's account minimum per ticket
COST_CAPS = (5.0, 12.0, 20.0)


def market(odds_to_one: Mapping[int, float]) -> dict[int, float]:
    """De-vigged chances from odds-to-1 (Racing Post forecast, or tote odds minus 1)."""
    raw = {n: 1.0 / (o + 1.0) for n, o in odds_to_one.items()}
    s = sum(raw.values())
    return {n: v / s for n, v in raw.items()}


def ranked_points(picks: Sequence[int], scheme: Sequence[float] = (3, 2, 1, 1, 1),
                  bonus: Mapping[int, float] | None = None) -> dict[int, float]:
    """Points for one capper's ranked list (3-2-1-1-1 by default), plus any best-bet bonus."""
    out: dict[int, float] = {}
    for i, n in enumerate(picks):
        out[n] = out.get(n, 0.0) + (scheme[i] if i < len(scheme) else scheme[-1])
    for n, b in (bonus or {}).items():
        out[n] = out.get(n, 0.0) + b
    return out


def add_points(*tables: Mapping[int, float]) -> dict[int, float]:
    out: dict[int, float] = {}
    for t in tables:
        for n, v in t.items():
            out[n] = out.get(n, 0.0) + v
    return out


def blend(mkt: Mapping[int, float], cap_points: Mapping[int, float], capper_weight: float,
          floor: float = CAP_FLOOR) -> dict[int, float]:
    c = {n: cap_points.get(n, 0.0) + floor for n in mkt}
    s = sum(c.values())
    return {n: (1 - capper_weight) * mkt[n] + capper_weight * c[n] / s for n in mkt}


def _power(p: Mapping[int, float], lam: float) -> dict[int, float]:
    q = {n: v ** lam for n, v in p.items()}
    s = sum(q.values())
    return {n: v / s for n, v in q.items()}


class OrderModel:
    """P(a 1st, b 2nd, c 3rd) under Harville with discounted 2nd/3rd legs."""

    def __init__(self, p: Mapping[int, float], lam2: float = LAM2, lam3: float = LAM3):
        self.p1 = dict(p)
        self.p2 = _power(p, lam2)
        self.p3 = _power(p, lam3)

    def __call__(self, a: int, b: int, c: int) -> float:
        p1, p2, p3 = self.p1, self.p2, self.p3
        return p1[a] * p2[b] / (1 - p2[a]) * p3[c] / (1 - p3[a] - p3[b])

    def ticket(self, legs: Sequence[Sequence[int]]) -> tuple[int, float]:
        combos = [(a, b, c) for a in legs[0] for b in legs[1] for c in legs[2] if len({a, b, c}) == 3]
        return len(combos), sum(self(*t) for t in combos)


@dataclass
class Ticket:
    legs: tuple[tuple[int, ...], tuple[int, ...], tuple[int, ...]]
    combos: int
    hit: float

    @property
    def cost(self) -> float:
        return round(self.combos * BASE, 2)

    def __str__(self) -> str:
        legs = " / ".join(",".join(map(str, leg)) for leg in self.legs)
        return f"{legs}: {self.combos} combos ${self.cost:.2f} hit {self.hit * 100:.0f}%"


def _leg(order: list[int], k: int, must: Iterable[int]) -> list[int]:
    keep = list(dict.fromkeys(list(must) + order[:k]))
    return sorted(keep, key=order.index)


def nested_tickets(p: Mapping[int, float], caps: Sequence[float] = COST_CAPS, *, fade: Iterable[int] = (),
                   force_all: Sequence[int] = (), force_under: Sequence[int] = (), min_top: int = 2,
                   lam2: float = LAM2, lam3: float = LAM3) -> list[Ticket | None]:
    """Best nested ticket (highest hit chance) under each cost cap.

    ``force_all`` horses go in every leg; ``force_under`` horses go in legs 2 and 3
    (DJ's "all of a key capper's horses in every bet" rule). Faded horses never appear.
    """
    fade = set(fade)
    order = [n for n in sorted(p, key=lambda n: -p[n]) if n not in fade]
    model = OrderModel(p, lam2, lam3)
    out: list[Ticket | None] = []
    for cap in caps:
        best: Ticket | None = None
        for k1 in range(min_top, 7):
            for k2 in range(max(k1, 2), 9):
                for k3 in range(max(k2, 3), min(12, len(order)) + 1):
                    l1 = _leg(order, k1, force_all)
                    l2 = _leg(order, k2, set(l1) | set(force_under))
                    l3 = _leg(order, k3, set(l2))
                    n, hit = model.ticket((l1, l2, l3))
                    if n < MIN_COMBOS or n * BASE > cap + 1e-9:
                        continue
                    if best is None or hit > best.hit:
                        best = Ticket((tuple(l1), tuple(l2), tuple(l3)), n, hit)
        out.append(best)
    return out


@dataclass
class RaceBlend:
    chances: dict[int, float]
    market: dict[int, float]
    capper_weight: float
    tickets: list[Ticket | None]


def race(forecast: Mapping[int, float], cap_points: Mapping[int, float], *,
         live_odds: Mapping[int, float] | None = None, capper_weight: float | None = None,
         **ticket_kw) -> RaceBlend:
    """Blend one race. ``forecast`` and ``live_odds`` are odds-to-1 keyed by saddle number.

    Live odds, when given, replace the forecast as the market (scratched horses are
    dropped by leaving them out of ``live_odds``).
    """
    mkt = market(live_odds if live_odds else forecast)
    w = capper_weight if capper_weight is not None else (CAPPER_W_LIVE if live_odds else CAPPER_W_FORECAST)
    p = blend(mkt, cap_points, w)
    return RaceBlend(p, mkt, w, nested_tickets(p, **ticket_kw))


def _int_keys(d: Mapping) -> dict[int, float]:
    return {int(k): float(v) for k, v in d.items()}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="HK race-day blend from a JSON card (see docs/HK_BACKTEST.md).")
    ap.add_argument("card", help='JSON: {"races": {"3": {"forecast": {"1": 2.5}, "cappers": {"1": 10.9}, '
                                 '"live": {...}, "fade": [6], "force_all": [], "force_under": []}}}')
    ap.add_argument("races", nargs="*", type=int)
    a = ap.parse_args(argv)
    card = json.load(open(a.card))["races"]
    for r in a.races or sorted(map(int, card)):
        c = card[str(r)]
        rb = race(_int_keys(c["forecast"]), _int_keys(c.get("cappers", {})),
                  live_odds=_int_keys(c["live"]) if c.get("live") else None,
                  fade=c.get("fade", ()), force_all=c.get("force_all", ()), force_under=c.get("force_under", ()))
        print(f"R{r}  (capper weight {rb.capper_weight:.0%}, market = {'live tote' if c.get('live') else 'forecast'})")
        for n in sorted(rb.chances, key=lambda n: -rb.chances[n]):
            print(f"  #{n:<2} blend {rb.chances[n] * 100:4.1f}%  mkt {rb.market[n] * 100:4.1f}%  "
                  f"cap {c.get('cappers', {}).get(str(n), 0):>4}  fair {1 / rb.chances[n] - 1:5.1f}/1")
        for cap, t in zip(COST_CAPS, rb.tickets):
            print(f"  <= ${cap:g}: {t if t else '(no ticket under cap)'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
