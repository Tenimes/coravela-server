"""A pair of plays in plain words (designs/play_match_design.md, section 3), from distance.pairwise's pair, over the
stretch the two share (each play's own part of it): the kept routes, the shift, the players who went elsewhere, the
dropped player, who played whose role; and, apart, what is reported but never scored: the grenades per kind and the buy. Counts in digits as
the brief writes them ("3 of 4"), small words for the rest."""
from __future__ import annotations

from collections import Counter

from src import config
from src.layer3_reads.playmatch.model import DEAD, Path, Play

NUM = {1: "one", 2: "two", 3: "three", 4: "four", 5: "five"}
PLURAL = {"he": "HEs", "flash": "flashes", "smoke": "smokes", "molotov": "molotovs", "incendiary": "incendiaries",
          "decoy": "decoys"}
GRENADE_KINDS = 3            # grenade kinds a sentence names, the most thrown first (as the brief's likeness)


def _kind(kind: str, n: int) -> str:
    word = "HE" if kind == "he" else kind
    return word if n == 1 else PLURAL.get(kind, word + "s")


def _routes(n: int, same: int, close: int) -> str:
    """'same four routes', 'same 3 of 4 routes, 1 close' or 'no route the same, 2 close' (close: kept, mean cost under
    PLAYMATCH_ALIGN_THETA, the score's own line for together)."""
    if same == n:
        return "the same route" if n == 1 else f"same {NUM.get(n, n)} routes"   # one player left (a post-plant)
    return (f"same {same} of {n} routes" if same else "no route the same") + (f", {close} close" if close else "")


def grenades(a: Play, b: Play, pairs: list[list], seg: list[float]) -> str:
    """Per kind, the matched grenades landing in the same spot (the landing cost only), out of the larger count of
    each play's grenades landed within its part of the stretch (seg: a's start and end, b's, s from the start);
    "no grenades" when neither threw one."""
    ka = Counter(u.kind for u in a.utility if seg[0] <= u.t - a.t0 <= seg[1])
    kb = Counter(u.kind for u in b.utility if seg[2] <= u.t - b.t0 <= seg[3])
    alike = Counter(a.utility[i].kind for i, j, _, spot in pairs
                    if a.utility[i].kind == b.utility[j].kind and spot <= config.PLAYMATCH_SAME_MAX)
    kinds = sorted(ka.keys() | kb.keys(), key=lambda k: (-(ka[k] + kb[k]), k))[:GRENADE_KINDS]
    parts = [f"{alike[k]} of {max(ka[k], kb[k])} {_kind(k, max(ka[k], kb[k]))} on the same spots" for k in kinds]
    return ", ".join(parts) or "no grenades"


def _clock(shift: float | None) -> str:
    """The second round against the first: "on the same clock" or "15 s later"."""
    if shift is None:
        return ""
    return f"{abs(shift):.0f} s {'later' if shift > 0 else 'earlier'}" if round(abs(shift)) else "on the same clock"


def buy(a: Play, b: Play) -> str:
    return f"same {a.buy} buy" if a.buy == b.buy else f"{a.buy} buy against {b.buy}"


def _shared(p: Path, lo: float, hi: float) -> Path:
    """The path over its part of the shared stretch only (lo to hi, s from the play's start)."""
    hz = config.PLAYMATCH_HZ
    return Path(p.player, p.name, p.regions[int(round(lo * hz)):int(round(hi * hz)) + 1])


def _last(p: Path) -> str | None:
    """The region the player ended in (his last one alive)."""
    return next((r for r in reversed(p.regions) if r != DEAD), None)


def _diverged(pa: Path, pb: Path) -> str:
    """Where two routes that are not the same parted: the region each ended in, or, when both ended in one region,
    where b's player went that a's did not (`_where`)."""
    ea, eb = _last(pa), _last(pb)
    if ea and eb and ea != eb:
        return f"ended in {ea} against {eb}"
    return _where(pa, pb)


def _where(pa: Path, pb: Path) -> str:
    """Where b's player went that a's did not."""
    ra, rb = [r for r in pa.regions if r != DEAD], [r for r in pb.regions if r != DEAD]
    new = next((r for r in reversed(rb) if r not in ra), None)          # the farthest along of his own
    if new:
        return f"went {new} instead"
    gone = next((r for r in ra if r not in rb), None)
    return f"never went {gone}" if gone else "took the same ground at another pace"


def _others(a: Play, b: Play, rows: list[list], seg: list[float]) -> str:
    off = [(s, u) for s, u, _, c, _ in rows if c > config.PLAYMATCH_SAME_MAX]
    if not off:
        return ""
    whats = [_diverged(_shared(a.paths[s], *seg[:2]), _shared(b.paths[u], *seg[2:])) for s, u in off]
    if len(off) == 1:
        return f"one player {whats[0]}"
    told = Counter(whats)                       # one clause per way of parting, in the order first met
    return f"{NUM.get(len(off), len(off))} players differ: " + ", ".join(f"{NUM.get(k, k)} {w}" for w, k in told.items())


def dropped(pair: dict, a: Play, b: Play) -> str:
    """The pair the score left out, by name and where it parted over the shared part; "" when none was."""
    row = pair.get("dropped")
    if not row:
        return ""
    seg = pair["seg"]
    pa, pb = a.paths[row[0]], b.paths[row[1]]
    who = pa.name if pa.player == pb.player else f"{pa.name} / {pb.name}"
    return f"{who} ({_diverged(_shared(pa, *seg[:2]), _shared(pb, *seg[2:]))})"


def sentence(pair: dict, a: Play, b: Play) -> str:
    """'Same 3 of 4 routes, 1 close, 15 s later; one player ended in B Frontside against Lower T; 3 of 4 roles
    by the same player.' over the shared stretch; `a` and `b` are the pair's plays (pair["a"], pair["b"])."""
    rows = pair["players"]
    same = sum(c <= config.PLAYMATCH_SAME_MAX for _, _, _, c, _ in rows)
    close = sum(config.PLAYMATCH_SAME_MAX < c < config.PLAYMATCH_ALIGN_THETA for _, _, _, c, _ in rows)
    head = ", ".join(x for x in (_routes(len(rows), same, close), _clock(pair["shift"])) if x)
    roles = f"{pair['same_people']} of {len(rows)} roles by the same player" if rows else ""
    text = "; ".join(x for x in (head, _others(a, b, rows, pair["seg"]), roles) if x)
    return text[:1].upper() + text[1:] + "."
