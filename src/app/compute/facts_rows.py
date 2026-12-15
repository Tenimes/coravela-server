"""The facts store's round and player rows (facts.py), one round at a time from its layer-2 TRound (score, streak,
result, plant, the round's classes), the bundle's meta and kill feed (facts_demo.py) and what the team's results say
about the round (`extra`: formation, family, setup moment, pace, the opponents' T pace on CT rounds); the clutch by
the clutches reader's own rule (src/layer3_reads/clutches.py `starts`)."""
from __future__ import annotations

from dataclasses import dataclass, field

from src import config
from src.app.compute import facts_results
from src.app.compute.economy_ledger import buy_class, match_point
from src.app.compute.facts_demo import Demo, kill_detail
from src.layer2_round.geometry import Geometry
from src.layer2_round.model import TRound
from src.layer2_round.round_roles import roles
from src.layer2_round.round_timeline import Timeline
from src.layer2_round.site_hits import episodes, hits_at, primary
from src.layer2_round.tactical_map import SITES
from src.layer3_reads.clutches import starts
from src.layer3_reads.indicators.public import in_half


@dataclass
class Round:
    """One round of the scouted team: its TRound (`tr`: the T lane, `tr.ct` the CT lane) and who is who."""
    key: str
    n: int                                        # in-game round number (1-based)
    rnd: int                                      # the bundle's round index
    side: str                                     # the scouted team's side
    tr: TRound
    team_of: dict[str, str] = field(default_factory=dict)      # steamid -> "us" / "them"
    side_of: dict[str, str] = field(default_factory=dict)      # steamid -> "T" / "CT"
    kills: list[dict] = field(default_factory=list)            # the kill feed, by time, with steamids
    deaths: dict[str, float] = field(default_factory=dict)     # steamid -> when he died
    hit_t: float | None = None                                 # the round's T hit (ours on T, theirs on CT)
    entry: tuple[str | None, str | None, str | None] = (None, None, None)   # t_entry: (player, entrance, site)

    @property
    def plant_t(self) -> float | None:
        return self.tr.plant[0] if self.tr.plant else None

    @property
    def won(self) -> bool | None:
        """The scouted team won the round (the TRound's `won` is the Ts')."""
        return None if self.tr.won is None else (self.tr.won if self.side == "T" else not self.tr.won)

    def players(self) -> list[str]:
        return list(self.tr.players) + list(self.tr.ct.players)

    def enemy_kills(self) -> list[dict]:
        return [k for k in self.kills if k["team"] is not None and k["victim_team"] not in (None, k["team"])]

    def alive(self, team: str, t: float) -> int:
        """The team's players alive just before t (a death at t itself still counts him alive)."""
        return sum(1 for p, w in self.team_of.items() if w == team and self.deaths.get(p, float("inf")) >= t)


def round_ctx(d: Demo, tr: TRound, side: str) -> Round:
    n = int(tr.key.rsplit(":", 1)[1])
    r = Round(tr.key, n, n - 1, side, tr)
    for lane, s in ((tr, "T"), (tr.ct, "CT")):
        for p in lane.players:
            r.team_of[p], r.side_of[p] = ("us" if s == side else "them"), s
    for k in sorted((k for k in d.bundle.kills if int(k.get("round", -1)) == r.rnd), key=lambda k: k["t"]):
        a, v = d.who(r.rnd, k.get("attacker")), d.who(r.rnd, k.get("victim"))
        r.kills.append({**k, "a": a, "v": v, "team": r.team_of.get(a), "victim_team": r.team_of.get(v),
                        "gun": kill_detail(str(k.get("weapon", "")))})
        if v is not None and v not in r.deaths:
            r.deaths[v] = float(k["t"])
    for lane in (tr, tr.ct):                # a death the kill feed does not name (the lane's alive -> dead)
        for x in lane.deaths:
            r.deaths.setdefault(x.player, float(x.t))
    return r


def t_entry(tr: TRound, geo: Geometry) -> tuple[str | None, str | None, str | None]:
    """(the entry player, the entrance he came into the site through, the site) of the round's T lane (ours on T,
    theirs on CT), by the player cards' rule (src/layer2_round/ct_holds.py t_round_holds: layer 2's round_roles on the
    primary attempt, its door time as the commit), so the scouted team's entry here is players.role's entry. The
    entrance is round_roles' entry region: the region he stood in just before stepping onto the site, named by its
    entrance (Ancient: A Main, Donut on A; Ramp, Cave on B), else the region itself (a CT-side wrap: CT Lane; a duel
    in the door: the door region). All None without an attempt."""
    tl = Timeline(tr, geo)
    main = primary([e for s in SITES for e in episodes(hits_at(tl, s))])
    if main is None:
        return None, None, None
    x = roles(tl, main, main.door_t)
    return (x.entry, x.entry_region, main.site) if x.entry is not None else (None, None, None)


def post_pistol(half_round: int | None, streak: int) -> dict:
    """post_pistol: the round right after a regulation half's pistol (half_round 2); post_pistol_won: the scouted team
    won that pistol, read from the streak before this round (its sign is the previous round's result, the pistol;
    the pistol's row need not be in the store); anti_eco / opp_anti_eco: the pistol's winner (us / them) buying
    against the loser's eco, whatever the Economy tab's class says."""
    post = half_round == 2
    won = (streak > 0) if post and streak != 0 else None
    return {"post_pistol": post, "post_pistol_won": won, "anti_eco": won is True, "opp_anti_eco": won is False}


def _death_area(d: Demo, r: Round, k: dict | None) -> str | None:
    """The area a kill-feed row's victim stood in just before he died (the events' rule: one sample earlier)."""
    return None if k is None else d.place(d.region(r.rnd, k["v"], k["t"] - 1.0 / config.SAMPLE_HZ))[0]


def _first_kill(d: Demo, r: Round) -> dict:
    """The opening duel (the round's first enemy kill) and each team's first death in the kill feed, any cause."""
    firsts = {f"first_death_area_{w}": _death_area(d, r, next((k for k in r.kills if k["victim_team"] == w), None))
              for w in ("us", "them")}
    ks = r.enemy_kills()
    if not ks:
        return {"first_kill_team": None, "first_kill_player": None, "first_death_player": None,
                "first_death_team": None, "first_death_area": None, "opening_area": None, **firsts}
    k = ks[0]
    area = _death_area(d, r, k)
    return {"first_kill_team": k["team"], "first_kill_player": d.names.get(k["a"], k["a"]),
            "first_death_player": d.names.get(k["v"], k["v"]), "first_death_team": k["victim_team"],
            "first_death_area": area, "opening_area": area, **firsts}


def round_row(d: Demo, r: Round, info: dict, extra: dict, map_key: str) -> dict:
    """One rounds-table row (facts_schema.ROUNDS)."""
    tr, side, opp = r.tr, r.side, "CT" if r.side == "T" else "T"
    m, pub = d.meta.get(r.rnd, {}), d.public.get(r.key, {})
    us, them = tr.score if tr.score is not None else (None, None)
    ks = r.enemy_kills()
    ot = bool(tr.is_ot)
    half_round = in_half({"n": r.n, "half": int(tr.half), "ot": ot})
    return {"key": r.key, "match": d.stem, "round": r.n, "map": map_key, "opponent": info.get("opponent"),
            "event": info.get("event"), "date": info.get("date"), "side": side, "half": int(tr.half),
            "half_round": half_round, "ot": ot, "pistol": bool(m.get("is_pistol", False)),
            **post_pistol(half_round, int(tr.streak)),
            "match_point": match_point([us, them], int(m.get("rounds_played", r.rnd))) if us is not None else None,
            "buy": buy_class(m, side), "opp_buy": buy_class(m, opp),
            "money": int(m.get(f"money_{side}", 0) or 0), "opp_money": int(m.get(f"money_{opp}", 0) or 0),
            "equipment": int(m.get(f"equip_{side}", 0) or 0), "opp_equipment": int(m.get(f"equip_{opp}", 0) or 0),
            "score_us": us, "score_them": them, "streak": int(tr.streak), "prev_won": None, "prev_buy": None,
            "won": r.won, "end_reason": tr.end_reason or None, "end_t": round(float(tr.end_t), 2),
            "plant": tr.plant[1] if tr.plant else None,
            "plant_t": round(float(tr.plant[0]), 2) if tr.plant else None, "hit_site": pub.get("hit_site"),
            "kills_us": sum(k["team"] == "us" for k in ks), "kills_them": sum(k["team"] == "them" for k in ks),
            "survivors": sum(1 for p, w in r.team_of.items() if w == "us" and p not in r.deaths),
            "opp_survivors": sum(1 for p, w in r.team_of.items() if w == "them" and p not in r.deaths),
            **_first_kill(d, r), "timeout": pub.get("timeout"), **_clutch(d, r),
            "score_diff": None if us is None else us - them, "prev_plant": None, "prev_hit_site": None,
            "prev_family": None, "changed_site": None, **extra}


def _clutch(d: Demo, r: Round) -> dict:
    """The round's clutch (clutches.py's rule: the first death that leaves a side one man against one or more), either
    team; in a round where both sides end up alone, the scouted team's (so every clutch of ours is a row, and a 1v1
    of ours shows as one)."""
    cs = sorted(starts(r.tr), key=lambda c: (c[1] != r.side, c[2]))
    if not cs:
        return {"clutch_player": None, "clutch_vs": None, "clutch_won": None, "clutch_team": None}
    p, side, _, n = cs[0]
    team = "us" if side == r.side else "them"
    return {"clutch_player": d.names.get(p, p), "clutch_vs": int(n), "clutch_team": team,
            "clutch_won": None if r.won is None else (r.won if team == "us" else not r.won)}


NO_AT_SETUP = {"opp_at_our_setup": None, "opp_at_our_A": None, "opp_at_our_Mid": None, "opp_at_our_B": None}


def opp_at_setup(d: Demo, r: Round, t: float | None, groups: dict[str, str]) -> dict:
    """opp_at_our_*: the other team's living players at the scouted team's setup moment t, each at his last movement
    sample at or before t, his region's formation area counted in its group (`groups`: the map's levels.area_groups,
    as the setup columns count); a player outside the editor's regions is left out. Null without t."""
    if t is None:
        return NO_AT_SETUP
    areas = [d.area_of.get(reg) for p, w in r.team_of.items() if w == "them"
             if (reg := d.region(r.rnd, p, t, living=True)) is not None]
    names = sorted({a for a in areas if a is not None})
    by = facts_results.group_counts([areas.count(a) for a in names], names, groups)
    return {"opp_at_our_setup": by["setup"], "opp_at_our_A": by["A"], "opp_at_our_Mid": by["Mid"],
            "opp_at_our_B": by["B"]}


def chain(rows: list[dict]) -> None:
    """prev_*: the scouted team's round before in the same half of the same match, when it is there; changed_site:
    the hit site against that round's (null when either has none)."""
    at = {(x["match"], x["round"]): x for x in rows}
    for x in rows:
        p = at.get((x["match"], x["round"] - 1))
        if p is not None and p["half"] == x["half"]:
            for col in ("won", "buy", "plant", "hit_site", "family"):
                x[f"prev_{col}"] = p[col]
        both = x["hit_site"] is not None and x["prev_hit_site"] is not None
        x["changed_site"] = x["hit_site"] != x["prev_hit_site"] if both else None


def _buy(d: Demo, rnd: int, side: str, sid: str) -> tuple[int | None, int | None]:
    try:
        b = d.buys.loc[(rnd, side, sid)]
    except (KeyError, TypeError, AttributeError):
        return None, None
    return int(b["spent"]), int(b["kept"])


def player_rows(d: Demo, r: Round, regulars: set[str], cards: dict, map_key: str) -> list[dict]:
    """The round's players (both lanes: every player alive at some point of it), facts_schema.PLAYERS."""
    slot_of = {sid: slot for slot, sid in d.slots.get(r.rnd, {}).items()}
    ks = r.enemy_kills()
    first = ks[0] if ks else None
    won = r.won
    entry, entrance, site = r.entry
    out = []
    for p in r.players():
        kit = d.kits.get(r.rnd, {}).get(slot_of.get(p, ""), {})
        spent, kept = _buy(d, r.rnd, r.side_of[p], p)
        mine = [k for k in ks if k["a"] == p]
        spot, role = cards.get((r.key, p), (None, None))
        bought = d.carried.get((r.rnd, p), [])
        lost = won is not None and (won if r.team_of[p] == "them" else not won)
        out.append({"key": r.key, "match": d.stem, "round": r.n, "map": map_key, "player": d.names.get(p, p),
                    "steamid": p, "team": r.team_of[p], "standin": r.team_of[p] == "us" and p not in regulars,
                    "side": r.side_of[p], "primary": kit.get("gun"), "secondary": kit.get("pistol"),
                    "armor": kit.get("armor"), "helmet": kit.get("helmet"), "defuser": kit.get("kit"),
                    "grenades_bought": bought, "grenades_thrown": d.thrown.get((r.rnd, p), []),
                    "spent": spent, "money_left": kept,
                    "kills": len(mine), "headshots": sum(bool(k.get("headshot")) for k in mine),
                    "died": p in r.deaths, "death_t": round(r.deaths[p], 2) if p in r.deaths else None,
                    "first_kill": first is not None and first["a"] == p,
                    "first_death": first is not None and first["v"] == p,
                    "opener": first is not None and p in (first["a"], first["v"]), "spot": spot, "role": role,
                    "saved": lost and p not in r.deaths, "damage": d.damage.get((r.rnd, p), 0),
                    "enemies_flashed": d.flashed.get((r.rnd, p), 0),
                    "entry_from": entrance if p == entry else None, "entry_site": site if p == entry else None})
    return out
