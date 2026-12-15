"""One side's formation matching from demos to the result (designs/formation_design.md, section 6), and the
acceptance check `expect` (a set of rounds said to be one setup: their distances, how many share a type, what
separates the others). The page and the playback tracks are the report's (src/report/formation.py)."""
from __future__ import annotations

import re

import dataclasses
from datetime import datetime
from pathlib import Path

import numpy as np

from src import config
from src.layer2_round.geometry import nav_geometry
from src.layer2_round.tactical_map import load_tactical_map
from src.layer3_reads.playmatch import formation as fm, formation_route as fr
from src.layer3_reads.playmatch.formation_setup import Moment, moments
from src.layer3_reads.playmatch.formation_types import default_lambda, describe, lambdas, linkage, prototypes, pseudo
from src.layer3_reads.playmatch.load import load
from src.layer3_reads.playmatch.model import Play
from src.layer3_reads.playmatch.result import Stages


@dataclasses.dataclass
class Read:
    """One round read as formations: per-player tokens, its setup and opening-end samples, the setup formation's
    code (every counted player at his area, the dead at their role's) and the sequence's codes; the players the setup
    counts, the dead's areas as a code (fm.split_row) and how many, each player's route to the setup."""
    tokens: np.ndarray
    setup_k: int
    end_k: int
    setup: int
    seq: list[int]
    setup_n: int = 0
    routes: tuple = ()
    setup_dead: int = 0
    died: int = 0


def read_play(play: Play, mom: Moment | None, areas: fm.Areas) -> Read:
    tok = fm.player_tokens(play, areas)
    hz = config.PLAYMATCH_HZ
    setup_t = mom.setup_t if mom else config.FORMATION_SETUP_FALLBACK_SEC
    end_t = mom.end_t if mom else min(config.FORMATION_SEQ_MAX_SEC, play.t1)
    k = int(np.clip(round((setup_t - play.t0) * hz), 0, len(tok) - 1))
    e = int(np.clip(round((end_t - play.t0) * hz), k, len(tok) - 1))
    return _read(tok, k, e, areas, play.side, fm.setup_row(tok, k, areas, _held(play, mom, areas)))


def _held(play: Play, mom: Moment | None, areas: fm.Areas) -> dict[int, int]:
    """Column -> the area of his role, for the players dead before the setup (formation_setup's Moment.held)."""
    col = {x.player: c for c, x in enumerate(play.paths[:config.TEAM_SIZE])}
    return {col[p]: areas.of[reg] for p, reg in (mom.held if mom else ()) if p in col and reg in areas.of}


def _read(tok: np.ndarray, k: int, e: int, areas: fm.Areas, side: str, setup_row: np.ndarray | None = None,
          routes: tuple | None = None) -> Read:
    """A round's read from its setup row (fm.setup_row; default: the dead where they died); a pseudo-round passes
    its row (each player at his own round's setup) and its players' routes (each to his own round's setup)."""
    forms = np.sort(tok, axis=1)
    row = setup_row if setup_row is not None else fm.setup_row(tok, k, areas)
    pos, dead = fm.split_row(row, areas)
    setup = int(fm.code(pos, areas))
    seq = fm.sequence(forms, e, areas, side) or [setup]
    return Read(tok, k, e, setup, seq, int((pos != areas.dead).sum()),
                routes if routes is not None else fr.routes(tok, k, areas, side), int(fm.code(dead, areas)),
                int((dead != areas.dead).sum()))


def distances(a: list[Read], b: list[Read], m: np.ndarray, at: dict[int, int], same: bool = False,
              areas: fm.Areas | None = None) -> dict[str, np.ndarray]:
    """setup, seq, route and combined distances between every read of a and of b (`same`: a is b, symmetric, only the
    upper triangle computed); `m` is the formation matrix over the codes `at` indexes. Without `areas` no route
    distance (formation only)."""
    if same:
        ia, ib = np.triu_indices(len(a), k=1)
    else:
        ia, ib = (x.ravel() for x in np.meshgrid(np.arange(len(a)), np.arange(len(b)), indexing="ij"))
    qa = [np.array([at[c] for c in x.seq]) for x in a]
    qb = [np.array([at[c] for c in x.seq]) for x in b]
    setup = _setups(a, b, m, at, areas)[ia, ib]
    seq = fm.dtw([qa[i] for i in ia], [qb[j] for j in ib], m)
    route = fr.distances([x.routes for x in a], [x.routes for x in b], areas, ia, ib) if areas is not None else None
    out = {}
    named = (("setup", setup), ("seq", seq)) + ((("route", route),) if route is not None else ())
    for name, v in named + (("combined", fm.combined(setup, seq, route)),):
        full = np.zeros((len(a), len(b)))
        full[ia, ib] = v
        if same:
            full[ib, ia] = v
        out[name] = full
    return out


def _setups(a: list[Read], b: list[Read], m: np.ndarray, at: dict[int, int], areas: fm.Areas | None) -> np.ndarray:
    """The setup distance between every read of a and of b (fm.setup_matrix over the distinct setups; without
    `areas`, the formation distance between the positions, the dead at full weight)."""
    if areas is None:
        sa = np.array([at[x.setup] for x in a], dtype=np.int64)
        sb = np.array([at[x.setup] for x in b], dtype=np.int64)
        return m[np.ix_(sa, sb)]
    ka, kb = [(x.setup, x.setup_dead) for x in a], [(x.setup, x.setup_dead) for x in b]
    ua, ub = sorted(set(ka)), sorted(set(kb))
    s = fm.setup_matrix(ua, ub, areas, m, at)
    ia, ib = {k: i for i, k in enumerate(ua)}, {k: i for i, k in enumerate(ub)}
    return s[np.ix_([ia[k] for k in ka], [ib[k] for k in kb])]


def result(demos: list[Path], roster: set[str], side: str, stages: Stages | None = None) -> dict:
    """The section 6 result: areas, the team's rounds read as formations, the three distance matrices, the types
    and the linkage clusters at every lambda, the field rounds the badges name, the chance numbers."""
    stages = stages or Stages()
    team, field, _, map_name = load(demos, roster, side)
    tmap = load_tactical_map(map_name)
    areas = fm.build_areas(tmap, nav_geometry(tmap).rn)
    mom = moments(demos)
    stages.done("plays")
    reads = [read_play(p, mom.get((p.key, side)), areas) for p in team]
    freads = [read_play(p, mom.get((p.key, side)), areas) for p in field]
    rows = [_row(p, r, mom.get((p.key, side)), areas) for p, r in zip(team, reads)]
    nulls = [_read(tok, min(len(tok) - 1, int(np.median([r.setup_k for r in reads]))), e, areas, side, row,
                   tuple(reads[r].routes[c] for r, c in src) + ((),) * (config.TEAM_SIZE - len(src)))
             for tok, row, e, src in pseudo([r.tokens for r in reads], [r.setup_k for r in reads],
                                            [r.end_k for r in reads],
                                            [[x.player for x in p.paths[:config.TEAM_SIZE]] for p in team],
                                            config.FORMATION_NULL_PSEUDO, config.FORMATION_NULL_SEED, areas.dead, rows)]
    codes = sorted({c for r in reads + freads + nulls for c in [r.setup, *r.seq]})
    at = {c: i for i, c in enumerate(codes)}
    m = fm.matrix(codes, areas)
    tt = distances(reads, reads, m, at, same=True, areas=areas)
    tf = distances(reads, freads, m, at, areas=areas)
    tn = distances(reads, nulls, m, at, areas=areas)
    stages.done("distances")
    grid = lambdas()
    d = tt["combined"]
    types = [describe(prototypes(d, lam), lam, tn["combined"], tf["combined"]) for lam in grid]
    link = [[{"medoid": t[0][0], "members": [[i, round(x, 4)] for i, x in t]} for t in linkage(d, lam)] for lam in grid]
    stages.done("types")
    shown = sorted({f for rows in types for r in rows for f, _ in r["examples"]})
    lam = default_lambda(tn["combined"], grid)
    return {"side": side, "map": map_name, "built": datetime.now().isoformat(timespec="seconds"),
            "config": {k: getattr(config, k) for k in dir(config) if k.startswith("FORMATION_")}
            | {k: getattr(config, k) for k in dir(config) if k.startswith(("PLAYMATCH_SETUP_", "PLAYMATCH_SYNC_"))}
            | {"weights": list(fm.weights())},
            "demos": [str(x) for x in demos], "roster": sorted(roster),
            "areas": [{"name": n, "regions": r, "anchor": a, "xy": [round(x), round(y)]}
                      for n, r, a, (x, y) in zip(areas.names, areas.regions, areas.anchors, areas.anchor_xy)],
            "plays": [_play(p, r, mom.get((p.key, side)), areas) for p, r in zip(team, reads)],
            "field_keys": [p.key for p in field],
            "field_rounds": {field[f].key: _play(field[f], freads[f], mom.get((field[f].key, side)), areas)
                             for f in shown},
            "dist": {k: np.round(v, 4).tolist() for k, v in tt.items()},
            "lambdas": grid, "lambda": lam, "types": types, "linkage": link,
            "field_plays": [_play(p, r, mom.get((p.key, side)), areas) for p, r in zip(field, freads)],
            "field_type": field_types(types[min(range(len(grid)), key=lambda k: abs(grid[k] - lam))],
                                      tf["combined"], lam),
            "chance": {"pseudo": len(nulls), "q": config.FORMATION_CHANCE_Q, "lambda_q": config.FORMATION_LAMBDA_Q,
                       "null_median": round(float(np.median(tn["combined"])), 4) if tn["combined"].size else None},
            "formations": len(codes)}


def field_types(types: list[dict], tf: np.ndarray, lam: float) -> list[int]:
    """Each field round's type: the type whose medoid it is nearest, within lambda (the combined distance), else -1.
    Approximate: a type is the team's rounds near ITS medoid, the field round is only compared with the medoid."""
    out = []
    for f in range(tf.shape[1] if tf.ndim == 2 else 0):
        d = [(float(tf[t["medoid"], f]), i) for i, t in enumerate(types)]
        best = min(d, default=(np.inf, -1))
        out.append(best[1] if best[0] <= lam + 1e-9 else -1)
    return out


def _row(p: Play, r: Read, mom: Moment | None, areas: fm.Areas) -> np.ndarray:
    """The round's setup row as read_play built it (for the pseudo-rounds)."""
    return fm.setup_row(r.tokens, r.setup_k, areas, _held(p, mom, areas))


def _play(p: Play, r: Read, mom: Moment | None, areas: fm.Areas) -> dict:
    setup = fm.decode(r.setup, areas)
    return {"key": p.key, "buy": p.buy, "round_plant": p.round_plant, "plant_t": p.plant_t, "won": p.won,
            "t0": p.t0, "t1": p.t1, "setup_t": round(p.t0 + r.setup_k / config.PLAYMATCH_HZ, 2),
            "rule": mom.rule if mom else "fixed", "end_t": round(p.t0 + r.end_k / config.PLAYMATCH_HZ, 2),
            "setup": fm.counts(setup, areas), "setup_words": fm.words(setup, areas) + dead_suffix(r.died, p.side),
            "setup_n": r.setup_n, "setup_died": r.died, "setup_dead": fm.counts(fm.decode(r.setup_dead, areas), areas),
            "routes": [[areas.names[a] for a in x] for x in r.routes if x],
            "seq": [fm.counts(fm.decode(c, areas), areas) for c in r.seq],
            "seq_words": [fm.words(fm.decode(c, areas), areas) for c in r.seq]}


def dead_before(side: str) -> str:
    """The setup moment as the setup names say it: on T the hit, on CT the moment they are set."""
    return "the hit" if side == "T" else "they were set"


def dead_suffix(n: int, side: str) -> str:
    """A setup name's mark for players dead before the setup moment: " (1 dead before the hit)" (never "lost")."""
    return f" ({n} dead before {dead_before(side)})" if n else ""


def base_setup(name: str) -> str:
    """A type's setup without its dead mark and its version: "4 Ramp, 1 Cave (1 dead before the hit) (2)" ->
    "4 Ramp, 1 Cave"."""
    return re.sub(r"(?: \(\d+ dead before [^)]*\))?(?: \(\d+\))?$", "", name)


def type_at(res: dict, lam: float | None = None) -> list[dict]:
    """The result's types at lambda (default: the page's)."""
    lam = res["lambda"] if lam is None else lam
    return res["types"][min(range(len(res["lambdas"])), key=lambda k: abs(res["lambdas"][k] - lam))]


def expect(res: dict, keys: list[str]) -> str:
    """The acceptance check for a set of rounds said to be one setup: pairwise setup / sequence / combined distances,
    how many land in one type at the page's lambda, and for each outlier what separates it from that type's medoid
    (its setup against the medoid's, area by area, and which distance is the larger)."""
    index = {p["key"]: i for i, p in enumerate(res["plays"])}
    found = [k for k in keys if k in index]
    lines = [f"{len(found)} of {len(keys)} rounds found on {res['side']}" +
             (f" (missing: {', '.join(k for k in keys if k not in index)})" if len(found) < len(keys) else "")]
    ids = [index[k] for k in found]
    lines += [f"  {n + 1:2d} {k}" for n, k in enumerate(found)]
    for name in ("setup", "seq", "route", "combined"):
        if name not in res["dist"]:
            continue
        full = np.array(res["dist"][name])
        d = full[np.ix_(ids, ids)]
        off = d[np.triu_indices(len(ids), k=1)]
        every = full[np.triu_indices(len(full), k=1)]
        lines.append(f"\n{name} distances" + (f" (median {np.median(off):.3f}, max {off.max():.3f}; every pair of the "
                                              f"team's rounds: median {np.median(every):.3f})" if len(off) else "") + ":")
        lines.append("    " + "".join(f"{n + 1:7d}" for n in range(len(ids))))
        lines += [f"  {n + 1:2d}" + "".join(f"{x:7.3f}" for x in row) for n, row in enumerate(d)]
    types = type_at(res)
    of = {i: t for t in types for i, _ in t["members"]}
    count: dict[int, int] = {}
    for i in ids:
        if i in of:
            count[of[i]["medoid"]] = count.get(of[i]["medoid"], 0) + 1
    lines.append(f"\nat lambda {res['lambda']:g}: " + (", ".join(
        f"{n} in the type of {_short(res['plays'][m]['key'])} (size {len(next(t for t in types if t['medoid'] == m)['members'])})"
        for m, n in sorted(count.items(), key=lambda x: -x[1])) or "none in a type") +
        f"; {sum(1 for i in ids if i not in of)} in no type")
    if count:
        main = max(count, key=lambda m: (count[m], -m))
        lines.append(f"modal type medoid {_short(res['plays'][main]['key'])}: {res['plays'][main]['setup_words']}")
        for i in ids:
            if of.get(i, {}).get("medoid") != main:
                lines.append("  outlier " + _why(res, i, main))
    return "\n".join(lines)


def _why(res: dict, i: int, m: int) -> str:
    p, q = res["plays"][i], res["plays"][m]
    diff = [f"{d:+d} {a['name']}" for a, d in zip(res["areas"], np.subtract(p["setup"], q["setup"])) if d]
    w = res["config"].get("weights") or [config.FORMATION_ONLY_W_SETUP, config.FORMATION_ONLY_W_SEQ, 0.0]
    parts = {n: res["dist"][n][i][m] for n in ("setup", "seq", "route") if n in res["dist"]}
    most = max(parts, key=lambda n: parts[n] * w[("setup", "seq", "route").index(n)])
    return (f"{_short(p['key'])}: setup {p['setup_words']} at {p['setup_t']:.0f} s ({p['rule']}); against the medoid "
            f"{', '.join(diff) or 'the same setup'}; " + " ".join(f"{n} {x:.3f}" for n, x in parts.items()) +
            f" -> the {'sequence' if most == 'seq' else most} separates it (weighted)")


def _short(key: str) -> str:
    return key.split("_", 1)[-1].replace("-ancient", "")
