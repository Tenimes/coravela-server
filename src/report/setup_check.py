r"""The setup cross-check (src/layer3_reads/setup_check/) as files and a page:

  python -m src.report.setup_check data/*fut*.dem --roster r.txt --formation dir/formation_T.json
         [--plans plan_changes_T.json] --out dir [--team FUT] [--no-page]

-> dir/setup_check_T.json (counts, every round), dir/setup_check_T.txt (the disagreement list) and
dir/setup_check_T.html (src/report/setup_check_page.py)."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from src.layer3_reads.setup_check.result import result, text


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("demos", nargs="+", type=Path)
    ap.add_argument("--roster", type=Path, required=True)
    ap.add_argument("--formation", type=Path, required=True)
    ap.add_argument("--plans", type=Path)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--team", default="FUT")
    ap.add_argument("--no-page", action="store_true")
    a = ap.parse_args(argv)
    roster = set(a.roster.read_text(encoding="utf-8").split())
    fres = json.loads(a.formation.read_text(encoding="utf-8"))
    plans = json.loads(a.plans.read_text(encoding="utf-8")) if a.plans else None
    res = result(a.demos, roster, fres, plans)
    a.out.mkdir(parents=True, exist_ok=True)
    (a.out / "setup_check_T.json").write_text(json.dumps(res, indent=1), encoding="utf-8")
    (a.out / "setup_check_T.txt").write_text(text(res), encoding="utf-8")
    print(json.dumps(res["counts"], indent=1))
    if not a.no_page:
        from src.report.setup_check_page import write_page
        print(f"[setup_check] page -> {write_page(res, a.out / 'setup_check_T.html', a.team)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
