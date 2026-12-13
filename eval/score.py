#!/usr/bin/env python3
"""Score the project-09 finops roi dashboard eval v1 eval set.

Usage:
  python3 score.py --split dev|holdout|all [--model <ollama model>]
      [--project <project path>] [--endpoint http://127.0.0.1:11434]
      [--results <results json>]

Without --results, runs the split live (all kinds deterministic,
against the project code), saves the run record under runs/, then
scores it. With --results, re-scores the
recorded responses from scratch, never trusting the file's stored
verdicts (all cases are deterministic, so they re-run).

Exit code: 0 only if every case in the split passes. See EVAL.md for
the thresholds.

"""

import argparse
import json
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import checks  # noqa: E402

SET_PATH = HERE / "eval_set.json"
RUNS_DIR = HERE / "runs"
DEFAULT_PROJECT = "/home/jarvis/spark/fde-projects/project-09-finops-roi-dashboard"
DEFAULT_MODEL = "qwen4:latest"
DEFAULT_ENDPOINT = "http://127.0.0.1:11434"


def load_set():
    with open(SET_PATH, encoding="utf-8") as handle:
        return json.load(handle)


def run_split(cases, project, model, endpoint):
    results = []
    for case in cases:
        check = case["expected"].get("check")
        if check == "quant" and model is None:
            results.append({"id": case["id"], "kind": case["kind"],
                            "split": case["split"], "passed": False,
                            "detail": "quant case needs --model",
                            "record": {}})
            continue
        passed, detail, record = checks.run_case(
            project, case, model=model, endpoint=endpoint)
        results.append({"id": case["id"], "kind": case["kind"],
                        "split": case["split"], "passed": passed,
                        "detail": detail, "record": record})
    return results


def rescore_recorded(cases, recorded, project):
    """Re-score recorded responses. Quant: re-check the recorded text.
    Deterministic kinds: re-run (they are deterministic)."""
    by_id = {r["id"]: r for r in recorded}
    results = []
    for case in cases:
        rec = by_id.get(case["id"])
        if rec is None:
            results.append({"id": case["id"], "kind": case["kind"],
                            "split": case["split"], "passed": False,
                            "detail": "no recorded response", "record": {}})
            continue
        if case["expected"].get("check") == "quant":
            text = (rec.get("record") or {}).get("response", "")
            want = case["expected"]["expected_substring"]
            passed = want.lower() in text.lower()
            results.append({"id": case["id"], "kind": case["kind"],
                            "split": case["split"], "passed": passed,
                            "detail": ("ok" if passed else
                                       "recorded response %r lacks %r"
                                       % (text[:200], want)),
                            "record": rec.get("record", {})})
        else:
            passed, detail, record = checks.run_case(project, case)
            results.append({"id": case["id"], "kind": case["kind"],
                            "split": case["split"], "passed": passed,
                            "detail": detail, "record": record})
    return results


def summarize(results):
    kinds = {}
    for result in results:
        entry = kinds.setdefault(result["kind"], [0, 0])
        entry[1] += 1
        if result["passed"]:
            entry[0] += 1
    total_pass = sum(1 for r in results if r["passed"])
    return {"cases": len(results), "passed": total_pass,
            "by_kind": {k: {"passed": v[0], "total": v[1]}
                        for k, v in sorted(kinds.items())},
            "failed_ids": [r["id"] for r in results if not r["passed"]]}


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--split", choices=("dev", "holdout", "all"),
                        default="dev")
    parser.add_argument("--model", default=None)
    parser.add_argument("--project", default=DEFAULT_PROJECT)
    parser.add_argument("--endpoint", default=DEFAULT_ENDPOINT)
    parser.add_argument("--results", default=None)
    args = parser.parse_args(argv)

    data = load_set()
    cases = data["cases"]
    if args.split != "all":
        cases = [c for c in cases if c["split"] == args.split]
    model = args.model
    if model is None and any(c["expected"].get("check") == "quant"
                             for c in cases):
        model = DEFAULT_MODEL

    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H%M%SZ")
    if args.results:
        with open(args.results, encoding="utf-8") as handle:
            recorded = json.load(handle)
        rec_results = recorded.get("results", recorded)
        results = rescore_recorded(cases, rec_results, args.project)
        report = {"eval": data.get("version"),
                  "split": args.split, "model": model,
                  "rescored_from": args.results,
                  "results": results,
                  "summary": summarize(results)}
    else:
        results = run_split(cases, args.project, model, args.endpoint)
        report = {"eval": data.get("version"),
                  "split": args.split, "model": model,
                  "endpoint": args.endpoint,
                  "results": results,
                  "summary": summarize(results)}
        RUNS_DIR.mkdir(exist_ok=True)
        out_path = RUNS_DIR / ("%s-%s.json" % (stamp, args.split))
        with open(out_path, "w", encoding="utf-8") as handle:
            json.dump(report, handle, indent=2)
        print("run record: %s" % out_path)

    summary = report["summary"]
    print("split %s: %d/%d passed"
          % (args.split, summary["passed"], summary["cases"]))
    for kind, counts in sorted(summary["by_kind"].items()):
        print("  %s: %d/%d" % (kind, counts["passed"], counts["total"]))
    for result in results:
        if not result["passed"]:
            print("  FAIL %s: %s" % (result["id"], result["detail"]))
    return 0 if summary["passed"] == summary["cases"] else 1


if __name__ == "__main__":
    sys.exit(main())
