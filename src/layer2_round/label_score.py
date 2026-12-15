"""Score the layer-2 engine against hand labels (design section 9: the inter-rater gate and the pass criteria).

Per round one reference labeller is used: "consensus" when the file has one (reconciled labels), else the one
named on the command line, else the first by name. Each field is compared by its kind (labels.FIELDS): times
within TACTICS_VALID_TOL_SEC, players and choices exactly, lurkers as precision / recall over players, set plays
by core overlap (SET_MERGE_JACCARD), "other site first" as recall of real firsts plus the false-first share.
Every share carries its 95 % Wilson interval; a criterion is certified only with TACTICS_VALID_MIN_N events.
Rounds labelled by two people give the labellers' own agreement (and Cohen's kappa); a field they agree on
less than TACTICS_IRR_MIN_AGREEMENT leaves pass/fail, and the engine must reach their agreement minus
TACTICS_IRR_MARGIN.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass

from src import config
from src.layer2_round import stats
from src.layer2_round.labels import FIELDS, truth

FIRSTS = ("pressure", "contact", "loud", "utility", "hit")     # grades printed as "<site> first"
OTHER = "other"                                                 # a labelled set play the engine does not know


@dataclass
class Share:
    name: str
    k: int
    n: int
    note: str = ""

    @property
    def value(self) -> float:
        return self.k / self.n if self.n else float("nan")

    @property
    def bounds(self) -> tuple[float, float]:
        return wilson(self.k, self.n)


def wilson(k: int, n: int) -> tuple[float, float]:
    return stats.wilson(k, n, config.TACTICS_VALID_CI_Z)


def _truth(key: str, label: dict):
    value = truth(label)
    if FIELDS[key] == "set" and label.get("verdict") == "wrong":
        return [] if value in (None, "", "none") else OTHER
    return value


def agrees(key: str, a, b) -> bool:
    kind = FIELDS[key]
    if kind == "time":
        return (a is None and b is None) or (a is not None and b is not None
                                             and abs(a - b) <= config.TACTICS_VALID_TOL_SEC.get(key, 0.0))
    if kind == "players":
        return sorted(a or []) == sorted(b or [])
    if kind == "set":
        if a == OTHER or b == OTHER:
            return False
        sa, sb = set(a or []), set(b or [])
        return sa == sb or (bool(sa & sb) and len(sa & sb) / len(sa | sb) >= config.TACTICS_SET_MERGE_JACCARD)
    return a == b


def references(label_file: dict, labeller: str | None = None) -> dict[int, dict]:
    """round -> {field: label} of one labeller per round (see the module doc)."""
    out = {}
    for rnd, by in label_file.get("rounds", {}).items():
        name = "consensus" if "consensus" in by else labeller if labeller in by else min(by) if by else None
        if name is not None:
            out[int(rnd)] = by[name]["fields"]
    return out


def pairs(engine: dict[int, dict], refs: dict[int, dict]) -> dict[str, list[tuple]]:
    """field -> [(engine value now, true value)] over every labelled round the engine also read."""
    out: dict[str, list[tuple]] = {k: [] for k in FIELDS}
    for rnd, fields in refs.items():
        if rnd not in engine:
            continue
        for key, label in fields.items():
            out[key].append((engine[rnd].get(key), _truth(key, label)))
    return out


def shares(p: dict[str, list[tuple]]) -> list[Share]:
    """Every scored quantity of the pass table (plus the fields it only reports)."""
    out = [Share(k, sum(agrees(k, e, t) for e, t in p[k]), len(p[k]), _median_note(k, p[k]))
           for k in ("primary_site", "hit_t", "commit_t", "set_up_t", "entry", "bomb")]
    tp = sum(len(set(e or []) & set(t or [])) for e, t in p["lurkers"])
    out += [Share("lurkers_precision", tp, sum(len(e or []) for e, _ in p["lurkers"])),
            Share("lurkers_recall", tp, sum(len(t or []) for _, t in p["lurkers"]))]
    sets = p["set_play"]
    out += [Share("set_play_precision", sum(agrees("set_play", e, t) for e, t in sets if e), sum(1 for e, _ in sets if e)),
            Share("set_play_recall", sum(agrees("set_play", e, t) for e, t in sets if t), sum(1 for _, t in sets if t))]
    real = [(e, t) for e, t in p["other_first"] if t in FIRSTS]
    calm = [(e, t) for e, t in p["other_first"] if t in ("none", "control")]
    out += [Share("other_first_recall", sum(e == t for e, t in real), len(real)),
            Share("false_first", sum(e in FIRSTS for e, _ in calm), len(calm), "lower is better")]
    return out


def _median_note(key: str, rows: list[tuple]) -> str:
    if FIELDS[key] != "time":
        return ""
    diffs = sorted(abs(e - t) for e, t in rows if e is not None and t is not None)
    return f"median off by {diffs[len(diffs) // 2]:.1f} s" if diffs else ""


def irr(label_files: list[dict]) -> dict[str, tuple[Share, float | None]]:
    """field -> (agreement of the first two labellers on rounds both labelled, Cohen's kappa or None)."""
    rows: dict[str, list[tuple]] = {k: [] for k in FIELDS}
    for f in label_files:
        for by in f.get("rounds", {}).values():
            names = sorted(n for n in by if n != "consensus")
            if len(names) < 2:
                continue
            a, b = by[names[0]]["fields"], by[names[1]]["fields"]
            for key in set(a) & set(b):
                rows[key].append((_truth(key, a[key]), _truth(key, b[key])))
    return {k: (Share(k, sum(agrees(k, x, y) for x, y in r), len(r)), _kappa(k, r)) for k, r in rows.items() if r}


def _kappa(key: str, rows: list[tuple]) -> float | None:
    if FIELDS[key] not in ("choice", "player") or not rows:
        return None
    po = sum(x == y for x, y in rows) / len(rows)
    ca, cb = Counter(str(x) for x, _ in rows), Counter(str(y) for _, y in rows)
    pe = sum(ca[v] * cb[v] for v in ca) / (len(rows) ** 2)
    return None if pe >= 1 else (po - pe) / (1 - pe)


def verdict(s: Share, agreement: dict[str, tuple[Share, float | None]]) -> str:
    """certified pass / FAIL / dropped / reported, by the design's rules (module doc)."""
    if s.name == "false_first":
        return "reported" if s.n < config.TACTICS_VALID_MIN_N else (
            "pass" if s.value <= config.TACTICS_VALID_FALSE_FIRST_MAX else "FAIL")
    target = config.TACTICS_VALID_PASS.get(s.name)
    if target is None or s.n == 0:
        return "reported"
    base = s.name.rsplit("_", 1)[0] if s.name.endswith(("_precision", "_recall")) else s.name
    human = agreement.get(base, (None, None))[0]
    if human is not None and human.n and human.value < config.TACTICS_IRR_MIN_AGREEMENT:
        return "dropped (labellers disagree)"
    if s.n < config.TACTICS_VALID_MIN_N:
        return "reported"
    ok = s.value >= target[0] and s.bounds[0] >= target[1]
    if human is not None and human.n:
        ok = ok and s.value >= human.value - config.TACTICS_IRR_MARGIN
    return "pass" if ok else "FAIL"


def report(scores: list[Share], agreement: dict[str, tuple[Share, float | None]]) -> str:
    lines = ["Engine vs labels", "----------------",
             f"{'field':<20}{'agree':>10}{'share':>8}{'95% interval':>16}  verdict"]
    for s in scores:
        lo, hi = s.bounds
        cell = f"{s.k}/{s.n}"
        share = "-" if not s.n else f"{s.value:.0%}"
        band = "-" if not s.n else f"{lo:.0%}-{hi:.0%}"
        lines.append(f"{s.name:<20}{cell:>10}{share:>8}{band:>16}  {verdict(s, agreement)}"
                     + (f"  ({s.note})" if s.note else ""))
    if agreement:
        lines += ["", "Labeller vs labeller (rounds both labelled)", "-------------------------------------------"]
        for key, (s, kappa) in agreement.items():
            k = f", kappa {kappa:.2f}" if kappa is not None else ""
            lines.append(f"{key:<20}{s.k}/{s.n} agree ({s.value:.0%}{k})")
    return "\n".join(lines)


def grouping_agreement(groups: dict[str, str | None], reference: dict[str, str | None]) -> dict[str, float]:
    """Two groupings of the same rounds (round key -> group, None = in no group) compared pair by pair: of the
    pairs `groups` puts together, the share the reference also does (precision), of the reference's pairs the
    share `groups` finds (recall), and the adjusted Rand index (1 = the same grouping, 0 = chance). Used to score
    strats.py against hand groupings (designs/fut_strat_answer_keys.json)."""
    keys = sorted(set(groups) & set(reference))
    a = {k: groups[k] if groups[k] is not None else f"solo {k}" for k in keys}
    b = {k: reference[k] if reference[k] is not None else f"solo {k}" for k in keys}
    together = lambda lab: {(x, y) for i, x in enumerate(keys) for y in keys[i + 1:]               # noqa: E731
                            if lab[x] == lab[y] and not lab[x].startswith("solo ")}
    pa, pb = together(a), together(b)
    pairs2 = lambda counts: sum(c * (c - 1) / 2 for c in counts)                                   # noqa: E731
    cont = pairs2(Counter((a[k], b[k]) for k in keys).values())
    sa, sb, total = pairs2(Counter(a.values()).values()), pairs2(Counter(b.values()).values()), pairs2([len(keys)])
    expected = sa * sb / total if total else 0.0
    ari = (cont - expected) / ((sa + sb) / 2 - expected) if (sa + sb) / 2 != expected else 1.0
    return {"rounds": len(keys), "precision": len(pa & pb) / len(pa) if pa else 0.0,
            "recall": len(pa & pb) / len(pb) if pb else 0.0, "ari": ari}
