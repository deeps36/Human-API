"""python -m human_api.evals [--extractor heuristic|claude] [--save-db URL] [--check]"""

from __future__ import annotations

import argparse
import json
import sys

from human_api.config import Settings
from human_api.evals.runner import RESULTS, evaluate, save_to_db
from human_api.extraction.factory import build_extractor


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m human_api.evals")
    parser.add_argument("--extractor", choices=["heuristic", "claude"], default="heuristic")
    parser.add_argument("--save-db", metavar="URL", help="also store the run in this database")
    parser.add_argument("--out", default=str(RESULTS / "latest.json"))
    parser.add_argument("--check", action="store_true", help="exit 1 if a floor is missed")
    args = parser.parse_args()

    settings = Settings(llm_provider=args.extractor)
    extractor = build_extractor(settings)
    name = args.extractor if args.extractor == "heuristic" else f"claude:{settings.claude_model}"
    report = evaluate(extractor, name, settings)

    out = RESULTS.__class__(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    if args.save_db:
        save_to_db(report, args.save_db)

    width = max(len(k) for k in report["metrics"])
    for name_, value in report["metrics"].items():
        floor = report["floors"].get(name_)
        bound = "" if floor is None else f"  (limit {floor})"
        print(f"{name_:<{width}}  {value}{bound}")
    print(json.dumps(report["details"]["duplicate_threshold"]))
    for failure in report["details"]["failures"]:
        print("FAIL", failure)
    print(f"wrote {out}")
    return 1 if args.check and not report["passed"] else 0


if __name__ == "__main__":
    sys.exit(main())
