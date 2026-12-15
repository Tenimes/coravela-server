"""The scouting report's page (src/report/scout_report.py builds its data): one self-contained HTML file in the approved
design (Archivo at its widest for the display type, the map of the side glowing where the team stands, three numbers,
the plan list, one card per plan), then a few lines beyond the plans and the reading guide.

A plan's card: its setup on the map, how its rounds ended, the signs that give it away (the indicator page's, its
badges and record kept) and a replay: one round at a time in the round reviewer (review.js: the replay's renderer,
names, guns, kill feed), picked from a strip of the plan's rounds or, after a click on a sign, of the sign's rounds
with the sign's moment marked; or every round at once in the overlay (overlay.js). The reviewer's rounds are packed
per round and decoded when shown; the overlay's tracks are one gzip block, unpacked with its code the first time it
opens (scout_report.js)."""
from __future__ import annotations

import base64
import io
import json
from datetime import datetime
from functools import lru_cache
from html import escape
from pathlib import Path

from src import theme
from src.replay.builder import RADAR_DIR, RADAR_PX, radar_data_uri
from src.report.glossary import badge_tips, verdict_rule, words_js
from src.report.overlay import OVERLAY_CSS, overlay_js, sheet
from src.report.regions_layer import REGIONS_JS, blob as regions_blob
from src.viewer.page import HIGHLIGHT_CSS, HIGHLIGHT_JS
from src.report.review_rounds import REVIEW_CSS, REVIEW_JS, reviewer
from src.viewer.page import DECODE_JS, renderer

HERE = Path(__file__).parent
PAGE_JS = HERE / "scout_report.js"
PAGE_CSS = HERE / "scout_report.css"
PLAYER_JS = HERE / "playmatch_player.js"         # the overlay's round tracks (window.BRIEF_TRACKS)
FONT = Path(theme.__file__).parent / "fonts" / "archivo-latin-standard-normal.woff2"
MASK_PX = 640                                     # the map's silhouette, as the design drew it
LINE_CHARS = 11                                   # the headline's lines, about this many letters each
QUIET = 0.1                                       # a plan under this share of the rounds is drawn quiet
SHARE_WORDS = ((0.95, "Almost all"), (0.7, "Three in four of"), (0.62, "Two thirds of"), (0.55, "Six in ten of"),
               (0.45, "Half"), (0.37, "Four in ten of"), (0.3, "A third of"), (0.22, "A quarter of"))


def pct(v: float) -> str:
    return f"{round(v * 100)}%"


def one(v: float) -> str:
    """An average as the design prints it: 3.1, 1.0."""
    return f"{v:.1f}"


# ── the map ────────────────────────────────────────────────────────────────────────────────────────────────────────
@lru_cache(maxsize=4)
def masks(map_name: str) -> tuple[str, str]:
    """The map's floor as a mask and its outline (PNG data URIs), from the radar's own transparency."""
    import numpy as np
    from PIL import Image, ImageFilter
    img = Image.open(io.BytesIO(base64.b64decode(radar_data_uri(map_name).split(",", 1)[1]))).convert("RGBA")
    alpha = np.asarray(img.resize((MASK_PX, MASK_PX), Image.LANCZOS))[..., 3]
    floor = Image.fromarray(np.where(alpha > 60, 255, 0).astype("uint8")).filter(ImageFilter.GaussianBlur(0.6))
    inner = floor.filter(ImageFilter.MinFilter(5))
    edge = Image.fromarray(np.clip(np.asarray(floor, dtype=int) - np.asarray(inner, dtype=int), 0, 255).astype("uint8"))

    def uri(a: Image.Image) -> str:
        out = io.BytesIO()
        Image.merge("RGBA", (*[Image.new("L", a.size, 255)] * 3, a)).save(out, "PNG", optimize=True)
        return "data:image/png;base64," + base64.b64encode(out.getvalue()).decode("ascii")
    return uri(floor), uri(edge)


def _at(px: list[float]) -> tuple[float, float]:
    return px[0] / RADAR_PX * 100, px[1] / RADAR_PX * 100


def heat(setup: list[tuple[str, float, list[float]]], base: str) -> str:
    """The glow where they stand: a radial light per area, its size and heat by the players there, over `base`."""
    if not setup:
        return base
    top = setup[0][1]
    layers = []
    for _, m, px in setup[:7]:
        x, y = _at(px)
        s = (m / top) ** 0.5
        stops = (f"#fff3e2 0, #ffc46b {5 * s:.1f}%, #ff7a1a {13 * s:.1f}%, transparent {30 * s:.1f}%" if m == top else
                 f"#ffd08a 0, #ff6a14 {6 * s:.1f}%, transparent {20 * s:.1f}%" if s > 0.6 else
                 f"#ff8a2a 0, transparent {15 * s:.1f}%")
        layers.append(f"radial-gradient(circle at {x:.1f}% {y:.1f}%, {stops})")
    return ", ".join(layers + [base])


def spots(setup: list[tuple[str, float, list[float]]], n: int = 4, extra: str = "") -> str:
    """The areas' names and averages on the map, the label away from the edge."""
    out = []
    for name, m, px in setup[:n]:
        x, y = _at(px)
        left = x < 40 or x > 80
        move = "translate(calc(-100% + 6px),-50%)" if left else "translate(-6px,-50%)"
        out.append(f'<span class="spot{" spot--left" if left else ""}" style="--x:{x:.1f}%;--y:{y:.1f}%;transform:{move}">'
                   f'<span>{escape(name)} <b>{one(m)}</b></span></span>')
    return "".join(out) + extra


def radar(setup: list, base: str, labels: int = 4, style: str = "") -> str:
    at = f' style="{style}"' if style else ""
    return (f'<div class="radar"{at}><div class="radar__heat" '
            f'style="background:{heat(setup, base)}"></div><div class="radar__line"></div>'
            f'{spots(setup, labels) if labels else ""}</div>')


def mean_setup(rep: dict) -> list:
    """Every round's average players per area once set (the hero's map)."""
    rounds, areas = rep["rounds"], rep["areas"]
    sets = [r["su"] for r in rounds if r.get("su")]
    if not sets:
        return []
    out = [(a["name"], sum(s[j] for s in sets) / len(sets), a["px"]) for j, a in enumerate(areas)]
    return sorted((o for o in out if o[1] >= 0.25), key=lambda o: -o[1])


# ── words ──────────────────────────────────────────────────────────────────────────────────────────────────────────
def share_words(s: float) -> str:
    for lim, w in SHARE_WORDS:
        if s >= lim:
            return w
    return f"{max(1, round(s * 10))} in ten of"


def low(name: str) -> str:
    """A plan's name inside a sentence: "Default" -> "default", "B stack" and "B-heavy plan" kept."""
    return name if name[:2].isupper() else name[:1].lower() + name[1:]


def headline(rep: dict) -> str:
    """The side's first fact in one sentence: "Half their T rounds are a B stack." (its biggest plan's share)."""
    p, n = rep["plans"][0], len(rep["rounds"])
    name = low(p["name"])
    if name.endswith(" plan"):           # a CT plan reads as what they are: "are B-heavy"
        return f"{share_words(p['n'] / n)} their {rep['side']} rounds are {name.removesuffix(' plan')}."
    art = "an" if name[:1].lower() in "aeiou" else "a"
    return f"{share_words(p['n'] / n)} their {rep['side']} rounds are {art} {name}."


def hero_key(rep: dict) -> str:
    """The words of the headline kept on one line: the plan's name."""
    name = low(rep["plans"][0]["name"])
    return name.removesuffix(" plan") if name.endswith(" plan") else name


def lines(text: str, keep: str = "", width: int = LINE_CHARS) -> list[str]:
    """The headline cut into short lines of whole words; `keep` (the plan's name) never split."""
    words = text.split()
    if keep and keep in text:
        head = text[:text.index(keep)].split()
        words = head + [text[text.index(keep):]]
    out: list[str] = []
    for w in words:
        if out and len(out[-1]) + 1 + len(w) <= width:
            out[-1] += " " + w
        else:
            out.append(w)
    return out


def _long(parts: list[str]) -> bool:
    """A headline set smaller: more than four lines, or a line longer than the design's ten letters."""
    return len(parts) > 4 or max(map(len, parts)) > 10


def display(text: str, keep: str = "", indent_from: int | None = None) -> str:
    parts = lines(text, keep)
    cut = len(parts) // 2 if indent_from is None else indent_from
    return "".join(f'<span class="ln{" indent" if i >= cut and len(parts) > 2 else ""}">{escape(s)}</span>'
                   for i, s in enumerate(parts))


def setup_words(setup: list, k: int = 3) -> str:
    parts = [f"{one(m)} {'in' if name in ('Cave', 'Middle', 'CT spawn', 'T spawn') else 'on'} {name}"
             for name, m, _ in setup[:k] if m >= 0.5]
    return ", ".join(parts[:-1]) + f" and {parts[-1]}" if len(parts) > 1 else parts[0] if parts else "spread out"


# ── parts of the page ──────────────────────────────────────────────────────────────────────────────────────────────
def top_bar(rep: dict) -> str:
    big = rep["plans"][0]
    return (f'<header class="wrap bar"><a class="logo" href="#top" aria-label="Coravela">{theme.logo_svg()}</a>'
            f'<span class="crumb">{escape(rep["team"])} · {escape(rep["side"])} side · {escape(map_word(rep["map"]))}</span>'
            f'<nav class="nav" aria-label="Sections"><a class="pill" href="#plans">Plans</a>'
            f'<a class="pill" href="#plan-{big["y"]}" data-open="{big["y"]}">{escape(big["name"])}</a>'
            f'<a class="pill pill--solid" href="#guide" data-guide>How to read it</a></nav></header>')


def map_word(map_name: str) -> str:
    return map_name.removeprefix("de_").capitalize()


def hero(rep: dict) -> str:
    big, n = rep["plans"][0], len(rep["rounds"])
    who = "CTs" if rep["side"] == "T" else "Ts"
    setup = mean_setup(rep)
    return (f'<section class="hero wrap" id="top"><div class="glow" aria-hidden="true"></div><div class="hero__grid"><div>'
            f'<h1 class="display{" long" if _long(lines(headline(rep), hero_key(rep))) else ""}">{display(headline(rep), hero_key(rep))}</h1><div class="hero__copy"><p><strong>{n} {escape(rep["side"])} '
            f'rounds from {rep["matches"]} matches.</strong> What the {who} could hear and see before {escape(rep["team"])} '
            f'were set, and how often it was right on a match the search had not seen.</p><div class="actions">'
            f'<a class="pill pill--solid" href="#plan-{big["y"]}" data-open="{big["y"]}"><span>Open the '
            f'{escape(low(big["name"]))}</span>'
            f'<span class="dot" aria-hidden="true"></span></a><a class="pill" href="#plans">Every plan</a></div></div></div>'
            f'<figure class="hero__radar" aria-label="{escape(map_word(rep["map"]))}, where they stand once set, averaged over '
            f'{n} rounds">{radar(setup, "linear-gradient(160deg, #4a0903, #240301 60%, #120100)")}'
            f'<figcaption class="radar__key">Players standing in each area once set, averaged over every '
            f'{escape(rep["side"])} round.</figcaption></figure></div></section>')


def stats(rep: dict) -> str:
    big, n = rep["plans"][0], len(rep["rounds"])
    first = (f'<article class="stat stat--fire"><div class="stat__n">{round(big["n"] / n * 100)}<small>%</small></div><div>'
             f'<h3>The {escape(low(big["name"]))}</h3>'
             f'<p>{big["n"]} of {n} rounds: about {escape(setup_words(big["setup"], 2))}, set some '
             f'{round(big["set"] or 0)} s into the round.</p></div></article>')
    return f'<section class="wrap stats" aria-label="The report in three numbers">{first}{_record_card(rep)}{_warning_card(rep)}</section>'


def _record_card(rep: dict) -> str:
    """The Strong badge on a match the search had not seen: on paper, there, a guess (the signs listed at first; else
    every Strong sign, said so; else unproven)."""
    held = rep["held"] or {}
    first, every = (held.get("shown") or {}).get("Strong") or {}, (held.get("all") or {}).get("Strong") or {}
    c, which = (first, "Strong signs listed at first") if first.get("rounds") else (every, "Every Strong sign, whatever "
                                                                                          "its warning (those listed at first could not be checked)")
    if not c.get("rounds"):
        return ('<article class="stat stat--paper"><div class="stat__n">?</div><div><h3>Not checked on a new match</h3>'
                '<p>Too few rounds to check the badges on a match the search had not seen: unproven.</p></div></article>')
    bars = "".join(f'<div><span>{w}</span><i style="--w:{v * 100:.0f}%{c2}"></i><span>{pct(v)}</span></div>'
                   for w, v, c2 in (("On paper", c["claimed"], ""), ("New match", c["held"], "; --c:#ff4a14"),
                                    ("A guess", c["base"], "; --c:rgba(0,0,0,.35)")))
    weak = " Worse than guessing: ignore them." if c["held"] < c["base"] else ""
    return (f'<article class="stat stat--paper"><div class="stat__n">{round(c["held"] * 100)}<small>%</small></div><div>'
            f'<div class="bars" aria-label="Strong signs, right on a new match">{bars}</div><h3>Right on a match it had not '
            f'seen</h3><p>{escape(which)}: each of the {held.get("matches", "")} matches left out in turn, the search run on '
            f'the others. Expect this number, not a row\'s own.{weak}</p></div></article>')


def _warning_card(rep: dict) -> str:
    """The earliest proven warning of the biggest plan; without one, when that plan is set."""
    big = rep["plans"][0]
    live = [s for s in big["signs"] if s["proven"] and s["lead"] is not None]
    map_ = radar(big["setup"][:1], "linear-gradient(160deg, #3a0702, #1a0200)", labels=0)
    name = low(big["name"])
    if live:
        s = max(live, key=lambda s: s["lead"])
        hit = f", {s['lead'] + rep['hit']:g} s before the hit" if rep["hit"] else ""
        return (f'<article class="stat stat--map">{map_}<div class="stat__n">{s["lead"]}<small>s</small></div><div>'
                f'<h3>The earliest warning</h3><p>{escape(s["words"])} comes about {s["lead"]} s before the {escape(name)} '
                f'is set{hit}.</p></div></article>')
    return (f'<article class="stat stat--map">{map_}<div class="stat__n">{round(big["set"] or 0)}<small>s</small></div><div>'
            f'<h3>When the {escape(name)} is set</h3><p>No sign of it is proven yet: the time it is set, over its '
            f'{big["n"]} rounds, is the best warning there is.</p></div></article>')


def plan_list(rep: dict) -> str:
    n, rows = len(rep["rounds"]), []
    for i, p in enumerate(rep["plans"]):
        strong = sum(s["trust"] == 2 for s in p["signs"])
        meta = (f'won {p["won"]}, ' + (f"{strong} Strong sign{'s' if strong != 1 else ''}" if strong else
                                        f"{len(p['signs'])} Maybe sign{'s' if len(p['signs']) != 1 else ''}"
                                        if p["signs"] else "too few to read" if p["n"] < rep["min_k"] else "no sign yet"))
        lost = "lost" if p["n"] == 1 else f"lost all {p['n']}"
        cls = " plan--main" if i == 0 else " plan--quiet" if p["n"] / n < QUIET else ""
        rows.append(f'<a class="plan{cls}" href="#plan-{p["y"]}" data-open="{p["y"]}"><div class="plan__n">{p["n"]}</div>'
                    f'<div class="plan__name">{escape(p["name"])} <span>{escape(_sub(p))}</span></div><div class="plan__bar">'
                    f'<i style="--w:{p["n"] / n * 100:.1f}%"></i><b style="--won:{p["won"] / n * 100:.1f}%"></b></div>'
                    f'<div class="plan__meta">{escape(meta if p["won"] else meta.replace("won 0", lost))}</div></a>')
    return (f'<section class="wrap section" id="plans"><div class="section__head"><h2 class="display">Their plans<br>on '
            f'{escape(rep["side"])}</h2><p>Each round sorted by where the five stand once they are set. The bright part '
            f'of each bar is the rounds the plan won. Click a plan for its card and its rounds.</p></div>'
            f'<div class="plans">{"".join(rows)}</div></section>')


def _sub(p: dict) -> str:
    """A plan's areas and its buys, for the list: "Ramp and Cave; 43 full buys, 10 ecos"."""
    b = p["buys"]
    buys = [f"{b['full']} full buy{'s' if b['full'] != 1 else ''}"] if b["full"] else []
    buys += [f"{b['eco']} eco{'s' if b['eco'] != 1 else ''}"] if b["eco"] else []
    buys += [f"{b['force'] + b['pistol']} pistol or force"] if b["force"] + b["pistol"] else []
    return "; ".join(x for x in (p["sub"], ", ".join(buys)) if x)


def card(rep: dict, p: dict) -> str:
    n = len(rep["rounds"])
    title = f"The {low(p['name'])}"
    words = title.split()
    h2 = escape(" ".join(words[:-1])) + "<br>" + escape(words[-1]) if len(words) > 1 else escape(title)
    size = " long" if max(len(w) for w in words) > 6 or len(" ".join(words[:-1])) > 9 else ""
    facts = [("Set, about", f"{round(p['set'] or 0)} s in"), ("Won", f"{p['won']} of {p['n']}")]
    facts += [("Fast hits", str(p["fast"]))] if rep["side"] == "T" else [("Planted on", str(sum(e["n"] for e in p["ends"] if e["site"] != "none")))]
    b = p["buys"]
    facts += [("Full buys", str(b["full"])), ("Ecos", str(b["eco"])), ("Pistol, force", f"{b['pistol']}, {b['force']}")]
    dl = "".join(f"<div><dt>{escape(k)}</dt><dd>{escape(v)}</dd></div>" for k, v in facts)
    xs = [_at(px)[0] * m for _, m, px in p["setup"]]
    w = sum(m for _, m, _ in p["setup"]) or 1
    cx = sum(xs) / w if xs else 50
    cy = sum(_at(px)[1] * m for _, m, px in p["setup"]) / w if xs else 50
    style = f"left:calc(50% - {cx * 1.5:.1f}%);top:calc(50% - {cy * 1.575:.1f}%)"
    lede = (f'{escape(p["sub"][:1].upper() + p["sub"][1:]) + ", in " if p["sub"] else "In "}{p["n"]} of {n} '
            f'{escape(rep["side"])} rounds. <span>On average {escape(setup_words(p["setup"], 3))} once set.</span>')
    return (f'<article class="play" id="plan-{p["y"]}" data-plan="{p["y"]}" hidden><div class="play__top"><div>'
            f'<h2 class="display{size}">{h2}</h2><p class="play__lede">{lede}</p><dl class="facts">{dl}</dl></div>'
            f'<figure class="play__map" aria-label="{escape(title)}: {escape(setup_words(p["setup"], 3))} on average">'
            f'<div class="clip">{radar(p["setup"], "linear-gradient(160deg, #3a0702, #1a0200 70%)", 4, style)}</div></figure>'
            f'</div>{ends(p)}{signs(rep, p)}{replay(rep, p)}</article>')


def ends(p: dict) -> str:
    segs = "".join(f'<div class="ends__seg ends__seg--{e["site"].lower()}" style="--n:{e["n"]}; --won:{e["won"] / e["n"] * 100:.1f}%">'
                   f'<i></i></div>' for e in p["ends"])
    legend = "".join(
        f'<div class="{"a" if k == len(p["ends"]) - 1 and k else ""}" style="--n:{e["n"]}"><b>{e["n"]}</b>{escape(e["name"])} '
        f'<span>{_wl(e)}</span></div>' for k, e in enumerate(p["ends"]))
    return (f'<div class="ends"><h3>How it ended <span>{p["n"]} rounds, the bright part won</span></h3>'
            f'<div class="ends__bar" aria-hidden="true">{segs}</div><div class="ends__legend">{legend}</div></div>')


def _wl(e: dict) -> str:
    if not e["lost"]:
        return "won" if e["won"] == 1 else f"all {e['won']} won" if e["won"] else "no result"
    if not e["won"]:
        return "lost" if e["lost"] == 1 else f"all {e['lost']} lost"
    return f"{e['won']} won, {e['lost']} lost"


def signs(rep: dict, p: dict) -> str:
    who = "CTs" if rep["side"] == "T" else "Ts"
    head = (f'<h3>What gives it away <span>The signs the {who} can see or hear, the most trusted first; click one to '
            f'watch its rounds</span></h3>')
    if not p["signs"]:
        times = "once" if p["n"] == 1 else f"{p['n']} times"
        why = (f"Played {times}: too few rounds for a sign (a sign needs "
               f"{rep['min_k']} rounds with the plan)." if p["n"] < rep["min_k"] else
               f"Nothing the {who} can see or hear before {rep['moment']['word']} sets this plan apart from the others.")
        return f'<div class="signs">{head}<p class="note">{escape(why)}</p></div>'
    shown = p["signs"][:rep["card_max"]]
    more = len(p["signs"]) - len(shown)
    rest = f'<p class="note">{more} more signs on the indicator page.</p>' if more else ""
    return f'<div class="signs">{head}{"".join(sign_row(rep, p, s) for s in shown)}{rest}{_verdict_note(rep, p)}</div>'


def sign_row(rep: dict, p: dict, s: dict) -> str:
    name = low(p["name"])
    tag = f'<span class="rec" title="its badge on a new match">{s["tag"]}</span>' if s["tag"] else ""
    other = (f'Other teams: {s["f_k"]} of {s["f_nx"]} then this plan.' if s["f_nx"] else "Other teams never show it.") \
        if s["verdict"] is not None else "Not compared with the other teams."
    verdict = (f'<span class="vd vd--{["unsure", "every", "own"][s["verdict"]]}">{escape(s["verdict_words"])}</span>'
               if s["verdict"] is not None else "")
    coach = (f'<span class="coach">Coach: {escape(s["coach"]["verdict"] or "a note")}'
             f'{". " + escape(s["coach"]["note"]) if s["coach"]["note"] else ""}</span>' if s["coach"] else "")
    cv = s.get("cv")
    tip = ("The coach's verdict" + (f": {cv['note']}" if cv["note"] else "") + ". It replaces the data's badge.") if cv else ""
    by = f'<span class="rec cvb" title="{escape(tip)}">coach, data: {escape(s["data_badge"])}</span>' if cv else ""
    neg = ('<span class="rec neg" title="Its absence is the sign: this did NOT happen by that time">when this does NOT '
           'happen</span>' if s.get("neg") else "")
    a = s.get("apart")
    apart = (f'<span class="apart">What tells them apart: when also {escape(a["z"])}, the {escape(name)} in {a["k1"]} '
             f'of {a["n1"]}; without it, {a["k2"]} of {a["n2"]}.</span>' if a else "")
    dots = "".join(f'<i class="o{d}"></i>' for d in s["dots"])
    again = f", found again in {s['keep']} of {s['m']}" if s["keep"] is not None and s["m"] else ""
    warn = (f'<div class="warn">{s["lead"]}<small>s</small></div><div class="cap">before {escape(rep["moment"]["word"])}</div>'
            if s["lead"] is not None else '<div class="warn warn--pre">Pre</div><div class="cap">known before the round</div>')
    return (f'<div class="sign" role="button" tabindex="0" data-sign="{escape(s["id"])}" aria-label="{escape(s["said"])}">'
            f'<div class="sign__what"><span class="badge badge--{s["badge"].lower()}">{s["badge"]}</span>{by}{tag}{neg}<br>'
            f'{escape(s["words"])}<small>{escape(other)} {verdict}{coach}{apart}</small></div>'
            f'<div><div class="k">{s["k"]}<span>/{s["nx"]}</span></div><div class="cap">then the {escape(name)}</div></div>'
            f'<div class="meter-cell"><div class="meter" style="--e:{s["expect"] * 100:.0f}%; --b:{s["base"] * 100:.0f}%">'
            f'<i></i><u></u><em class="e">expect {pct(s["expect"])}</em><em class="b">normally {pct(s["base"])}</em></div></div>'
            f'<div><div class="held" aria-label="showed in {s["up"]} of {s["m"]} matches">{dots}</div><div class="cap">'
            f'showed in {s["up"]} of {s["m"]} matches{again}</div></div><div>{warn}</div></div>')


def _verdict_note(rep: dict, p: dict) -> str:
    team, who = rep["team"], "CTs" if rep["side"] == "T" else "Ts"
    v = [s["verdict"] for s in p["signs"] if s["verdict"] is not None]
    if not v:
        return ""
    name = low(p["name"])
    if all(x == 1 for x in v):
        say = (f"<strong>Every team does these.</strong> The other teams on {rep['side']} showed the same signs before "
               f"their own {escape(name)}, so read them as the {escape(name)} coming, not as something only "
               f"{escape(team)} gives away.")
    elif all(x == 2 for x in v):
        say = f"<strong>{escape(team)}'s own.</strong> The other teams did not show these signs as often before it."
    else:
        say = (f"<strong>Against the other teams:</strong> {escape(verdict_rule(team))} Each sign says which.")
    return f'<p class="note">{say} Only what the {who} could see, hear or read in the kill feed counts.</p>'


def replay(rep: dict, p: dict) -> str:
    return (f'<section class="replay" aria-label="Watch the rounds" data-replay="{p["y"]}"><header class="replay__head">'
            f'<h3>Watch the rounds <span data-what>all {p["n"]}</span></h3><div class="modes" role="tablist" '
            f'aria-label="How to watch"><button type="button" role="tab" data-mode="one" class="on" aria-selected="true">One '
            f'round</button><button type="button" role="tab" data-mode="all" aria-selected="false">All at once</button>'
            f'</div></header><div class="replay__body"><div class="replay__stage" data-stage></div><aside class="replay__side">'
            f'<p class="replay__say" data-say></p><div class="strip" data-strip></div><p class="replay__key">Bright: won. '
            f'Hollow: lost. Click a round to watch it; Previous and Next walk the '
            f'list.</p></aside></div></section>')


def more(rep: dict) -> str:
    if not rep["extra"]:
        return ""
    rows = "".join(f'<div class="plan info"><div class="plan__n">{escape(x["n"])}<small>{escape(x["unit"])}</small></div>'
                   f'<div class="plan__name">{escape(x["name"])} <span>{escape(x["sub"])}</span></div>'
                   f'<div class="plan__meta"><span class="vd vd--{x["kind"]}">{escape(x["tag"])}</span></div></div>'
                   for x in rep["extra"])
    return (f'<section class="wrap section" id="more"><div class="section__head"><h2 class="display">Beyond<br>the plans'
            f'</h2><p>The rest a coach asks about, one line each with its number, and how far to trust it.</p></div>'
            f'<div class="plans infos">{rows}</div></section>')


def guide(rep: dict) -> str:
    tips = badge_tips()
    m = rep["moment"]
    items = [tips["Strong"], tips["Maybe"],
             "Then the plan, k/n: of the rounds with the sign, how many were the plan. Expect: the rate to expect on a "
             "new match (the count pulled towards normal: a sign found by searching looks better than it is). Normally: "
             "how often they run the plan over all their rounds.",
             "Showed in: of the matches where the sign came up, in how many the plan then came more often than normal "
             "(a filled dot: the plan in most of them; half: more often than normal; hollow: no more). Found again: with "
             "each of those matches left out, in how many the search still listed the sign.",
             "A hint: signs with that badge beat a guess by little on a new match. Unproven: too few rounds to check.",
             f"Warning: seconds from the sign to the moment {m['word']} ({m['def']}).",
             verdict_rule(rep["team"])] + list(rep["notes"][:2])
    lis = "".join(f"<li>{escape(t)}</li>" for t in items)
    return (f'<section class="wrap section guide-wrap"><details class="guide" id="guide"><summary>How to read this report'
            f'</summary><ul>{lis}</ul></details></section>')


def page_data(rep: dict) -> dict:
    """What scout_report.js reads: the rounds, each plan's rounds and example round, its signs' rounds."""
    return {"side": rep["side"], "team": rep["team"], "word": rep["moment"]["word"], "areas": rep["areas"],
            "rounds": [{"key": r["key"], "label": r["label"], "st": r["st"], "buy": r["buy"],
                        "end": r["plant"] if r["plant"] in ("A", "B") else "none", "won": r["won"]} for r in rep["rounds"]],
            "plans": [{"y": p["y"], "name": p["name"], "ids": p["ids"], "medoid": p["medoid"],
                       "signs": [{"id": s["id"], "words": s["words"], "said": s["said"], "occ": s["occ"]}
                                 for s in p["signs"]]} for p in rep["plans"]]}


def _json(data) -> str:
    return json.dumps(data, separators=(",", ":")).replace("</", "<\\/")


def css(rep: dict) -> str:
    mask, edge = masks(rep["map"])
    font = base64.b64encode(FONT.read_bytes()).decode("ascii")
    face = (f'@font-face {{ font-family: "Archivo"; font-style: normal; font-weight: 100 900; font-stretch: 62% 125%; '
            f'font-display: swap; src: url(data:font/woff2;base64,{font}) format("woff2-variations"); }}')
    own = PAGE_CSS.read_text(encoding="utf-8").replace("{{MASK}}", mask).replace("{{EDGE}}", edge)
    parts = [theme.css(), OVERLAY_CSS.read_text(encoding="utf-8"), (RADAR_DIR / "radar.css").read_text(encoding="utf-8"),
             REVIEW_CSS.read_text(encoding="utf-8"), HIGHLIGHT_CSS.read_text(encoding="utf-8"), face, own]
    return "\n".join(parts)


def render(rep: dict, media: dict | None = None) -> str:
    """The page; `media`: the reviewer's rounds and config and the overlay's tracks (scout_report.media), None: a
    page without a replay."""
    media = media or {}
    built = rep.get("built") or datetime.now().isoformat()
    when = datetime.fromisoformat(built)
    date = f"{when.day} {when:%b %Y}"           # the day without a leading zero ("%-d" exists on Linux only)
    body = (f'{top_bar(rep)}<main>{hero(rep)}{stats(rep)}{plan_list(rep)}<section class="wrap section cards" id="cards">'
            f'{"".join(card(rep, p) for p in rep["plans"])}</section>{more(rep)}{guide(rep)}'
            f'<div class="display big-word" aria-hidden="true">{escape(map_word(rep["map"]))}</div></main>'
            f'<footer class="wrap"><span>Coravela scouting. Only what the {"CTs" if rep["side"] == "T" else "Ts"} could see, '
            f'hear or read in the kill feed counts as a sign.</span><span>{rep["matches"]} matches, built {date}</span></footer>'
            f'<div class="holder" hidden>{reviewer(rep["moment"]["word"])}{sheet(rep["moment"]["word"])}</div>')
    code = PLAYER_JS.read_text(encoding="utf-8") + "\n" + overlay_js()
    assert "</script" not in code.lower()
    scripts = (f'<script type="application/json" id="sr-data">{_json(page_data(rep))}</script>\n'
               f'<script type="application/json" id="rv-rounds">{_json(media.get("rounds") or {})}</script>\n'
               f'<script type="application/json" id="rv-config">{_json(media.get("config") or {})}</script>\n'
               f'<script type="text/plain" id="sr-tracks">{media.get("tracks", "")}</script>\n'
               f'<script type="text/plain" id="sr-ovcode">{code}</script>\n{regions_blob(rep["map"])}\n'
               f'<script>\n{words_js(rep["team"], rep["side"])}\n{renderer()}\n{DECODE_JS.read_text(encoding="utf-8")}\n'
               f'{REGIONS_JS.read_text(encoding="utf-8")}\n{HIGHLIGHT_JS.read_text(encoding="utf-8")}\n'
               f'{REVIEW_JS.read_text(encoding="utf-8")}\n{PAGE_JS.read_text(encoding="utf-8")}</script>')
    title = escape(f"{rep['team']} on {rep['side']}, {map_word(rep['map'])}")
    return (f'<!doctype html>\n<html lang="en"><head><meta charset="utf-8"><meta name="viewport" '
            f'content="width=device-width, initial-scale=1"><meta name="color-scheme" content="dark"><title>{title}</title>'
            f'<style>\n{css(rep)}\n</style></head><body class="sr sr-{escape(rep["side"])}"><svg width="0" height="0" '
            f'style="position:absolute" aria-hidden="true"><defs><image id="radar" href="{radar_data_uri(rep["map"])}" '
            f'x="0" y="0" width="{RADAR_PX}" height="{RADAR_PX}"/></defs></svg>{body}\n{scripts}\n</body></html>\n')

