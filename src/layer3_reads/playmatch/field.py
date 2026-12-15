"""Is a team play theirs, or the map's standard? (designs/play_match_design.md, section 3b.)

Each team group (group.centres, at every cut) is matched against the field: the opponents' rounds on the same side
in the same demos, already scored against every team round (distance.pairwise never compares the field with the
field). The same score, the same rule (rules.py) and the same membership rule as a team member: a field round holds
the group's play when its opening matches the group's CENTRE at S >= the cut and at least PLAYMATCH_GROUP_MIN_SHARE of
the group's other members (v7: one anchored match per pair of rounds, so it is always the same field opening). Then
the team's rate (the group's size over the team's rounds) against the field's (field rounds holding it over the
field's rounds), tested exactly WITHIN matches as the indicators do (indicators/search.match_p: each match deals its
rounds holding the play at random between its two teams; one-sided, the team does it more often), Benjamini-Hochberg
over the groups of the cut. Pooled, Fisher's test took rounds as independent: a play run 5 times in one match counted
as 5 separate pieces of evidence (the CT's only "theirs", 14 of 109 v 2 of 117, had 8 of its 14 in two matches). The
test leaves the centre out on the team's side (its members over the team's other rounds): the centre holds its own
play by definition, and counting it would hand every group one free round. `_p` (pooled Fisher) stays for the
formation types (formation_types.py), whose numbers this change leaves as they were.

  theirs    q <= PLAYMATCH_FIELD_Q: the team does it clearly more often than the field
  standard  the field does it at least as often as the team (the map's way of playing it)
  shared    the field does it too, less often but not clearly so
  unclear   the field never does it, but too few rounds to tell it from chance (a group of 2 or 3)

Information only, never a filter (the field principle): every group stays as it is, with its label beside it. It
answers "theirs or the map's standard"; whether a group is more alike than chance is c(n)'s question (null.py), whose
null leaves the field out.
The team's rate is conservative: a team round whose play an earlier group took is not this group's, while a field
round can hold every group's play."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy.stats import false_discovery_control, fisher_exact

from src import config
from src.layer3_reads.indicators.search import match_p

EPS = 1e-9
LABELS = ("theirs", "shared", "standard", "unclear")


@dataclass(frozen=True)
class FieldMatch:
    """A listed match between a team round and a field round (passing the rule), each side's opening on its round's
    clock."""
    team: int                                # team round (index into the team's rounds)
    field: int                               # field round (index into the field's rounds)
    S: float
    shift: float                             # the field's timing offset against the team's (s)
    team_span: tuple[float, float]
    field_span: tuple[float, float]


Index = dict[int, dict[int, FieldMatch]]


def index(matches: list[FieldMatch]) -> Index:
    """team round -> field round -> their match."""
    out: Index = {}
    for m in matches:
        out.setdefault(m.team, {})[m.field] = m
    return out


def hits(centre: dict, members: list[dict], by: Index, c: float) -> dict[int, tuple[float, FieldMatch]]:
    """Field round -> (its share of the members, its match with the centre) for every field round holding the
    group's play at cut c (centre matched at c, share >= PLAYMATCH_GROUP_MIN_SHARE). `centre` and `members` are the
    result's nodes."""
    out = {}
    for f, m in by.get(centre["play"], {}).items():
        if m.S < c - EPS:
            continue
        k = sum(_holds(by, x, f, c) for x in members)
        share = k / len(members) if members else 1.0
        if share >= config.PLAYMATCH_GROUP_MIN_SHARE - EPS:
            out[f] = (share, m)
    return out


def _holds(by: Index, node: dict, f: int, c: float) -> bool:
    """Whether field round f matches the member node at c."""
    m = by.get(node["play"], {}).get(f)
    return m is not None and m.S >= c - EPS


def label(q: float, team_rate: float, field_rate: float | None, field_hits: int) -> str:
    if q <= config.PLAYMATCH_FIELD_Q + EPS:
        return "theirs"
    if field_rate is not None and field_rate >= team_rate - EPS:
        return "standard"
    return "unclear" if field_hits == 0 else "shared"


def compare(nodes: list[dict], groups: dict, matches: list[FieldMatch], team_rounds: int, field_rounds: int,
            field_keys: list[str], team_keys: list[str]) -> list[list[dict]]:
    """Per cut of `groups` (the result's: cuts, at and below), per group in its order, the plays (`at`) first, then
    the groups under c(n) (`below`, when there): field_hits, field_rounds, team_hits (its size), team_rounds,
    team_rate, field_rate, p (exact within matches, one-sided, the centre left out), q (BH over every group of the
    cut: the page shows each with its badge), label and up to PLAYMATCH_FIELD_EXAMPLES field occurrences ({key, t0,
    t1, S, shift, share}, best first). `team_rounds` / `field_rounds`: how many rounds each side has; `team_keys` /
    `field_keys` their rounds' keys ("match:round"), whose match the test stays within."""
    by = index(matches)
    out = []
    below = groups.get("below") or [[] for _ in groups["cuts"]]
    for c, at, under in zip(groups["cuts"], groups["at"], below):
        rows = [_group(nodes[x], [nodes[y] for y, _, _ in mem], by, c, team_rounds, field_rounds, field_keys,
                       team_keys)
                for x, mem, *_ in at + under]
        ps = [r["p"] for r in rows]
        qs = false_discovery_control(ps, method="bh") if ps else []
        for r, q in zip(rows, qs):
            r["q"] = round(float(q), 4)
            r["label"] = label(r["q"], r["team_rate"], r["field_rate"], r["field_hits"])
        out.append(rows)
    return out


def _group(centre: dict, members: list[dict], by: Index, c: float, n_team: int, n_field: int,
           field_keys: list[str], team_keys: list[str]) -> dict:
    found = hits(centre, members, by, c)
    k_team, k_field = len(members) + 1, len(found)
    p = within_matches([team_keys[m["play"]] for m in members], [field_keys[f] for f in found],
                       [k for i, k in enumerate(team_keys) if i != centre["play"]], field_keys)
    best = sorted(found.items(), key=lambda kv: (-kv[1][0], -kv[1][1].S, kv[0]))[:config.PLAYMATCH_FIELD_EXAMPLES]
    return {"field_hits": k_field, "field_rounds": n_field, "team_hits": k_team, "team_rounds": n_team,
            "team_rate": round(k_team / n_team, 4) if n_team else 0.0,
            "field_rate": round(k_field / n_field, 4) if n_field else None, "p": p,
            "examples": [{"key": field_keys[f], "t0": m.field_span[0], "t1": m.field_span[1], "S": m.S,
                          "shift": m.shift, "share": round(share, 3)} for f, (share, m) in best]}


def _match(key: str) -> str:
    return key.rsplit(":", 1)[0]


def within_matches(team_hits: list[str], field_hits: list[str], team: list[str], field: list[str]) -> float:
    """The exact test within matches, one-sided (the team holds the play more often): per match its rounds (both
    teams'), its rounds holding the play and the team's rounds (indicators/search.match_p). Keys are "match:round";
    the centre is already out of `team` and `team_hits`. 1 when no match has rounds of both sides."""
    count = lambda keys, m: sum(_match(k) == m for k in keys)
    both = sorted({_match(k) for k in team} & {_match(k) for k in field})
    strata = [(count(team, m) + count(field, m), count(team_hits, m) + count(field_hits, m), count(team, m))
              for m in both]
    k = sum(count(team_hits, m) for m in both)
    return round(match_p(k, strata), 6) if strata else 1.0


def _p(k_team: int, n_team: int, k_field: int, n_field: int) -> float:
    """Fisher's exact test, one-sided: the team's rate above the field's (1 when either side has no rounds)."""
    if n_team <= 0 or not n_field:
        return 1.0
    table = np.array([[k_team, n_team - k_team], [k_field, n_field - k_field]])
    return round(float(fisher_exact(table, alternative="greater").pvalue), 6)
