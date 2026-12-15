"""A demo's metadata for the app: its map, rounds, date, and its two teams with their players and rounds won, read
from the parsed bundle (`load_demo_bundle`: the first read parses and caches the whole demo, which every builder
needs anyway; later reads come from the cache in about a second).

    python -m src.app.pipeline.intake data/a.dem --out meta.json

Teams are followed by their players, not by side or name: a round's side set joins the team it shares most players
with (the sides swap at the half), and the team is named by the clan name the game carried most often for it ("" when
the demo carries none). The date is the event's (config.EVENT_DATES by the file name's "<event>_" prefix), else None."""
from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path

from src import config


def demo_meta(bundle, path: Path) -> dict:
    """{file, stem, map, rounds, event, date, teams: [{name, wins, players: [{steamid, name, rounds}]}]}."""
    meta = bundle.meta
    if "knife_round" in meta.columns:
        meta = meta[~meta["knife_round"].astype(bool)]
    mv = bundle.mv[bundle.mv["round"].isin(meta["round"])]
    ids = mv["steamid"].astype(str)
    names = dict(zip(ids, mv["name"].astype(str))) if "name" in mv.columns else {}
    sides = {(r, s): set(g) for (r, s), g in ids.groupby([mv["round"], mv["side"]]) if s in ("T", "CT")}
    teams: list[dict] = []
    for _, row in meta.sort_values("round").iterrows():
        for side in ("T", "CT"):
            players = sides.get((row["round"], side), set())
            if players:
                _join(teams, players, str(row.get(f"team_{side}") or ""), row.get("winner_side") == side)
    teams.sort(key=lambda t: -sum(t["rounds"].values()))
    stem = path.stem
    event = stem.split("_", 1)[0] if "_" in stem else ""
    return {"file": path.name, "stem": stem, "map": bundle.map_name, "rounds": int(len(meta)), "event": event,
            "date": config.EVENT_DATES.get(event),
            "teams": [{"name": t["names"].most_common(1)[0][0] if t["names"] else "", "wins": t["wins"],
                       "players": [{"steamid": p, "name": names.get(p, p), "rounds": n} for p, n in t["rounds"].most_common()]}
                      for t in teams[:2]]}


def _join(teams: list[dict], players: set[str], clan: str, won: bool) -> None:
    """Add one round's side set to the team sharing most players with it (a new team when none does)."""
    best = max(teams, key=lambda t: len(players & set(t["rounds"])), default=None)
    if best is None or not players & set(best["rounds"]):
        best = {"rounds": Counter(), "names": Counter(), "wins": 0}
        teams.append(best)
    best["rounds"].update(players)
    if clan:
        best["names"][clan] += 1
    best["wins"] += int(won)


def cached(path: Path) -> bool:
    """The demo was parsed before (its cache is there): reading it takes seconds, not a minute (progress weights)."""
    from src.pipeline import CACHE_DIR, _cache_key
    try:
        return (CACHE_DIR / f"{_cache_key(path)}_mv.parquet").exists()
    except OSError:
        return False


def read(path: Path) -> dict:
    from src.pipeline import load_demo_bundle
    return demo_meta(load_demo_bundle(path), path)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m src.app.pipeline.intake", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("demo", type=Path)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args(argv)
    res = read(args.demo)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(res, indent=1), encoding="utf-8")
    print(f"[intake] {res['stem']}: {res['map']}, {res['rounds']} rounds, "
          f"{' vs '.join(t['name'] or '?' for t in res['teams'])}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
