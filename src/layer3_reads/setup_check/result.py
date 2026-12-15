"""The setup cross-check (compare.py) over demos, the team's and the field's T rounds: `result` (counts, every round,
the disagreeing rounds) and `text` (the disagreement list). The CLI and the page are the report's
(src/report/setup_check.py)."""
from __future__ import annotations

from pathlib import Path

from src.layer2_round.tactical_map import load_tactical_map
from src.layer3_reads.setup_check.compare import compare_round, counts, disagrees, formation_sites
from src.layer3_reads.setup_check.extract import demo_rounds_read


def result(demos: list[Path], roster: set[str], fres: dict, plans: dict | None) -> dict:
    """Every T round of the demos compared (compare.py); `fres` formation_T.json, `plans` plan_changes_T.json."""
    tmap = load_tactical_map(fres["map"])
    sites, typed, past = formation_sites(fres, tmap)
    team_plan = {r["key"]: r["plan"] for r in (plans or {}).get("rounds", []) if r.get("plan")}
    field_plan = {r["key"]: {"plan": r["plan"]} for r in (plans or {}).get("field_tendencies", [])}
    out = {"map": fres["map"], "demos": [str(d) for d in demos], "team": [], "field": [], "approach": {}, "names": {}}
    zones = tmap.site_zones()
    for d in demos:
        rec = demo_rounds_read(Path(d), roster)
        out["approach"], names = rec["approach"], rec["names"]
        out["names"] |= names
        for side, plan in (("team", team_plan), ("field", field_plan)):
            out[side] += [compare_round(r, sites.get(r["key"]), zones, plan.get(r["key"]), names) | {
                "typed": typed.get(r["key"], False), "past": past.get(r["key"], 0)} for r in rec[side]]
    out["counts"] = {s: counts(out[s]) for s in ("team", "field")}
    out["counts"]["team_typed"] = counts([x for x in out["team"] if x["typed"] and x["formation"]])
    out["disagree"] = {s: [x["key"] for x in out[s] if disagrees(x)] for s in ("team", "field")}
    return out


def text(res: dict) -> str:
    """The disagreement list, one block per round: the timeline in clock time and what to watch."""
    lines = []
    for side in ("team", "field"):
        rows = [x for x in res[side] if x["key"] in set(res["disagree"][side])]
        lines.append(f"== {side}: {len(rows)} rounds where method 2 and the formation disagree")
        for x in rows:
            lines.append(f"{x['key']}  formation {x['formation'] or 'no stack'}, first set {x['first']}, "
                         f"plant {x['plant'] or 'none'}, plan {x['plan'] or '-'}"
                         + (f"; cause: {', '.join(x['causes'])}" if x["causes"] else ""))
            lines.append(f"    {x['timeline']}")
            if x["watch"]:
                lines.append(f"    watch: {x['watch']}")
    return "\n".join(lines) + "\n"
