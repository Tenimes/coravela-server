"""Flash blinds (player_blind): which player a flashbang blinded, who threw it and for how long.

The event fires on the flashbang's detonation tick, once per blinded player (teammates and the thrower
included), so the tactics layer can say "Krabeni's flash blinded sFade8 for 2.1 s" and tie the blind to
the grenade by thrower and detonation time. Blinds shorter than config.BLIND_MIN_SEC are dropped: a
flash seen from the side or behind still fires the event with a fraction of a second of white.

GOTV match demos do not record player_blind. `blinds_from_flash` rebuilds the same rows from
flashbang_detonate and each pawn's flash_duration, which takes the new blind's length on the detonation tick.
"""
from __future__ import annotations

import pandas as pd

from src import config
from src.events._common import slot_lookup, tick_to_round_sec

BLIND_EVENT_NAMES = ["player_blind", "flashbang_detonate"]
FLASH_READ_OFFSETS = (-1, 1)   # flash state read one tick before and one tick after each detonation


def flash_ticks(detonations: pd.DataFrame) -> list[int]:
    """The ticks `blinds_from_flash` needs the flash state at."""
    if detonations.empty:
        return []
    return sorted({int(t) + o for t in detonations["tick"] for o in FLASH_READ_OFFSETS})


def blinds_from_flash(detonations: pd.DataFrame, state: pd.DataFrame) -> pd.DataFrame:
    """player_blind rows (tick, user_steamid, attacker_steamid, blind_duration, entityid) from flashbang_detonate
    and the flash state around it: a living player whose flash_duration changed across the detonation was
    blinded by it. A re-blind of exactly the same length while the old one still shows is missed. When two flashes
    pop within a tick of each other, both see the same change, so a player is given to the nearer one only
    (on 10 FUT demos, 13 of 2,954 blinds were counted twice before this)."""
    cols = ["tick", "user_steamid", "attacker_steamid", "blind_duration", "entityid"]
    if detonations.empty or state.empty:
        return pd.DataFrame(columns=cols)
    before, after = FLASH_READ_OFFSETS
    st = state.set_index(["tick", "steamid"])
    out = []
    for i, (tick, thrower, entity) in enumerate(zip(detonations["tick"], detonations["user_steamid"],
                                                    detonations["entityid"])):
        try:
            pre = st.loc[int(tick) + before, "flash_duration"]
            post = st.loc[int(tick) + after]
        except KeyError:
            continue
        hit = post[(post["flash_duration"] > 0) & post["is_alive"].astype(bool)
                   & (post["flash_duration"] != pre.reindex(post.index).fillna(0.0))]
        dist = _distances(detonations.iloc[i], hit)
        out += [(int(tick), sid, thrower, float(d), entity, dd)
                for (sid, d), dd in zip(hit["flash_duration"].items(), dist)]
    rows = pd.DataFrame(out, columns=cols + ["dist"])
    return _nearest_claim(rows)[cols].reset_index(drop=True)


def _distances(det: pd.Series, hit: pd.DataFrame) -> list[float]:
    """Each blinded player's distance to the flash (0 when the positions are not known)."""
    if not {"x", "y", "z"} <= set(det.index) or not {"X", "Y", "Z"} <= set(hit.columns):
        return [0.0] * len(hit)
    d = hit[["X", "Y", "Z"]].to_numpy(float) - det[["x", "y", "z"]].to_numpy(float)
    return list((d ** 2).sum(axis=1) ** 0.5)


def _nearest_claim(rows: pd.DataFrame) -> pd.DataFrame:
    """One claim per blind: rows for the same player within a tick of each other are one blind, kept for the
    nearest flash."""
    if rows.empty:
        return rows
    rows = rows.sort_values(["user_steamid", "tick", "dist"]).reset_index(drop=True)
    new_blind = (rows["user_steamid"] != rows["user_steamid"].shift()) | (rows["tick"].diff().abs() > 1)
    rows["blind_id"] = new_blind.cumsum()
    keep = rows.loc[rows.groupby("blind_id")["dist"].idxmin()]
    return keep.sort_values(["tick", "user_steamid"])


def _side(slot: str | None) -> str | None:
    return slot.split("_")[0] if slot else None


def process_blind(raw_events: dict[str, pd.DataFrame], meta: pd.DataFrame, mv: pd.DataFrame) -> list[dict]:
    """One record per blinded player: {round, t, victim, attacker, dur, enemy, entity}.

    `attacker` is the flash's thrower (None when unknown); `enemy` is true when the thrower is on the other
    side; `entity` is the flashbang entity id when the demo carries it (-1 otherwise)."""
    df = raw_events.get("player_blind", pd.DataFrame())
    if df.empty or "user_steamid" not in df.columns:
        return []
    when = tick_to_round_sec(meta)
    slot_of = slot_lookup(mv)
    durations = df["blind_duration"] if "blind_duration" in df.columns else pd.Series(0.0, index=df.index)
    attackers = df["attacker_steamid"] if "attacker_steamid" in df.columns else pd.Series(None, index=df.index)
    entities = df["entityid"] if "entityid" in df.columns else pd.Series(-1, index=df.index)
    out: list[dict] = []
    for tick, victim_id, attacker_id, dur, entity in zip(df["tick"], df["user_steamid"], attackers, durations, entities):
        rs = when(int(tick))
        if rs is None or pd.isna(dur) or float(dur) < config.BLIND_MIN_SEC:
            continue
        rnd, sec = rs
        victim = slot_of(rnd, victim_id)
        if victim is None:
            continue
        attacker = slot_of(rnd, attacker_id)
        out.append({"round": rnd, "t": round(float(sec), 3), "victim": victim, "attacker": attacker,
                    "dur": round(float(dur), 2), "enemy": attacker is not None and _side(attacker) != _side(victim),
                    "entity": int(entity) if pd.notna(entity) else -1})
    return out
