r"""Formation matching's page from the command line (designs/formation_design.md):

    python -m src.report.formation data/*fut*.dem --roster roster.txt --side T --out dir [--expect rounds.txt]

Runs layer 3's formation matching (src/layer3_reads/playmatch/formation_result.py), adds the playback tracks of the
team's rounds and of the field rounds a type shows (play matching's track cache, src/report/playmatch.py), and writes
dir/formation_<side>.json and dir/formation_<side>.html; the Players view opens with the player cards
(src/layer3_reads/players/ct_cards.py and t_cards.py, src/report/ct_cards.py) and their player-position signs
(card_signs.py: the side's indicator search, minutes; `--no-signs` leaves them out). `--expect rounds.txt` (one round
key per line, "<demo stem>:<round>", e.g. rounds said to be one setup) prints their pairwise distances, how many share
a type at the page's lambda and what separates the others. `--formation-only`: the first version's weights (no
routes). `--analyst`: the analyst's page (the coach's has no average-linkage tab, no distance columns and no CT
setup-moment cards).
"""
from __future__ import annotations

import argparse
import json
import pickle
from pathlib import Path

from src import config
from src.layer3_reads.indicators.result import result as indicator_result
from src.layer3_reads.players import ct_cards, t_cards
from src.layer3_reads.players.card_signs import card_signs
from src.layer3_reads.players.setups import positions, players, roles
from src.layer3_reads.playmatch.formation_result import expect, result, type_at
from src.layer3_reads.playmatch.load import SIDES
from src.layer3_reads.playmatch.result import Stages, read_roster
from src.report.ct_cards import page_data
from src.report.formation_page import render
from src.report.playmatch import with_tracks


def player_panel(res: dict, pos: dict) -> dict:
    """The Players view: each player's record (setups.players, over the page's rounds) and each formation type's
    players at the page's lambda (setups.roles)."""
    keys = [p["key"] for p in res["plays"]]
    types = type_at(res)
    type_of = {keys[i]: t for t, x in enumerate(types) for i, _ in x["members"]}
    who = roles(pos["rounds"], keys, types)
    return {"lambda": res["lambda"], "players": players(pos["rounds"], keys, type_of),
            "roles": [{"size": len(t["members"]), "sw": res["plays"][t["medoid"]]["setup_words"], "players": w}
                      for t, w in zip(types, who)]}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m src.report.formation", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("demos", nargs="+", type=Path)
    ap.add_argument("--roster", type=Path, required=True, help="the team's steamids, comma or newline separated")
    ap.add_argument("--side", choices=SIDES, default="T")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--expect", nargs="+", type=Path, default=[], metavar="ROUNDS_TXT",
                    help="round keys, one per line: their distances, types and outliers are printed")
    ap.add_argument("--analyst", action="store_true",
                    help="the analyst's page: the average-linkage tab, the distance columns, the CT setup-moment cards")
    ap.add_argument("--no-signs", action="store_true",
                    help="no player-position signs on the cards (they run the side's indicator search, minutes)")
    ap.add_argument("--indicators", type=Path, metavar="PICKLE",
                    help="the side's indicator search as src.report.indicators --keep-result kept it, for the signs "
                         "(same demos, roster and side; else the search runs here)")
    ap.add_argument("--formation-only", action="store_true",
                    help="the formation-only weights (setup and sequence, no routes): FORMATION_HYBRID off")
    ap.add_argument("--name", help="the team's name in the result and page (default: read from the demos' names)")
    args = ap.parse_args(argv)
    if args.formation_only:
        config.FORMATION_HYBRID = False
    roster = read_roster(args.roster)
    stages = Stages()
    res = result(args.demos, roster, args.side, stages)
    if args.name:
        res["team"] = args.name
    for path in args.expect:
        keys = [k.strip() for k in path.read_text(encoding="utf-8").splitlines() if k.strip() and not k.startswith("#")]
        print(f"\n[formation] --expect {path}\n{expect(res, keys)}\n", flush=True)
    res["players"] = player_panel(res, positions(args.demos, roster, args.side))
    # the player cards (designs/formation_design.md sections 13-15) open the Players view, with their signs
    cards = (ct_cards if args.side == "CT" else t_cards).result(args.demos, roster)
    if not args.no_signs:
        kept = args.indicators if args.indicators and args.indicators.exists() else None
        ind = pickle.loads(kept.read_bytes()) if kept else indicator_result(args.demos, roster, args.side, stages)
        cards["signs"] = card_signs(ind, cards)
    res["cards"] = page_data(cards)
    stages.done("players")
    res = with_tracks(res, args.demos, roster)
    stages.done("tracks")
    page = render(res, analyst=args.analyst)
    stages.done("page")
    args.out.mkdir(parents=True, exist_ok=True)
    res["seconds"], res["stage_seconds"] = stages.total(), dict(stages.seconds)
    js, html = args.out / f"formation_{args.side}.json", args.out / f"formation_{args.side}.html"
    js.write_text(json.dumps({k: v for k, v in res.items() if k != "tracks"}, separators=(",", ":")), encoding="utf-8")
    html.write_text(page, encoding="utf-8")
    print(f"[formation] {len(res['plays'])} rounds, page {html.stat().st_size / 1e6:.1f} MB -> {html}")
    print(f"[formation] total {stages.total():.1f} s ({', '.join(f'{k} {v:.1f}' for k, v in stages.seconds.items())})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
