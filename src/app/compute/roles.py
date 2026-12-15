r"""Who does what in the team, from its demos (all maps together): the Team overview's role cards.

    python -m src.app.compute.roles data/*.dem --roster roster.txt --out workspace/teams/<id>/results

writes results/general/roles.json. Per player, with every count's sample size: the AWP (rounds he had one, on both
sides, by economy.t_awps' rule; his AWP kills: the kill's sample had the AWP in his hands), the entry on T (layer 2's
round_roles entry over the T rounds with a site attempt he played; the team's first firearm contact and first kill;
his opening duels, the round's first kill either way, taken and won on each side; his deaths traded), lurking (layer
2's lurkers over his T rounds, and where), support (grenades, flashes and enemies blinded per T round before the
plant; trade kills: a kill on the enemy who killed a teammate within TACTICS_TRADE_SEC) and his CT position (the CT
cards' main area from his holds, src/layer3_reads/players/ct_cards.py). The role names follow config's APP_ROLE_*
rule; the in-game leader is never named (it needs outside data). Against the other teams (their opponents in the same
demos): per role, each other team's leader in it, and the team's opening-duel and traded-death rates against theirs."""
from __future__ import annotations

from collections import Counter, defaultdict

from src import config
from src.app.compute.data import MapRounds, TeamRounds, demo_of, parser, rate, stamp, team_from_args, write
from src.layer2_round.model import TRound
from src.layer3_reads.player_cards import player_profiles
from src.layer3_reads.players import ct_cards

SNIPER = "AWP"


# ── per round, one side's players ────────────────────────────────────────────

def awp_holders(tr: TRound, cut_t: float) -> set[str]:
    """Players with an AWP as their active weapon before `cut_t`; one who first holds it after an earlier holder died
    picked it up and is not counted (economy.t_awps)."""
    cut = tr.sample(cut_t)
    first = {}
    for p in tr.players:
        hits = [i for i, w in enumerate(tr.weapon.get(p, [])[: cut + 1]) if str(w) == SNIPER]
        if hits:
            first[p] = float(tr.times[hits[0]])
    mine: set[str] = set()
    for p, t in sorted(first.items(), key=lambda x: x[1]):
        if not any((tr.death_t(q) or float("inf")) <= t for q in mine):
            mine.add(p)
    return mine


def kills(r: TRound, side: str) -> list[tuple[float, str, str]]:
    """(t, killer, victim) of the side's firearm kills; a CT kill is the T side's death record (the CT tracks carry no
    contacts)."""
    if side == "T":
        return [(c.t, c.player, c.other) for c in r.contacts if c.kind == "kill" and c.firearm and c.other]
    return [(c.t, c.other, c.player) for c in r.contacts if c.kind == "death" and c.firearm and c.other]


def deaths(r: TRound, side: str) -> list[tuple[float, str, str]]:
    """(t, victim, killer) of the side's players killed by an enemy firearm."""
    return [(t, v, k) for t, k, v in kills(r, "CT" if side == "T" else "T")]


def trades(r: TRound, side: str) -> tuple[Counter, Counter]:
    """(trade kills per player, his deaths traded per player): a teammate kills the killer within TACTICS_TRADE_SEC."""
    made, traded = Counter(), Counter()
    ks = kills(r, side)
    for t, victim, killer in deaths(r, side):
        by = next((p for tk, p, v in ks if v == killer and t <= tk <= t + config.TACTICS_TRADE_SEC and p != victim), None)
        if by is not None:
            made[by] += 1
            traded[victim] += 1
    return made, traded


def opening(r: TRound, side: str) -> tuple[str, bool] | None:
    """(the side's player in the round's first kill, won), from the T side's contacts."""
    first = min((c for c in r.contacts if c.kind in ("kill", "death") and c.other), key=lambda c: c.t, default=None)
    if first is None:
        return None
    if side == "T":
        return first.player, first.kind == "kill"
    return first.other, first.kind == "death"


# ── one map's counts ─────────────────────────────────────────────────────────

def side_counts(rounds: list[TRound], side: str, players: set[str]) -> dict[str, Counter]:
    """Per player, the raw counts of one side's rounds (`rounds` as the T side's TRound; CT players in `.ct`)."""
    out: dict[str, Counter] = defaultdict(Counter)
    for r in rounds:
        tr = r if side == "T" else r.ct
        mine = [p for p in tr.players if p in players]
        cut = r.plant[0] if (side == "T" and r.plant) else r.end_t
        holders = awp_holders(tr, cut)
        made, traded = trades(r, side)
        op = opening(r, side)
        for p in mine:
            c = out[p]
            c["rounds"] += 1
            c["awp"] += p in holders
            c["deaths"] += tr.death_t(p) is not None
            c["traded"] += traded[p]
            c["trade_kills"] += made[p]
            if op is not None and op[0] == p:
                c["opening"] += 1
                c["opening_won"] += op[1]
        for t, k, _ in kills(r, side):
            if k in mine:
                out[k]["kills"] += 1
                out[k]["awp_kills"] += str(tr.weapon.get(k, [""])[tr.sample(t)]) == SNIPER
    return out


def t_counts(mr: MapRounds, rounds: list[TRound], players: set[str]) -> dict[str, Counter]:
    """The T-only counts: entries, first contact and kill, lurks (layer 2 via player_cards), utility, blinds."""
    out: dict[str, Counter] = defaultdict(Counter)
    reads = [mr.reads[r.key] for r in rounds if r.key in mr.reads]
    for prof in player_profiles(rounds, reads, {}, players):
        c = out[prof["player"]]
        c.update({"entries": prof["entry"], "lurk": prof["lurk"], "grenades": sum(prof["grenades"].values()),
                  "flashes": prof["grenades"]["flash"]})
        c.update({f"lurk@{k}": v for k, v in prof["lurk_regions"].items()})
    for r in rounds:
        rd = mr.reads.get(r.key)
        fire = sorted((c for c in r.contacts if c.firearm), key=lambda c: c.t)
        first_kill = next((c.player for c in fire if c.kind == "kill"), None)
        cut = r.plant[0] if r.plant else r.end_t
        for p in (p for p in r.players if p in players):
            c = out[p]
            c["attempts"] += rd is not None and rd.primary is not None
            c["contact_rounds"] += bool(fire)
            c["first_contact"] += bool(fire) and fire[0].player == p
            c["first_kill"] += first_kill == p
            c["blinded"] += sum(1 for b in r.blinds if b.thrower == p and b.t <= cut)
    return out


def counts(team: TeamRounds, field: bool = False) -> dict[str, dict[str, Counter]]:
    """player -> {"T": counts, "CT": counts} over every map; `field`: the other teams' players instead, keyed by
    "<team name>|<player>" so each other team's leader can be found."""
    out: dict[str, dict[str, Counter]] = defaultdict(lambda: {"T": Counter(), "CT": Counter()})
    for mr in team.maps.values():
        t_rounds, ct_rounds = (mr.ct, mr.t) if field else (mr.t, mr.ct)
        for d in mr.demos:
            mine_t = [r for r in t_rounds if demo_of(r.key) == d]
            mine_ct = [r for r in ct_rounds if demo_of(r.key) == d]
            players = (set(team.players) if not field else
                       {p for r in mine_t for p in r.players} | {p for r in mine_ct for p in r.ct.players})
            tag = f"{mr.opponents.get(d) or d}|" if field else ""
            for side, got in (("T", side_counts(mine_t, "T", players)), ("T", t_counts(mr, mine_t, players)),
                              ("CT", side_counts(mine_ct, "CT", players))):
                for p, c in got.items():
                    out[tag + p][side].update(c)
    return out


# ── the cards ────────────────────────────────────────────────────────────────

def card(p: str, team: TeamRounds, c: dict[str, Counter], ct: dict | None) -> dict:
    t, x = c["T"], c["CT"]
    n_t, n_ct = t["rounds"], x["rounds"]
    per = (lambda k: round(t[k] / n_t, 2) if n_t else None)        # noqa: E731
    regions = sorted(((k.split("@", 1)[1], v) for k, v in t.items() if k.startswith("lurk@")), key=lambda kv: -kv[1])
    return {
        "id": p, "name": team.who(p), "standin": p in team.standins, "rounds": {"T": n_t, "CT": n_ct},
        "awp": {"rounds": rate(t["awp"] + x["awp"], n_t + n_ct), "T": rate(t["awp"], n_t), "CT": rate(x["awp"], n_ct),
                "kills": rate(t["awp_kills"] + x["awp_kills"], t["kills"] + x["kills"])},
        "entry": {"entries": rate(t["entries"], t["attempts"]), "first_contact": rate(t["first_contact"], t["contact_rounds"]),
                  "first_kill": rate(t["first_kill"], n_t)},
        "opening": {s: {"taken": c[s]["opening"], "won": c[s]["opening_won"], "rounds": c[s]["rounds"]} for s in ("T", "CT")},
        "lurk": {"rounds": rate(t["lurk"], n_t), "regions": [{"region": k, "k": v} for k, v in regions[:3]]},
        "support": {"grenades": per("grenades"), "flashes": per("flashes"), "blinded": per("blinded"),
                    "trade_kills": rate(t["trade_kills"] + x["trade_kills"], t["kills"] + x["kills"])},
        "traded": rate(t["traded"] + x["traded"], t["deaths"] + x["deaths"]),
        "kills": {"T": t["kills"], "CT": x["kills"]}, "ct": ct, "roles": [],
    }


def ct_positions(team: TeamRounds) -> dict[str, dict]:
    """player -> his CT card's position (the map he played most CT rounds on)."""
    out: dict[str, dict] = {}
    for mr in team.maps.values():
        if not mr.ct:
            continue
        for cd in ct_cards.result(mr.paths, set(team.roster))["cards"]:
            if cd["id"] in out and out[cd["id"]]["n"] >= cd["n"]:
                continue
            out[cd["id"]] = {"map": mr.map_name, "n": cd["n"], "role": cd["role"], "main": cd["main"],
                             "main_share": cd["main_share"],
                             "areas": [{"area": a["area"], "k": a["k"], "share": a["share"]} for a in cd["areas"][:3]]}
    return out


def _pct(r: dict) -> str:
    return f"{r['k']} of {r['n']} ({round(100 * r['share'])}%)"


def name_roles(cards: list[dict]) -> None:
    """Tags each card with the roles config's APP_ROLE_* rule gives it (module doc), each with its reason."""
    least = config.APP_ROLE_MIN_ROUNDS

    def leader(get, ok) -> dict | None:
        cands = [c for c in cards if ok(c) and get(c)["share"] is not None and get(c)["n"] >= least]
        return max(cands, key=lambda c: get(c)["share"], default=None)

    def tag(c: dict | None, role: str, got: dict, bar: float, what: str) -> None:
        if c is not None and got["share"] >= bar:
            c["roles"].append({"role": role, "why": f"{what} in {_pct(got)}"})

    awp = leader(lambda c: c["awp"]["rounds"], lambda c: True)
    tag(awp, "AWPer", awp["awp"]["rounds"] if awp else {}, config.APP_ROLE_AWP_MIN_SHARE, "an AWP")
    entry = leader(lambda c: c["entry"]["entries"], lambda c: True)
    tag(entry, "Entry", entry["entry"]["entries"] if entry else {}, config.APP_ROLE_ENTRY_MIN_SHARE,
        "first onto the site")
    lurk = leader(lambda c: c["lurk"]["rounds"], lambda c: True)
    tag(lurk, "Lurker", lurk["lurk"]["rounds"] if lurk else {}, config.APP_ROLE_LURK_MIN_SHARE, "lurking")
    named = {id(c) for c in cards if c["roles"]}
    support = max((c for c in cards if id(c) not in named and c["rounds"]["T"] >= least
                   and c["support"]["grenades"] is not None), key=lambda c: c["support"]["grenades"], default=None)
    if support is not None:
        support["roles"].append({"role": "Support", "why": f"{support['support']['grenades']:g} grenades a T round, "
                                                          f"the most outside the AWPer and the entry"})
    for c in cards:
        ct = c["ct"]
        if ct and ct["role"] in ("A", "B") and ct["n"] >= least and ct["main_share"] >= config.APP_ROLE_ANCHOR_MIN_SHARE:
            c["roles"].append({"role": f"{ct['role']} anchor",
                               "why": f"{ct['main']} in {round(100 * ct['main_share'])}% of {ct['n']} CT rounds"})


# ── against the other teams ──────────────────────────────────────────────────

ROLE_STATS = {"awp": lambda c: c["awp"]["rounds"], "entry": lambda c: c["entry"]["entries"],
              "lurk": lambda c: c["lurk"]["rounds"]}


def versus(mine: list[dict], others: dict[str, dict[str, Counter]], team: TeamRounds) -> dict:
    """Per role, the team's leader against each other team's leader; the team's duel rates against theirs."""
    least = config.APP_ROLE_MIN_ROUNDS
    teams: dict[str, list[dict]] = defaultdict(list)
    for key, c in others.items():
        name, p = key.split("|", 1)
        teams[name].append(card(p, team, c, None))
    out = {"teams": len(teams), "rounds": {"T": sum(len(m.ct) for m in team.maps.values()),
                                           "CT": sum(len(m.t) for m in team.maps.values())}}
    for role, get in ROLE_STATS.items():
        best = lambda cs: max((get(c) for c in cs if get(c)["n"] >= least and get(c)["share"] is not None),  # noqa: E731
                              key=lambda r: r["share"], default=None)
        rows = [{"team": t, **b} for t, cs in sorted(teams.items()) if (b := best(cs)) is not None]
        shares = sorted(r["share"] for r in rows)
        out[role] = {"team": best(mine), "others": rows,
                     "median": shares[len(shares) // 2] if shares else None}
    for side in ("T", "CT"):
        out[f"opening_{side}"] = {"team": _duels(mine, side), "others": _duels(list(c for cs in teams.values() for c in cs), side)}
    out["traded"] = {"team": _sum(mine, "traded"), "others": _sum([c for cs in teams.values() for c in cs], "traded")}
    return out


def _duels(cards: list[dict], side: str) -> dict:
    return rate(sum(c["opening"][side]["won"] for c in cards), sum(c["opening"][side]["taken"] for c in cards))


def _sum(cards: list[dict], key: str) -> dict:
    return rate(sum(c[key]["k"] for c in cards), sum(c[key]["n"] for c in cards))


def result(team: TeamRounds) -> dict:
    mine = counts(team)
    ct = ct_positions(team)
    cards = sorted((card(p, team, mine[p], ct.get(p)) for p in team.players if p in mine),
                   key=lambda c: (c["standin"], -(c["rounds"]["T"] + c["rounds"]["CT"]), c["id"]))   # id: one order whatever the set order
    name_roles(cards)
    rounds = {"T": sum(len(m.t) for m in team.maps.values()), "CT": sum(len(m.ct) for m in team.maps.values())}
    return stamp(team, "roles") | {
        "maps": sorted(team.maps), "matches": sum(len(m.demos) for m in team.maps.values()), "rounds": rounds,
        "players": cards, "versus": versus([c for c in cards if not c["standin"]], counts(team, field=True), team),
        "igl": "needs outside data (calls are not in the demo)",
        "rule": {k: getattr(config, k) for k in dir(config) if k.startswith("APP_ROLE_")} | {
            "TACTICS_TRADE_SEC": config.TACTICS_TRADE_SEC}}


def main(argv: list[str] | None = None) -> int:
    args = parser("python -m src.app.compute.roles", __doc__).parse_args(argv)
    team = team_from_args(args)
    res = result(team)
    write(args.out / "general" / "roles.json", res)
    for c in res["players"]:
        print(f"  {c['name']:<12} T {c['rounds']['T']:>3} CT {c['rounds']['CT']:>3}  "
              + (", ".join(f"{r['role']} ({r['why']})" for r in c["roles"]) or "no role named"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
