"""Each row against the other teams (designs/indicators_design.md, section 4): the field is the opponents' rounds on
the same side in the same demos, read with the same indicators (perceived by the side that would scout them) and
placed in the scouted team's Ys (levels.field_y). Per (X, Y) row: the field's rounds, those with X, of Y and with
both, its P(X), P(Y), P(Y | X) and P(X | Y), and a label:

  FUT-specific   the team's P(Y | X) above the field's: one-sided Fisher (the team's k of n_X against the field's),
                 BH over the level's rows the page shows at first (`tested`: Strong and Maybe after the default
                 filters; the others get no q and cannot be specific), q <= INDICATOR_FIELD_Q, and at least
                 INDICATOR_FIELD_POINTS higher. The rows were picked on the team's own numbers, so the gap is
                 optimistic (the winner's curse): the label is a hint, new demos the test;
  map standard   the field's P(Y | X) within INDICATOR_FIELD_SAME_POINTS of the team's or higher, with
                 INDICATOR_FIELD_MIN_X or more field rounds with X;
  unclear        anything else (few field rounds, or a gap the test cannot tell from luck).
Information only, never a filter."""
from __future__ import annotations

import numpy as np
from scipy.stats import hypergeom

from src import config
from src.layer3_reads.indicators.search import bh

LABELS = ("unclear", "map standard", "FUT-specific")     # a row's f_label indexes this


def label(p_team: float, p_field: float | None, n_xf: int, q: float | None) -> int:
    """2 specific, 1 standard, 0 unclear (module doc)."""
    if p_field is not None and q is not None and q <= config.INDICATOR_FIELD_Q and p_team - p_field >= config.INDICATOR_FIELD_POINTS - 1e-9:
        return 2
    if p_field is not None and n_xf >= config.INDICATOR_FIELD_MIN_X and \
            p_field >= p_team - config.INDICATOR_FIELD_SAME_POINTS - 1e-9:
        return 1
    return 0


def compare(rows: list[dict], first: list[dict[str, float]], y: list[int], tested=lambda w: True) -> None:
    """Each row's field numbers and label, in place (`first`: per field round its indicator keys; `y`: its Y at the
    rows' level, -1 none; `tested`: the rows in the test's family, the others get f_q None)."""
    n = len(first)
    has: dict[str, set[int]] = {}
    for i, f in enumerate(first):
        for k in f:
            has.setdefault(k, set()).add(i)
    ys = np.asarray(y, dtype=int)
    p = []
    for w in rows:
        rounds = has.get(w["x"], set())
        kf = sum(1 for i in rounds if ys[i] == w["y"])
        nxf, nyf = len(rounds), int((ys == w["y"]).sum()) if n else 0
        w |= {"f_n": n, "f_nx": nxf, "f_k": kf, "f_ny": nyf, "f_px": round(nxf / n, 4) if n else 0.0,
              "f_py": round(nyf / n, 4) if n else 0.0, "f_pyx": round(kf / nxf, 4) if nxf else None,
              "f_pxy": round(kf / nyf, 4) if nyf else None}
        p.append(float(hypergeom.sf(w["k"] - 1, w["nx"] + nxf, w["k"] + kf, w["nx"])) if nxf else 1.0)
    family = [i for i, w in enumerate(rows) if tested(w)]
    qs = dict(zip(family, bh(np.array([p[i] for i in family], dtype=float)))) if family else {}
    for i, w in enumerate(rows):
        w["f_q"] = float(f"{qs[i]:.3g}") if i in qs else None
        w["f_label"] = label(w["p_yx"], w["f_pyx"], w["f_nx"], w["f_q"])
