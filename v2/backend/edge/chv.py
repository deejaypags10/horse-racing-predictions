"""CHV-style handicapping factors (a free-data recreation of Charting Horse Value).

Charting Horse Value (chartinghorsevalue.com) is a paid US thoroughbred
service. Its public pages (glossary, CHV Insights blog, Races of the Day)
describe *what* its report shows but not the formulas. This module rebuilds
the parts we can from the data Equine Edge has (finishing positions, class
by purse, surface, distance, dates, morning line), and says plainly which
parts are documented by CHV and which are our inference. See
``docs/CHV.md`` for sources and the backtest.

Two layers:

* :func:`runner_factors` — pure function of a horse's past runs and today's
  race (same cutoff rule as :mod:`edge.features`): performance figure
  (PFIG), best figure (BFIG), distance/surface fit (FIT) and form-cycle
  codes (FC). ``features.runner_features`` feeds a few of these to the form
  model, so they are trained, not hand-weighted.
* :func:`race_report` — race-level view on top of a :class:`RacePrediction`:
  adjusted morning line (AML), Value (VAL), letter grade (GRD), wagering
  confidence (CONF), horizontal score (HxS), single score (1xS), key-factor
  agreement and a bottom line.

Not available from free data, so never shown as numbers: early/late speed
and Energy (need running-line calls or speed figures), Fitness Workout
Rating (needs workouts), Trainer-Jockey Rating and the ``tj`` code (need
trainer/jockey results history), claim codes C1–C3 (need claim records).
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from .odds import fair_decimal

if TYPE_CHECKING:  # pragma: no cover
    from .features import PastRun, RaceContext
    from .history import History
    from .model.predict import RacePrediction

# --------------------------------------------------------------------------
# Runner level
# --------------------------------------------------------------------------

LAYOFF_DAYS = 90            # CHV glossary: layoff codes 1/2/3 are starts after 90+ days off (documented)
CLASS_DROP = 0.85           # inferred: today's purse ≤ 85% of last race's purse counts as a drop ("d")
ROUTE_F = 8.0               # sprint < 1 mile ≤ route (US convention)
FIG_BASE, FIG_SPREAD, FIG_CLASS = 60.0, 40.0, 10.0
FIT_PRIOR_STRENGTH = 3.0

# Green FC combinations listed by CHV ("Reading Form Cycles", 2026). Only
# combos built from codes we can compute are ever matched; the rest need
# claim or trainer/jockey data.
GREEN_COMBOS = ("1/3L/d", "1/C1", "1/C3", "2/tj", "C1/d", "C3/sr", "d/tj")


def _finish_score(position: int, field_size: int) -> float:
    from .features import finish_score
    return finish_score(position, field_size)


def run_figure(run: PastRun, today_purse: float | None) -> float:
    """Performance-figure proxy for one past run (inferred, not CHV's figure).

    CHV's PFIG/BFIG come from speed and pace figures we do not have. Ours is
    a class-adjusted finish: 60 + 40 × finish score (1 = won, 0 = last),
    plus 10 points per doubling of the purse the run was for relative to
    today's purse (capped at ±20). A win at today's class ≈ 100.
    """
    fig = FIG_BASE + FIG_SPREAD * _finish_score(run.position, run.field_size)
    if run.purse and run.purse > 0 and today_purse and today_purse > 0:
        fig += max(min(FIG_CLASS * math.log2(run.purse / today_purse), 20.0), -20.0)
    return fig


def _dist_cat(d: float | None) -> str | None:
    if d is None:
        return None
    return "route" if d >= ROUTE_F else "sprint"


def form_cycle(past: list[PastRun], ctx: RaceContext) -> list[str]:
    """CHV form-cycle codes we can compute, ordered like CHV prints them.

    Documented meanings (CHV glossary): 1L/2L/3L = 1st/2nd/3rd lifetime
    start; 1/2/3 = 1st/2nd/3rd start after a 90+ day layoff; d = dropping in
    class; sr = surface rebound (back to a preferred surface). Our
    "lifetime" means "in our history", which starts 2025-01-01, so L codes
    on older horses can be wrong; the report hides them for 4yo+ runners.
    """
    codes: list[str] = []
    n = len(past)
    days = [r.day for r in past] + [ctx.day]
    # layoff: which start back is today, counting from the last 90+ day gap
    for back in (1, 2, 3):
        i = len(days) - back            # index of the start that came off the layoff
        if i - 1 < 0:
            break
        if (days[i] - days[i - 1]).days >= LAYOFF_DAYS:
            codes.append(str(back))
            break
    if n < 3:
        codes.append(f"{n + 1}L")
    if past and ctx.purse and past[-1].purse and ctx.purse <= CLASS_DROP * past[-1].purse:
        codes.append("d")
    if past and past[-1].surface != ctx.surface:
        on = [_finish_score(r.position, r.field_size) for r in past if r.surface == ctx.surface]
        off = [_finish_score(r.position, r.field_size) for r in past if r.surface != ctx.surface]
        if on and off and sum(on) / len(on) - sum(off) / len(off) >= 0.15:
            codes.append("sr")
    return codes


def fc_combo(codes: list[str]) -> str:
    return "/".join(codes)


def is_green(codes: list[str]) -> bool:
    """Exact CHV green combination (only 1/3L/d is computable from our data)."""
    return fc_combo(codes) in GREEN_COMBOS


@dataclass(frozen=True, slots=True)
class RunnerFactors:
    pfig: float | None
    bfig: float | None
    fit: float
    fc: tuple[str, ...]
    starts: int


def runner_factors(past: list[PastRun], ctx: RaceContext) -> RunnerFactors:
    """PFIG, BFIG, FIT and FC for one runner. ``past`` is oldest → newest,
    strictly before ``ctx.day``."""
    fc = tuple(form_cycle(past, ctx))
    if not past:
        return RunnerFactors(None, None, 40.0, fc, 0)
    figs = [run_figure(r, ctx.purse) for r in past]
    last3 = figs[-3:][::-1]
    w = (0.5, 0.3, 0.2)[: len(last3)]
    pfig = sum(a * b for a, b in zip(w, last3)) / sum(w)

    cat = _dist_cat(ctx.dist_f)
    recent = list(zip(past[-10:], figs[-10:]))
    match = [f for r, f in recent if r.surface == ctx.surface and _dist_cat(r.dist_f) == cat]
    bfig = max(match) if match else max(f for _, f in recent) - 5.0

    # FIT: finish score (field-size neutral, 0.5 = mid-field) at today's
    # surface and sprint/route, shrunk toward the horse's overall level.
    scores = [_finish_score(r.position, r.field_size) for r in past]
    overall = (sum(scores) + 0.5 * 4.0) / (len(scores) + 4.0)
    m_scores = [sc for r, sc in zip(past, scores) if r.surface == ctx.surface and _dist_cat(r.dist_f) == cat]
    r_match = (sum(m_scores) + overall * FIT_PRIOR_STRENGTH) / (len(m_scores) + FIT_PRIOR_STRENGTH)
    fit = 50.0 + 120.0 * (r_match - 0.5) - (0.0 if m_scores else 10.0)
    return RunnerFactors(round(pfig, 1), round(bfig, 1), round(max(0.0, min(100.0, fit)), 1), fc, len(past))


# --------------------------------------------------------------------------
# Race level
# --------------------------------------------------------------------------

# Letter grades. CHV documents the realised win rate per grade (K 47%, A 33%,
# B 19%, C 10%, X 5% over 69,164 starts) and that X targets about 20% of the
# field. The cut-offs below are inferred so each band's mean lands near those
# rates.
GRADE_CUTS = (("K", 0.40), ("A", 0.25), ("B", 0.14), ("C", 0.07))
X_SHARE = 0.20
VALUE_SUFFIX_PTS = 5.0       # inferred: VAL ≥ +5 pts earns the "v" suffix
VALUE_PLAY_PTS = 5.0         # bottom-line value play threshold (inferred)
_GRADE_ORDER = "KABCX"


@dataclass
class ChvRunner:
    key: str
    name: str
    w_pct: float                       # W%: model win chance (0..100)
    fair: float | None                 # fair decimal odds = 1 / W
    ml: str | None                     # morning line as printed
    aml_pct: float | None              # AML: morning line de-vigged over runners still in
    aml_rank: int | None
    val: float | None                  # VAL: value-line % − AML% (points); value line = form-only W%
    form_pct: float = 0.0              # the market-independent "value odds line" as a % chance
    val_blend: float | None = None     # W% (blend) − AML%: smaller, because W% already leans on the market
    grade: str = "X"
    suffix: str = ""
    pfig: float | None = None
    bfig: float | None = None
    fit: float = 40.0
    fc: str = ""
    green: bool = False
    firsts: list[str] = field(default_factory=list)   # factors this runner ranks 1st in
    rank: int = 0


@dataclass
class ChvRace:
    race_id: str
    conf: float                        # 0..5, higher = clearer race
    pace: None = None                  # needs running-line data; always None
    hxs: float | None = None           # 0..5 horizontal (beat-the-favourite) suitability
    one_xs: float | None = None        # 0..5 single suitability
    runners: list[ChvRunner] = field(default_factory=list)
    key_horse: str | None = None
    value_plays: list[str] = field(default_factory=list)
    agreement: list[str] = field(default_factory=list)   # ranked 1st in ≥ 3 factors
    notes: list[str] = field(default_factory=list)


def _clamp(x: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, x))


def grade_for(w: float) -> str:
    for g, cut in GRADE_CUTS:
        if w >= cut:
            return g
    return "X"


def assign_grades(ws: list[float], floors: list[str | None] | None = None) -> list[str]:
    """Grade by W% band, then make the weakest ~20% of the field X (CHV:
    "X targets about 20% of a field"); ``floors`` lifts a runner to at least
    that grade (CHV "minimum upgrades", e.g. a green FC combo → C)."""
    grades = [grade_for(w) for w in ws]
    n_x = round(X_SHARE * len(ws))
    for idx in sorted(range(len(ws)), key=lambda i: ws[i])[:n_x]:
        if grades[idx] in ("C", "B"):
            grades[idx] = "X"
    if floors:
        for idx, f in enumerate(floors):
            if f and _GRADE_ORDER.index(grades[idx]) > _GRADE_ORDER.index(f):
                grades[idx] = f
    return grades


def confidence(ws: list[float], top_grade: str, top_val: float | None, *, maiden: bool, field_size: int,
               top_fit: float, top_evidence: str) -> float:
    """CONF 0..5 (inferred formula).

    Documented inputs (CHV, "What Wagering Confidence Says About Price"):
    the leading contender's grade, W%, Value and separation from the next
    horse, then marked down for maiden races, surface changes, large fields,
    weak distance/surface fit, uncertain form cycles and incomplete data.
    The weights are ours.
    """
    s = sorted(ws, reverse=True)
    top, gap = s[0], s[0] - (s[1] if len(s) > 1 else 0.0)
    score = 2.5 * _clamp((top - 0.12) / 0.38) + 1.5 * _clamp(gap / 0.25)
    score += {"K": 1.0, "A": 0.6, "B": 0.25}.get(top_grade, 0.0)
    if top_val is not None and top_val > 0:
        score += 0.3
    if maiden:
        score -= 0.6
    if field_size >= 12:
        score -= 0.5
    if top_fit <= 50:
        score -= 0.4
    if top_evidence in ("thin", "none"):
        score -= 0.6
    return round(_clamp(score, 0.0, 5.0), 1)


def horizontal_score(ws: list[float], amls: list[float | None], ml_dec: list[float | None]) -> float | None:
    """HxS 0..5 (inferred weights; inputs documented by CHV, "Stop Playing
    Every Daily Double"): favourite vulnerability (the ML favourite's W% and
    where it ranks), outsider strength (combined W% of the two strongest
    horses outside the top 3 on the AML) and their price (AML odds)."""
    priced = [i for i, a in enumerate(amls) if a is not None]
    if len(priced) < 5:
        return None
    by_aml = sorted(priced, key=lambda i: -amls[i])
    fav = by_aml[0]
    w_rank = sorted(range(len(ws)), key=lambda i: -ws[i]).index(fav) + 1
    vuln = _clamp(1.0 - ws[fav] / max(amls[fav], 1e-9)) * 0.7 + (0.3 if w_rank > 1 else 0.0)
    outs = sorted(by_aml[3:], key=lambda i: -ws[i])[:2]
    strength = _clamp(sum(ws[i] for i in outs) / 0.30)
    odds = [ml_dec[i] - 1.0 for i in outs if ml_dec[i]]
    price = _clamp((math.log(sum(odds) / len(odds)) - math.log(5.0)) / (math.log(20.0) - math.log(5.0))) if odds else 0.0
    return round(5.0 * (0.4 * vuln + 0.4 * strength + 0.2 * price), 1)


def single_score(ws: list[float]) -> float:
    """1xS 0..5 (inferred; CHV does not publish the inputs): how safely the
    top horse can be singled — its W% and its margin over the second."""
    s = sorted(ws, reverse=True)
    gap = s[0] - (s[1] if len(s) > 1 else 0.0)
    return round(5.0 * (0.6 * _clamp((s[0] - 0.20) / 0.35) + 0.4 * _clamp(gap / 0.25)), 1)


def race_report(pred: RacePrediction, history: History) -> ChvRace:
    """CHV-style race view built on an Equine Edge prediction.

    W% is the model's blended win chance (``p_model``), used for grades,
    CONF and the scores. AML is the morning line de-vigged over the runners
    still in the race — CHV's published example (Lukas Classic 2026: W%
    44.5, ML 6-1, Value +32.8) matches VAL = W% − de-vigged AML% to within a
    point for a typical 120-125% ML book, which is why we use that shape.

    VAL uses the **form-only** line, not the blend: CHV's W% is a "value
    odds line" built from past performances, independent of the morning
    line, and a blend that already contains the ML can't disagree with it
    much. On our May 2026 sample the form-line VAL was the only version with
    a positive return (docs/CHV.md). Runners with no history get no VAL.
    """
    from .features import RaceContext, breed_group, horse_key, normalise_surface
    from .odds import market_probabilities

    race = pred.race
    interests = pred.interests
    if not interests:
        return ChvRace(race.id, conf=0.0, notes=["no active runners"])

    ctx = RaceContext(day=race.card_date, track=race.track_code, surface=normalise_surface(race.surface),
                      dist_f=race.distance_furlongs, purse=race.purse, field_size=len(interests))
    bg = breed_group(race.breed.value, race.country)

    ml_dec = []
    for i in interests:
        ml = next((r.morning_line for r in i.runners if r.morning_line), None)
        ml_dec.append(ml.decimal if ml else None)
    aml = market_probabilities(ml_dec)
    aml_order = sorted([k for k, a in enumerate(aml) if a is not None], key=lambda k: -aml[k])

    ws = [i.p_model for i in interests]
    out: list[ChvRunner] = []
    floors: list[str | None] = []
    for k, i in enumerate(interests):
        lead = i.runners[0]
        past = history.past(horse_key(lead.name, bg), before=race.card_date)
        f = runner_factors(past, ctx)
        fc = list(f.fc)
        if lead.age and lead.age >= 4:       # our history can't see their debut
            fc = [c for c in fc if not c.endswith("L")]
        green = is_green(fc)
        floors.append("C" if green else None)
        ml = next((r.morning_line for r in i.runners if r.morning_line), None)
        out.append(ChvRunner(
            key=i.key, name=lead.name, w_pct=round(100 * i.p_model, 1), fair=fair_decimal(i.p_model),
            ml=ml.raw if ml else None,
            aml_pct=None if aml[k] is None else round(100 * aml[k], 1),
            aml_rank=aml_order.index(k) + 1 if aml[k] is not None else None,
            val=None if aml[k] is None or i.evidence == "none" else round(100 * (i.p_form - aml[k]), 1),
            form_pct=round(100 * i.p_form, 1),
            val_blend=None if aml[k] is None else round(100 * (i.p_model - aml[k]), 1),
            pfig=f.pfig, bfig=f.bfig, fit=f.fit, fc=fc_combo(fc), green=green,
        ))

    for r, g in zip(out, assign_grades(ws, floors)):
        r.grade = g
        sfx = ""
        if r.green:
            sfx += "g"
        if r.val is not None and r.val >= VALUE_SUFFIX_PTS:
            sfx += "v"
        r.suffix = sfx

    # key-factor agreement: who ranks 1st in each factor we have
    factors = {
        "W%": [r.w_pct for r in out],
        "PFIG": [r.pfig for r in out],
        "BFIG": [r.bfig for r in out],
        "FIT": [r.fit for r in out],
        "VAL": [r.val for r in out],
    }
    for name, vals in factors.items():
        known = [v for v in vals if v is not None]
        if not known:
            continue
        best = max(known)
        for r, v in zip(out, vals):
            if v is not None and v == best:
                r.firsts.append(name)
    for rank, r in enumerate(sorted(out, key=lambda x: -x.w_pct), start=1):
        r.rank = rank

    top = max(range(len(out)), key=lambda k: ws[k])
    maiden = "maiden" in (race.race_class or "").lower() or "maiden" in (race.race_name or "").lower()
    conf = confidence(ws, out[top].grade, out[top].val, maiden=maiden, field_size=len(out),
                      top_fit=out[top].fit, top_evidence=interests[top].evidence)
    rep = ChvRace(
        race_id=race.id, conf=conf, hxs=horizontal_score(ws, aml, ml_dec), one_xs=single_score(ws),
        runners=out, key_horse=out[top].key,
        value_plays=[r.key for r in sorted(out, key=lambda x: -(x.val or -99))
                     if r.val is not None and r.val >= VALUE_PLAY_PTS and r.grade in "KABC"],
        agreement=[r.key for r in out if len(r.firsts) >= 3],
    )
    if pred.market == "none":
        rep.notes.append("no morning line or odds: W% is form-only and AML/VAL are blank")
    if race.country != "USA":
        rep.notes.append("CHV is a US product; on non-US races the grades and scores are untested")
    return rep


def report_dict(rep: ChvRace) -> dict:
    return {
        "conf": rep.conf, "pace": rep.pace, "hxs": rep.hxs, "one_xs": rep.one_xs,
        "key_horse": rep.key_horse, "value_plays": rep.value_plays, "agreement": rep.agreement,
        "notes": rep.notes,
        "runners": [
            {"key": r.key, "name": r.name, "grade": r.grade + r.suffix, "w_pct": r.w_pct,
             "fair": None if r.fair is None else round(r.fair, 2), "ml": r.ml, "aml_pct": r.aml_pct,
             "aml_rank": r.aml_rank, "form_pct": r.form_pct, "val": r.val, "val_blend": r.val_blend, "pfig": r.pfig, "bfig": r.bfig, "fit": r.fit,
             "fc": r.fc, "green_fc": r.green, "firsts": r.firsts, "rank": r.rank}
            for r in sorted(rep.runners, key=lambda x: x.rank)
        ],
    }
