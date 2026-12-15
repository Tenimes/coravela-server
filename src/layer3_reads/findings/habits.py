"""Kind C, habits (designs/indicators_v2_design.md, section 2.C): "P does Y in k of n", no search and no p-value: a
fixed list (FINDINGS_HABITS) asked once per player (or the team) and behaviour, each a rate with its matches and
the field's rate where the field has the same data.

  ct_spot / ct_awp_spot   his spot (the player cards' rule: facts' players.spot), all his CT rounds; and for an AWPer
                          with and without the AWP
  ct_early_push           a push (layer 2's, facts' push events) by FINDINGS_EARLY_PUSH_SEC, by area, and "his
                          ground": the areas of one group where he is the team's main early pusher, together (the
                          Cave / Ramp of finding 5); its median time, what it got (his kills and deaths by
                          FINDINGS_HABIT_OUTCOME_SEC), whether any situation moves it (the grid's contexts)
  ct_opening_duel         the round's opening duel taken by him, by area (won / lost in the controls)
  t_entry / t_lurk        the first man in on the site hit / away from it (the player cards' roles), by site
  t_opening_death         the round's first death is his, by area
  early_grenade           his grenade of a kind going off in an area by FINDINGS_EARLY_UTILITY_SEC
  team_utility            the team's grenade of a kind in an area by FINDINGS_EARLY_UTILITY_SEC
  team_round_play         the T side's pistol and eco rounds: the site and a hit by FINDINGS_FAST_HIT_SEC
  spot_repeat             his spot the same as his previous round's, against his spots shuffled within each match
                          (the one tested habit: a lead at BH q FINDINGS_REPEAT_Q over the players asked)

A habit is a card when k >= FINDINGS_MIN_ROUNDS, it is there in FINDINGS_MIN_MATCHES matches, it is at least
FINDINGS_HABIT_MIN_RATE of his opportunities (a rate a coach can plan on), and it is FINDINGS_HABIT_MIN_SHARE of his
opportunities or FINDINGS_HABIT_TEAM_SHARE of the team's rounds with it ("the early Cave push is Krabeni's"). Its
origin comes from the field (`origin`: "theirs" only when the team's rate differs from the other teams'). The CT spots
are one card, "who stands where" (`spots_card`), their own early grenades one card (`utility_card`: the map's
standard ones left out), the spot repeat only "checked" lines. A habit card (model.Card): y "<habit id>:<what>" (`y_of` gives the result's
record), its player the id's third part ("team" for the team's), k of n his rounds with it of his
opportunities, k0 of n0 the team's rounds where a teammate did it, held {by_match, opponents, opponents_played,
own: his k of the team's rounds with it}, rounds {both, x_only, y_only, at: key -> its moment}, p None (no test;
the spot repeat's lead has one).

`habits(frame, side)` -> (cards, checked); `python -m src.layer3_reads.findings.habits <facts.json>`."""
from __future__ import annotations

from collections import defaultdict

import numpy as np
import pandas as pd
from scipy.stats import fisher_exact

from src import config
from src.layer3_reads.findings import stats
from src.layer3_reads.findings.frame import CONTEXTS, Frame
from src.layer3_reads.findings.model import KIND_HABIT, Card, Checked
from src.layer3_reads.indicators.search import bh

# a habit's id -> the Y class of the result's words (result.py reads a habit card's y "<id>:<what>" through `y_of`)
HABIT_CLS = {"ct_spot": "spot", "ct_spots": "spots", "ct_awp_spot": "spot", "ct_early_push": "push", "t_entry": "entry", "t_lurk": "lurk",
             "t_opening_death": "opening_death", "ct_opening_duel": "opening_duel", "early_grenade": "utility",
             "team_utility": "utility", "team_round_play": "round_play", "spot_repeat": "spot_repeat"}
NADE_WORDS = {"smoke": "a smoke", "flash": "a flash", "molotov": "a molotov", "he": "an HE grenade",
              "decoy": "a decoy"}


def y_of(card: Card) -> dict:
    """A habit card's Y as the result's record {cls, value, player?}: the player is the card id's third part."""
    hid, _, what = card.y.partition(":")
    player = card.id.split(":")[2]
    return {"cls": HABIT_CLS.get(hid, hid), "value": what} | ({} if player == "team" else {"player": player})


def _clock(t: float) -> str:
    return f"{int(t // 60)}:{int(t % 60):02d}"


class _Data:
    """The side's rounds, players and events, indexed for the habit questions."""

    def __init__(self, frame: Frame, side: str):
        self.side = side
        self.team, self.field = frame(side)
        p, e = frame.players, frame.events
        self.us = p[(p["team"] == "us") & (p["side"] == side)]
        self.e_us = e[(e["team"] == "us") & (e["side"] == side)]
        self.e_them = e[(e["team"] == "them") & (e["side"] == side)]
        self.kills = e[e["kind"] == "kill"]
        self.match = dict(zip(frame.rounds["key"], frame.rounds["match"]))
        self.opponent = dict(zip(frame.rounds["key"], frame.rounds["opponent"]))
        self.team_keys = list(self.team["key"])
        self.field_keys = list(self.field["key"])
        self.opp = dict(zip(self.field["key"], self.field["team"]))

    def rounds_of(self, player: str) -> list[str]:
        return list(self.us.loc[self.us["player"] == player, "key"])

    def players(self) -> list[str]:
        return list(self.us["player"].value_counts().index)


def candidate(d: _Data, hid: str, player: str | None, what: str, words: str, his: dict[str, float | None],
              opp: list[str], team_has: set[str], field: tuple[int, int] | None = None,
              controls: list | None = None) -> dict:
    """One habit asked: `his` the rounds with it (key -> the moment, None for a whole-round habit), `opp` his
    opportunities, `team_has` the team's rounds with it by anyone, `field` (k, n) the field's rounds with it."""
    keys = set(his) & set(opp)
    others = team_has - keys
    by_match: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for k in opp:
        by_match[d.match[k]][1] += 1
        by_match[d.match[k]][0] += int(k in keys)
    return {"hid": hid, "player": player, "what": what, "words": words, "k": len(keys), "n": len(opp),
            "k_team": len(team_has), "share": len(keys) / len(opp) if opp else 0.0,
            # a team habit has no owner to share it with
            "team_share": len(keys) / len(team_has) if team_has and player else 0.0, "k0": len(others),
            "n0": len(d.team_keys), "matches": sum(1 for v in by_match.values() if v[0]),
            "played": len(by_match), "by_match": dict(by_match), "field": field,
            "opponents": len({d.opponent[k] for k in keys}), "opponents_played": len({d.opponent[k] for k in opp}),
            "at": {k: his[k] for k in sorted(keys) if his[k] is not None}, "both": sorted(keys),
            "x_only": sorted(set(opp) - keys), "y_only": sorted(others), "controls": controls or []}


def plannable(c: dict) -> bool:
    """A rate a coach can plan on: FINDINGS_MIN_ROUNDS rounds in FINDINGS_MIN_MATCHES matches and at least
    FINDINGS_HABIT_MIN_RATE of his opportunities (a habit of one round in ten is not one to prepare for)."""
    return (c["k"] >= config.FINDINGS_MIN_ROUNDS and c["matches"] >= config.FINDINGS_MIN_MATCHES
            and c["share"] >= config.FINDINGS_HABIT_MIN_RATE - 1e-9)


def passes(c: dict) -> bool:
    """A habit card: `plannable`, and his (most of his opportunities, or most of the team's rounds with it)."""
    return (plannable(c)
            and (c["share"] >= config.FINDINGS_HABIT_MIN_SHARE - 1e-9
                 or c["team_share"] >= config.FINDINGS_HABIT_TEAM_SHARE - 1e-9))


def _spots(d: _Data, player: str, rows: pd.DataFrame, hid: str, note: str) -> list[dict]:
    """His spot shares over `rows` (his rounds of one kind)."""
    out = []
    opp = list(rows["key"])
    for spot in rows["spot"].dropna().unique():
        his = {k: None for k in rows.loc[rows["spot"] == spot, "key"]}
        team_has = set(d.us.loc[d.us["spot"] == spot, "key"]) & set(opp) | set(his)
        out.append(candidate(d, hid, player, spot, f"{player} holds {spot}{note}", his, opp, team_has))
    return out


def ct_spots(d: _Data) -> list[dict]:
    out = []
    for pl in d.players():
        rows = d.us[d.us["player"] == pl]
        out += _spots(d, pl, rows, "ct_spot", "")
        awp = rows["primary"] == "AWP"
        if awp.sum() >= config.FINDINGS_MIN_ROUNDS:
            out += _spots(d, pl, rows[awp], "ct_awp_spot", " with the AWP")
            out += _spots(d, pl, rows[~awp], "ct_awp_spot", " without the AWP")
    return out


def _first_t(ev: pd.DataFrame) -> dict[str, float]:
    return ev.groupby("key")["t"].min().to_dict()


def _ground(pushes: pd.DataFrame, player: str) -> list[str]:
    """His ground: the areas of one group where he is the team's main early pusher (rounds), the group with most."""
    per = pushes.drop_duplicates(["key", "player", "area"]).groupby(["area", "player"]).size().unstack(fill_value=0)
    if player not in per.columns:
        return []
    mine = per.index[(per[player] == per.max(axis=1)) & (per[player] > 0)]
    group = pushes.drop_duplicates("area").set_index("area")["group"]
    by_g: dict[str, list[str]] = defaultdict(list)
    for a in mine:
        by_g[group[a]].append(a)
    best = max(by_g.values(), key=lambda a: per.loc[a, player].sum(), default=[])
    return sorted(best, key=lambda a: -per.loc[a, player]) if len(best) > 1 else []


def ct_pushes(d: _Data) -> list[dict]:
    early = config.FINDINGS_EARLY_PUSH_SEC
    pu = d.e_us[(d.e_us["kind"] == "push") & (d.e_us["t"] <= early)]
    fpu = d.e_them[(d.e_them["kind"] == "push") & (d.e_them["t"] <= early)]
    out = []
    for pl in d.players():
        opp = d.rounds_of(pl)
        sets = [[a] for a in pu.loc[pu["player"] == pl, "area"].unique()]
        ground = _ground(pu, pl)
        sets += [ground] if ground else []
        for areas in sets:
            mine = pu[(pu["player"] == pl) & pu["area"].isin(areas)]
            team_has = set(pu.loc[pu["area"].isin(areas), "key"])
            fk = fpu[fpu["area"].isin(areas)]
            name = " / ".join(areas)
            c = candidate(d, "ct_early_push", pl, name, f"{pl} pushes into {name} by {_clock(early)}",
                          _first_t(mine), opp, team_has, (fk["key"].nunique(), len(d.field_keys)))
            c["controls"] = _push_controls(d, c, pl, fk) if passes(c) else []
            c["areas"] = areas
            if passes(c):
                _push_words(c, mine)
            out.append(c)
    return _drop_covered(out)


def _push_words(c: dict, mine: pd.DataFrame) -> None:
    """A push card's sentence and action from its data, in place: the way he most often goes (his first push of
    the round, from area into region), when (the median and the latest of his first pushes: the trade window runs
    to the latest), and the action for the T side reading it ("expect it, trade it")."""
    first = mine.sort_values("t").drop_duplicates("key")
    first = first[first["key"].isin(set(c["both"]))]
    path = first.groupby(["from_area", "region"])["key"].nunique().sort_values(ascending=False)
    (src, region), kp = path.index[0], int(path.iloc[0])
    t = np.array(list(c["at"].values()), dtype=float)
    med, late = float(np.median(t)), float(np.ceil(t.max()))
    pl = c["player"]
    c["words"] = (f"{pl} pushes early out of {c['what']}, most often from {src} into {region} "
                  f"(in {kp} of the {c['k']})")
    c["action"] = (f"Expect {pl}'s early push from {src} into {region}, about {med:.0f} s in and as late as "
                   f"{late:.0f} s in: keep a second player on it to trade until then.")


def _drop_covered(cands: list[dict]) -> list[dict]:
    """A player's single area is left out when his ground holding it passes (one card, not three)."""
    grounds = [c for c in cands if len(c.get("areas", ())) > 1 and passes(c)]
    return [c for c in cands if not any(g["player"] == c["player"] and len(c["areas"]) == 1
                                        and c["areas"][0] in g["areas"] for g in grounds)]


def _push_controls(d: _Data, c: dict, player: str, fk: pd.DataFrame) -> list[dict]:
    """What the push got, what moves it, how the field does it."""
    lim, keys = config.FINDINGS_HABIT_OUTCOME_SEC, set(c["both"])
    k = d.kills[d.kills["key"].isin(keys) & (d.kills["t"] <= lim)]
    kills = int(((k["player"] == player) & (k["team"] == "us")).sum())
    deaths = int(((k["other_player"] == player) & (k["team"] == "them")).sum())
    t = list(c["at"].values())
    teams = {}
    for tm in sorted(set(d.opp.values())):
        tk = [x for x in d.field_keys if d.opp[x] == tm]
        f = fk[fk["key"].isin(tk)]
        top = f.drop_duplicates(["key", "player"])["player"].value_counts()
        teams[tm] = {"k": int(f["key"].nunique()), "n": len(tk),
                     "top_share": round(float(top.iloc[0] / f["key"].nunique()), 2) if len(top) else None}
    return [{"name": "median time", "value": float(np.median(t)) if t else None},
            {"name": f"his kills and deaths by {_clock(lim)} in those rounds", "kills": kills, "deaths": deaths},
            {"name": "the field by team", "teams": teams},
            _situations(d, c)]


def _situations(d: _Data, c: dict) -> dict:
    """Whether a situation moves the habit: the grid's contexts over his rounds, the smallest p."""
    rows = d.team[d.team["key"].isin(set(c["both"]) | set(c["x_only"]))]
    y = rows["key"].isin(set(c["both"])).to_numpy()
    best = None
    for cx in config.FINDINGS_CONTEXTS:
        x = rows[f"ctx_{cx}"].to_numpy(bool)
        if min(x.sum(), (~x).sum()) < config.FINDINGS_GRID_MIN_ROUNDS:
            continue
        r = stats.row(rows, x, y)
        if best is None or r["p"] < best["p"]:
            best = {"name": "the situations asked: the closest", "context": cx, "k": r["k"], "n": r["n"],
                    "k0": r["k0"], "n0": r["n0"], "p": r["p"],
                    "words": f"No situation moves it (the closest: when {CONTEXTS[cx]}, {r['k']} of {r['n']} of "
                             f"his rounds, otherwise {r['k0']} of {r['n0']}; p {r['p']:.2f})."}
    return best or {"name": "the situations asked: none had the rounds"}


def _duels(kills: pd.DataFrame, keys: set[str], ours: bool) -> pd.DataFrame:
    """The opening duels of one side of the rounds `keys`: who of the team (ours: the scouted team, else the field)
    took it, where he stood, whether he won it."""
    op = kills[kills["opening"].astype(bool) & kills["key"].isin(keys)]
    me, them = ("us", "them") if ours else ("them", "us")
    won = op[op["team"] == me][["key", "player", "area"]].rename(columns={"player": "who"})
    lost = op[op["team"] == them][["key", "other_player", "other_area"]].rename(
        columns={"other_player": "who", "other_area": "area"})
    return pd.concat([won.assign(won=True), lost.assign(won=False)], ignore_index=True)


def opening_duels(d: _Data) -> list[dict]:
    """CT: the opening duel is his, by area; T: the opening death is his, by area."""
    rows = _duels(d.kills, set(d.team_keys), True)
    field = _duels(d.kills, set(d.field_keys), False)
    if d.side == "T":
        rows, field = rows[~rows["won"]], field[~field["won"]]
    hid = "ct_opening_duel" if d.side == "CT" else "t_opening_death"
    verb = "takes the opening duel in" if d.side == "CT" else "is the first to die, in"
    out = []
    for pl in d.players():
        opp = d.rounds_of(pl)
        for area in rows.loc[rows["who"] == pl, "area"].unique():
            mine = rows[(rows["who"] == pl) & (rows["area"] == area)]
            team_has = set(rows.loc[rows["area"] == area, "key"])
            c = candidate(d, hid, pl, area, f"{pl} {verb} {area}", {k: None for k in mine["key"]}, opp, team_has,
                          (int((field["area"] == area).sum()), len(d.field_keys)))
            c["controls"] = [{"name": "won", "k": int(mine["won"].sum()), "n": len(mine)}]
            out.append(c)
    return out


def t_roles(d: _Data) -> list[dict]:
    """T: entry and lurk by the site hit (the player cards' roles)."""
    hit = dict(zip(d.team["key"], d.team["hit_site"]))
    out = []
    for role, hid in (("entry", "t_entry"), ("lurk", "t_lurk")):
        r = d.us[d.us["role"] == role]
        for pl in d.players():
            for site in ("A", "B"):
                opp = [k for k in d.rounds_of(pl) if hit.get(k) == site]
                team_has = {k for k in r["key"] if hit.get(k) == site}
                mine = r[(r["player"] == pl) & r["key"].isin(team_has)]
                words = (f"{pl} is the first man in on {site}" if role == "entry"
                         else f"{pl} lurks away from the {site} hit")
                c = candidate(d, hid, pl, site, words, {k: None for k in mine["key"]}, opp, team_has)
                c["controls"] = [{"name": "his spot", "counts": _counts(mine["spot"])}]
                out.append(c)
    return out


def _counts(s: pd.Series) -> dict:
    return {str(k): int(v) for k, v in s.dropna().value_counts().items()}


def grenades(d: _Data) -> list[dict]:
    """His (and the team's) grenade of a kind in an area by FINDINGS_EARLY_UTILITY_SEC."""
    lim = config.FINDINGS_EARLY_UTILITY_SEC
    g = d.e_us[(d.e_us["kind"] == "grenade") & (d.e_us["t"] <= lim)]
    gf = d.e_them[(d.e_them["kind"] == "grenade") & (d.e_them["t"] <= lim)]
    out = []
    for (kind, area), rows in g.groupby(["detail", "area"]):
        team_has = set(rows["key"])
        field = (int(gf[(gf["detail"] == kind) & (gf["area"] == area)]["key"].nunique()), len(d.field_keys))
        nade = NADE_WORDS.get(kind, kind)
        out.append(candidate(d, "team_utility", None, f"{kind} {area}",
                             f"they have {nade} in {area} by {_clock(lim)}", _first_t(rows), d.team_keys,
                             team_has, field))
        for pl, mine in rows.groupby("player"):
            out.append(candidate(d, "early_grenade", pl, f"{kind} {area}",
                                 f"{pl} puts {nade} in {area} by {_clock(lim)}", _first_t(mine), d.rounds_of(pl),
                                 team_has, field))
    return out


def round_plays(d: _Data) -> list[dict]:
    """T: the pistol and eco rounds' site and pace."""
    if d.side != "T":
        return []
    out = []
    for name, x in (("pistol", d.team["pistol"].astype(bool)), ("eco", d.team["buy"] == "eco")):
        rows, frows = d.team[x.to_numpy()], d.field[(d.field["pistol"].astype(bool) if name == "pistol"
                                                     else d.field["buy"] == "eco").to_numpy()]
        for what, y, fy in (("hit A", rows["hit_site"] == "A", frows["hit_site"] == "A"),
                            ("hit B", rows["hit_site"] == "B", frows["hit_site"] == "B"),
                            ("fast", rows["fast"], frows["fast"])):
            his = {k: None for k in rows.loc[y.to_numpy(bool), "key"]}
            verb = f"hit {what[-1]}" if what != "fast" else f"hit by {_clock(config.FINDINGS_FAST_HIT_SEC)}"
            out.append(candidate(d, "team_round_play", None, f"{name} {what}", f"on their {name} rounds they {verb}",
                                 his, list(rows["key"]), set(his), (int(fy.sum()), len(frows))))
    return out


def _repeat(rows: pd.DataFrame) -> tuple[int, int]:
    s = rows.groupby("match")["spot"].shift(1)
    return int((rows["spot"] == s).sum()), int(s.notna().sum())


def spot_repeats(d: _Data) -> list[dict]:
    """His spot the same as his previous round's, against the order shuffled within each match (one-sided both
    ways: the smaller tail doubled)."""
    rng = np.random.default_rng(config.FINDINGS_ORDER_SEED)
    rnd = dict(zip(d.team["key"], d.team["round"]))
    out = []
    for pl in d.players():
        rows = d.us[(d.us["player"] == pl) & d.us["spot"].notna()].copy()
        rows["round"] = rows["key"].map(rnd)
        for what, sub in (("all", rows), ("AWP", rows[rows["primary"] == "AWP"])):
            if len(sub) < 2 * config.FINDINGS_MIN_ROUNDS:
                continue
            sub = sub.sort_values(["match", "round"])
            k, n = _repeat(sub)
            ks = []
            for _ in range(int(config.FINDINGS_REPEAT_RUNS)):
                z = sub.copy()
                z["spot"] = z.groupby("match")["spot"].transform(lambda s: rng.permutation(s.to_numpy()))
                ks.append(_repeat(z)[0])
            ks = np.array(ks)
            lo, hi = (np.sum(ks <= k) + 1) / (len(ks) + 1), (np.sum(ks >= k) + 1) / (len(ks) + 1)
            out.append({"player": pl, "what": what, "k": k, "n": n, "chance": round(float(ks.mean()), 1),
                        "p": float(min(1.0, 2 * min(lo, hi))), "fewer": bool(k < ks.mean())})
    return out


ASKED = {"ct_spot": ct_spots, "ct_early_push": ct_pushes, "ct_opening_duel": opening_duels, "t_entry": t_roles,
         "t_opening_death": opening_duels, "early_grenade": grenades, "team_round_play": round_plays}
SIDE_ONLY = {"ct_spot": "CT", "ct_awp_spot": "CT", "ct_early_push": "CT", "ct_opening_duel": "CT", "t_entry": "T",
             "t_lurk": "T", "t_opening_death": "T", "team_round_play": "T", "spot_repeat": "CT"}


def asked(d: _Data) -> list[dict]:
    """Every habit candidate of the side (FINDINGS_HABITS; one function may answer several ids)."""
    want = {h for h in config.FINDINGS_HABITS if SIDE_ONLY.get(h, d.side) == d.side}
    out = []
    for hid, fn in ASKED.items():
        if hid in want:
            out += [c for c in fn(d) if c["hid"] in want]
    return out


def origin(c: dict) -> str | None:
    """Whose the habit is, by the field: "theirs" only when the team's rounds with it differ from the field's (Fisher,
    two-sided, at FINDINGS_FIELD_P, and FINDINGS_MIN_GAIN apart), "map_follow" when the other teams do it as much;
    None when the field has no such data (a spot: the player cards are the scouted team's only). Whether it is HIS
    within the team is the card's own share, not its origin."""
    if c["field"] is None or not c["field"][1]:
        return None
    k = len(set(c["both"]) | set(c["y_only"]))
    fk, fn = c["field"]
    p = float(fisher_exact([[k, c["n0"] - k], [fk, fn - fk]])[1])
    apart = abs(k / max(c["n0"], 1) - fk / fn) >= config.FINDINGS_MIN_GAIN - 1e-9
    return "theirs" if p <= config.FINDINGS_FIELD_P and apart else "map_follow"


def card(c: dict) -> Card:
    """A habit's card: k of n his rounds, k0 of n0 the team's rounds where a teammate did it."""
    fld = None if c["field"] is None else {"k": c["field"][0], "n": c["field"][1], "k0": None, "n0": None}
    team_row = {"k": c["k"], "n": c["n"], "k0": c["k0"], "n0": c["n0"]}
    f_row = None if fld is None else {"k": fld["k"], "n": fld["n"]}
    p_pool = stats.pool_rate(team_row, f_row)
    out = Card(id=f"C:{c['hid']}:{c['player'] or 'team'}:{c['what']}", kind=KIND_HABIT, x="",
               y=f"{c['hid']}:{c['what']}", k=c["k"], n=c["n"], k0=c["k0"], n0=c["n0"],
               expect=stats.shrink(c["k"], c["n"], p_pool), p=None, matches=c["played"], up=c["matches"],
               words=f"{c['words']}.", action=c.get("action", ""), field=fld, origin=origin(c), when="habit",
               held={"by_match": c["by_match"], "opponents": c["opponents"], "opponents_played": c["opponents_played"],
                     "own": {"k": c["k"], "n": c["k_team"]} if c["player"] else None}, controls=c["controls"],
               rounds={"both": c["both"], "x_only": c["x_only"], "y_only": c["y_only"], "at": c["at"]})
    out.score = round(c["share"], 3)          # how often a reader meets it
    return out


def repeat_lines(d: _Data) -> list[Checked]:
    """spot_repeat, as "checked" lines only: BH over the players asked. One past FINDINGS_REPEAT_Q is named on its
    own line (a count against the shuffle, with no per-match check behind it: not a card), the rest on one line."""
    if "spot_repeat" not in config.FINDINGS_HABITS or d.side != "CT":
        return []
    rows = spot_repeats(d)
    if not rows:
        return []
    q = bh(np.array([r["p"] for r in rows], dtype=float))
    lines, quiet = [], []
    for r, v in zip(rows, q):
        who = f"{r['player']}{' (AWP)' if r['what'] == 'AWP' else ''}"
        if v <= config.FINDINGS_REPEAT_Q:
            what = "his AWP spot" if r["what"] == "AWP" else "his spot"
            lines.append(Checked(family=f"C:{d.side}:spot_repeat:{r['player']}:{r['what']}", n=1,
                                 best_p=round(float(r["p"]), 4),
                                 words=f"{r['player']} {'seldom' if r['fewer'] else 'often'} holds {what} of the round "
                                       f"before: {r['k']} of {r['n']} times, {r['chance']:g} by chance (against the "
                                       f"order shuffled; not checked match by match, so not a card)."))
        else:
            quiet.append(f"{who} {r['k']} of {r['n']}, {r['chance']:g} by chance")
    if quiet:
        lines.append(Checked(family=f"C:{d.side}:spot_repeat", n=len(rows),
                             best_p=round(float(min(r["p"] for r in rows)), 4),
                             words=f"Whether a player holds the spot of his round before more or less than chance: "
                                   f"{len(rows)} asked, nothing ({'; '.join(quiet)})."))
    return lines


def _listed(names: list[str]) -> str:
    return ", ".join(names[:-1]) + f" and {names[-1]}" if len(names) > 1 else names[0]


def _member(c: dict, words: str, owner: dict | None = None) -> dict:
    """One line of a merged card: its count, matches, the field's rounds with it, origin and rounds."""
    fld = None if c["field"] is None else {"k": c["field"][0], "n": c["field"][1]}
    return {"words": words, "k": c["k"], "n": c["n"], "up": c["matches"], "matches": c["played"], "field": fld,
            "origin": origin(c), "own": None if owner is None else {"k": owner["k"], "n": c["k"]},
            "player": (owner or c)["player"],
            "rounds": {"both": c["both"], "x_only": c["x_only"], "y_only": c["y_only"], "at": c["at"]}}


def _merged(cid: str, y: str, members: list[dict], words: str, action: str) -> Card:
    """A card made of several habits of one kind (members, the most usual first): the first's count on its face."""
    head = members[0]
    out = Card(id=cid, kind=KIND_HABIT, x="", y=y, k=head["k"], n=head["n"], k0=0, n0=0,
               expect=head["k"] / max(head["n"], 1), p=None, matches=head["matches"], up=head["up"], words=words,
               origin=None, when="habit", action=action, members=members, held={"own": None},
               rounds={k: head["rounds"][k] for k in ("both", "x_only", "y_only", "at")})
    out.score = round(head["k"] / max(head["n"], 1), 3)
    return out


def spots_card(cands: list[dict], players: list[str]) -> Card | None:
    """The CT spots as one card, "who stands where" (the player cards' spot, facts' players.spot, as ct_cards.py
    counts it): every player's spot at a rate to plan on (`plannable`), his most usual first. Whether a spot is "his"
    within the team does not matter here: the card says where each one stands."""
    ok = sorted((c for c in cands if c["hid"] == "ct_spot" and plannable(c)), key=lambda c: -c["share"])
    if not ok:
        return None
    by: dict[str, list[str]] = defaultdict(list)
    for c in ok:
        by[c["player"]].append(c["what"])
    names = [f"{p} in {' or '.join(by[p])}" for p in by]
    regular = {c["player"] for c in cands if c["hid"] == "ct_spot" and c["played"] >= config.FINDINGS_MIN_MATCHES}
    loose = [p for p in players if p not in by and p in regular]
    tail = f"; {_listed(loose)} {'has' if len(loose) == 1 else 'have'} no usual spot" if loose else ""
    return _merged("C:ct_spots:team:who stands where", "ct_spots:",
                   [_member(c, f"{c['player']} holds {c['what']}") for c in ok],
                   f"Who stands where: {_listed(names)}{tail}.",
                   "Plan the utility and the first contact against these spots, the most usual first.")



def utility_card(cands: list[dict], side: str) -> Card | None:
    """The team's early utility as one card: each grenade in an area at a rate to plan on that is theirs (the other
    teams throw it less: `origin`; the map's standard grenades are not a finding), the player who throws most of
    them named when it is his (passes), the field's rounds with it beside each. None without such a grenade."""
    team = sorted((c for c in cands if c["hid"] == "team_utility" and passes(c) and origin(c) == "theirs"),
                  key=lambda c: -c["share"])
    if not team:
        return None
    own = {c["what"]: c for c in cands if c["hid"] == "early_grenade" and passes(c)}
    lim = _clock(config.FINDINGS_EARLY_UTILITY_SEC)
    members = []
    for c in team:
        kind, _, area = c["what"].partition(" ")
        who = own.get(c["what"])
        words = f"{NADE_WORDS.get(kind, kind)} in {area}" + (f", {who['player']}'s" if who else "")
        members.append(_member(c, words, who))
    listed = _listed([m["words"].split(",")[0] for m in members])
    return _merged(f"C:team_utility:team:early {side}", "team_utility:", members,
                   f"Their own utility by {lim}: {listed}.",
                   f"Expect it by {config.FINDINGS_EARLY_UTILITY_SEC:g} s in and time the first contact around it; "
                   f"other teams throw it less.")


def habits(frame: Frame, side: str) -> tuple[list[Card], list[Checked]]:
    """The side's habit cards (the gate of the module doc) and the "checked" lines."""
    d = _Data(frame, side)
    cands = asked(d)
    shown = [c for c in cands if passes(c)]
    merged = [c for c in (spots_card(cands, d.players()), utility_card(cands, side)) if c]
    single = ("ct_spot", "team_utility", "early_grenade")       # in the merged cards
    cards = merged + sorted((card(c) for c in shown if c["hid"] not in single), key=lambda c: -c.score)
    lines = repeat_lines(d)
    by_hid: dict[str, int] = defaultdict(int)
    for c in cands:
        by_hid[c["hid"]] += 1
    for hid, n in by_hid.items():
        if not any(c["hid"] == hid for c in shown):
            lines.append(Checked(family=f"C:{side}:{hid}", n=n,
                                 words=f"{HABIT_WORDS.get(hid, hid)}: {n} asked, none is a habit (in "
                                       f"{config.FINDINGS_MIN_ROUNDS}+ rounds and {config.FINDINGS_MIN_MATCHES}+ "
                                       f"matches, at least {config.FINDINGS_HABIT_MIN_RATE:.0%} of his chances, and "
                                       f"most of his rounds or most of the team's)."))
    return cards, lines


HABIT_WORDS = {"ct_spot": "A player's spot", "ct_awp_spot": "The AWP's spot", "ct_early_push": "An early push",
               "ct_opening_duel": "Who takes the opening duel", "t_entry": "The first man in",
               "t_lurk": "The lurker", "t_opening_death": "Who dies first", "early_grenade": "A player's early grenade",
               "team_utility": "Their early utility", "team_round_play": "Their pistol and eco rounds"}


def _print(frame: Frame) -> None:
    for side in ("T", "CT"):
        cards, chk = habits(frame, side)
        print(f"===== {side}: {len(cards)} habit cards")
        for c in cards:
            own = c.held.get("own")
            print(f"[{c.id}] {c.words} {c.k} of {c.n}" + (f", his {own['k']} of the team's {own['n']}" if own else "")
                  + f"; expect {c.expect:.0%}; in {c.up} of {c.matches} matches; field {c.field}; "
                  f"otherwise {c.k0} of {c.n0}; {c.origin}; opponents {c.held.get('opponents')} of "
                  f"{c.held.get('opponents_played')}" + (f"; p {c.p:.3f} q {c.q:.3f}" if c.p else ""))
            for ctl in c.controls:
                print("    ", ctl)
        for line in chk:
            print(f"  checked: {line.words}")


if __name__ == "__main__":
    import sys

    from src.layer3_reads.findings.frame import from_facts
    _print(from_facts(sys.argv[1]))
