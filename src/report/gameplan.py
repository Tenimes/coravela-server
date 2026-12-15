"""The game plan: what to do against them, each line a decision with the facts it rests on (designs/deductions_design.md,
layer 1). Rules chain facts the page has already established into a recommendation; they add no new statistics, so
a rule speaks only when its facts passed their own bars (a play's size, a stated habit, a count over its rounds).
Layer 2, the tested deductions (layer3_reads/deductions.py), are appended when they pass, with their level.

Each line: {"side": "CT" (when they are T: you defend) / "T" (when you attack them), "do": the decision, "because":
the facts, "keys": the rounds behind it, "level": "" for a rule, "read" / "lean" for a tested deduction}.
"""
from __future__ import annotations

import re

from scipy.stats import fisher_exact

from src import config
from src.clock import clock
from src.layer3_reads.deductions import Deduction

NUM_WORD = ["no one", "one", "two", "three", "four", "five"]


def game_plan(page: dict, deduced: list | None = None) -> list[dict]:
    """The plan from the page's data (scouting.payload, plus its "ct" and "t_awp" parts when present)."""
    rules = config.TACTICS_BRIEF_RULES
    plan = _defend(page, rules) + _attack(page, rules)
    for d in deduced or []:
        plan.append(_deduction_line(d) | {"id": f"ded:{d.template}:{d.subject}:{d.condition}:{d.gap > 0}"})
    order = [name for name, _ in GROUPS]
    return sorted(plan, key=lambda x: order.index(x["group"]))      # stable: each group keeps the rules' own order


# the brief's groups, in reading order, by the rule a line comes from (its key's prefix)
# the tells first: what a CT can see that gives their site away (a grenade, a player's spot, an area they hold)
GROUPS = (("What gives their site away", ("call", "mapctl-tell", "tell")),
          ("Reading their round", ("lean", "lean-early", "lean-late", "play", "rare", "fake", "rotate", "ctpos", "forward",
                                   "mid", "ctutil", "nofakes", "ded", "wait", "mapctl", "open")),
          ("Their players", ("centre", "tsaves", "alone", "lastman")),
          ("After the plant", ("retake", "plant", "retaketime")),
          ("Money", ("pistol", "ctpistol", "force", "ctforce", "save", "guns", "eco", "antieco")))


def _group(key: str) -> str:
    prefix = key.split(":", 1)[0]
    # a line without a known key (most tested deductions) reads the round; it never lands among the site tells
    return next((name for name, rules in GROUPS if prefix in rules), "Reading their round")


def _line(side: str, do: str, because: str, keys: list[str] | None = None, level: str = "", key: str = "") -> dict:
    """key: the rule and what it is about, without the numbers that move with the demos (a hold spot, a player, a site),
    so the same line can be found in a plan built on part of the demos; its prefix also picks the line's group."""
    return {"side": side, "do": do, "because": because, "keys": keys or [], "level": level, "id": key, "group": _group(key)}


# ── when they are T: you defend ─────────────────────────────────────────────

def _defend(page: dict, rules: dict) -> list[dict]:
    plays = sorted((f for f in page.get("families", []) if f["n"] >= rules["min_rounds"]), key=lambda f: -f["n"])
    out = _lean(page, rules, plays[0]["site"] if plays else None)
    for i, f in enumerate(plays[:2]):
        out.append(_play(f, page, rules, "their main play" if i == 0 else "their second play"))
    for f in plays[2:]:
        won, decided = f["won"] + f.get("uneven_won", 0), f["decided"] + f.get("uneven", 0)
        if f["n"] >= rules["strong_min"] and decided and won >= rules["strong_share"] * decided:
            out.append(_line("CT", f"Respect {f['name']} when you see it",
                             f"rare ({f['n']} rounds) but won {won} of {decided}: {shape(f)}", f["keys"], key=f"rare:{f['name']}"))
    out += _fakes(page, rules)
    out += _early_calls(page)
    if page.get("early") and not any(g.get("tell") or g.get("lean") for g in page["early"]) \
            and page["team"]["rounds"] >= rules["absence_min"]:
        out.append(_line("CT", "Rotate on their commit, not on their early grenades",
                         "they throw the same early grenades whichever site they hit", key="rotate"))
    out += _centre(page)
    out += _taken(page, rules)
    out += _control_tells(page)
    out += _waits(page)
    out += _plants(page, rules)
    # the buy-dependent lines last: they matter in a few rounds a match, the reading of the plays in every one
    out += _pistol(page, rules)
    out += _save_line(page, rules, "T") or _forces(page, rules)
    out += _force_guns(page, rules, "T")
    out += _t_saves(page, rules)
    out += _isolated(page, rules, "T")
    out += _last_man(page, rules)
    out += _ecos(page, rules)
    return out


# a strat's tempo (strats.py kind) -> the part of the round it hits in
TEMPO = {"fast": "early", "rush": "early", "late": "late"}


def _lean(page: dict, rules: dict, main_site: str | None) -> list[dict]:
    """Which site to favour: over all their site hits (unless their main play already points there: setting up for it
    says more than "more men there"), and in the early and late hits when those lean another way."""
    all_ = next((r for r in page.get("sites", []) if r["type"] == "all"), None)
    out, favoured = [], main_site
    if all_ and all_["A"] + all_["B"] >= rules["min_rounds"]:
        site = "A" if all_["A"] > all_["B"] else "B"
        if all_[site] >= rules["site_share"] * (all_["A"] + all_["B"]) and site != main_site:
            out.append(_line("CT", f"Play {site}-heavy by default", f"they hit {site} in {all_[site]} of their "
                             f"{all_['A'] + all_['B']} site hits", key=f"lean:{site}"))
            favoured = site
    for part, words in (("early", "Early in the round"), ("late", "Late in the round")):
        hits = {s: sum(x["n"] for x in page.get("strats", []) if TEMPO.get(x["kind"]) == part and x["site"] == s) for s in ("A", "B")}
        n = hits["A"] + hits["B"]
        site = "A" if hits["A"] > hits["B"] else "B"
        if n >= rules["min_rounds"] and hits[site] >= rules["site_share"] * n and site != favoured:
            out.append(_line("CT", f"{words}, favour {site}", f"{hits[site]} of their {n} {'fast and rush' if part == 'early' else 'late'} hits go {site}", key=f"lean-{part}:{site}"))
    return out


def _early_calls(page: dict) -> list[dict]:
    """An early grenade that calls the site (tested against their own A/B split in strats.py: a call, or leaning)."""
    out = []
    for g in page.get("early", []):
        site = g.get("tell") or g.get("lean")
        if not site:
            continue
        kind, path = g["lineup"].split(" ", 1)
        frm, to = path.split(" > ")
        k = g["sites"].get(site, 0)
        out.append(_line("CT", f"A {kind} from {frm} onto {to} around {clock(g['t'])} means {site}",
                         f"thrown in {g['n']} rounds (~{clock(g['t'])}), {k} of them went {site}, the hit ~{g['lead']:.0f} s later",
                         level="read" if g.get("tell") else "lean", key=f"call:{g['lineup']}"))
    return out


def _fakes(page: dict, rules: dict) -> list[dict]:
    """A fake they run often enough: early work on one site, the hit on the other. Said with its denominator: it is
    the exception among their rounds, so the call is a late one (a coach caught "don't over-rotate", which is wrong in
    most of the rounds that work that site first)."""
    return [_line("CT", f"Late in the round, after {s['first']} pressure and no plant, watch for the {s['site']} swing",
                  f"{s['n']} of their {page['team']['rounds']} rounds worked {s['first']} first and hit {s['site']} at "
                  f"~{clock(s['hit']['median'])} (won {s['won'] + s.get('uneven_won', 0)} of {s['decided'] + s.get('uneven', 0)})",
                  s["keys"], key=f"fake:{s['first']}-{s['site']}")
            for s in page.get("strats", []) if s["kind"] == "fake" and s["n"] >= rules["min_rounds"] and s.get("hit")]


def _play(f: dict, page: dict, rules: dict, label: str) -> dict:
    """Set up for a play: where its entry dies (hold it) and when it hits."""
    k = f.get("counter", {}).get("entry", {})
    h = entry_hold(f, rules)
    hold, spot = (h, None) if h and h["by"] == "killer" else (None, h)
    fixed, times = tempos(f, page, rules)
    fate = f.get("after_first", {}).get("entry")
    fate = fate if fate and fate["n"] >= rules["fate_min"] else None
    lead = f"Set up for {f['name']}" if label == "their main play" else f"Their other hit, {f['name']}"
    still = fate and fate["planted"] >= rules["fate_share"] * fate["n"]
    do = (lead + (f": hold {hold['region']}" if hold else f": hold the angles onto {spot['region']}" if spot else "")
          + ((f", expect it {times}" if fixed else f"; it comes at {NUM_WORD[times.count('~')]} tempos, so stay ready from "
              f"{_bare(times).split(',')[0]} on") if times else "")
          + ("; the entry kill is not enough, get the trade too" if still else ""))
    because = f"{label} ({f['n']} of {page['team']['rounds']} rounds): {shape(f)}" + (
        f"; their entry dies most to a CT at {hold['region']} ({hold['k']} of the {k['died']} times he died)" if hold else
        f"; their entry dies most at {spot['region']} ({spot['k']} of the {k['died']} times he died)" if spot else "")
    if times and not fixed:
        because += f"; it hits {times}: no single tempo in most of its rounds"
    if fate:
        base = f["after_first"]["base"]
        because += (f"; when their entry dies before the plant they still win {fate['won']} of {fate['n']} "
                    f"(all its rounds: {base['won']} of {base['n']}) and plant {f['site']} {fate['planted']} times; "
                    f"his death was traded {k.get('traded', 0)} of {k.get('died', 0)} times")
    return _line("CT", do, because, f["keys"], key=f"play:{f['name']}:{(hold or spot or {}).get('region', '')}")


def entry_hold(f: dict, rules: dict) -> dict | None:
    """Where to hold against a play: the CT spot its entry dies to most ({"by": "killer"}), or, with no single such
    spot, the place he falls most ({"by": "falls"}: hold the angles onto it). None when neither stands out. The page's
    card shows the same spot (scouting.py stores it on the play)."""
    k = f.get("counter", {}).get("entry", {})
    for by, field in (("killer", "killed_from"), ("falls", "where")):
        x = (k.get(field) or [None])[0]
        if _clear_spot(x, k, rules):
            return {"by": by, "region": x["region"], "k": x["k"], "of": k["died"]}
    return None


def _clear_spot(x: dict | None, entry: dict, rules: dict) -> bool:
    """A spot that stands out among the entry's deaths: this many, this share of them."""
    return bool(x) and x["k"] >= rules["killer_min"] and x["k"] >= rules["killer_share"] * entry.get("died", 0)


def shape(f: dict) -> str:
    """A play in a few words: how many come through where, behind which grenade, who has the bomb."""
    lane = next((l for l in f["lanes"] if not l["label"].startswith("lurk ")), None)
    men = (f"{NUM_WORD[round(lane['players'])] if round(lane['players']) < 6 else round(lane['players'])} through {lane['label']}"
           if lane and lane["rounds"] > f["n"] / 2 else "mixed routes")
    ex = next((x for x in f.get("execute") or [] if x["k"] > f["n"] / 2), None)
    who = ex["thrower"] + "'s" if ex and ex.get("thrower") and ex["thrower_k"] > ex["k"] / 2 else "a"
    nade = (f" behind {who} {'HE' if ex['kind'] == 'he' else ex['kind']} from {ex['frm']} onto {ex['to']}"
            f" ({ex['k']} of {f['n']}" + (f", {ex['thrower']} {ex['thrower_k']}" if who != "a" else "") + ")") if ex else ""
    bomb = next((p for p in sorted(f["players"], key=lambda p: -p["bomb"]) if p["bomb"] > f["n"] / 2), None)
    return men + nade + (f", {bomb['player']} with the bomb" if bomb else "")


def tempos(f: dict, page: dict, rules: dict) -> tuple[bool, str]:
    """(one tempo carries the play, its hit times): "at ~1:32" or "at ~1:32 (fast), ~1:18 (default) or ~0:46 (late)"."""
    parts = [s for s in page.get("strats", []) if s["id"] in f["strats"] and s.get("hit") and s["n"] > config.TACTICS_STRAT_MIN_ROUNDS]
    parts.sort(key=lambda s: s["hit"]["median"])
    if len(parts) < 2:
        return True, f"at ~{clock(parts[0]['hit']['median'])}" if parts else ""
    words = [f"~{clock(s['hit']['median'])} ({s['name'].split(' ')[0].lower()}, {s['n']})" for s in parts]
    main = max(parts, key=lambda s: s["n"])
    if main["n"] >= rules["tempo_share"] * f["n"]:
        return True, f"at ~{clock(main['hit']['median'])} ({main['n']} of {f['n']})"
    return False, "at " + ", ".join(words[:-1]) + " or " + words[-1]


def _bare(times: str) -> str:
    """ "at ~1:33 (fast, 15), ~1:18 (default, 12) or ~0:47 (late, 15)" -> "~1:33, ~1:18 or ~0:47" """
    return re.sub(r" \([^)]*\)", "", times).removeprefix("at ")


def _habit(page: dict, pattern: str) -> list[tuple[re.Match, dict]]:
    return [(m, h) for h in page.get("habits", []) if h["kind"] == "habit" and h["stated"]
            for m in [re.match(pattern, h["text"])] if m]


def _centre(page: dict) -> list[dict]:
    """The player the round runs through: the bomb carrier who also has their AWP."""
    bomb = _habit(page, r"^(\S+) bomb$")
    awp = page.get("t_awp") or {}
    holder = (awp.get("holders") or [None])[0] if awp.get("rounds") else None
    if not bomb:
        return []
    (m, h), = bomb[:1]
    player = m.group(1)
    facts = [f"he carries the bomb ({h['k']} of {h['n']} site hits)"]
    if holder and holder["player"] == player:
        main = [a for am, a in _habit(page, r"^(\S+) AWP as main gun$") if am.group(1) == player]
        facts.append(f"of the {awp['rounds']} rounds they have an AWP at any point ({awp['rounds']} of {awp['full']} full buys), "
                     f"he holds it in {holder['k']}" + (f" (as his main gun in {main[0]['k']})" if main else ""))
    return [_line("CT", f"Know where {player} is: the bomb {'and the AWP are' if len(facts) > 1 else 'is'} his",
                  " and ".join(facts), key=f"centre:{player}")]


def _waits(page: dict) -> list[dict]:
    return [_line("CT", f"Expect {m.group(1)} late: he waits at {m.group(2)} before they commit",
                  f"he is at {m.group(2)} before the commit in {h['k']} of the {h['n']} rounds his spot is known", key=f"wait:{m.group(1)}:{m.group(2)}")
            for m, h in _habit(page, r"^(\S+) at (.+) before the commit$")]


def _ecos(page: dict, rules: dict) -> list[dict]:
    eco = next((r for r in page.get("sites", []) if r["type"] == "eco"), None)
    if not eco or eco["n"] < rules["min_rounds"] or max(eco["A"], eco["B"]) < rules["buy_share"] * eco["n"]:
        return []
    site = "A" if eco["A"] >= eco["B"] else "B"
    rush = next((r for r in page.get("reactions", []) if r["situation"] == "eco" and r["choice"] == "rush"), None)
    keys = [r["key"] for r in page.get("rounds", []) if r["type"] == "eco"]
    rush_do = (" and expect a rush" if rush["level"] == "stated" else " and watch for a rush") if rush else ""
    return [_line("CT", f"On their ecos, stack {site}" + rush_do,
                  f"they went {site} in {max(eco['A'], eco['B'])} of {eco['n']} ecos" +
                  (f", rushing in {rush['k1']} of {rush['n1']}" if rush else ""), keys, key=f"eco:{site}")]


def _pistol(page: dict, rules: dict) -> list[dict]:
    """Their T pistol: how often it ends in a plant, and the round after a won one."""
    pistols = [r for r in page.get("rounds", []) if r["type"] == "pistol"]
    if len(pistols) < rules["min_rounds"] or sum(r["planted"] for r in pistols) < rules["plant_share"] * len(pistols):
        return []
    sites = {s: sum(r["site"] == s for r in pistols) for s in ("A", "B")}
    because = (f"they planted in {sum(r['planted'] for r in pistols)} of {len(pistols)} pistols "
               f"(A {sites['A']}, B {sites['B']}) and won {sum(bool(r['won']) for r in pistols)}")
    after = next((x for x in page.get("economy", {}).get("T", []) if x["after"] == "after winning the pistol"), None)
    if after and after["buys"]["force"] >= rules["force_share"] * after["n"]:
        because += f"; the round after a won pistol they won {sum(after['won'].values())} of {after['n']}"
    # what the facts support: they get the plant and either site can come, so a stack is a guess. Not "play for the
    # retake": they win most of these rounds, the retakes failed (a coach caught the overreach)
    lean = max(sites, key=sites.get)
    do = (f"Pistol: lean {lean}, but expect the plant either way" if sites[lean] >= rules["site_share"] * len(pistols)
          else f"Pistol: don't stack a site: they planted in {sum(r['planted'] for r in pistols)} of {len(pistols)}, on either site")
    return [_line("CT", do, because, [r["key"] for r in pistols], key="pistol")]


BUY_WORD = {"pistol": "the pistol", "full": "a full buy", "force": "a force", "eco": "an eco"}


def _save_line(page: dict, rules: dict, side: str) -> list[dict]:
    """The lost buy they save after (economy.save_after, tested), their full buy after any lost eco, and how their force
    does. side: whose rounds ("T": their T rounds, a line for your CT)."""
    m = page.get("economy", {}).get("money", {}).get(side) or {}
    sv, after = m.get("save"), m.get("after_eco")
    if not sv or sv["level"] != "read":     # several families of tests on one page: only reads reach the brief (design doc)
        return []
    kind = BUY_WORD[sv["after"]]
    do = f"{'On T, b' if side == 'CT' else 'B'}eat their {kind.split(' ', 1)[1]} and " + _expect("their eco", sv["k1"] / sv["n1"])
    because = (f"after losing {kind} they eco {sv['k1']} of {sv['n1']} times (after their other lost buys {sv['k0']} of {sv['n0']})")
    if after and after["n"] >= rules["min_rounds"] and after["buys"]["full"] >= rules["buy_share"] * after["n"]:
        do += ", then a full buy"
        because += f"; after any lost eco they full-buy {after['buys']['full']} of {after['n']}"
    row = next((r for r in page.get("economy", {}).get(side, []) if r["after"] == "after losing a full buy"), None)
    if row and row["buys"]["force"] >= rules["min_rounds"]:
        because += f"; after a lost full buy they force {row['buys']['force']} of {row['n']} times, winning {row['won']['force']}"
    # the loss bonus sets this for any team with that bank: a plain fact, not a tested read about them
    because += "; the loss bonus makes every team do this"
    return [_line("CT" if side == "T" else "T", do, because, sv["keys"][:rules["keys_max"]], "", key=f"save:{side}:{sv['after']}")]


def _force_guns(page: dict, rules: dict, side: str) -> list[dict]:
    """What their force buys hold: mostly rifles (play it as a gun round) or pistols and SMGs (take range)."""
    g = page.get("economy", {}).get("money", {}).get(side, {}).get("guns") or {}
    if g.get("rounds", 0) < rules["min_rounds"] or not g["players"]:
        return []
    top = ", ".join(f"{x['gun']} {x['k']}" for x in g["guns"][:3])
    rifle = g["rifles"] >= rules["rifle_share"] * g["players"]
    do = (f"{'On T, p' if side == 'CT' else 'P'}lay their force as a gun round: it is rifles" if rifle
          else f"{'On T, t' if side == 'CT' else 'T'}ake range against their force: it is pistols and SMGs")
    return [_line("CT" if side == "T" else "T", do, f"on {g['rounds']} forces (not counting the round after a won pistol), "
                  f"{g['rifles']} of {g['players']} players had a rifle "
                  f"(most held: {top})", key=f"guns:{side}")]


def _isolated(page: dict, rules: dict, side: str) -> list[dict]:
    """The player whose deaths go untraded far more than his teammates' (pressure.trades, tested): take his duel."""
    t = ((page.get("pressure") or {}).get("trades") or {}).get(side) or {}
    alone = [x for x in t.get("players", []) if x["level"] == "read" and x["traded"] / x["died"] < x["others"][0] / x["others"][1]]
    if not alone:
        return []
    x = min(alone, key=lambda x: x["p"])
    # a lone player who also holds his own in duels is fought two on one, not dueled
    card = next((c for c in page.get("players", []) if c.get("name") == x["player"]), None) if side == "T" else None
    duels = card if card and card.get("opening", 0) >= rules["min_rounds"] else None
    strong = duels is not None and duels["opening_won"] > rules["duel_share"] * duels["opening"]
    # the trade is the point; his duels only decide whether to take him one on one ("wins his duels" overstated 15 of 28)
    do = (f"When {x['player']} is found, commit two players to him: nobody trades him" if strong
          else f"Take {x['player']}'s duels: he is rarely traded")
    # pressure.trades tests only deaths with a teammate near enough to trade (a lurker alone is his role, not a habit)
    near = " with a teammate near enough to trade" if t.get("near") else ""
    because = (f"on their bought {side} rounds, when he died{near}, he was traded within a few seconds {x['traded']} of "
               f"{x['died']} times, his teammates {x['others'][0]} of {x['others'][1]}")
    if t.get("near"):
        because += f"; he died with nobody that near {x['alone']} of {x['deaths']} times"
    if duels:
        because += f"; he wins {duels['opening_won']} of the {duels['opening']} opening duels he takes"
    return [_line("CT" if side == "T" else "T", do, because, level=x["level"], key=f"alone:{side}:{x['player']}")]


def _last_man(page: dict, rules: dict) -> list[dict]:
    """The player most often left as their last T against two or more CTs, and what came of it (pressure.last_men):
    counted, not tested; the other teams' last men in the same matches are the first screen's comparison."""
    rows = (page.get("pressure") or {}).get("last_men") or []
    if not rows or rows[0]["n"] < rules["min_rounds"]:
        return []
    x = rows[0]
    alone = sum(r["n"] for r in rows)
    return [_line("CT", f"When {x['player']} is their last man, play the clock and the bomb: he won {x['won']} of the "
                  f"{x['n']} times he was left alone",
                  f"he was the last T against two or more CTs in {x['n']} of their {alone} such rounds; he saved "
                  f"{x['survived']} times and planted in {x['planted']}; the team won {sum(r['won'] for r in rows)} of {alone}",
                  key=f"lastman:{x['player']}")]



def _t_saves(page: dict, rules: dict) -> list[dict]:
    """They do not save: a lost round without a plant ends with every T dead (and they rarely run out of time)."""
    sv = page.get("economy", {}).get("money", {}).get("T", {}).get("saves") or {}
    if sv.get("n", 0) < rules["min_rounds"] or sv["saved"] > rules["t_save_share"] * sv["n"]:
        return []
    because = f"in {sv['n']} rounds they lost without a plant, a T was still alive at the end in {sv['saved']}"
    return [_line("CT", "They don't save: the last Ts keep fighting, and a lost round costs them their guns", because, key="tsaves")]


def _forces(page: dict, rules: dict) -> list[dict]:
    """After they lose a gun round: a force, or a save."""
    lost = next((x for x in page.get("economy", {}).get("T", []) if x["after"] == "after losing a full buy"), None)
    if not lost or lost["n"] < rules["min_rounds"] or lost["buys"]["force"] < rules["force_share"] * lost["n"] \
            or lost["buys"]["eco"] > rules["save_share"] * lost["n"]:
        return []
    return [_line("CT", "After you win a gun round, expect a force, not a save",
                  f"after losing a full buy they forced {lost['buys']['force']} of {lost['n']} times (won {lost['won']['force']} "
                  f"of those) and saved {lost['buys']['eco']}", key="force")]


def _plants(page: dict, rules: dict) -> list[dict]:
    out = []
    for site in ("A", "B"):
        plant = next((h for h in page.get("habits", []) if h["section"] == "Plant spots"
                      and h["text"].startswith(f"{site} plant spot 1 ")), None)
        holds = sorted((h for h in page.get("habits", []) if h["section"] == "Post-plant"
                        and h["text"].startswith(f"{site} planted")), key=lambda h: -h["k"])
        if not plant or plant["n"] < rules["min_rounds"] or plant["k"] < rules["plant_share"] * plant["n"] or not holds:
            continue
        spot = re.sub(r" \(.*$", "", plant["text"].replace(f"{site} plant spot 1 in ", ""))
        # every spot cluster in the same region counts (FUT: two A spots are both in Triple, 25 + 4 of 32)
        in_region = sum(h["k"] for h in page["habits"] if h["section"] == "Plant spots"
                        and h["text"].startswith(f"{site} plant spot ") and f" in {spot} (" in h["text"])
        top = [h for h in holds if h["k"] >= rules["hold_tie"] * holds[0]["k"]]
        names = [h["text"].replace(f"{site} planted: a T holds ", "") for h in top]
        out.append(_line("CT", f"Retaking {site}: clear {' and '.join(names)} first",
                         f"they plant {'on the site itself' if spot.startswith('Bombsite') else 'at ' + spot} "
                         f"({in_region} of {plant['n']}), then a T holds "
                         + ", ".join(f"{n} ({h['k']} of {h['n']})" for n, h in zip(names, top)), key=f"retake:{site}:{names[0]}"))
    return out


# ── when you are T: you attack them ─────────────────────────────────────────

def _attack(page: dict, rules: dict) -> list[dict]:
    ct = page.get("ct") or {}
    players = ct.get("players") or []
    if not players:
        return []
    window, pistol_w = ct["rules"]["window"], ct["rules"]["pistol"]
    out = [_line("T", "Expect " + ", ".join(f"{p['player']} {_side(p, rules)}" for p in players),
                 f"where each stands from {clock(window[0])} to {clock(window[1])} in their usual five's {players[0]['n']} CT rounds: "
                 + ", ".join(f"{p['player']} " + " / ".join(f"{a} {k}" for a, k in sorted(p["areas"].items(), key=lambda x: -x[1])[:2])
                             for p in players), key="ctpos:" + ",".join(f"{p['player']}={_side(p, rules)}" for p in players))]
    mid = max(players, key=lambda p: p["mid_duels"])
    mid = mid if (mid["mid_duels"] >= max(rules["mid_share"] * mid["n"], rules["min_rounds"])
                  and mid["mid_won"] * 2 < mid["mid_duels"]) else None
    for p in players:
        if p["forward"] >= rules["forward_share"] * p["n"] and p is not mid:
            out.append(_line("T", f"Clear {_forward_spots(p)} before you walk through: {p['player']} is there from ~{clock(p['forward_t'])}",
                             f"he is past the T entrances early in {p['forward']} of {p['n']} rounds ("
                             + ", ".join(f"{x['region']} {x['k']}" for x in p["forward_at"][:3]) + "); there he died "
                             f"{_times_word(p['forward_died'])} and killed {p['forward_kills']}", _spread(p.get("forward_at_keys", []), rules["keys_max"]), key=f"forward:{p['player']}"))
    if mid:
        fwd = f" (he is forward early in {mid['forward']} of {mid['n']} rounds, mostly at {_forward_spots(mid)})" \
            if mid["forward"] >= rules["forward_share"] * mid["n"] else ""
        # a warning needs only a real count, not a share: he may fight mid less often and still win it
        strong = [p for p in players if p is not mid and p["mid_duels"] >= rules["min_rounds"] and p["mid_won"] * 2 > p["mid_duels"]]
        out.append(_line("T", f"Take the mid fight against {mid['player']}" + (" (not " + " or ".join(p["player"] for p in strong) + ")" if strong else ""),
                         f"his first gunfight is in mid in {mid['mid_duels']} rounds and he loses "
                         f"{mid['mid_duels'] - mid['mid_won']} of them{fwd}"
                         + "".join(f"; {p['player']} wins {p['mid_won']} of his {p['mid_duels']} mid fights" for p in strong), key=f"mid:{mid['player']}"))
    out += _ct_utility(ct, rules)
    out += _open(page, rules)
    out += _anti_eco(ct, rules)
    out += _no_fakes(ct, rules)
    out += _ct_force(page, rules)
    out += _save_line(page, rules, "CT")
    out += _isolated(page, rules, "CT")
    out += _force_guns(page, rules, "CT")
    out += _retake_site(ct, rules)
    out += _retake_timing(ct, rules)
    pistol = [f"{p['player']} {p['pistol'][0]['region']}" for p in players
              if p.get("pistol") and p["pistol"][0]["k"] >= rules["pistol_min"]]
    if pistol:
        out.append(_line("T", "Pistol round: expect " + ", ".join(pistol),
                         f"where each stood from {clock(pistol_w[0])} to {clock(pistol_w[1])} of their CT pistol rounds, "
                         f"in {rules['pistol_min']} or more of them (few rounds: a guide)", key="ctpistol:" + ",".join(pistol)))
    return out


def _times_word(n: int) -> str:
    return "once" if n == 1 else f"{n} times"


def _no_fakes(ct: dict, rules: dict) -> list[dict]:
    """Nothing they react to: every early show tested, none moved a CT more than the drift before it."""
    trig = ct.get("triggers") or []
    if not trig or any(t["read"] for t in trig) or ct.get("main", 0) < rules["absence_min"]:
        return []
    return [_line("T", "Don't spend utility on fakes",
                  f"none of the {sum(t['n'] for t in trig)} early shows (gunfights or grenades at either site by their opponents, over their "
                  f"{ct['main']} CT rounds) moved a CT toward it more than they drift anyway", key="nofakes")]


def _taken(page: dict, rules: dict) -> list[dict]:
    """Contested key areas (mid, the site entrances) they hold at the scouting moment of their T rounds more than the
    other teams of the same matches do (control_scout's versus, a read): theirs, not the map's."""
    c = page.get("control") or {}
    rows = [v for v in c.get("versus", []) if v["side"] == "T" and v["level"] == "read" and v["area"] in c.get("contested", [])
            and v["k1"] / v["n1"] > v["k0"] / v["n0"]]
    if not rows:
        return []
    names = ", ".join(v["area"] for v in rows)
    return [_line("CT", f"Expect a fight for {names} early: they take {'them' if len(rows) > 1 else 'it'} more than their opponents do",
                  f"held by them at {clock(c['at'])} " + ", ".join(f"{v['area']} in {v['k1']} of {v['n1']} rounds" for v in rows)
                  + "; their opponents in the same matches " + ", ".join(f"{v['k0']} of {v['n0']}" for v in rows),
                  level="read", key="mapctl:" + ",".join(v["area"] for v in rows))]


def _control_tells(page: dict) -> list[dict]:
    """Holding an area at the scouting moment that says where they hit (control_scout's tells, reads only, the site
    outcomes; the win is not something a CT can act on)."""
    c = page.get("control") or {}
    out = []
    for t in c.get("tells", []):
        if t["level"] == "read" and t["outcome"] in ("A", "B") and t["n1"] and t["n0"] and t["k1"] / t["n1"] > t["k0"] / t["n0"]:
            out.append(_line("CT", f"Ts holding {t['area']} at {clock(c['at'])}: " + _expect(t["outcome"], t["k1"] / t["n1"]),
                             f"they hit {t['outcome']} in {t['k1']} of the {t['n1']} rounds they held it then, "
                             f"{t['k0']} of {t['n0']} otherwise", t["keys"], level="read", key=f"mapctl-tell:{t['area']}:{t['outcome']}"))
    return out


def _open(page: dict, rules: dict) -> list[dict]:
    """Site entrances their CTs hold at the scouting moment less than the other teams of the same matches do (a read):
    yours to take early."""
    c = page.get("control") or {}
    rows = [v for v in c.get("versus", []) if v["side"] == "CT" and v["level"] == "read" and v["area"] in c.get("entries", [])
            and v["k1"] / v["n1"] < v["k0"] / v["n0"]]
    if not rows:
        return []
    names = " and ".join(v["area"] for v in rows)
    return [_line("T", f"Take {names} early: their CTs give {'them' if len(rows) > 1 else 'it'} up more than their opponents' CTs",
                  f"at {clock(c['at'])} they hold " + ", ".join(f"{v['area']} in {v['k1']} of {v['n1']} rounds" for v in rows)
                  + "; their opponents' CTs in the same matches " + ", ".join(f"{v['k0']} of {v['n0']}" for v in rows),
                  level="read", key="open:" + ",".join(v["area"] for v in rows))]


def _anti_eco(ct: dict, rules: dict) -> list[dict]:
    """Their CTs against your ecos: when they usually wait, you can set up on the site you want."""
    push = ct.get("push") or {}
    if push.get("n", 0) < rules["min_rounds"] or push["k"] > rules["push_share"] * push["n"]:
        return []
    return [_line("T", "On your ecos, expect them to wait for you: they usually do",
                  f"they pushed up in {push['k']} of the {push['n']} ecos and force buys they faced", key="antieco")]


def _ct_force(page: dict, rules: dict) -> list[dict]:
    """Their CT buy after losing the pistol: your second round as T."""
    lost = next((x for x in page.get("economy", {}).get("CT", []) if x["after"] == "after losing the pistol"), None)
    if not lost or lost["n"] < rules["after_pistol_min"] or lost["buys"]["force"] < rules["force_share"] * lost["n"]:
        return []
    return [_line("T", "After you win the pistol, expect them to force",
                  f"after losing their CT pistol they forced {lost['buys']['force']} of {lost['n']} times and won {lost['won']['force']}", key="ctforce")]


def _forward_spots(p: dict) -> str:
    return " or ".join(x["region"] for x in p["forward_at"][:2])


def _spread(keys: list[tuple[str, float]], n: int) -> list[str]:
    """Up to n round keys taken from every demo in turn, so the chips are not all from the first match."""
    by: dict[str, list[str]] = {}
    for k, _ in keys:
        by.setdefault(k.rsplit(":", 1)[0], []).append(k)
    out, lists = [], list(by.values())
    while len(out) < n and any(lists):
        for ks in lists:
            if ks and len(out) < n:
                out.append(ks.pop(0))
    return out


def _ct_utility(ct: dict, rules: dict) -> list[dict]:
    """Their CT grenades early in most rounds: where a fast T play runs into them."""
    util = ct.get("utility", {})
    common = [x for x in util.get("early", []) if util.get("rounds") and x["rounds"] >= rules["util_share"] * util["rounds"]]
    if not common:
        return []
    regions = list(dict.fromkeys(x["region"] for x in common))
    words = [f"{x['thrower'] + chr(39) + 's ' if x.get('thrower') else ''}{'HE' if x['kind'] == 'he' else x['kind']} on "
             f"{x['region']} ({x['rounds']} of {util['rounds']}, going off ~{clock(x['t'])})" for x in common]
    return [_line("T", f"Don't run into {' or '.join(regions)} in the first seconds", "they throw these early: " + ", ".join(words), key="ctutil:" + ",".join(regions))]


def _side(p: dict, rules: dict) -> str:
    return usual_area(p, rules) + (" (AWP)" if "AWP" in ct_traits(p, rules) else "")


def ct_traits(p: dict, rules: dict) -> list[str]:
    """What the CT section says about a player beside his area, by the brief's own bars."""
    out = ["often up past the T entrances"] if p.get("placed") and p["up"] >= rules["up_share"] * p["placed"] else []
    if p.get("full") and p["awp_full"] >= rules["awp_share"] * p["full"]:
        out.append("AWP")
    if p["mid_duels"] >= max(rules["mid_share"] * p["n"], rules["min_rounds"]):
        out.append(f"fights for mid (wins {p['mid_won']} of {p['mid_duels']})")
    return out


def usual_area(p: dict, rules: dict) -> str:
    """A CT player's side in words: "B" (he anchors it), "A or B" (a near tie), "mostly A". The page's CT section
    shows the same words (scouting.py stores them on the player)."""
    if p.get("anchor"):
        return p["anchor"]
    (a, ka), (b, kb) = sorted(p["areas"].items(), key=lambda x: -x[1])[:2]
    # "mostly" only for a majority of his rounds (a fact-check caught "mostly A" on 39 of 82, mid a strong second)
    major = ka > 0.5 * sum(p["areas"].values())
    return f"{a} or {b}" if kb >= rules["area_tie"] * ka or not major else f"mostly {a}"


def _retake_site(ct: dict, rules: dict) -> list[dict]:
    takes = [h for h in ct.get("plants", []) if h.get("site") and h["retakes"] >= rules["retake_min"]]
    if len(takes) != 2:
        return []
    weak, strong = sorted(takes, key=lambda h: h["defused"] / h["retakes"])
    table = [[weak["defused"], weak["retakes"] - weak["defused"]], [strong["defused"], strong["retakes"] - strong["defused"]]]
    if strong["defused"] / strong["retakes"] - weak["defused"] / weak["retakes"] < rules["retake_gap"] \
            or fisher_exact(table)[1] >= rules["retake_p"]:
        return []
    return [_line("T", f"Plant {weak['site']}", f"their retakes on {weak['site']} defused {weak['defused']} of {weak['retakes']}, "
                  f"on {strong['site']} {strong['defused']} of {strong['retakes']}; in all, after {_a(weak['site'])} plant they won "
                  f"{weak['ct_won']} of {weak['planted']}, after {_a(strong['site'])} plant {strong['ct_won']} of {strong['planted']}"
                  + "".join(f"; with no plant they won {x['ct_won']} of {x['planted']}" for x in ct.get("plants", []) if not x.get("site")), key=f"plant:{weak['site']}")]


def _retake_timing(ct: dict, rules: dict) -> list[dict]:
    """When their first CT reaches the site after your plant, and how many come (their usual five)."""
    hits = [h for h in ct.get("hits", []) if h["retakes"] >= rules["retake_min"]]
    if not hits:
        return []
    parts = [f"{h['site']} ~{h['retake_delay']:.0f} s with {h['retake_men']:.1f} men ({h['retakes']} retakes)" for h in hits]
    return [_line("T", "After your plant, set up for their retake: " + ", ".join(f"{h['site']} by ~{h['retake_delay']:.0f} s" for h in hits),
                  "their first CT reaches the site after the plant on " + "; ".join(parts) + ", in their usual five's rounds", key="retaketime")]


def _a(site: str) -> str:
    return f"an {site}" if site == "A" else f"a {site}"


# ── layer 2: the tested deductions ──────────────────────────────────────────

# a counter's decision: (when the answer hurt them, when it helped them)
COUNTER_DO = {"two or more CTs held the site": ("put two on the site", "don't stack the site"),
              "a CT rotated in before the hit": ("rotate early", "don't rotate before the hit")}


def _deduction_line(d: Deduction) -> dict:
    side = "CT" if d.side == "T" else "T"          # their T rounds inform your CT side, and the other way round
    keys = d.keys[:config.TACTICS_BRIEF_RULES["keys_max"]]
    if d.template == "tell":
        site, k1, k0 = ("B", d.k1, d.k0) if d.gap > 0 else ("A", d.n1 - d.k1, d.n0 - d.k0)
        where = d.condition.replace("is at ", "").replace(" early", "")
        return _line(side, f"When {d.subject} waits at {where}, " + _expect(site, k1 / d.n1),
                     f"with him there early (until {config.TACTICS_DEDUCE_TELL_LEAD_SEC:.0f} s before their commit) they hit {site} "
                     f"in {k1} of {d.n1} rounds, otherwise in {k0} of {d.n0}", keys, d.level, key=f"tell:{d.subject}:{where}")
    if d.template == "counter":
        return _line(side, f"Against {d.subject}, {COUNTER_DO[d.condition][d.gap > 0]}",
                     f"in its full buys, when {d.condition} they won {d.k1} of {d.n1}, otherwise {d.k0} of {d.n0}", keys, d.level)
    if d.template == "sequence":
        site = d.subject.split()[-1]
        where = f"{_a(site)} hit" if d.subject != "after a hit" else "a site hit"
        same = d.k1 / d.n1
        do = f"After they lose {where}, " + (_expect("the same site again", same) if d.gap > 0 else _expect("the other site", 1 - same))
        return _line(side, do, f"after losing {where} they went back to the same site in {d.k1} of {d.n1} rounds, "
                     f"after winning it in {d.k0} of {d.n0}", keys, d.level)
    if d.template == "dependency":
        do = f"Kill {d.subject} first" if d.gap < 0 else f"Don't hunt {d.subject} first: they do better when he dies first"
    elif d.template == "style":
        do = f"When {d.subject} {d.condition}, they {'win' if d.gap > 0 else 'lose'} more"
    else:
        do = f"{d.subject} {'wins' if d.gap > 0 else 'loses'} more when {d.condition}"
    because = (f"when {d.subject} {d.condition} they win {d.k1} of {d.n1}, otherwise {d.k0} of {d.n0}"
               if d.template != "cause" else f"won {d.k1} of {d.n1} when {d.condition}, {d.k0} of {d.n0} otherwise")
    return _line(side, do, because, keys, d.level)


def _expect(what: str, rate: float) -> str:
    """"expect X" only when X is the likelier outcome; otherwise X just becomes likelier than usual."""
    return f"expect {what}" if rate > 0.5 else f"{what} becomes likelier than usual"
