"""Player-position signs on the player cards (designs/formation_design.md section 15): "when X happens, P is at R",
for CT and T, the indicator search narrowed by player (signs.py's player levels) with the cards' spots as the Y.

Y          his card spot's area in each of his rounds (ct_cards / t_cards: his longest stay before his first duel or
           the hit, else where he was then); a round without a spot is not his here.
X          every sign the team's indicator search reads (the other team's perceivable signs and the round-history
           signs), counted only before he takes his spot that round (before the team's setup moment too: the
           indicator result keeps nothing later); his lead is to his spot.
The rules are the player levels' own: k >= INDICATOR_MIN_K, the luck check within matches with BH over his level's
rows, the order shuffles, the circular pairs left out (a sign naming him at an area never predicts him there), the
held-up counts, the badge (Strong / Maybe / Weak) and the matches left out (Strong only when found again). One more
circular pair here: an unnamed sighting, sound or fight of his side in an area never predicts him in it ("the Ts hear
a CT in Cave" 1.7 s before Krabeni holds Cave is him walking in). Per card and area, the signs a coach can lean on:
Maybe or Strong, raising the area over his normal, best first, a refinement of the same rounds shown once.
"""
from __future__ import annotations

from src.layer3_reads.players.signs import player_levels

MAX_SIGNS = 3


def _spots(cards: list[dict]) -> tuple[dict[str, list[dict]], dict[tuple[str, str], float]]:
    """The cards' spots as signs.py's per-round spots, and when each was taken."""
    rounds: dict[str, list[dict]] = {}
    cut: dict[tuple[str, str], float] = {}
    for c in cards:
        for r in c["rounds"]:
            if r["area"] is None:
                continue
            rounds.setdefault(r["key"], []).append({"player": c["id"], "name": c["name"], "area": r["area"],
                                                    "region": r["region"], "dead": False, "forward": False,
                                                    "standin": c["standin"]})
            cut[(r["key"], c["id"])] = float(r["t0"])
    return rounds, cut


def _row(w: dict, cat: list[dict]) -> dict:
    c = cat[w["x"]]
    return {"x": w["x"], "words": c.get("words", c["x"]), "pre": all(o[1] < 0 for o in c["occ"]), "k": w["k"],
            "nx": w["nx"], "ny": w["ny"], "p_yx": w["p_yx"], "base": w["base"], "trust": w["trust"], "q": w["q"],
            "lead": w["lead"], "matches": w["matches"], "ho_keep": w["ho_keep"], "ho_m": w["ho_m"]}


def card_signs(ind: dict, cards: dict) -> dict:
    """{"by_player": {steamid: {"n", "areas": {area: [sign, best first]}, "counts"}}, "heldout"} from the side's
    indicator result `ind` (indicators/result.py) and its cards result (ct_cards / t_cards)."""
    rounds, cut = _spots(cards["cards"])
    pl = player_levels(ind, {"rounds": rounds}, cards["side"], kinds=("pl",), cut=cut)
    cat = ind["indicators"]
    out = {}
    for p in pl["players"]:
        lv = pl["levels"][f"pl:{p['j']}"]
        rows = [dict(zip(lv["cols"], w)) for w in lv["rows"]]
        areas = {}
        for y, ys in enumerate(lv["ys"]):
            good = sorted((w for w in rows if w["y"] == y and w["trust"] >= 1 and w["p_yx"] > w["base"]),
                          key=lambda w: (-w["trust"], -w["score"], -w["k"], w["depth"]))
            seen, best = set(), []
            for w in good:                 # a refinement of the same rounds ("... by 1:35 left") says nothing new
                if (w["k"], w["nx"], w["ho_keep"]) not in seen:
                    seen.add((w["k"], w["nx"], w["ho_keep"]))
                    best.append(w)
            if best:
                areas[ys["name"]] = [_row(w, cat) for w in best[:MAX_SIGNS]]
        out[p["id"]] = {"n": p["n"], "areas": areas, "counts": lv["counts"]}
    return {"by_player": out, "heldout": pl["heldout"]}
