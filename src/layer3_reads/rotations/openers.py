"""The map's opening utility (designs/t_rotations_design.md, the fake): the lineups both the scouted team and the field
throw in the first seconds of many T rounds (default_utility.opening_tokens), learned on all their T rounds of the
demos together, per map, so a fake never starts with them. Cached per demo set and roster
(output/.cache/openers_<hash>.json: every learned lineup of each map and the openers among them)."""
from __future__ import annotations

import hashlib
import json
import os
from dataclasses import asdict, dataclass
from pathlib import Path

from src import config
from src.data.view_geometry import CACHE_DIR
from src.layer2_round import default_utility, lineups
from src.layer2_round.demo_rounds import team_t_rounds
from src.layer2_round.geometry import nav_geometry
from src.layer2_round.lineups import Token, attach_throws, learn_tokens
from src.layer2_round.model import TRound
from src.layer2_round.tactical_map import load_tactical_map
from src.parsing.stamp import demo_stamp

_SOURCES = [Path(__file__), Path(default_utility.__file__), Path(lineups.__file__)]
_KNOBS = ("PLAY_FAKE_", "TACTICS_LINEUP_")


@dataclass(frozen=True)
class Openers:
    tokens: dict[str, Token]        # every lineup learned on the map (a throw joins the nearest of all of them)
    ids: frozenset[str]             # the opening utility among them

    def throws(self, rounds: list[TRound]) -> frozenset:
        """(thrower, throw t to 0.01 s) of each opener throw in these rounds: layer 2's staple convention."""
        if not self.ids:
            return frozenset()
        return frozenset((th.thrower, round(th.throw_t, 2)) for ths in attach_throws(rounds, self.tokens).values()
                         for th in ths if th.token in self.ids)

    def key(self) -> str:
        return hashlib.sha1(json.dumps([sorted(self.ids), sorted((k, asdict(v)) for k, v in self.tokens.items())],
                                       default=list).encode()).hexdigest()[:12]

    def as_dict(self) -> dict:
        return {"tokens": {k: asdict(v) for k, v in self.tokens.items()}, "ids": sorted(self.ids)}


def _of(d: dict) -> Openers:
    tokens = {k: Token(**(v | {"land_xy": tuple(v["land_xy"]), "throw_xy": tuple(v["throw_xy"])}))
              for k, v in d["tokens"].items()}
    return Openers(tokens, frozenset(d["ids"]))


def _compute(demos: list[Path], roster: set[str], theirs: dict[str, frozenset[str]]) -> dict:
    from src.pipeline import load_demo_bundle
    by_map: dict[str, tuple[list[TRound], list[TRound]]] = {}
    of: dict[str, str] = {}
    for d in demos:
        bundle = load_demo_bundle(d)
        geo = nav_geometry(load_tactical_map(bundle.map_name))
        team, field = by_map.setdefault(bundle.map_name, ([], []))
        team += team_t_rounds(bundle, roster, geo, tag=d.stem)
        field += team_t_rounds(bundle, set(theirs[d.stem]), geo, tag=d.stem)
        of[d.stem] = bundle.map_name
    maps = {}
    for name, (team, field) in by_map.items():
        tokens, throws = learn_tokens(team + field, load_tactical_map(name))
        maps[name] = Openers(tokens, frozenset(default_utility.opening_tokens(throws, [team, field]))).as_dict()
    return {"maps": maps, "demos": of}


def cache_key(demos: list[Path], roster: set[str]) -> str:
    h = hashlib.sha1(repr(sorted(demo_stamp(d) for d in demos)).encode())
    h.update(repr(sorted(roster)).encode())
    for src in _SOURCES:
        h.update(src.read_bytes())
    for name in sorted(vars(config)):
        if name.startswith(_KNOBS):
            h.update(f"{name}={getattr(config, name)!r}".encode())
    return h.hexdigest()[:12]


def map_openers(demos: list[Path], roster: set[str], theirs: dict[str, frozenset[str]]) -> dict[str, Openers]:
    """Demo stem -> its map's Openers, learned on the roster's and the field's (`theirs`: demo stem -> the other
    team) T rounds of every demo on that map."""
    demos = [Path(d) for d in demos]
    cache = CACHE_DIR / f"openers_{cache_key(demos, roster)}.json"
    out = None
    if cache.exists():
        try:
            out = json.loads(cache.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            out = None
    if out is None:
        out = _compute(demos, roster, theirs)
        cache.parent.mkdir(parents=True, exist_ok=True)
        tmp = cache.with_name(f"{cache.stem}.{os.getpid()}.tmp")
        tmp.write_text(json.dumps(out), encoding="utf-8")
        os.replace(tmp, cache)
    maps = {k: _of(v) for k, v in out["maps"].items()}
    return {stem: maps[m] for stem, m in out["demos"].items()}
