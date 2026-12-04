# CHV-style factors: a free-data recreation of Charting Horse Value

[Charting Horse Value](https://www.chartinghorsevalue.com/) (CHV) is a paid
US thoroughbred handicapping service. Its reports (Handicap Report PDF,
CHVMODEL.xlsx, mobile app) are for members only; we used **only its free
public pages** (read 2026-12-04) and did not sign in. CHV is US-only, so
everything below is built and tested on US thoroughbred races.

Code: `backend/edge/chv.py` (factors and race report),
`backend/edge/chv_backtest.py` (tests), features in
`backend/edge/features.py`. Decisions: D-019, D-020.

## What CHV documents (public pages)

| CHV item | What the public pages say | Source |
|---|---|---|
| W% | Modeled win probability, "built from experience and form cycle"; the main factor. Calibrated across 11,058 races / 77,457 starters (weighted mean gap 0.39 pts). No formula. | Glossary; "The Probability Receipts" |
| "Value odds line" | "Advanced statistical models translate past performance information into a value odds line for each horse"; inputs: trainer angles, form cycle, pace figures, workouts, race conditions. | Home, About |
| AML | Morning line adjusted after scratches. Horses outside the AML top 3 are highlighted. | Glossary |
| VAL | Compares W% with AML; "higher is better". No formula. | Glossary; Saratoga articles |
| GRD | K/A/B/C/X: realised win rates K 47.0%, A 32.9%, B 19.4%, C 10.3%, X 5.2% (69,164 starts). X targets about 20% of a field. Grades re-flow after scratches; some angles set a minimum grade. | "CHV Letter Grades" |
| FC codes | 1L/2L/3L lifetime starts; 1/2/3 starts off a 90+ day layoff; C1/C2/C3 off a claim; tj profitable trainer/jockey; d class drop; sr surface rebound. Green combos: 1/3L/d, 1/C1, 1/C3, 2/tj, C1/d, C3/sr, d/tj. | Glossary; "Reading Form Cycles" |
| ES/LS/ENY | Early and late speed; Energy blends them by surface and distance; 5 points is a significant gap. | Glossary |
| PFIG/BFIG | Projected performance figure (class) and best possible figure for today's conditions. | Glossary |
| FWR, TJR, FIT | Workout fitness, trainer/jockey rating, distance/surface fit (≤ 50 shown pink). | Glossary |
| CONF | 0–5 race score from the leading contender's grade, W%, Value and separation, marked down for maidens, surface changes, large fields, weak fit, uncertain form, missing data. | "What Wagering Confidence Says About Price" |
| HxS / 1xS | 0–5 horizontal score from favourite vulnerability, the two strongest horses outside the AML top 3, and their prices; 1xS = suitability to single. | "Stop Playing Every Daily Double" |
| Factor agreement | Ranking 1st in 3 of the 9 factors (W%, PFIG, BFIG, ENY, ES, LS, TJR, FWR, VAL) is a screen they publish. | "When Key Factors Agree"; Saratoga results |

One worked number pins down Value: Races of the Day, Lukas Classic
(Churchill R10, 2026-09-26), #4 Banishing, W% 44.5, ML 6-1, Value +32.8. A
6-1 ML is 14.3% raw; at a typical 120–125% ML book it de-vigs to about 11.7%,
and 44.5 − 11.7 = 32.8. So **VAL ≈ W% − de-vigged AML%, in points** (inferred).

## What we built, and what is inferred

| Ours | How | Status |
|---|---|---|
| AML% | Morning line de-vigged over runners still in | Matches CHV's worked example (inferred) |
| W% | Equine Edge blended chance (form + market) | Ours, not CHV's model |
| Value line / VAL | Form-only chance − AML% (D-020) | Inferred definition; see test below |
| GRD | W% bands K ≥ 40, A ≥ 25, B ≥ 14, C ≥ 7, else X; weakest 20% of field → X; green FC combo floors at C; `v` suffix VAL ≥ +5, `g` green combo | Cut-offs inferred to reproduce CHV's published win rates |
| FC | 1/2/3 (90+ days), 1L/2L/3L (in our history, hidden for 4yo+), d (purse ≤ 85% of last), sr (last race off today's surface and better record on it) | Codes documented; d and sr thresholds inferred |
| PFIG | 60 + 40 × finish score + 10 per purse doubling vs today (±20), weighted last 3 | Proxy: no speed figures in free data |
| BFIG | Best figure in last 10 at today's surface and sprint/route (else best − 5) | Proxy |
| FIT | 0–100 from finish scores at today's surface/trip, shrunk; −10 if unproven | Proxy |
| CONF, HxS, 1xS | CHV's documented inputs, our weights | Inferred formulas |
| ES, LS, ENY, PACE, FWR, TJR, tj, C1–C3 | Left blank | Need running lines, workouts, trainer/jockey and claim history |

## Integration

* **Model features (trained):** PFIG, BFIG, FIT and the 2nd-off-layoff,
  class-drop and surface-rebound flags joined the form model. Walk-forward,
  fit before 2026-01-01, scored on 11,985 races to 2026-05-09: log loss
  1.8955 → **1.8820**, top pick 28.0% → **28.6%** (thoroughbred 1.916 →
  1.907). PFIG has the largest thoroughbred coefficient of any feature.
* **Report layer (read-only):** `edge chv --track CD-20260606 [--race N]
  [--json]` and the `chv` block in `GET /api/races/{id}`. It never changes a
  probability, so exotics and value flags are unaffected.

## Validation

### 1. Angles on 33,996 held-out US thoroughbred starters (`edge chv-backtest`)

W% here is form-only (the archive has no reliable pre-race odds, D-007).
Flat $2 win bets vs final tote; all starters −25.2%.

| Angle | Starts | Win % | ROI | CHV published |
|---|---:|---:|---:|---|
| Grade K | 206 | 42.2 | −20.1 | 47.0% win |
| Grade A | 1,985 | 31.3 | −13.9 | 32.9% |
| Grade B | 8,821 | 19.0 | −21.4 | 19.4% |
| Grade C | 13,743 | 9.9 | −27.0 | 10.3% |
| Grade X | 9,241 | 5.7 | −28.7 | 5.2% |
| Betting favourite | 4,284 | 37.1 | −18.1 | |
| Top W% | 4,279 | 26.6 | −18.1 | 33.0%, −21.7% |
| Top PFIG | 4,306 | 23.3 | −23.1 | 28.2% |
| Top in 3+ of W%/PFIG/BFIG/FIT | 2,029 | 28.3 | −20.7 | |
| FC 1/3L/d (green) | 167 | 14.4 | −25.9 | +43.4% |
| FC 1/2L/d | 213 | 16.0 | +24.3 | |
| FC d | 4,470 | 17.1 | −19.4 | |
| FC sr | 390 | 7.7 | −58.7 | |

The grade bands reproduce CHV's published win rates closely, but our form
model hands out far fewer K grades (0.6% of starters vs 4% at CHV) because
it is weaker without speed figures. CHV's green 1/3L/d angle did not
replicate (our "lifetime" starts only go back to 2025).

### 2. Value vs morning line on real cards (`edge chv-validate-ml`)

84 thoroughbred races from 11 recorded TVG cards (Charles Town, Evangeline,
Parx, Mountaineer, Penn, Prairie Meadows, Thistledown, 11–16 May 2026) with
results and $2 win payouts from free HorseRacingNation pages
(`docs/chv/hrn_results_2026-05.txt`). Form history ends 2026-05-09, so it
is fresh for these races.

| Strategy | Bets | Win % | ROI |
|---|---:|---:|---:|
| ML favourite | 84 | 28.6 | −39.7 |
| Model top W% (blend) | 84 | 28.6 | −37.7 |
| VAL ≥ +5, blend W% | 50 | 28.0 | −41.5 |
| **VAL ≥ +5, form line (shipped)** | 109 | 21.1 | **+23.5** |
| Bottom-line value plays | 70 | 27.1 | +15.8 |
| Outside ML top 3 with VAL > 0 | 267 | 8.2 | −15.2 |

Log loss on the winner: morning line 1.926, blend 1.891, form-only 1.878.
The ML favourite won 28.6%, in line with the 27% from the earlier
ml-vs-finish test.

**Caveat:** 84 races is small. One $56.80 winner supplies most of the
form-line profit; without it the ROI is about −2%. Treat VAL and the `v`
suffix as research flags until a larger sample (more HRN result pages for
the recorded cards, or live snapshots) confirms them.

## Sources (free pages)

- Glossary: https://www.chartinghorsevalue.com/glossary/
- Tutorial videos: https://www.chartinghorsevalue.com/tutorial/
- Races of the Day: https://www.chartinghorsevalue.com/races-of-the-day/
- About: https://www.chartinghorsevalue.com/about/
- Probability calibration: https://www.chartinghorsevalue.com/l/chv-probability-calibration/
- Letter grades: https://www.chartinghorsevalue.com/l/letter-grades/
- Key factors (1,482 races): https://www.chartinghorsevalue.com/l/key-factor-roi-in-horse/
- Form cycles: https://www.chartinghorsevalue.com/l/reading-form-cycles-what-chv-s-fc-combinations-reveal-about-readiness-and-value/
- FWR: https://www.chartinghorsevalue.com/l/fitness-work-out-rating-fwr/
- Trainer/jockey: https://www.chartinghorsevalue.com/l/trainer-jock-combination/
- Wagering confidence: https://www.chartinghorsevalue.com/l/what-wagering-confidence-says-about-price/
- Saratoga angles: https://www.chartinghorsevalue.com/l/profitable-angles-at-saratoga/
- Daily doubles / HxS: https://www.chartinghorsevalue.com/l/stop-playing-every-daily-double/
- Substack: https://chv23.substack.com/p/charting-horse-value , https://chv23.substack.com/p/saratoga-results-analysis
- HRN feature: https://amp.horseracingnation.com/news/Playing_Saratoga_with_Charting_Horse_Value_123
