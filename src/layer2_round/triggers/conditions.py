"""Round-level conditions (E1-E5, K2, X1-X5: strata and exceptions, t = 0) and K1, the 0:50 checkpoint (the reads'
swing question, at TELLS_READ_LATE_SEC)."""
from __future__ import annotations

from src import config
from src.layer2_round.tactical_map import SITES
from src.layer2_round.triggers.contact import duels
from src.layer2_round.triggers.model import Trigger, spec_trigger
from src.layer2_round.triggers.view import RoundView

AWP = "AWP"


def checkpoint_trigger(v: RoundView, calls: list[Trigger]) -> list[Trigger]:
    """K1: at TELLS_READ_LATE_SEC, no plant yet and the round still on, the side worked first: the first site call
    (U1, `calls`), else the site group of the first duel. Unlike the reads, the fallback is the first duel, not
    layer 1's first fight (layer 1 does not run here)."""
    t = config.TELLS_READ_LATE_SEC
    if v.end <= t or (v.r.plant is not None and v.r.plant[0] <= t):
        return []
    first = min((c for c in calls if c.id == "U1" and c.t < t), key=lambda c: c.t, default=None)
    worked = first.variant if first is not None else next((g for d_t, _, _, g in duels(v) if d_t < t and g in SITES), None)
    if worked is None:
        return []
    return [spec_trigger("K1", worked, t, {"by": "site call" if first is not None else "duel"})]


def _awp(kit: dict[str, tuple[str, ...]], players: list[str]) -> bool:
    return any(AWP in kit.get(p, ()) for p in players)


def _band(n: int) -> str:
    lo, hi = config.TRIGGER_UTIL_BANDS
    return "low" if n <= lo else "mid" if n <= hi else "high"


def conditions(v: RoundView) -> dict:
    """{condition id: value} (model.CONDITIONS)."""
    r, x = v.r, v.x
    nades = sum(1 for p in r.players for item in x.kit.get(p, ()) if config.WEAPON_KIND.get(item) == "grenade")
    first = next((d[0] for d in duels(v)), None)
    prev = x.prev
    out = {"E1": r.round_type_t, "E2": _awp(x.kit, r.players), "E3": _band(nades), "E3n": nades,
           "E4": r.round_type_ct, "E5": _awp(x.kit, v.ct.players),
           "K2": None if first is None else bool(first <= config.TRIGGER_FAST_CONTACT_SEC),
           "X1": None if prev is None else ("won" if prev["won"] else "lost"),
           "X2": None if prev is None else (prev["plant"] or "none"),
           "X3": {"pistol": r.round_type_t == "pistol", "half": r.half, "ot": r.is_ot},
           "X5": list(x.tags)}
    out["X4"], out["X4mp"] = _score(r.score)
    return out


def _score(score: tuple[int, int] | None) -> tuple[str | None, str | None]:
    """(ahead / level / behind, match point: us / them / both / None) from the scouted team's score before the round.
    Regulation is won at HALFTIME_ROUND + 1; overtime is played in blocks of OT_HALF_ROUNDS * 2 from the tie at
    HALFTIME_ROUND, each won at OT_HALF_ROUNDS + 1 of its own."""
    if score is None:
        return None, None
    us, them = score
    state = "ahead" if us > them else "behind" if us < them else "level"
    reg = config.HALFTIME_ROUND
    if us < reg or them < reg:
        need = reg + 1
    else:
        block = config.OT_HALF_ROUNDS
        base = reg + block * ((min(us, them) - reg) // block)
        need = base + block + 1
    mp = [name for name, s in (("us", us), ("them", them)) if s == need - 1]
    return state, "both" if len(mp) == 2 else (mp[0] if mp else None)
