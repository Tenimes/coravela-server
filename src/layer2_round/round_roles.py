"""P5: who did what in the primary attempt (design section 4, P5).

  entry       first onto the site, or first in a firearm duel at its door (with "died, traded by")
  bomb        the carrier at the commit
  lurker      detached from the pack by TRAVEL distance (region matrix), alone, outside the attempt's
              staging and door; typed before the attempt (active / quiet) and after (flank / late join / hold)
  O players   who stayed on the other site, away from the pack
  awp         modal weapon before the attempt (AWP, scout, auto-sniper)
  default_pos each player's modal region before the commit (counted across rounds by the playbook)
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field

import numpy as np

from src import config
from src.layer2_round.model import Contact
from src.layer2_round.site_hits import Episode
from src.layer2_round.tactical_map import SITES
from src.layer2_round.round_timeline import Timeline

SNIPERS = {"AWP": "awp", "Scout": "scout", "SCAR": "auto", "G3SG1": "auto"}


@dataclass
class Lurk:
    player: str
    region: str
    pre: str                      # "active" / "quiet" before the attempt
    post: str                     # "flank" / "late join" / "hold" / "died" / "planted" / "hit" (solo)
    contact_region: str | None = None
    died_t: float | None = None


@dataclass
class Roles:
    entry: str | None = None
    entry_region: str | None = None
    entry_died: bool = False
    traded_by: str | None = None
    bomb: str | None = None
    lurkers: list[Lurk] = field(default_factory=list)
    o_players: list[str] = field(default_factory=list)
    snipers: list[tuple[str, str, str]] = field(default_factory=list)   # (player, awp/scout/auto, region)
    default_pos: dict[str, str] = field(default_factory=dict)


def other(site: str) -> str:
    return SITES[1] if site == SITES[0] else SITES[0]


def roles(tl: Timeline, ep: Episode, commit_t: float) -> Roles:
    w0, w1 = tl.index(config.TACTICS_PRE_WINDOW_START_SEC), tl.index(ep.t_start)
    out = Roles()
    out.entry, out.entry_region, out.entry_died, out.traded_by = _entry(tl, ep, commit_t)
    out.bomb = _carrier(tl, commit_t)
    joined = tl.in_zone(tl.z.site[ep.site])[:, w1:tl.index(ep.t_end) + 1].any(axis=1)
    out.o_players = [p for p in _o_players(tl, ep.site, w0, w1) if not joined[tl.players.index(p)]]
    out.lurkers = _lurkers(tl, ep, w0, w1, out.o_players)
    out.snipers = _snipers(tl, w0, w1)
    out.default_pos = {p: _modal(tl.regions[k, w0:tl.index(commit_t) + 1][tl.counted[k, w0:tl.index(commit_t) + 1]])
                       for k, p in enumerate(tl.players)}
    return out


# ── entry and trade ──────────────────────────────────────────────────────────

def _entry(tl: Timeline, ep: Episode, commit_t: float) -> tuple[str | None, str | None, bool, str | None]:
    s, z = ep.site, tl.z
    start = max(commit_t, ep.door_t) - config.TACTICS_ENTRY_PAD_SEC
    i0 = tl.index(start)
    on = tl.in_zone(z.site[s])
    first_on = [(int(np.argmax(on[k, i0:])) + i0, k) for k in range(len(tl.players)) if on[k, i0:].any()]
    a = min(first_on) if first_on else None
    duel = next((c for c in sorted(tl.r.contacts, key=lambda c: c.t)
                 if c.firearm and c.kind in ("hurt_dealt", "hurt_taken") and c.region in z.door[s] and c.t >= start), None)
    if a is not None and (duel is None or tl.times[a[0]] <= duel.t + config.TACTICS_ENTRY_PAD_SEC):
        who, region = tl.players[a[1]], str(tl.regions[a[1], max(0, a[0] - 1)])
    elif duel is not None:
        who, region = duel.player, duel.region
    else:
        return None, None, False, None
    region = z.entry_name.get(region, region)          # "A Long" is printed as its entrance, "A Main"
    died = tl.r.death_t(who)
    entry_died = died is not None and ep.door_t <= died <= ep.t_end
    return who, region, entry_died, _trade(tl.r.contacts, who) if entry_died else None


def _trade(contacts: list[Contact], victim: str) -> str | None:
    """The teammate who killed the victim's killer within TRADE_SEC."""
    death = next((c for c in contacts if c.kind == "death" and c.player == victim), None)
    if death is None or death.other is None:
        return None
    trade = next((c for c in contacts if c.kind == "kill" and c.other == death.other
                  and death.t <= c.t <= death.t + config.TACTICS_TRADE_SEC), None)
    return trade.player if trade else None


def _carrier(tl: Timeline, t: float) -> str | None:
    """Who had the bomb at the commit, else early in the round, else just before the plant (the planter): a dropped
    bomb at the commit once left "bomb ?" on planted rounds."""
    if tl.r.carrier is None:
        return None
    plant = [tl.r.plant[0] - config.TACTICS_CARRIER_PLANT_LOOKBACK_SEC] if tl.r.plant else []
    for when in (t, config.TACTICS_PRE_WINDOW_START_SEC, *plant):
        who = str(tl.r.carrier[tl.index(when)])
        if who:
            return who
    return None


# ── the pack, O players and lurkers ──────────────────────────────────────────

def _pack(tl: Timeline, s: str, i: int) -> tuple[list[int], str | None]:
    """The need(t) counted players nearest the site, and their modal region (tie -> nearer)."""
    rows = [k for k in np.argsort(tl.navd[s][:, i]) if tl.counted[k, i] and np.isfinite(tl.navd[s][k, i])]
    pack = rows[: int(tl.need[i])]
    if not pack:
        return [], None
    count = Counter(str(tl.regions[k, i]) for k in pack)
    best = max(count.values())
    return pack, next(str(tl.regions[k, i]) for k in pack if count[str(tl.regions[k, i])] == best)


def _o_players(tl: Timeline, s: str, w0: int, w1: int) -> list[str]:
    o = other(s)
    zone = (tl.z.stage[o] | tl.z.door[o]) - tl.z.mid
    sep = config.TACTICS_LURK_SEP_NAV_U
    out = []
    span = range(w0, w1 + 1)
    for k, p in enumerate(tl.players):
        live = [i for i in span if tl.counted[k, i]]
        if not live:
            continue
        at_o = sum(tl.regions[k, i] in zone for i in live) / len(live)
        far = sum(tl.geo.between(str(tl.regions[k, i]), _pack(tl, s, i)[1] or "") >= sep for i in live) / len(live)
        if at_o >= config.TACTICS_OTHER_SITE_MIN_SHARE and far >= config.TACTICS_OTHER_SITE_SEP_SHARE:
            out.append(p)
    return out


def _detached_seconds(tl: Timeline, s: str, w0: int, w1: int) -> Counter:
    """Seconds each player spent far (travel) from the pack and from every other far player."""
    sep, z = config.TACTICS_LURK_SEP_NAV_U, tl.z
    near_site = z.stage[s] | z.door[s] | z.spawn_t
    alone: Counter = Counter()
    for i in range(w0, w1 + 1):
        if tl.alive_n[i] < config.TACTICS_LURK_MIN_ALIVE:
            continue
        pack, pr = _pack(tl, s, i)
        if pr is None:
            continue
        cand = [k for k in range(len(tl.players)) if tl.counted[k, i] and tl.r.alive[tl.players[k]][i]
                and k not in pack and tl.regions[k, i] not in near_site
                and tl.geo.between(str(tl.regions[k, i]), pr) >= sep]
        for k in cand:
            if all(tl.geo.between(str(tl.regions[k, i]), str(tl.regions[j, i])) >= sep for j in cand if j != k):
                alone[tl.players[k]] += tl.dt
    return alone


def _lurkers(tl: Timeline, ep: Episode, w0: int, w1: int, o_players: list[str]) -> list[Lurk]:
    s = ep.site
    if ep.solo:
        k = max(range(len(tl.players)), key=lambda k: tl.in_zone(tl.z.door[s])[k, tl.index(ep.t_start):].sum())
        return [Lurk(tl.players[k], tl.player_region(tl.players[k], tl.index(ep.t_start)), "quiet",
                     "planted" if ep.plant else "hit")]
    out = []
    for p, sec in _detached_seconds(tl, s, w0, w1).most_common():
        if sec < config.TACTICS_LURK_MIN_SEC or (p in o_players and len(o_players) >= 2):
            continue
        died = tl.r.death_t(p)
        at = tl.index(min(ep.t_start, died) if died is not None else ep.t_start)
        region = tl.player_region(p, at)
        if min((tl.geo.tmap.hop(region, d) for d in tl.z.door[s]), default=99) < config.TACTICS_STAGE_HOPS:
            continue      # a second entry path, shown in the shape
        out.append(_lurk_type(tl, ep, p, region, died))
        if len(out) >= config.TACTICS_LURK_MAX:
            break
    return out


def _lurk_type(tl: Timeline, ep: Episode, p: str, region: str, died: float | None) -> Lurk:
    mine = sorted((c for c in tl.r.contacts if c.player == p and c.firearm), key=lambda c: c.t)
    pre = "active" if any(c.t < ep.t_start for c in mine) else "quiet"
    first = mine[0].region if mine else None
    if died is not None and died < ep.t_start:
        return Lurk(p, region, pre, "died", first, died)
    s, o = ep.site, other(ep.site)
    after = [c for c in mine if c.t >= ep.t_start]
    k = tl.players.index(p)
    i0 = tl.index(ep.t_start)
    w = tl.samples(config.TACTICS_RISE_WINDOW_SEC)
    d_o = tl.navd[o][k]
    pushes_o = any(d_o[i - w] - d_o[i] >= config.TACTICS_RISE_U for i in range(i0 + w, len(tl.times))
                   if np.isfinite(d_o[i]) and np.isfinite(d_o[i - w]))
    if any(c.region not in tl.z.door[s] for c in after) or pushes_o:
        post = "flank"
    elif tl.in_zone(tl.z.door[s])[k, i0:].any():
        post = "late join"
    else:
        post = "hold"
    return Lurk(p, region, pre, post, first, died)


def _snipers(tl: Timeline, w0: int, w1: int) -> list[tuple[str, str, str]]:
    out = []
    for k, p in enumerate(tl.players):
        held = Counter(str(w) for w in tl.r.weapon.get(p, np.array([]))[w0:w1 + 1] if w is not None)
        if not held:
            continue
        weapon = held.most_common(1)[0][0]
        if weapon in SNIPERS:
            out.append((p, SNIPERS[weapon], _modal(tl.regions[k, w0:w1 + 1][tl.counted[k, w0:w1 + 1]])))
    return out


def _modal(regions: np.ndarray) -> str:
    count = Counter(str(r) for r in regions)
    return count.most_common(1)[0][0] if count else ""
