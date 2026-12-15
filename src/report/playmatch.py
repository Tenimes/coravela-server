r"""Play matching's review page from the command line (designs/play_match_design.md, section 4):

    python -m src.report.playmatch data/*fut*.dem --roster roster.txt --side T --out dir [--viewer folder]

Runs layer 3's play matching (src/layer3_reads/playmatch), adds the playback tracks of every round
of the team's plays (playmatch_tracks, so the player can load any round) and of the field rounds a group shows as
examples (field.py), and writes dir/playmatch_<side>.json and dir/playmatch_<side>.html. The page stays under
PAGE_MAX_BYTES: past it, only the best matches are listed (every round's track stays) (said on the console and in the result's `capped`).
`--viewer`: the coach viewer's folder relative to the page; each round then links into it at freeze end.
`--exclude-labels labels_T.json ...`: a fresh label set, sharing no pair of rounds with the files (label_set.py).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import pickle
from pathlib import Path

from src import config
from src.layer3_reads.playmatch.load import SIDES
from src.layer3_reads.playmatch.result import Stages, read_roster, result
from src.pipeline import load_demo_bundle
from src.report import playmatch_tracks
from src.report.playmatch_page import render
from src.viewer import pack
from src.parsing.stamp import demo_stamp

PAGE_MAX_BYTES = 15_000_000      # a page past this opens slowly on a laptop: the matches list is cut to the best


def with_tracks(res: dict, demos: list[Path], roster: set[str]) -> dict:
    """The result with `tracks`: every round of the team's plays and the field rounds shown as a group's examples
    (`field_rounds`, field.py; no other field round, to keep the page small), from each demo's track cache
    (`_demo_tracks`). A field round is drawn for the field: the side's players are the ones picked out."""
    field = res.get("field_rounds") or {}
    keys = {p["key"] for p in res["plays"]} | set(field)
    tracks: dict[str, dict] = {}
    for d in map(Path, demos):
        want = {k for k in keys if k.rsplit(":", 1)[0] == d.stem}
        if want:
            tracks |= _demo_tracks(d, want, roster)
    for k in field.keys() & tracks.keys():
        tracks[k] = for_field(tracks[k], res["side"], field[k])
    return res | {"tracks": tracks}


def for_field(track: dict, side: str, play: dict) -> dict:
    """A round track (drawn for the roster) redrawn for the field's play on `side`: that side's players picked out,
    its buy and result."""
    return track | {"side": side, "buy": play.get("buy"), "won": play.get("won"),
                    "players": [p | {"team": p["side"] == side} for p in track["players"]]}


def _demo_tracks(demo: Path, keys: set[str], roster: set[str]) -> dict[str, dict]:
    """The demo's round tracks for `keys`, kept under output/.cache keyed by the demo, the roster and the code that
    draws them; only rounds not kept yet load the demo (a warm rerun reads no demo)."""
    h = hashlib.sha1(f"{demo_stamp(demo)}|{sorted(roster)}|{config.BRIEF_TRACK_HZ}".encode())
    for src in (playmatch_tracks.__file__, pack.__file__):
        h.update(Path(src).read_bytes())
    cache = config.OUTPUT_DIR / ".cache" / f"playmatch_tracks_{demo.stem}_{h.hexdigest()[:12]}.pkl"
    kept: dict[str, dict] = {}
    if cache.exists():
        with open(cache, "rb") as f:
            kept = pickle.load(f)
    missing = keys - kept.keys()
    if missing:
        kept |= playmatch_tracks.tracks([load_demo_bundle(demo)], missing, roster)
        cache.parent.mkdir(parents=True, exist_ok=True)
        tmp = cache.with_name(f"{cache.stem}.{os.getpid()}.tmp")       # processes may write it at once
        with open(tmp, "wb") as f:
            pickle.dump(kept, f, protocol=pickle.HIGHEST_PROTOCOL)
        tmp.replace(cache)
    return {k: kept[k] for k in keys if k in kept}


def fit(res: dict, viewer: str | None) -> tuple[dict, str]:
    """(result, page) with the page under PAGE_MAX_BYTES: the listed matches cut to the best that fit (sorted best
    first; the plays, nodes and edges stay whole, so grouping is unchanged); every round's track is kept."""
    page = render(res, viewer)
    total = len(res["matches"])
    keep = total
    while len(page.encode("utf-8")) > PAGE_MAX_BYTES and keep > 1:
        keep = max(1, int(keep * PAGE_MAX_BYTES / len(page.encode("utf-8")) * 0.95))
        res = res | {"matches": res["matches"][:keep], "capped": {"listed": keep, "of": total, "max_bytes": PAGE_MAX_BYTES}}
        page = render(res, viewer)
    if keep < total:
        print(f"[playmatch] the page was over {PAGE_MAX_BYTES / 1e6:.0f} MB: listing the best {keep} of {total} "
              f"matches (S >= {res['matches'][-1]['S']:.2f})", flush=True)
    return res, page


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m src.report.playmatch", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("demos", nargs="+", type=Path)
    ap.add_argument("--roster", type=Path, required=True, help="the team's steamids, comma or newline separated")
    ap.add_argument("--side", choices=SIDES, default="T")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--exclude-labels", nargs="+", type=Path, default=[], metavar="LABELS_JSON",
                    help="label files already answered: the new label set shares no pair of rounds with them")
    ap.add_argument("--viewer", help="the coach viewer's folder, relative to the page")
    ap.add_argument("--name", help="the team's name in the result and page (default: read from the demos' names)")
    args = ap.parse_args(argv)
    roster = read_roster(args.roster)
    stages = Stages()
    res = with_tracks(result(args.demos, roster, args.side, stages, args.exclude_labels), args.demos, roster)
    if args.name:
        res["team"] = args.name
    stages.done("tracks")
    res, page = fit(res, args.viewer)
    stages.done("page")
    args.out.mkdir(parents=True, exist_ok=True)
    res |= {"seconds": stages.total(), "stage_seconds": dict(stages.seconds)}
    js, html = args.out / f"playmatch_{args.side}.json", args.out / f"playmatch_{args.side}.html"
    js.write_text(json.dumps(res, separators=(",", ":")), encoding="utf-8")
    html.write_text(page, encoding="utf-8")
    stages.done("write")
    print(f"[playmatch] {len(res['plays'])} rounds, {len(res['matches'])} matches listed, {len(res['nodes'])} plays in "
          f"rounds, {len(res['tracks'])} rounds "
          f"embedded; page {html.stat().st_size / 1e6:.1f} MB -> {html}")
    print(f"[playmatch] total {stages.total():.1f} s ({', '.join(f'{k} {v:.1f}' for k, v in stages.seconds.items())})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
