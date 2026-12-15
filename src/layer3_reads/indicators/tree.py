"""The indicators as a refinement tree (designs/indicators_design.md, section 2): from the most general to the specific,
each level its own indicator with its parent and depth, so the two-way table holds "a smoke", "a smoke in Mid" and
"a smoke in Mid by 40 s" side by side. Times are CUMULATIVE ("by 20 s": at or before INDICATOR_BY_SEC's thresholds),
never narrow bins. Built after extraction from each occurrence's own variant and time (extract.py's records are not
changed); a key's first time is the earliest of the occurrences that make it.

  nade        any utility (-> any @ by t) -> kind -> kind @ area -> kind @ area @ by t (the kinds: smoke, fire (a
              molotov or an incendiary: they look and burn alike), flash, HE, decoy; the thrower is not perceived)
  seen        any -> area -> area @ by t;  seen_p (by name) player -> @ area -> @ by t (the player's only home)
  steps       any -> area -> area @ count -> area @ count @ by t;  any -> first_step by t;  runners any -> area -> by t
  contact     any -> area -> area @ by t
  first_kill  any -> the side that died -> side @ area -> side @ area @ by t; the side that died -> first_death (the
              kill feed names him) side @ player -> @ area -> @ by t; any -> first_kill_by side @ the killer -> @ by t
  weapon      class -> class @ by t; class -> weapon_p class @ player (shown in hand or in the kill feed) -> @ by t
  prev_first_death   player (his team's first death last round) -> @ area -> @ area @ won / lost
  shown       only pistols / a rifle (by the first duel) -> @ by t
  prev_result won / lost -> how (prev_outcome the parent); prev_eco under "lost"
  history     the family -> its setup -> the exact type; the family -> + the result -> the setup with it -> the exact
              type with it (history.py sets the parent and depth)
  triggers    id (any variant) -> id @ variant
Everything else stands alone at depth 0.

Absences (`absences`, the "does NOT happen" signs): for a sign X the other side usually perceives (`absence_universe`:
an untimed node of the grenades, sightings, footsteps, runners, fights, first kills, weapons or the triggers, in
INDICATOR_ABSENT_MIN_SHARE of the rounds), "no X by t" for each t of INDICATOR_ABSENT_SEC the round is still open at
(t before its setup moment), and "no X before they are set" (just before the setup moment: a confirmation, with no
warning). "No X by 30 s" is a subset of "no X by 20 s" (it needs the round open at 30 s too): the later times hang
under the first one; the setup moment's stands alone."""
from __future__ import annotations

import math

from src import config
from src.layer2_round.triggers.model import SPECS as TRIGGER_SPECS

ANY = "any"
ABSENT = "absent"                   # the id of a "does NOT happen" sign: variant "<key> @ by <t> s" or "<key> @ before set"
BEFORE_SET = "before set"
_ABSENT_IDS = frozenset({"nade", "seen", "steps", "runners", "contact", "first_kill", "weapon"})
_ABSENT_SKIP = frozenset({"I4", "U4", "K1"})    # already an absence (no T seen, a lull) or a read late in the round
NADE_KIND = {"molotov": "fire", "incendiary": "fire"}   # the T molotov and the CT incendiary: one fire grenade


def by_sec(t: float) -> list[str]:
    """The cumulative thresholds an occurrence at t meets: "by 20 s", "by 30 s", ..."""
    return [f"by {s:g} s" for s in config.INDICATOR_BY_SEC if t <= s]


def _chain(levels: list[tuple[str, str]], x: dict, times: bool = True) -> list[dict]:
    """Nodes from the general to the specific along `levels` ((id, variant) each), the last one also refined by every
    cumulative threshold when `times`."""
    out, parent = [], None
    for depth, (i, v) in enumerate(levels):
        out.append(_node(x, i, v, parent, depth))
        parent = f"{i}:{v}"
    if times:
        i, v = levels[-1]
        out += [_node(x, i, f"{v} @ {b}", parent, len(levels)) for b in by_sec(x["t"])]
    return out


def _node(x: dict, ind_id: str, variant: str, parent: str | None, depth: int) -> dict:
    return {"id": ind_id, "variant": variant, "t": x["t"], "perceived_by": x["perceived_by"],
            "evidence": x.get("evidence") or {}, "parent": parent, "depth": depth}


def _parts(v: str) -> list[str]:
    return v.split(" @ ")


def _seen(x: dict) -> list[dict]:
    player, area = (_parts(x["variant"]) + [""])[:2]
    # "this player in this area by t" has one home, the named chain: under the area chain too, it was the same sign
    # twice (same rounds, same words), shown as two Strong rows
    out = _chain([("seen", ANY), ("seen", area)], x)
    return out + _chain([("seen_p", player), ("seen_p", f"{player} @ {area}")], x)


def _first_kill(x: dict) -> list[dict]:
    victim, area = (_parts(x["variant"]) + [""])[:2]
    ev = x.get("evidence") or {}
    side, killer = ev.get("victim_side", ""), ev.get("killer")
    out = _chain([("first_kill", ANY), ("first_kill", side), ("first_kill", f"{side} @ {area}")], x)
    out += _under(_chain([("first_death", f"{side} @ {victim}"), ("first_death", f"{side} @ {victim} @ {area}")], x),
                  f"first_kill:{side}", 2)
    if killer and side in ("T", "CT"):
        out += _under(_chain([("first_kill_by", f"{'CT' if side == 'T' else 'T'} @ {killer}")], x),
                      f"first_kill:{ANY}", 1)
    return out


def _weapon(x: dict) -> list[dict]:
    out = _chain([("weapon", x["variant"])], x)
    who = (x.get("evidence") or {}).get("player")
    return out + (_under(_chain([("weapon_p", f"{x['variant']} @ {who}")], x), f"weapon:{x['variant']}", 1)
                  if who else [])


def _under(nodes: list[dict], parent: str, depth: int) -> list[dict]:
    """A chain hung under `parent` (its root's parent), every depth `depth` deeper."""
    return [n | {"parent": n["parent"] or parent, "depth": n["depth"] + depth} for n in nodes]


def _prev_first_death(x: dict) -> list[dict]:
    """The round before's first death (his team's, by name): him -> where -> and how that round ended."""
    steps = _accumulate(_parts(x["variant"]))
    return [_node(x, "prev_first_death", v, f"prev_first_death:{steps[d - 1]}" if d else None, d)
            for d, v in enumerate(steps)]


def _steps(x: dict) -> list[dict]:
    area, count = (_parts(x["variant"]) + [""])[:2]
    return _chain([("steps", ANY), ("steps", area), ("steps", f"{area} @ {count}")], x)


def _first_step(x: dict) -> list[dict]:
    return [_node(x, "first_step", b, f"steps:{ANY}", 1) for b in by_sec(x["t"])]


def _trigger(x: dict) -> list[dict]:
    if not x["variant"]:
        return [_node(x, x["id"], "", None, 0)]
    return [_node(x, x["id"], ANY, None, 0), _node(x, x["id"], x["variant"], f"{x['id']}:{ANY}", 1)]


def _prev_result(x: dict) -> list[dict]:
    won = x["variant"].split(" ", 1)[0]
    return [_node(x, "prev_outcome", won, None, 0), _node(x, "prev_result", x["variant"], f"prev_outcome:{won}", 1)]


def _nade(x: dict) -> list[dict]:
    """Any utility (and by when), then its kind, where it went off and by when (module doc)."""
    kind, area = (_parts(x["variant"]) + [""])[:2]
    kind = NADE_KIND.get(kind, kind)
    return _chain([("nade", ANY)], x) + _under(_chain([("nade", kind), ("nade", f"{kind} @ {area}")], x),
                                                f"nade:{ANY}", 1)


_TREES = {
    "nade": _nade,
    "seen": _seen,
    "steps": _steps,
    "first_step": _first_step,
    "runners": lambda x: _chain([("runners", ANY), ("runners", x["variant"])], x),
    "contact": lambda x: _chain([("contact", ANY), ("contact", _parts(x["variant"])[0])], x),
    "first_kill": _first_kill,
    "weapon": _weapon,
    "shown": lambda x: _chain([("shown", x["variant"])], x),
    "prev_result": _prev_result,
    "prev_first_death": _prev_first_death,
    "prev_eco": lambda x: [_node(x, "prev_outcome", "lost", None, 0), _node(x, "prev_eco", x["variant"],
                                                                             "prev_outcome:lost", 1)],
}


def _accumulate(parts: list[str]) -> list[str]:
    """["smoke", "Mid"] -> ["smoke", "smoke @ Mid"]."""
    return [" @ ".join(parts[:i + 1]) for i in range(len(parts))]


def expand(instances: list[dict]) -> list[dict]:
    """Every occurrence as its nodes (module doc), each {id, variant, t, perceived_by, evidence, parent, depth}."""
    out = []
    for x in instances:
        if x["id"] in _TREES:
            out += _TREES[x["id"]](x)
        elif x["id"] in TRIGGER_SPECS:
            out += _trigger(x)
        else:
            parent = x.get("parent")
            out.append(_node(x, x["id"], x["variant"], parent, x.get("depth", 1) if parent else 0))
    return out


def absent_base(node: dict) -> bool:
    """A node whose absence is a sign (module doc): untimed, naming no player."""
    i, v = node["id"], node["variant"]
    if " @ by " in v or i in _ABSENT_SKIP or (i == "seen" and node["depth"] >= 3):
        return False
    return i in _ABSENT_IDS or i in TRIGGER_SPECS


def absence_universe(rounds: list[list[dict]]) -> list[str]:
    """The keys whose absence is searched: absent_base nodes in INDICATOR_ABSENT_MIN_SHARE of `rounds` (each round's
    nodes, cut at its setup moment), at least INDICATOR_MIN_N."""
    counts: dict[str, int] = {}
    for nodes in rounds:
        for k in {f"{x['id']}:{x['variant']}" for x in nodes if absent_base(x)}:
            counts[k] = counts.get(k, 0) + 1
    need = max(config.INDICATOR_MIN_N, math.ceil(config.INDICATOR_ABSENT_MIN_SHARE * len(rounds)))
    return sorted(k for k, c in counts.items() if c >= need)


def absences(nodes: list[dict], setup_t: float, universe: list[str], perceived_by: str) -> list[dict]:
    """One round's "does NOT happen" signs (module doc) from its nodes cut at its setup moment `setup_t`."""
    first: dict[str, float] = {}
    for x in nodes:
        k = f"{x['id']}:{x['variant']}"
        first[k] = min(first.get(k, math.inf), x["t"])
    by, out = config.INDICATOR_ABSENT_SEC, []
    for k in universe:
        t = first.get(k, math.inf)
        mk = lambda v, at, parent, depth: {"id": ABSENT, "variant": f"{k} @ {v}", "t": at,   # noqa: E731
                                           "perceived_by": perceived_by, "evidence": {}, "parent": parent,
                                           "depth": depth}
        if t >= setup_t:
            out.append(mk(BEFORE_SET, setup_t - 1e-3, None, 0))
        out += [mk(f"by {b:g} s", b, None if b == by[0] else f"{ABSENT}:{k} @ by {by[0]:g} s", int(b != by[0]))
                for b in by if b < setup_t and t > b]
    return out
