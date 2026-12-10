# Hong Kong backtest (48 races, 2026-10-28 to 2026-12-09)

Every race we projected: Sha Tin 10-28 (R1-9), Happy Valley 11-04 (R1-9),
11-11 (R1-9), 11-25 (R4-9), 12-02 (R4-9), 12-09 (R1-9). Full finishing orders
and final tote odds come from racingpost.com results; tierce dividends from
HKJC results pages (34 races) or DJ's TwinSpires screenshots, and are
estimated from final odds for 5 races where neither loaded (12-02 R6,
12-09 R3/R4/R7/R8). Data and the recommended tickets are in
`v2/hkjc/backtest/`. Rerun with `python -m edge.hk_backtest`.

48 races is a small sample and HV trifectas are lumpy, so ROI figures move
a lot with one or two races. Treat hit counts as the stronger signal.

## Findings

1. **Winners: the blend helped, the morning forecast is the weak link.**
   Winner log-loss: forecast 2.234, v2 form model 2.176 (27 races),
   what we bet off 2.199, final tote odds 2.125. In the 50/50 blend era the
   blend beat the forecast (2.130 vs 2.222), but final tote odds were better
   again (2.024; winner in the tote top 4 in 81% of races vs 67% for the
   forecast). Late money is the largest single gap.
2. **Capper weight: 25-50% all score the same** (2.240-2.258 log-loss);
   leave-one-meeting-out picks anywhere from 5% to 50%. No change made (DJ
   wants cappers weighted heavily). With final tote odds as the market, any
   capper weight made it worse (0% 2.122, 25% 2.127, 50% 2.170).
3. **Cappers' top picks win about as often as the forecast already says**
   (10 wins from 55 runners with 6+ capper points vs 9.4 implied). Best on
   a flat $1 win bet: xbosnipes −5% on 39 picks, Closing Angles −12% on 21.
   Smokin Joe: 1 win from 12 top picks (1.6 implied); 15 of his 36 horses
   ran top 3. Samples are too small to re-rank cappers.
4. **The real gap is 2nd and 3rd.** The 3rd-place horse was ranked 7th or
   worse by our blend in 17 of 48 races, the 2nd-place horse in 14. In 35 of
   48 races a top-3 finisher was ranked 6th or worse. Horses at 16/1+ on the
   forecast still ran top 3 14% of the time.
5. **Plain Harville was the cause on the ticket side.** The race-day
   `blend.py` scripts used plain Harville, which rates favourites too highly
   for 2nd and 3rd, so the ticket search kept choosing 4- and 5-horse boxes.
   A top-4 box hit 3 times in 48 races (−64% ROI). The repo's own
   `model/orders.py` already discounted the lower legs (0.81 / 0.65). Fitting
   on these races gives 0.70 / 0.50; we use 0.75 / 0.60 in between.
6. **Tickets we recommended (19 races, 11-25 to 12-09):** $200 staked,
   $298 returned (+49%), 5 hits; 3 of the 5 hits were 4- and 5-horse boxes
   at 11-25 and 12-02. 7 of the 14 misses were missing exactly one horse,
   most often the 3rd-place runner (and 12-09 R4 had all three, with the
   2nd-place horse only in leg 3).

## Changes

- `edge/hk_blend.py` replaces the per-meeting `blend.py` copies: forecast or
  live tote odds as the market, capper points, discounted Harville
  (`LAM2=0.75`, `LAM3=0.60`), nested ticket search under $5 / $12 / $20 with
  at least 2 horses on top, `fade`, `force_all` / `force_under` for a key
  capper's horses. `python -m edge.hk_blend card.json`.
- When live tote odds are given the capper weight drops to 25%.
- Best nested ticket under each cap, same 48 races, plain vs discounted:
  $5: −54% → +41% (5 → 7 hits); $12: +4% → +24% (12 → 15); $20: −29% → +59%
  (14 → 17). This is in-sample for the discount, so expect less.

## Next

- Get tote odds within ~5 minutes of post (screenshot or `edge hk-fetch`) and
  pass them as `live`: the biggest measured gain.
- Keep appending each meeting's results to `v2/hkjc/backtest/` and rerun;
  revisit the capper weights and the discount after ~100 races.
