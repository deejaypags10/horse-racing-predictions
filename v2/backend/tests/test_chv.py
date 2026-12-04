from datetime import date, timedelta

import numpy as np
import pytest

from edge.chv import (
    assign_grades,
    form_cycle,
    horizontal_score,
    is_green,
    race_report,
    report_dict,
    run_figure,
    runner_factors,
    single_score,
)
from edge.domain import Breed, Race, Runner
from edge.features import FEATURES, PastRun, RaceContext
from edge.history import History
from edge.model.logit import BreedModel, FormModel
from edge.model.predict import predict_race
from edge.odds import parse_odds

DAY = date(2026, 6, 6)


def _ctx(purse=30000.0, surface="dirt", dist=6.0):
    return RaceContext(DAY, "CD", surface, dist, purse, 8)


def _run(days_ago, pos=3, surface="dirt", dist=6.0, purse=30000.0):
    return PastRun(DAY - timedelta(days=days_ago), "CD", surface, dist, purse, 8, pos, False)


def test_layoff_and_lifetime_codes():
    # first start back after 120 days off, 3rd start in our history
    assert form_cycle([_run(200), _run(150)], _ctx()) == ["1", "3L"]
    # second start back: layoff between the last two runs
    assert form_cycle([_run(300), _run(30)], _ctx()) == ["2", "3L"]
    assert form_cycle([_run(300), _run(30), _run(10)], _ctx())[0] == "3"
    assert form_cycle([], _ctx()) == ["1L"]


def test_class_drop_and_surface_rebound():
    past = [_run(80, pos=1, surface="dirt"), _run(60, pos=1, surface="dirt"), _run(40, pos=8, surface="turf"),
            _run(20, pos=7, surface="turf", purse=60000.0)]
    codes = form_cycle(past, _ctx(purse=30000.0, surface="dirt"))
    assert "d" in codes and "sr" in codes


def test_green_combo_only_exact():
    assert is_green(["1", "3L", "d"])
    assert not is_green(["1", "3L"])
    assert not is_green(["1", "3L", "d", "sr"])


def test_figures_reward_wins_and_class():
    win_same = run_figure(_run(10, pos=1), 30000.0)
    win_cheaper = run_figure(_run(10, pos=1, purse=15000.0), 30000.0)
    last = run_figure(_run(10, pos=8), 30000.0)
    assert win_same == pytest.approx(100.0)
    assert win_cheaper == pytest.approx(90.0)
    assert last == pytest.approx(60.0)
    f = runner_factors([_run(30, pos=5), _run(10, pos=1)], _ctx())
    assert f.bfig >= f.pfig > 60
    assert 0 <= f.fit <= 100
    assert runner_factors([], _ctx()).pfig is None


def test_grades_bands_bottom_x_and_floor():
    ws = [0.45, 0.27, 0.15, 0.08, 0.05]
    assert assign_grades(ws) == ["K", "A", "B", "C", "X"]
    # the weakest ~20% become X even when their W% is in the C band
    assert assign_grades([0.2, 0.2, 0.2, 0.2, 0.1])[-1] == "X"
    # a floor (green FC combo) lifts an X to C
    assert assign_grades(ws, [None, None, None, None, "C"])[-1] == "C"


def test_scores_in_range():
    ws = [0.5, 0.2, 0.1, 0.08, 0.07, 0.05]
    assert 0 <= single_score(ws) <= 5
    assert single_score(ws) > single_score([0.2, 0.19, 0.18, 0.15, 0.15, 0.13])
    amls = [0.35, 0.2, 0.15, 0.12, 0.1, 0.08]
    dec = [2.5, 4.0, 5.0, 7.0, 9.0, 11.0]
    h = horizontal_score([0.15, 0.2, 0.15, 0.25, 0.15, 0.10], amls, dec)
    assert 0 <= h <= 5
    # a dominant favourite the model agrees with is a poor horizontal race
    assert horizontal_score([0.6, 0.1, 0.1, 0.1, 0.05, 0.05], amls, dec) < h
    assert horizontal_score(ws[:4], amls[:4], dec[:4]) is None


def _race():
    runners = [Runner(program=str(i), post=i, name=n, morning_line=parse_odds(p))
               for i, (n, p) in enumerate([("Midday Sun", "5-2"), ("Evening Star", "9-5"), ("Debut", "4-1"),
                                           ("Other", "10-1"), ("Another", "6-1")], start=1)]
    return Race(id="CD-20260606-2", track_id="CD-20260606", track_code="CD", track_name="Churchill Downs",
                breed=Breed.THOROUGHBRED, number=2, card_date=DAY, distance="6f", distance_furlongs=6.0,
                surface="Dirt", purse=30000.0, runners=runners, source="test")


def test_race_report_is_coherent(tiny_history_frame):
    k = len(FEATURES)
    coef = np.zeros(k)
    coef[FEATURES.index("form_last")] = 2.0
    model = FormModel({"thoroughbred": BreedModel(np.zeros(k), np.ones(k), coef)}, version="test")
    hist = History(tiny_history_frame)
    pred = predict_race(_race(), hist, model)
    rep = race_report(pred, hist)
    d = report_dict(rep)
    assert len(d["runners"]) == 5
    # AML is the de-vigged morning line: sums to 100 over runners still in
    assert sum(r["aml_pct"] for r in d["runners"]) == pytest.approx(100.0, abs=0.3)
    by = {r["key"]: r for r in d["runners"]}
    # no-history runners get no Value (the form line knows nothing about them)
    assert by["3"]["val"] is None and by["1"]["val"] is not None
    assert by["1"]["val"] == pytest.approx(by["1"]["form_pct"] - by["1"]["aml_pct"], abs=0.15)
    assert 0 <= d["conf"] <= 5
    assert d["key_horse"] == max(d["runners"], key=lambda r: r["w_pct"])["key"]
    assert d["pace"] is None
