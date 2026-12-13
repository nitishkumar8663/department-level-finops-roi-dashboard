# project-09 finops roi dashboard eval v1

Status: ADOPTED live 13 Dec 2026 on Nitish's go. Frozen 2026-12-11T21:07:42Z.
This is the live eval for this project. The frozen files are byte-identical
copies in eval/ (SHA-256 b746ba09e0cb081bc9bb8b024ac688f654301770e12ab5acaa02ba931d930e12);
the previous frozen eval is archived at eval/v1/EVAL.md.

Authored by Muse Ember 1.1 from written kind briefs, then verified by
hand and by executing the project code: every deterministic case was
run against the real code before freezing, every arithmetic answer
recomputed, every factual answer checked by a reader. Ember never
self-verifies.

## Composition (100 cases: 69 dev / 31 holdout)

| Kind | Cases | Dev | Hold | What it proves |
| spans | 20 | 14 | 6 | OTel span exporter scenarios |
| ledger | 20 | 14 | 6 | Cost-attribution ledger scenarios |
| power | 12 | 8 | 4 | Power readings and energy arithmetic |
| grader | 16 | 11 | 5 | P10 grader adapter scenarios |
| alerter | 16 | 11 | 5 | Silent-failure alerter scenarios |
| dashboard | 16 | 11 | 5 | Static HTML dashboard scenarios |
## Thresholds (written before any run)

- alerter: dev 1.0, holdout 1.0. deterministic: the threshold policy is exact code behaviour on every split
- dashboard: dev 1.0, holdout 1.0. deterministic: every HTML number is recomputed from the spans and baseline; no hardcoded values
- grader: dev 1.0, holdout 1.0. deterministic: P10 grades the same spans the same way every time; exact scores are the ones verified live on the box
- ledger: dev 1.0, holdout 1.0. deterministic: seq numbers, totals and the cost rule are exact; zero money strings allowed anywhere
- power: dev 1.0, holdout 1.0. deterministic: energy arithmetic is exact; live readings are floats in (0, 1000] on the box
- spans: dev 1.0, holdout 1.0. deterministic: id formats, parent links and round trip are exact properties of the exporter
Default rule: 100 percent on both splits for adoption. Every kind
in this set is deterministic, so every threshold is 1.0 on both
splits, written here before the run, never after a failure.

## Acceptance bar (checked on the dev split)

1. Every case passes against the project code at freeze time; a failure means a bad case or a code bug, investigated by hand, never tuned away.
2. No duplicate or near-duplicate cases (same input modulo whitespace and case).
3. No money string appears in any expected value; money-trap cases carry the money word in the input fixture only, to assert rejection, and never in an expected value (the cost rule governs ledger and dashboard outputs, and no output in this set may contain one).
4. Every grader exact-score case uses a score verified live on the box and listed in the grader brief; no exact score is asserted from reasoning alone.
5. Every dashboard number is recomputed from the spans (wall sums, energy = watts x seconds / 3600 rounded to 6 places, ratio = manual / agent rounded to 2); no number is copied from the README without recomputation.
## Scorer

score.py implements the framework CLI: `--split dev|holdout|all`,
exit 0 only if every case passes, run record written to runs/.
Deterministic kinds run against the project code in
`/home/jarvis/spark/fde-projects/project-09-finops-roi-dashboard` (spans against the OTel exporter, ledger against
the cost ledger, power against nvidia-smi and energy arithmetic,
grader through the P10 adapter, alerter against the threshold
policy, dashboard built from recorded spans). This set has no
live-model kind.

## Freeze procedure

1. Draft with generate.py (Ember generation + ground-truth
   verification + hand checks). 2. Freeze with generate.py --stage
   freeze (re-verifies the draft, assigns splits, assembles the
   files, writes FROZEN.md). 3. Holdout runs once per frozen version.
   A bad case found later is fixed in a new frozen version, never by
   editing the frozen set.
