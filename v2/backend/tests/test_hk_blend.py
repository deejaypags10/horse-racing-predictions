from itertools import permutations

from edge import hk_blend as hb
from edge import hk_backtest as bt


def test_market_and_blend_sum_to_one():
    m = hb.market({1: 2.5, 2: 5, 3: 10, 4: 20})
    assert abs(sum(m.values()) - 1) < 1e-9 and m[1] > m[2] > m[3] > m[4]
    p = hb.blend(m, {3: 6.0}, 0.5)
    assert abs(sum(p.values()) - 1) < 1e-9 and p[3] > m[3]


def test_discounted_orders_are_coherent_and_flatter():
    p = hb.market({1: 1.5, 2: 4, 3: 8, 4: 12, 5: 20, 6: 33})
    om, plain = hb.OrderModel(p), hb.OrderModel(p, 1.0, 1.0)
    assert abs(sum(om(*t) for t in permutations(p, 3)) - 1) < 1e-9
    # the favourite runs 3rd less often than plain Harville says; the outsider more often
    third = lambda m, h: sum(m(a, b, h) for a in p for b in p if len({a, b, h}) == 3)
    assert third(om, 1) < third(plain, 1) and third(om, 6) > third(plain, 6)


def test_tickets_nest_respect_caps_and_rules():
    p = hb.market({n: o for n, o in zip(range(1, 13), (3, 4, 5, 7, 8, 10, 12, 14, 16, 20, 25, 33))})
    for cap, t in zip(hb.COST_CAPS, hb.nested_tickets(p, fade=[2], force_under=[11])):
        l1, l2, l3 = map(set, t.legs)
        assert l1 <= l2 <= l3 and len(l1) >= 2 and 2 not in l3 and 11 in l2
        assert hb.MIN_COMBOS <= t.combos and t.cost <= cap


def test_backtest_data_loads():
    races, div = bt.load()
    assert len(races) == 48 and all(len(set(bt.finish(rs))) == 3 for rs in races.values())
    assert len(div) >= 40
