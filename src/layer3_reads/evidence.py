"""Evidence rows (design R step 5): every printed number and label with what it rests on, as one JSON file.

  {"lodo": bool, "staples": {...}, "habits": [{section, text, k, n, demos, lo, hi, stated, kind, n_eff, p0, vs,
   p_value, family, k0, n0, demos0_eff, demos_eff, rounds}],
   "rounds": [{key, lines, fields, set, commit, prior, setup, roles}]}

A coach (or a later layer) can check any claim: which rounds make a habit, which grenades made a set
detection, what the commit rests on (hold / approach / utility) and which prior grade was printed.
"""
from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path

from src.layer3_reads.playbook import Playbook
from src.layer3_reads.habits import Habit
from src.layer2_round.labels import engine_fields
from src.layer2_round.round_reading import RoundReading
from src.layer3_reads.round_text import round_lines
from src.layer2_round.set_plays import SetPlay


def write_evidence(path: str | Path, pb: Playbook, habits: list[Habit], sets: dict[str, SetPlay],
                   names: dict[str, str]) -> None:
    data = {
        "lodo": pb.lodo,
        "staples": {"rule": "decided" if pb.staples_decided else "provisional", "tokens": sorted(pb.staples)},
        "habits": [{**{k: v for k, v in asdict(h).items() if k != "keys"}, "rounds": h.keys} for h in habits],
        "rounds": [_round(rd, sets, names) for rd in pb.readings],
    }
    Path(path).write_text(json.dumps(data, indent=1, default=float), encoding="utf-8")


def _round(rd: RoundReading, sets: dict[str, SetPlay], names: dict[str, str]) -> dict:
    ep = rd.primary
    det = ep.printed if ep is not None else None
    prior = rd.prior
    return {
        "key": rd.key,
        "lines": list(round_lines(rd, names, sets)),
        "fields": engine_fields(rd, sets),
        "set": None if det is None else {"id": det.set_id, "core": list(sets[det.set_id].core) if det.set_id in sets else [],
                                         "present": list(det.present), "excused": list(det.excused)},
        "commit": {"t": rd.commit_t, "source": rd.commit_source, "rush": rd.rush, "fast": rd.fast},
        "prior": None if prior is None else {"site": prior.site, "grade": prior.grade, "t0": prior.t0, "t1": prior.t1,
                                             "set": prior.set_id, "regions": prior.regions},
        "setup": None if rd.setup is None else {"t": rd.setup[0], "regions": list(rd.setup[1])},
        "template": rd.template,
        "roles": {"entry": rd.roles.entry, "bomb": rd.roles.bomb, "lurkers": [lk.player for lk in rd.roles.lurkers],
                  "other_site": rd.roles.o_players, "snipers": [s[0] for s in rd.roles.snipers]},
    }
