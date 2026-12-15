"""Reads and leads in words: plain coach sentences, the counts inline, nothing statistical."""
from __future__ import annotations

import numpy as np

from src import config
from src.clock import clock

_KIND = {"smoke": "smoke", "molotov": "molotov", "flash": "flash", "he": "HE grenade"}
_HELD = {"smoke": "smoke", "molotov": "molotov", "flash": "flash", "he": "HE grenade", "awp": "AWP", "bomb": "bomb"}
_SOUND = {"step": "footsteps", "shot": "shots", "throw": "grenade throws"}
_BUY = {"pistol": "In a pistol round", "eco": "On an eco", "force": "On a force buy", "full": "On a full buy"}
_NEXT = {"push": "their next push reaches {d}", "fight": "the next fight is {d}", "rotate": "their next rotation ends {d}",
         "lurk": "a lurker moves {d}", "plant": "they plant {d}"}
_RARE = {"push": "their next push rarely reaches {d}", "fight": "the next fight is rarely {d}",
         "rotate": "their next rotation rarely ends {d}", "lurk": "a lurker rarely moves {d}", "plant": "they rarely plant {d}"}


def place(name: str) -> str:
    return {"A": "the A side", "B": "the B side", "Mid": "mid", "T_spawn": "their spawn"}.get(name, name)


def at(name: str) -> str:
    """'on the B side', 'in mid', 'in B Short'."""
    return f"on {place(name)}" if name in ("A", "B") else f"in {place(name)}"


def toward(name: str) -> str:
    return f"toward {place(name)}" if name in ("A", "B") else f"to {place(name)}"


def cue_text(cue: str) -> str:
    """An open-search cue in words."""
    kind, _, rest = cue.partition(":")
    if kind == "seen":
        return f"a T is seen {at(rest)}"
    if kind == "util":
        g, _, where = rest.partition(":")
        return f"a T {_KIND.get(g, g)} goes off {at(where)}"
    if kind == "flying":
        g, _, where = rest.partition(":")
        return f"a T {_KIND.get(g, g)} flies over {place(where)}"
    if kind == "heard":
        s, _, where = rest.partition(":")
        return f"the CTs hear T {_SOUND.get(s, s)} {at(where)}"
    if kind == "hold":
        return f"a T is seen with {'the ' if rest in ('awp', 'bomb') else 'a '}{_HELD.get(rest, rest)} in hand"
    if kind == "micro":
        return f"a T is seen {rest.lower().replace('_', ' ')}"
    return {"t_down": "the first T dies", "ct_down": "the first CT dies"}.get(cue, cue)


def condition(name: str) -> str:
    """An exception's condition in words (reads and leads share the menu)."""
    near = f"{config.TELLS_NEAR_SEC:.0f} s"
    if name.startswith("with:"):
        return f"when {cue_text(name[5:])} around the same time"
    if name.startswith("tag:"):
        return f"in their {name[4:]} matches"
    return {"early": f"with more than {clock(config.TELLS_READ_EARLY_SEC)} on the clock",
            "late": f"with less than {clock(config.TELLS_READ_LATE_SEC)} on the clock",
            "full": "on a full buy", "up": "when they are a man up or more", "men>0": "when they are a man up or more",
            "down": "when they are a man down or more", "men<0": "when they are a man down or more",
            "after_win": "after a round they won", "after_loss": "after a round they lost",
            "mid_smoke": f"with a smoke in mid within {near}",
            "other_site": f"with a grenade at the other site within {near}"}.get(name, name)


def span(delays) -> str:
    """'usually 9-20 s later' from the hits' delays (the middle half of them), '' without any."""
    d = [x for x in ([] if delays is None else list(delays)) if x is not None and np.isfinite(x)]
    if not d:
        return ""
    a, b = np.percentile(d, [25, 75])
    return f"usually {a:.0f}-{b:.0f} s later" if b - a >= 1 else f"about {a:.0f} s later"


# ── reads ────────────────────────────────────────────────────────────────────

def read_cue(x: dict) -> str:
    """What the CTs see or hear, as the start of a sentence."""
    fam, var = x["family"], x["variant"]
    early = clock(config.TELLS_READ_EARLY_SEC)
    if fam == "site_grenade":
        kind, _, phase = var.partition(":") if ":" in var else ("", "", var)
        what = {"smoke": "Their first smoke", "molotov": "Their first molotov"}.get(kind, "Their first smoke or molotov")
        when = {"early": f" with more than {early} on the clock", "late": f" with {early} or less on the clock"}.get(phase, "")
        return f"{what} on a site or its CT entrance{when}"
    if fam == "grenade":
        kind, region = var.split(":", 1)
        return f"A T {_KIND.get(kind, kind)} goes off in {region}"
    if fam == "first_kill":
        side, _, g = var.partition(":")
        duel = "They win the first duel" if side == "CT" else "They lose the first duel"
        return f"{duel} {at(g)}" if g else duel
    if fam == "seen":
        return f"The first T seen {at(var)}"
    if fam == "seen_player":
        who, g = var.rsplit(":", 1)
        return f"{who} is seen {at(g)}"
    if fam == "seen_item":
        item, _, g = var.partition(":")
        return f"The {_HELD.get(item, item)} is seen" + (f" {at(g)}" if g else "")
    if fam == "heard":
        return f"Footsteps are heard {at(var)} before a T is seen there"
    if fam == "buy":
        return _BUY.get(var, var)
    if fam == "swing":
        side = "the side" if var == "any" else place(var)
        return f"They worked {side} first and there is no plant at {clock(config.TELLS_READ_LATE_SEC)}"
    if fam == "lurk":
        who, g = var.rsplit(":", 1)
        return f"{who} lurks {toward(g)}"
    return var


def read_answer(x: dict) -> str:
    """What follows: 'they plant B', 'the plant is at that site', 'they plant the other site'."""
    a = x["answer"]
    if a == "split":
        return "no read: as often at that site as at the other"
    if a == "same":
        return "they still plant there" if x["family"] == "swing" else "the plant is at that site"
    if a == "other":
        return "they plant the other site"
    if a == "none":
        return "no plant"
    return f"they plant {a}"


def read_counts(x: dict) -> str:
    """'27 of 43 rounds (A 3, no plant 13)'."""
    c = x["counts"]
    other = [f"{'the other site' if k == 'other' else 'that site' if k == 'same' else k} {v}" for k, v in c.items()
             if k not in (x["answer"], "none") and v]
    if c.get("none"):
        other.append(f"no plant {c['none']}")
    return f"{x['k']} of {x['n']} rounds" + (f" ({', '.join(other)})" if other else "")


def read_field(x: dict) -> str:
    """Them against the other teams on what the comparison tests, the plants after the same cue: 'of the plants
    after it, theirs 30 of 34 at that site, other teams 24 of 25'. Both per plant: their count per round beside the
    field's per plant once read as a difference that was not there."""
    f = x.get("field")
    if not f or not f.get("planted") or not x.get("planted"):
        return ""
    at = "at that site" if x["answer"] == "same" else "at the other site" if x["answer"] == "other" else f"at {x['answer']}"
    return f"of the plants after it, theirs {x['k']} of {x['planted']} {at}, other teams {f['k']} of {f['planted']}"


def read_sentence(x: dict) -> str:
    """One plain sentence with the counts, the timing, the maps, the exception and the field."""
    s = f"{read_cue(x)}: {read_answer(x)}, {read_counts(x)}"
    when = span([r["after_s"] for r in x["rounds"] if r["answer"] == x["answer"]])
    if when and x["answer"] != "none":
        s += f", the plant {when}"
    k, m = x["maps"]
    if m:
        s += f"; holds in {k} of {m} maps"
    for e in x["exceptions"]:
        s += (f". Except {condition(e['when'])}: {e['k']} of {e['n']} plants there (the rest {e['rest_k']} of "
              f"{e['rest_n']})")
    fld = read_field(x)
    if fld:
        s += f". {fld[0].upper() + fld[1:]}" + (" (unlike them)" if x["field"].get("differs") else "")
    return s + "."


# ── leads (the open search) ──────────────────────────────────────────────────

def lead_sentence(t: dict) -> str:
    """'When the first CT dies, their next push reaches the A side: 28 of 36 rounds, 3-9 s later (other teams 12 of
    30). Except ...'."""
    d = {"plant": t["dir"], "push": place(t["dir"]), "lurk": toward(t["dir"])}.get(t["cls"], at(t["dir"]))
    if t["sign"] < 0:
        what = _RARE[t["cls"]].format(d=d)
        s = f"When {cue_text(t['cue'])}, {what}: {t['k1']} of the {t['n1']} rounds where one came"
    else:
        what = _NEXT[t["cls"]].format(d=d)
        e = t.get("exception")
        if e and e["when"].startswith("with:") and e["rest_k"] * e["n"] > e["k"] * e["rest_n"]:
            # the rounds without the other cue carry the tell: lead with them, the exception after
            # no field figure here: the other teams' rate is over all their rounds with the cue, not this subset
            return (f"When {cue_text(t['cue'])}, {what}: {e['rest_k']} of {e['rest_n']} rounds, unless "
                    f"{cue_text(e['when'][5:])} around the same time (then {e['k']} of {e['n']}; all such rounds "
                    f"{t['k1']} of {t['n1']}).")
        when = span(t["delays"])
        s = f"When {cue_text(t['cue'])}, {what}: {t['k1']} of {t['n1']} rounds" + (f", {when}" if when else "")
    if t.get("field_n"):
        s += f" (other teams {t['field_k']} of {t['field_n']})"
    e = t.get("exception")
    if e:
        s += f". Except {condition(e['when'])}: {e['k']} of {e['n']} (the rest {e['rest_k']} of {e['rest_n']})"
    return s + "."


def proof(t: dict, tb) -> list[dict]:
    """Every round behind a lead: which, when (clock), what came next and when, what the CTs' knowledge expected."""
    hits = set(t["hits"].tolist())
    y, dt = tb.y[t["cls"]][1], tb.y[t["cls"]][2]
    out = []
    for m in t["rows"]:
        r = tb.rounds[tb.row_rnd[m]]
        d = int(y[m])
        out.append({"round": r.key, "t": round(float(tb.row_t[m]), 1), "clock": clock(float(tb.row_t[m])),
                    "next": tb.dirs[d] if d < len(tb.dirs) else None,
                    "after_s": None if not np.isfinite(dt[m]) else round(float(dt[m]), 1), "hit": int(m) in hits,
                    "expected": round(float(tb.expect[t["cls"]][m, t["d"]]), 2)})
    return out


def record(t: dict, tb) -> dict:
    """One lead for the page and the JSON file: the sentence, its numbers, its rounds."""
    e = t.get("exception")
    return {"sentence": lead_sentence(t), "cue": t["cue"], "class": t["cls"], "direction": t["dir"],
            "says": "goes" if t["sign"] > 0 else "does not go", "hits": t["k1"], "rounds": t["n1"],
            "expected": round(t["expected"], 2), "shuffled": round(t["shuffled"], 2), "p": float(f"{t['p']:.3g}"),
            "chance": round(t["chance"], 3), "family": round(t["family"], 3), "q": round(t["q"], 3),
            "obvious": t["obvious"], "field": {"hits": t["field_k"], "rounds": t["field_n"]},
            "held_out": {"hits": t["held_k"], "rounds": t["held_n"], "expected": round(t["held_e"], 2)},
            "exception": None if e is None else {k: v for k, v in e.items() if k != "rows"},
            "proof": proof(t, tb)}
