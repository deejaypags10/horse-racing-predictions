"""Backtest the CHV-style factors on the results archive (walk-forward).

``edge chv-backtest`` fits the form model on races before ``--test-from``,
then, for every held-out thoroughbred race with a complete field, computes
the CHV-style runner factors and reports, per angle, starters, win rate and
the flat $2 win-bet ROI using the archive's win payoffs.

What this can and cannot test: the archive has no reliable pre-race odds
(D-007), so W% here is the **form-only** model and AML/Value cannot be
backtested at scale. Grades are therefore graded on form-only W%, which is
weaker than the blended W% the app shows. ROI is against the final tote.
"""
from __future__ import annotations

import argparse
import json
import logging
import math
from collections import defaultdict
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

from .chv import assign_grades, fc_combo, is_green, runner_factors
from .features import PastRun, RaceContext, runner_features
from .history import load_archive

log = logging.getLogger(__name__)


def _payoffs(archive: Path) -> dict[str, float]:
    raw = pd.read_parquet(archive, columns=["race_id", "position", "win_payoff"])
    raw = raw[pd.to_numeric(raw["position"], errors="coerce") == 1]
    raw = raw[raw["win_payoff"].notna() & (raw["win_payoff"] > 2.0) & (raw["win_payoff"] < 2000)]
    return raw.groupby("race_id")["win_payoff"].first().astype(float).to_dict()


class _Tally:
    def __init__(self) -> None:
        self.n = 0
        self.wins = 0
        self.ret = 0.0
        self.bets = 0

    def add(self, won: bool, pay: float | None) -> None:
        self.n += 1
        self.wins += int(won)
        if pay is not None:          # only races with a known winner payoff count toward ROI
            self.bets += 1
            self.ret += pay if won else 0.0

    def row(self) -> dict:
        return {"starts": self.n, "win_pct": round(100 * self.wins / self.n, 1) if self.n else None,
                "roi_pct": round(100 * (self.ret / (2 * self.bets) - 1), 1) if self.bets else None}


def run(archive: Path, test_from: date, breed: str = "thoroughbred") -> dict:
    from .model.train import _subset, build_dataset, fit

    runs = load_archive(archive)
    ds = build_dataset(runs)
    models = fit(_subset(ds, ds.days < test_from))
    model = models[breed]
    pays = _payoffs(archive)

    tallies: dict[str, _Tally] = defaultdict(_Tally)
    calib: dict[str, list[float]] = defaultdict(list)
    hist: dict[str, list[PastRun]] = defaultdict(list)
    runs = runs.sort_values(["day", "race_id", "post"], kind="mergesort")
    for day, day_df in runs.groupby("day", sort=True):
        pending = []
        for race_id, r in day_df.groupby("race_id", sort=False):
            keys = r["key"].tolist()
            pos = r["position"].to_numpy()
            fs = int(r["field_size"].iloc[0])
            dist = r["dist_f"].iloc[0]
            dist = None if dist is None or (isinstance(dist, float) and math.isnan(dist)) else float(dist)
            purse = r["purse"].iloc[0]
            purse = None if purse is None or pd.isna(purse) else float(purse)
            surface, track = r["surface"].iloc[0], r["track"].iloc[0]
            for k, p, f in zip(keys, pos, r["favorite"].to_numpy()):
                pending.append((k, PastRun(day, track, surface, dist, purse, fs, int(p), bool(f))))
            if (day < test_from or r["breed"].iloc[0] != breed or len(r) != fs or fs < 4
                    or (pos == 1).sum() != 1 or len(set(keys)) != len(keys)):
                continue
            ctx = RaceContext(day, track, surface, dist, purse, fs)
            pasts = [hist[k][-20:] for k in keys]
            X = np.vstack([runner_features(p, ctx, None if pd.isna(pp) else int(pp))
                           for p, pp in zip(pasts, r["post"].to_numpy())])
            s = model.score(X)
            w = np.exp(s - s.max())
            w /= w.sum()
            facs = [runner_factors(p, ctx) for p in pasts]
            fcs = [list(f.fc) for f in facs]
            grades = assign_grades(list(w), ["C" if is_green(c) else None for c in fcs])
            pay = pays.get(race_id)
            won = pos == 1
            favs = r["favorite"].to_numpy()

            def best(vals):
                known = [v for v in vals if v is not None]
                if not known:
                    return set()
                m = max(known)
                return {i for i, v in enumerate(vals) if v is not None and v == m}

            top = {"W%": best(list(w)), "PFIG": best([f.pfig for f in facs]),
                   "BFIG": best([f.bfig for f in facs]), "FIT": best([f.fit for f in facs])}
            tallies["all starters"]
            for i in range(fs):
                ok = bool(won[i])
                tallies["all starters"].add(ok, pay)
                tallies[f"grade {grades[i]}"].add(ok, pay)
                calib[grades[i]].append(float(w[i]))
                if favs[i]:
                    tallies["betting favourite"].add(ok, pay)
                firsts = [name for name, idx in top.items() if i in idx]
                for name in firsts:
                    tallies[f"top {name}"].add(ok, pay)
                if len(firsts) >= 3:
                    tallies["top in 3+ of W%/PFIG/BFIG/FIT"].add(ok, pay)
                for code in fcs[i]:
                    tallies[f"FC has {code}"].add(ok, pay)
                if fcs[i]:
                    tallies[f"FC = {fc_combo(fcs[i])}"].add(ok, pay)
                if is_green(fcs[i]):
                    tallies["green FC combo"].add(ok, pay)
                if facs[i].fit <= 50 and facs[i].starts:
                    tallies["FIT <= 50 (poor fit)"].add(ok, pay)
        for k, run_ in pending:
            hist[k].append(run_)

    out = {name: t.row() for name, t in sorted(tallies.items()) if t.n >= 30}
    grade_model = {g: round(100 * float(np.mean(v)), 1) for g, v in calib.items()}
    return {"breed": breed, "test_from": str(test_from), "angles": out, "grade_mean_model_w_pct": grade_model}


def main(argv: list[str] | None = None) -> int:
    from .config import Settings

    st = Settings.load()
    ap = argparse.ArgumentParser(prog="edge chv-backtest", description=__doc__.splitlines()[0])
    ap.add_argument("--archive", type=Path, default=st.history_path)
    ap.add_argument("--test-from", default="2026-01-01")
    ap.add_argument("--breed", default="thoroughbred")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    res = run(args.archive, date.fromisoformat(args.test_from), args.breed)
    if args.json:
        print(json.dumps(res, indent=1))
        return 0
    print(f"CHV-style angles, {res['breed']}, held out from {res['test_from']} (flat $2 win ROI vs final tote)")
    print(f"{'angle':<34} {'starts':>7} {'win%':>6} {'ROI%':>7}")
    for name, row in res["angles"].items():
        print(f"{name:<34} {row['starts']:>7} {row['win_pct']!s:>6} {row['roi_pct']!s:>7}")
    print("mean model W% by grade:", res["grade_mean_model_w_pct"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


# --------------------------------------------------------------------------
# Value vs morning line on real cards (small sample, see docs/CHV.md)
# --------------------------------------------------------------------------

def _parse_results(path: Path) -> dict[tuple[str, str, int], dict]:
    out, cur = {}, None
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("@"):
            code, day = line[1:].split()
            cur = (code, day)
            continue
        rn, fin, pay, scr = [x.strip() for x in line.split("|")]
        out[(cur[0], cur[1], int(rn[1:]))] = {
            "finish": fin.split(">"), "win_pay": float(pay),
            "scratched": set() if scr == "-" else set(scr.split(",")),
        }
    return out


def validate_ml(results_path: Path, archive_dir: Path, history, model, value_pts: float = 5.0) -> dict:
    """Score TVG-captured cards against their morning lines and real results.

    Each strategy is a flat $2 win bet; ROI uses the actual win payout.
    W% (blend) is the app's model chance with the morning line as market;
    W% (form) is the form-only line, the closer analogue of CHV's
    market-independent "value odds line".
    """
    from .chv import race_report
    from .model.predict import predict_race
    from .sources.archive import ArchiveSource

    res = _parse_results(results_path)
    days = sorted({d for _, d, _ in res})
    tallies: dict[str, _Tally] = defaultdict(_Tally)
    ll = defaultdict(list)
    n_races = 0
    for day in days:
        src = ArchiveSource(archive_dir, replay_date=date.fromisoformat(day))
        for track in src.tracks(date.fromisoformat(day)):
            for race in src.card(track):
                r = res.get((track.code, day, race.number))
                if r is None or race.breed.value != "thoroughbred":
                    continue
                for rn in race.runners:
                    rn.live_odds = None                 # judge against the morning line only
                pred = predict_race(race, history, model, scratches=frozenset(r["scratched"]))
                if pred.market != "morning_line" or r["finish"][0] not in {i.key for i in pred.interests}:
                    continue
                n_races += 1
                rep = race_report(pred, history)
                winner = r["finish"][0]
                pay = r["win_pay"]
                by = {i.key: i for i in pred.interests}
                ll["morning line"].append(-math.log(by[winner].p_market))
                ll["model blend"].append(-math.log(by[winner].p_model))
                ll["form only"].append(-math.log(by[winner].p_form))
                fav = max(pred.interests, key=lambda i: i.p_market)
                top = max(pred.interests, key=lambda i: i.p_model)
                ftop = max(pred.interests, key=lambda i: i.p_form)
                tallies["ML favourite"].add(fav.key == winner, pay)
                tallies["model top W% (blend)"].add(top.key == winner, pay)
                tallies["form-only top pick"].add(ftop.key == winner, pay)
                for cr in rep.runners:
                    won = cr.key == winner
                    tallies["all starters"].add(won, pay)
                    tallies[f"grade {cr.grade}"].add(won, pay)
                    if cr.val_blend is not None and cr.val_blend >= value_pts:
                        tallies[f"VAL >= +{value_pts:g} (blend W%)"].add(won, pay)
                    if cr.val is not None and cr.val >= value_pts:
                        tallies[f"VAL >= +{value_pts:g} (form line, as shipped)"].add(won, pay)
                    if cr.key in rep.value_plays:
                        tallies["bottom-line value play"].add(won, pay)
                    if len(cr.firsts) >= 3:
                        tallies["top in 3+ factors"].add(won, pay)
                    if cr.aml_rank and cr.aml_rank > 3 and cr.val is not None and cr.val > 0:
                        tallies["outside ML top 3, VAL > 0"].add(won, pay)
    return {
        "races": n_races,
        "log_loss": {k: round(float(np.mean(v)), 4) for k, v in ll.items()},
        "angles": {k: t.row() for k, t in sorted(tallies.items())},
    }


def main_ml(argv: list[str] | None = None) -> int:
    from .config import Settings
    from .history import History
    from .model.logit import FormModel

    st = Settings.load()
    ap = argparse.ArgumentParser(prog="edge chv-validate-ml")
    ap.add_argument("--results", type=Path,
                    default=Path(__file__).resolve().parents[2] / "docs" / "chv" / "hrn_results_2026-05.txt")
    ap.add_argument("--value-pts", type=float, default=5.0)
    args = ap.parse_args(argv)
    res = validate_ml(args.results, st.archive_dir, History.from_sources(st.history_path),
                      FormModel.load(st.model_path), args.value_pts)
    print(f"{res['races']} races, flat $2 win bets vs actual payouts; log loss on the winner:", res["log_loss"])
    print(f"{'angle':<34} {'starts':>7} {'win%':>6} {'ROI%':>7}")
    for name, row in res["angles"].items():
        print(f"{name:<34} {row['starts']:>7} {row['win_pct']!s:>6} {row['roi_pct']!s:>7}")
    return 0
