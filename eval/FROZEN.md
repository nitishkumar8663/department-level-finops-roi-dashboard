# Freeze record - project-09 finops roi dashboard eval v1 (ADOPTED live)

Version: v1
Frozen: 2026-12-11T21:07:42Z
Cases: 100 (69 dev / 31 holdout)
SHA-256: b746ba09e0cb081bc9bb8b024ac688f654301770e12ab5acaa02ba931d930e12
Files hashed: eval_set.json, score.py, checks.py, EVAL.md
Method: evalkit freeze.compute_hash (SHA-256 over == name == + bytes + newline, in that order).
Pass threshold: all 100 cases pass (69 dev, 31 holdout); no partial credit.
Every kind in this set is deterministic, so every threshold is 1.0 on both splits.

## Status: ADOPTED live 13 Dec 2026

Adopted on Nitish's go of 13 Dec 2026 11:48 GMT, which approved both the
staged eval v1 freeze and the leak-rule gate call below. Parent commit
5ea771f. Local only, never pushed. The frozen files in this directory
(eval_set.json, score.py, checks.py, EVAL.md) are byte-identical copies
of the staged frozen set; the SHA above was recomputed over these live
copies after adoption and matches. The root EVAL.md is the adopted copy
of the staged EVAL.md with only its status header changed to the
adopted wording; the previous frozen eval (the root EVAL.md before
this adoption) is archived at eval/v1/EVAL.md.

## Per-file SHA-256 (frozen set, verified after adoption)

- eval_set.json: 8029bbb9b9b2a58177119930a21cdadfbde61d8e83249fc525f3ea7c5d32ad52
- score.py: 77826c1a6a4c27db672179fe4ba2958ee5cd54bcc41ebc4849dbed7643fa8dd4
- checks.py: 93cf4ae92734f7e642a5b49be9a401b36290bcf7276cdb8f535d3556c503385a
- EVAL.md: 093f1d3d1711712632bd96147562f0ddf7b9f4a686eef07267784cdba4397100

## Official runs

- Dev, staged: runs/2026-12-11T210748Z-dev.json, 69/69, exit 0.
  Per kind: spans 14/14, ledger 14/14, power 8/8, grader 11/11,
  alerter 11/11, dashboard 11/11.
- Holdout, adoption verdict: runs/2026-12-13T115040Z-holdout.json,
  31/31, exit 0. Per kind: spans 6/6, ledger 6/6, power 4/4,
  grader 5/5, alerter 5/5, dashboard 5/5. Zero failures. Run once,
  after Nitish accepted the dev result, as the frozen procedure
  requires. It is not re-run.
- Dev re-verification after the sweep fix: runs/2026-12-13T115702Z-dev.json,
  69/69, exit 0. The repo-sweep fix commit 1d7dd48 (12 Dec 2026,
  ledger seq race/lock) landed after the freeze and after the
  staged dev run, so the dev split was re-run against the adopted
  code to confirm the fix changed no asserted behaviour. It did
  not: 69/69, same per-kind counts as the staged dev run. The
  holdout above also ran against the adopted code.
- Unit suite re-run at adoption: `python3 -m unittest discover -s tests`,
  Ran 34 tests, OK.

## Unslop review (leak-rule gate call, NOT a PASS)

- Review: 11 Dec 2026, verdict FAIL, 4 findings, all rule "leak",
  all on the one internal box path
  `/home/jarvis/spark/fde-projects/project-09-finops-roi-dashboard`.
  Review file: team/unslop/reviews/2026-12-11T211615Z-repo-project-09.json.
  No re-review has run.
- Hand-verified 13 Dec 2026, finding by finding, against the flagged
  lines:
  - EVAL.md:47: the path is there, exactly as quoted. It is doc text
    naming where the project code lives.
  - score.py:34: `DEFAULT_PROJECT` is the path, exactly as quoted.
    It is the scorer's functional default: the path the scorer runs
    the project code from. Scrubbing it would break the default
    invocation, and the path is the on-box location of the code
    under test, not a secret, credential, or personal detail.
  - checks.py (model finding): the quoted text does NOT appear in
    checks.py. The finding misattributes EVAL.md:47 verbatim to
    checks.py. checks.py contains no absolute box path at all; its
    docstring states nothing there hard-codes box paths. This
    finding is false.
  - eval_set.json contains no absolute path of any kind.
  - No finding cites any other rule, secret, or personal detail.
- This is the accepted false-positive precedent from 9, 10 and 11 Dec:
  leak-only FAILs on internal box file paths that cannot be scrubbed.
  Nitish accepted it by gate call on 13 Dec 2026 11:48 GMT together
  with the staged eval v1 freeze. The adoption does not claim an
  Unslop PASS, and none is on file.

## How to run the adopted eval

From the eval directory (the scorer writes run records to runs/):

```bash
cd eval
python3 score.py --split dev
python3 score.py --split holdout
python3 score.py --split all
```

Exit 0 only if every case in the split passes. The holdout runs once
per frozen version and has already run for v1; do not re-run it. A bad
case found later is fixed in a new frozen version, never by editing
these files.

## Previous eval

The pre-adoption frozen eval (the root EVAL.md before this adoption,
123 lines, the hand-written case from before the code) is archived at
eval/v1/EVAL.md, byte-identical to the file at the parent commit
(verified by diff against `git show HEAD:.../EVAL.md`).
