r"""The score checked on the founder's eye (designs/play_match_design.md, section 4b):

    python -m src.layer3_reads.playmatch.fit labels_T.json [more_labels.json ...] --result playmatch_T.json

Reads the labels the review page's Label view exports (Same play / Partly / Different per matched pair; a pair
labelled in two files keeps the later file's answer) and the result to score them with. v7 matches openings only,
anchored at freeze end: a label made before v7 (an unanchored stretch) is kept only when its stretch starts within
PLAYMATCH_FIT_ANCHORED_START_SEC of freeze end in both rounds (and is not post-plant): then it labels the two
openings. Every kept pair is rescored as the run scores it (distance.scores on the openings among the same plays the
run read: the result's demos and roster, from the play cache; without them the team's rounds alone, which moves the
weights, so said), the rule (rules.py) applied (ruled out: S 0).

Reports how "S >= cut" agrees with Same: precision and recall at the page's cut (the result's chosen cut, else the
side's PLAYMATCH_PAGE_MIN_S_*), at c(2) (the bar a pair alone must clear, null.py, from the result), at the cut that
maximises F1, and the AUC (the chance a Same pair scores above a Different one). Partly is left out of those and
reported apart. For old labels the S they were labelled with (unanchored) is reported beside, on the same pairs.
Then PLAYMATCH_ALIGN_THETA and PLAYMATCH_QUORUM by grid search (`--theta`, `--quorum`: lo:hi:step), best = highest
AUC, then F1 at its best cut, then nearest the run's values. A few dozen labels move the AUC in steps of ~1/(same x
different): read a gain of a step or two as none.
"""
from __future__ import annotations

import argparse
import dataclasses
import json
import sys
from collections.abc import Callable
from contextlib import contextmanager
from pathlib import Path

import numpy as np

from src import config
from src.layer2_round.geometry import Geometry
from src.layer3_reads.playmatch import distance
from src.layer3_reads.playmatch.load import load
from src.layer3_reads.playmatch.model import Path as Track
from src.layer3_reads.playmatch.model import Play, Util
from src.layer3_reads.playmatch.rules import failed, page_cut
from src.layer3_reads.playmatch.segment import opening

LABELS = ("same", "partly", "different")
KNOBS = ("PLAYMATCH_ALIGN_THETA", "PLAYMATCH_QUORUM")


def read_labels(paths: list[Path]) -> list[dict]:
    """Every answered pair of the files (a later file's answer replaces an earlier one), each with its `phase`."""
    by: dict[str, dict] = {}
    for p in paths:
        for e in json.loads(Path(p).read_text(encoding="utf-8")):
            if e.get("label") in LABELS:
                by[e["pair"]] = e | {"phase": e.get("phase") or e["pair"].split("|")[2]}
    return list(by.values())


def anchored(e: dict) -> bool:
    """Whether a label is of an opening: a v7 label (its pair ends in "|open"), or an older one not post-plant whose
    stretch starts within PLAYMATCH_FIT_ANCHORED_START_SEC of freeze end in both rounds."""
    if e["pair"].endswith("|open"):
        return True
    lim = config.PLAYMATCH_FIT_ANCHORED_START_SEC + 1e-9
    return e["phase"] != "post" and e["a"]["start"] <= lim and e["b"]["start"] <= lim


# ── agreement ───────────────────────────────────────────────────────────────

def agreement(s: np.ndarray, y: np.ndarray, cut: float) -> dict:
    """"S >= cut" against Same: precision, recall, F1 (Partly out); Partly at or above the cut; the same with Partly
    counted as Same (`*_sp`)."""
    on = s >= cut - 1e-9
    out = {"cut": cut, "partly_above": int((on & (y == "partly")).sum()), "partly": int((y == "partly").sum())}
    for tag, pos in (("", y == "same"), ("_sp", y != "different")):
        tp, fp, fn = int((on & pos).sum()), int((on & (y == "different")).sum()), int((~on & pos).sum())
        p = tp / (tp + fp) if tp + fp else float("nan")
        r = tp / (tp + fn) if tp + fn else float("nan")
        out |= {f"precision{tag}": p, f"recall{tag}": r, f"f1{tag}": 2 * p * r / (p + r) if p + r > 0 else 0.0}
    return out


def best_cut(s: np.ndarray, y: np.ndarray) -> dict:
    """The agreement at the cut (a Same or Different pair's S) with the highest F1; of equal F1, the higher cut."""
    cuts = sorted({float(v) for v, lab in zip(s, y) if lab != "partly"}, reverse=True)
    best = None
    for c in cuts:
        a = agreement(s, y, c)
        if best is None or a["f1"] > best["f1"] + 1e-12:
            best = a
    return best or agreement(s, y, float("inf"))


def auc(s: np.ndarray, y: np.ndarray) -> float:
    """P(a Same pair's S > a Different pair's S), ties half: threshold-free agreement (nan without both)."""
    same, diff = s[y == "same"], s[y == "different"]
    if not len(same) or not len(diff):
        return float("nan")
    gt = (same[:, None] > diff[None, :]).sum() + 0.5 * (same[:, None] == diff[None, :]).sum()
    return float(gt / (len(same) * len(diff)))


# ── rescoring the labelled pairs ────────────────────────────────────────────

def play_of(d: dict) -> Play:
    """A play back from the result's JSON (dataclasses.asdict)."""
    names = {f.name for f in dataclasses.fields(Play)}
    paths = [Track(p["player"], p["name"], list(p["regions"]), [tuple(x) for x in p.get("steps") or []])
             for p in d["paths"]]
    return Play(**{k: v for k, v in d.items() if k in names} | {"paths": paths,
                                                                 "utility": [Util(**u) for u in d["utility"]]})


def field_plays(res: dict) -> list[Play] | None:
    """The field the run compared with: its demos and roster through the play cache (None when not at hand)."""
    demos = [Path(d) for d in res.get("demos") or []]
    if not demos or not res.get("roster") or not all(d.exists() for d in demos):
        return None
    return load(demos, set(res["roster"]), res["side"])[1]


@contextmanager
def knobs(theta: float, quorum: float):
    """config's THETA and QUORUM set for the block (the score reads config at call time), then restored."""
    old = [getattr(config, k) for k in KNOBS]
    for k, v in zip(KNOBS, (theta, int(round(quorum)))):
        setattr(config, k, v)
    try:
        yield
    finally:
        for k, v in zip(KNOBS, old):
            setattr(config, k, v)


class Rescorer:
    """The labelled pairs' anchored S at any THETA and QUORUM, the rule applied: one distance.Run over the team's
    and the field's openings (their weights do not depend on the two knobs), the labelled pairs scored in it."""

    def __init__(self, labels: list[dict], team: list[Play], field: list[Play], map_name: str, side: str,
                 geo: Geometry | None = None):
        rc = distance.region_cost(map_name, geo)
        own = [opening(p) for p in team]
        plays = own + [opening(p) for p in field]
        idx = {x.key: k for k, x in enumerate(own)}
        self.n, self.side = len(labels), side
        self.rows = [i for i, e in enumerate(labels) if e["a"]["key"] in idx and e["b"]["key"] in idx]
        self.missing = self.n - len(self.rows)
        ia = np.array([idx[labels[i]["a"]["key"]] for i in self.rows], dtype=np.int64)
        ib = np.array([idx[labels[i]["b"]["key"]] for i in self.rows], dtype=np.int64)
        swap = np.array([plays[i].key > plays[j].key for i, j in zip(ia, ib)], dtype=bool)
        self.run, self.ca, self.cb = distance.Run(plays, rc), np.where(swap, ib, ia), np.where(swap, ia, ib)

    def __call__(self, theta: float, quorum: float) -> np.ndarray:
        out = np.zeros(self.n)
        if not self.rows:
            return out
        hz = config.PLAYMATCH_HZ
        with knobs(theta, quorum):
            sc = distance.scores(self.run, self.ca, self.cb)
        for n, i in enumerate(self.rows):
            seg = [float(x) / hz for x in sc["seg"][n]]
            out[i] = 0.0 if failed(self.side, seg) else float(sc["S"][n])
        return out


# ── the grid and the report ─────────────────────────────────────────────────

def grid(spec: str) -> list[float]:
    lo, hi, step = (float(x) for x in spec.split(":"))
    return [round(v, 6) for v in np.arange(lo, hi + step / 2, step)]


def search(rescore: Callable[[float, float], np.ndarray], y: np.ndarray, thetas: list[float], quorums: list[float],
           here: tuple[float, float]) -> list[tuple[float, float, float, dict, np.ndarray]]:
    """Every grid point as (theta, quorum, AUC, its best cut's agreement, S), best first (AUC, F1, then the nearest
    the run's values, relative to each)."""
    out = []
    for t in thetas:
        for q in quorums:
            s = rescore(t, q)
            out.append((t, q, auc(s, y), best_cut(s, y), s))
    near = lambda r: abs(r[0] - here[0]) / max(here[0], 1e-9) + abs(r[1] - here[1]) / max(here[1], 1.0)
    return sorted(out, key=lambda r: (-np.nan_to_num(r[2], nan=-1), -r[3]["f1"], near(r)))


def _line(name: str, a: dict, area: float | None = None) -> str:
    pct = lambda v: "-" if v != v else f"{100 * v:.0f}%"
    head = f"  {name}: S >= {a['cut']:.2f}  precision {pct(a['precision'])}  recall {pct(a['recall'])}  F1 {a['f1']:.2f}"
    return (head + f"  | Partly above {a['partly_above']}/{a['partly']}  | Same+Partly: precision "
            f"{pct(a['precision_sp'])} recall {pct(a['recall_sp'])}" + ("" if area is None else f"  | AUC {area:.2f}"))


def _block(title: str, s: np.ndarray, y: np.ndarray, cut: float, c2: float | None) -> list[str]:
    out = [title, _line("page cut", agreement(s, y, cut))]
    if c2 is not None:
        out.append(_line("c(2)    ", agreement(s, y, c2)))
    return out + [_line("best cut", best_cut(s, y), auc(s, y))]


def report(labels: list[dict], res: dict, thetas: list[float], quorums: list[float],
           field: list[Play] | None = None, geo: Geometry | None = None) -> list[str]:
    """The printed report; `field` (None: the result's own, see field_plays) and `geo` (tests: flat) as given."""
    kept = [e for e in labels if anchored(e)]
    old = [e for e in kept if not e["pair"].endswith("|open")]
    out = [f"{len(labels)} labelled pairs, {len(kept)} of them openings ({len(old)} labelled before v7, starting "
           f"within {config.PLAYMATCH_FIT_ANCHORED_START_SEC:g} s of freeze end in both rounds), {res['side']} on "
           f"{res['map']}"]
    if not kept:
        return out + ["No labelled opening: nothing to score."]
    y = np.array([e["label"] for e in kept])
    out.append("  " + ", ".join(f"{(y == lab).sum()} {lab}" for lab in LABELS))
    cfg = res.get("config") or {}
    cut = float(res["cut"]) if res.get("cut") is not None else page_cut(res["side"], cfg)
    c2 = (res.get("chance") or {}).get("c", {}).get("2")
    here = tuple(float(cfg.get(k, getattr(config, k))) for k in KNOBS)
    if field is None:
        field = field_plays(res)
        if field is None:
            out.append("The run's demos are not at hand: rescored among the team's rounds alone (the weights move).")
    rescore = Rescorer(kept, [play_of(p) for p in res["plays"]], field or [], res["map"], res["side"], geo)
    if rescore.missing:
        out.append(f"{rescore.missing} labelled pairs name a round not in the result: left at S 0.")
    now = rescore(*here)
    out += _block(f"Anchored S at the run's THETA {here[0]:g}, QUORUM {here[1]:g} (the rule applied):", now, y, cut, c2)
    if old and len(old) == len(kept):
        out += _block("The S they were labelled with (unanchored, before v7), the same pairs:",
                      np.array([float(e["S"]) for e in kept]), y, cut, None)
    for lab in LABELS:
        if (y == lab).any():
            out.append(f"  {lab}: anchored S median {np.median(now[y == lab]):.2f} (min {now[y == lab].min():.2f}, "
                       f"max {now[y == lab].max():.2f})")
    ranked = search(rescore, y, thetas, quorums, here)
    t, q, area, at_best, _ = ranked[0]
    out += ["Grid search (AUC, then F1 at the best cut):",
            _line(f"run's   THETA {here[0]:g} quorum {here[1]:g}", best_cut(now, y), auc(now, y)),
            _line(f"best    THETA {t:g} quorum {q:g}", at_best, area), "  next best:"]
    out += [f"    THETA {r[0]:g} quorum {r[1]:g}: AUC {r[2]:.2f}, F1 {r[3]['f1']:.2f} at S >= {r[3]['cut']:.2f}"
            for r in ranked[1:6]]
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m src.layer3_reads.playmatch.fit", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("labels", nargs="+", type=Path, help="labels.json exported by the page's Label view")
    ap.add_argument("--result", type=Path, required=True, help="the playmatch_<side>.json the labels were made on")
    ap.add_argument("--theta", default="0.2:0.8:0.05", help="THETA grid, lo:hi:step")
    ap.add_argument("--quorum", default="0:3:1", help="QUORUM grid, lo:hi:step")
    args = ap.parse_args(argv)
    labels = read_labels(args.labels)
    if not labels:
        print("[fit] no answered pairs in the labels", file=sys.stderr)
        return 1
    res = json.loads(args.result.read_text(encoding="utf-8"))
    print("\n".join(report(labels, res, grid(args.theta), grid(args.quorum))))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
