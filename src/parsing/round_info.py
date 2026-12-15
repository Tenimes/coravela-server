"""Processing Layer: Round metadata and timeline definitions."""

from __future__ import annotations

import numpy as np
import pandas as pd
from src import config

def build_round_timeline(events: dict[str, pd.DataFrame], rules: pd.DataFrame | None = None,
                         dropped: list[str] | None = None) -> pd.DataFrame:
    """One row per real round: start_tick (freeze end), end_tick, restart_tick, winner_side, round classes.

    Each round_end that has a winner is paired with the latest round_freeze_end after the latest
    round_start before it. Pairing by position (freeze_end[i] with end[i]) let one stray event shift
    every later round. Knife rounds and rounds replayed after a backup restore, warmup rounds, rounds
    without a freeze end and over-long rounds are dropped and described in `dropped`. `rules` holds the game-rules props at freeze-end ticks. `restart_tick` is
    the latest round_start before the freeze end (0 when there is none): the round's own floor, so an
    event window that reaches back into the buy time never covers a dropped round or the previous one."""
    dropped = [] if dropped is None else dropped
    starts = _event_ticks(events, "round_start")
    freezes = _event_ticks(events, "round_freeze_end")
    ends = events.get("round_end", pd.DataFrame())
    if not len(freezes) or ends.empty:
        raise ValueError("No round_freeze_end or round_end events found.")
    ends = ends[ends["winner"].notna()].sort_values("tick")
    rules_at = _rules_by_tick(rules)

    rows, prev_end = [], -1
    for end_tick, winner, reason in zip(ends["tick"].astype(int), ends["winner"], ends.get("reason", ends["winner"])):
        freeze = _freeze_end_before(starts, freezes, prev_end, end_tick)
        problem = _round_problem(freeze, end_tick, rules_at)
        prev_end = end_tick
        if problem:
            dropped.append(f"round_end at tick {end_tick}: {problem}")
            continue
        rows.append({"start_tick": freeze, "end_tick": end_tick, "restart_tick": _restart_before(starts, freeze),
                     "winner_side": winner,
                     "end_reason": str(reason), "rounds_played": rules_at.get(freeze, {}).get("rounds_played"),
                     **{c: rules_at.get(freeze, {}).get(c) for c in ("loss_streak_T", "loss_streak_CT")}})
    rows = _drop_replayed(rows, dropped)
    for line in dropped:
        print(f"[rounds] dropped {line}")

    meta = pd.DataFrame(rows)
    meta.insert(0, "round", np.arange(len(meta)))
    _add_round_classes(meta)
    return meta


def _drop_replayed(rows: list[dict], dropped: list[str]) -> list[dict]:
    """Drop rounds a backup restore wiped. A restore to round k replays from k, so a round is real only if
    every LATER round counts higher: 10, 11, 12, 9, 10 keeps 9, 10 even when the demo ends before the replay
    passes 12. The restart after a knife round resets the counter, so the knife round (0, then 0) goes too.
    A counter that stalls longer than a restore can is broken: it is ignored (rounds counted by position)."""
    played = _game_counter(rows)
    if _counter_stuck(played):
        print(f"[rounds] WARNING rounds_played does not count up ({played}): ignored, no round dropped as "
              f"replayed, round classes by position")
        played = list(range(len(rows)))
    for r, n in zip(rows, played):
        r["rounds_played"] = n
    kept, wiped, later = [], [], np.inf
    for r in reversed(rows):
        if r["rounds_played"] < later:
            kept.append(r)
        else:
            wiped.append(f"round_end at tick {r['end_tick']}: replayed (rounds_played {r['rounds_played']}, "
                         f"a later round counts {int(later)})")
        later = min(later, r["rounds_played"])
    dropped.extend(wiped[::-1])
    return kept[::-1]


def _game_counter(rows: list[dict]) -> list[int]:
    """`rounds_played` per row. A missing value (no rules row at that freeze end) continues the previous
    count: the row's position would be off after any dropped or replayed round."""
    out, prev = [], -1
    for r in rows:
        prev = prev + 1 if pd.isna(r["rounds_played"]) else int(r["rounds_played"])
        out.append(prev)
    return out


def _counter_stuck(played: list[int]) -> bool:
    stalls = 0
    for a, b in zip(played, played[1:]):
        stalls = stalls + 1 if b <= a else 0
        if stalls > config.ROUND_COUNTER_MAX_STALLS:
            return True
    return False


def _event_ticks(events: dict[str, pd.DataFrame], name: str) -> np.ndarray:
    df = events.get(name, pd.DataFrame())
    return np.sort(df["tick"].dropna().astype(np.int64).values) if not df.empty else np.array([], dtype=np.int64)


def _rules_by_tick(rules: pd.DataFrame | None) -> dict[int, dict]:
    """tick -> {warmup, match_started, rounds_played, loss_streak_T/CT} (the props are global; one row per tick is
    enough)."""
    if rules is None or rules.empty:
        return {}
    first = rules.drop_duplicates("tick")
    return {int(r["tick"]): r for r in first.to_dict("records")}


def _restart_before(starts: np.ndarray, freeze: int) -> int:
    """The latest round_start at or before `freeze` (0 when the demo has none)."""
    earlier = starts[starts <= freeze]
    return int(earlier[-1]) if len(earlier) else 0


def _freeze_end_before(starts: np.ndarray, freezes: np.ndarray, prev_end: int, end_tick: int) -> int | None:
    """The latest freeze end after both the previous round's end and the latest round_start before `end_tick`."""
    floor = prev_end
    earlier_starts = starts[starts < end_tick]
    if len(earlier_starts):
        floor = max(floor, int(earlier_starts[-1]))
    candidates = freezes[(freezes >= floor) & (freezes < end_tick)]
    return int(candidates[-1]) if len(candidates) else None


def _round_problem(freeze: int | None, end_tick: int, rules_at: dict[int, dict]) -> str | None:
    """Why this round is not a real round (None when it is)."""
    if freeze is None:
        return "no freeze end since the previous round"
    length = (end_tick - freeze) / config.TICKS_PER_SEC
    if length > config.ROUND_MAX_SEC:
        return f"{length:.0f} s long (limit {config.ROUND_MAX_SEC:.0f} s)"
    rules = rules_at.get(freeze)
    if rules is not None and (rules.get("warmup") or not rules.get("match_started", True)):
        return "warmup or match not started"
    return None


def _add_round_classes(meta: pd.DataFrame) -> None:
    """Pistol, half and overtime flags from the game's own round counter (_drop_replayed filled every gap)."""
    if meta.empty:          # every round_end was dropped: no rounds, no flags (and no rounds_played column)
        for col in ("rounds_played", "is_ot", "is_pistol", "half"):
            meta[col] = pd.Series(dtype=int if col in ("rounds_played", "half") else bool)
        return
    played = meta["rounds_played"].astype(int)
    meta["rounds_played"] = played
    half_len = config.GAME_REG_ROUNDS // 2
    meta["is_ot"] = played >= config.GAME_REG_ROUNDS
    meta["is_pistol"] = played.isin([0, half_len])
    meta["half"] = np.where(meta["is_ot"], 3 + (played - config.GAME_REG_ROUNDS) // config.GAME_OT_HALF_ROUNDS,
                            1 + played // half_len)


def add_round_economy(meta: pd.DataFrame, mv: pd.DataFrame) -> pd.DataFrame:
    """Per side: team equipment value at freeze end (`equip_T`, `equip_CT`), the money the team still held then
    (`money_T`, `money_CT`; their equipment plus it is what they could have spent), the buy class (`round_type_T`,
    `round_type_CT`: pistol / eco / force / full, from each player's kit and spending, see _buy_class), its detail
    (`buy_<S>`: the class, or "partial" for an eco where a few players hold a gun), the cash the team spent on
    gear this round (`spent_<S>`), each player's kit strongest first (`kits_<S>`, e.g. "rifle+armour|pistol") and
    `knife_round`."""
    team = _player_equipment(mv).groupby(level=["round", "side"]).sum().unstack(fill_value=0)
    money = _player_money(mv).groupby(level=["round", "side"]).sum().unstack(fill_value=0)
    players = _player_buys(mv, meta)
    meta = meta.copy()
    for side in ("T", "CT"):
        values = team[side] if side in team.columns else pd.Series(dtype=float)
        meta[f"equip_{side}"] = meta["round"].map(values).fillna(0).astype(int)
        cash = money[side] if side in money.columns else pd.Series(dtype=float)
        meta[f"money_{side}"] = meta["round"].map(cash).fillna(0).astype(int)
        mine = {rnd: g for (rnd, s), g in players.groupby(level=["round", "side"], sort=False) if s == side}
        empty = players.iloc[:0]
        buys = [_buy_class(mine.get(rnd, empty), bool(p), side) for rnd, p in zip(meta["round"], meta["is_pistol"])]
        meta[f"round_type_{side}"] = [b[0] for b in buys]
        meta[f"buy_{side}"] = [b[1] for b in buys]
        meta[f"spent_{side}"] = [int(mine[rnd]["spent"].sum()) if rnd in mine else 0 for rnd in meta["round"]]
        meta[f"kits_{side}"] = [_kits_text(mine.get(rnd, empty)) for rnd in meta["round"]]
    kinds = mv["active_weapon_name"].map(config.WEAPON_SHORT).map(config.WEAPON_KIND)
    has_gun = kinds.isin(config.FIREARM_KINDS).groupby(mv["round"]).any()
    meta["knife_round"] = ~meta["round"].map(has_gun).fillna(False).astype(bool)
    return meta


def add_round_teams(meta: pd.DataFrame, mv: pd.DataFrame) -> pd.DataFrame:
    """Per side: the team's name (`team_T`, `team_CT`, the clan name the demo carries, "" without one) and its score
    before the round (`score_T`, `score_CT`, the game's own round counter, so halves and overtime need no logic).
    Read from the first sample after freeze end, like the money."""
    meta = meta.copy()
    after = mv[mv["second_in_round"] > 0].sort_values("second_in_round")
    for side in ("T", "CT"):
        rows = after[after["side"] == side].groupby("round", sort=False)
        name = rows["team_clan_name"].first() if "team_clan_name" in mv.columns else pd.Series(dtype=object)
        score = rows["team_rounds_total"].first() if "team_rounds_total" in mv.columns else pd.Series(dtype=float)
        meta[f"team_{side}"] = meta["round"].map(name).fillna("").astype(str)
        meta[f"score_{side}"] = pd.to_numeric(meta["round"].map(score), errors="coerce").fillna(0).astype(int)
    return meta


def _player_equipment(mv: pd.DataFrame) -> pd.Series:
    """(round, side, steamid) -> equipment value. The freeze-end snapshot prop is exact (buying goes on
    after freeze end, so the live value would overcount); without it, the best live value early on.
    The snapshot is read from the round's LAST sample: the prop is fixed after freeze end, but the sample
    on the freeze-end tick itself can still hold the previous round's value (a max kept that stale value)."""
    keys = ["round", "side", "steamid"]
    early = mv[mv["second_in_round"] <= config.ECO_SNAPSHOT_FALLBACK_SEC]
    live = early.groupby(keys, sort=False)["current_equip_value"].max()
    if "freeze_equip" not in mv.columns:
        return live.fillna(0)
    snapshot = mv.sort_values("second_in_round").groupby(keys, sort=False)["freeze_equip"].last()
    return snapshot.where(snapshot > 0, live.reindex(snapshot.index)).fillna(0)


_PRIMARY = {"rifle": "rifle", "sniper": "rifle", "smg": "smg", "shotgun": "smg", "mg": "smg"}   # WEAPON_KIND -> class
_KIT_RANK = {"rifle": 0, "smg": 1, "pistol": 2}


def _player_buys(mv: pd.DataFrame, meta: pd.DataFrame) -> pd.DataFrame:
    """(round, side, steamid) -> weapon (rifle: a rifle or sniper / smg: any other primary / pistol), armour (bool),
    spent (cash spent on gear this round), kept (money left) and value (equipment value), read ECON_KIT_SEC after
    freeze end. Spent is the freeze-end equipment less what the player brought in (_carried_in; at least the free pistol), plus what he bought
    after freeze end. A dropped gun counts for the buyer's spending and the receiver's weapon; the team sums agree."""
    keys = ["round", "side", "steamid"]
    cols = ["weapon", "armour", "spent", "kept", "value", "gun"]
    if mv.empty or not {"inventory", "armor_value", "balance", "current_equip_value"} <= set(mv.columns):
        return pd.DataFrame(columns=cols, index=pd.MultiIndex.from_arrays([[], [], []], names=keys))
    rows = mv[mv["second_in_round"] >= config.ECON_KIT_SEC].sort_values("second_in_round")
    props = ["inventory", "armor_value", "balance"] + (["has_helmet"] if "has_helmet" in mv.columns else [])
    kit = rows.groupby(keys, sort=False)[props].first()
    equip = _player_equipment(mv).reindex(kit.index).fillna(0)
    at_freeze_end = _player_money(mv).reindex(kit.index)
    kept = pd.to_numeric(kit["balance"], errors="coerce").fillna(0)
    brought = _carried_in(mv, meta).reindex(kit.index.droplevel("side")).fillna(0).to_numpy()
    late = (at_freeze_end.fillna(kept) - kept).clip(lower=0)
    out = pd.DataFrame(index=kit.index)
    out["weapon"] = kit["inventory"].map(_weapon_class)
    out["armour"] = pd.to_numeric(kit["armor_value"], errors="coerce").fillna(0) > 0
    out["spent"] = (equip - np.maximum(brought, config.GAME_DEFAULT_PISTOL_VALUE)).clip(lower=0) + late
    out["kept"] = kept
    out["value"] = pd.to_numeric(rows.groupby(keys, sort=False)["current_equip_value"].first(), errors="coerce") \
        .reindex(kit.index).fillna(0)
    helmet = kit["has_helmet"].fillna(False).astype(bool) if "has_helmet" in kit.columns else False
    armour_price = np.where(out["armour"] & helmet, config.ECON_ARMOUR_PRICE["helmet"],
                            np.where(out["armour"], config.ECON_ARMOUR_PRICE["kevlar"], 0))
    out["gun"] = kit["inventory"].map(_gun_price) + armour_price
    return out


def _gun_price(inventory) -> int:
    """The CS2 price of the primary weapon in an inventory (ECON_GUN_PRICE), 0 without one."""
    return max((config.ECON_GUN_PRICE.get(w, 0) for w in str(inventory or "").split("|")), default=0)


def _weapon_class(inventory) -> str:
    kinds = {_PRIMARY.get(config.WEAPON_KIND.get(w, ""), "") for w in str(inventory or "").split("|")}
    return "rifle" if "rifle" in kinds else "smg" if "smg" in kinds else "pistol"


def _carried_in(mv: pd.DataFrame, meta: pd.DataFrame) -> pd.Series:
    """(round, steamid) -> the equipment value a player brought from the previous round: his gear at that round's last
    sample if he was alive then. Nothing at a pistol round or a half's first round (gear resets), nor when the
    previous round is missing from the demo. Post-round pickups are not sampled, so a survivor's value can be short."""
    if "rounds_played" not in meta.columns or "is_alive" not in mv.columns:
        return pd.Series(dtype=float, index=pd.MultiIndex.from_arrays([[], []], names=["round", "steamid"]))
    by_played = dict(zip(meta["rounds_played"].astype(int), meta["round"]))
    next_of = {by_played[p - 1]: r for p, r, pistol in zip(meta["rounds_played"].astype(int), meta["round"], meta["is_pistol"])
               if not pistol and not _half_start(p) and p - 1 in by_played}
    last = mv.sort_values("second_in_round").groupby(["round", "steamid"], sort=False)[["current_equip_value", "is_alive"]].last()
    value = last["current_equip_value"].where(last["is_alive"].astype(bool), 0).reset_index()
    value["round"] = value["round"].map(next_of)
    value = value.dropna(subset=["round"]).astype({"round": int})
    return value.set_index(["round", "steamid"])["current_equip_value"].astype(float)


def _kits_text(players: pd.DataFrame) -> str:
    """Each player's kit, strongest first: "rifle+armour|smg+armour|pistol"."""
    order = sorted(zip(players["weapon"], players["armour"]), key=lambda k: (_KIT_RANK[k[0]], not k[1]))
    return "|".join(w + ("+armour" if a else "") for w, a in order)


def _player_money(mv: pd.DataFrame) -> pd.Series:
    """(round, side, steamid) -> money at freeze end: the first sample after the freeze-end tick (that tick can still
    hold the previous round's values, as the equipment snapshot showed), long before any kill reward."""
    keys = ["round", "side", "steamid"]
    if "balance" not in mv.columns:
        return pd.Series(dtype=float, index=pd.MultiIndex.from_arrays([[], [], []], names=keys))
    after = mv[mv["second_in_round"] > 0]
    first = after.sort_values("second_in_round").groupby(keys, sort=False)["balance"].first()
    return pd.to_numeric(first, errors="coerce").fillna(0)


def add_loss_bonus(meta: pd.DataFrame) -> pd.DataFrame:
    """Per side, what losing this round would pay and what the buy was worth against it (CS2 rules, checked Nov 2026:
    loss bonus 1400 + 500 per level up to 3400; the counter starts at 1 each half, so a pistol loss pays 1900). The
    counter is the game's own (loss_streak_<S>, read at freeze end) when the demo was parsed with it; otherwise it is
    rebuilt from the results: a loss adds one, a win takes off LOSS_WIN_DROP_AFTER_LOSS (2) straight after a loss and
    LOSS_WIN_DROP (1) otherwise (measured against the game's counter, 387 of 392 rounds; what losers were paid matched
    1400 + 500 x counter).
      loss_level_<S>     the counter entering the round (it keeps counting past 4; the bonus stops at 3400)
      bonus_if_lost_<S>  each player's loss bonus if the side loses this round
      wealth_<S>         team equipment + money at freeze end: what the side had to spend
      econ_<S>           what the side could do: full (a full buy, ECON_FULL_BUY_<S>), save (saving now gives a
                         full buy next round: what they had + five loss bonuses), broken (even saving does not), last (the
                         half's last round: money resets after it, so nothing is worth saving)
      decision_<S>       the buy (round_type) against that option, see ECON_DECISIONS; the round after a won
                         pistol is the winners' bonus round
    Rounds are read in the game's order (rounds_played); without the game's counter, a round missing from the demo
    is skipped, so a side's counter after a gap is a guess from the rounds that are there."""
    meta = meta.copy()
    order = meta.sort_values("rounds_played").index
    level = {"T": 1, "CT": 1}
    pistol_winner = None                      # the side that won the round just played, when it was a pistol round
    lost_last = {"T": False, "CT": False}
    cols: dict[str, dict] = {k: {} for k in ("loss_level", "bonus_if_lost", "econ", "decision", "wealth")}
    for i in order:
        r = meta.loc[i]
        played = int(r["rounds_played"])
        if bool(r["is_pistol"]) or _half_start(played):
            level = {"T": 1, "CT": 1}
            lost_last = {"T": False, "CT": False}
        for side in ("T", "CT"):
            game = r.get(f"loss_streak_{side}")
            if game is not None and not pd.isna(game):
                level[side] = int(game)
            lvl = level[side]
            bonus = min(config.LOSS_BONUS_BASE + config.LOSS_BONUS_STEP * lvl, config.LOSS_BONUS_MAX)
            wealth = int(r.get(f"equip_{side}", 0)) + int(r.get(f"money_{side}", 0))
            econ = econ_option(wealth, bonus, side, _half_end(played))
            cols["loss_level"][(i, side)] = lvl
            cols["bonus_if_lost"][(i, side)] = bonus
            cols["wealth"][(i, side)] = wealth
            cols["econ"][(i, side)] = econ
            buy = str(r.get(f"round_type_{side}", ""))
            bonus_round = side == pistol_winner and buy != "full"
            cols["decision"][(i, side)] = "bonus" if bonus_round else _decision(buy, econ)
        won = r.get("winner_side")
        pistol_winner = won if bool(r["is_pistol"]) else None
        for side in ("T", "CT"):
            if won == side:
                drop = config.LOSS_WIN_DROP_AFTER_LOSS if lost_last[side] else config.LOSS_WIN_DROP
                level[side] = max(level[side] - drop, 0)
            else:
                level[side] += 1
            lost_last[side] = won != side
    for name, values in cols.items():
        for side in ("T", "CT"):
            meta[f"{name}_{side}"] = [values[(i, side)] for i in meta.index]
    return meta


def econ_option(wealth: float, bonus: float, side: str, last: bool) -> str:
    """What a side with `wealth` (equipment + money) can do (add_loss_bonus's econ_<S>): last, full, save or broken.
    Also used on an estimate of the wealth (src/app/compute/economy_ledger.py: what the other side can work out)."""
    full = config.ECON_FULL_BUY[side]
    if last:
        return "last"
    if wealth >= full:
        return "full"
    if wealth + config.TEAM_SIZE * bonus >= full:     # not buying keeps what they had (carried guns included)
        return "save"
    return "broken"


def _half_start(played: int) -> bool:
    """The first round of a half, overtime included (the counter starts again at 1)."""
    reg, ot = config.GAME_REG_ROUNDS, config.GAME_OT_HALF_ROUNDS
    return played == reg // 2 or (played >= reg and (played - reg) % ot == 0)


def _half_end(played: int) -> bool:
    """The last round of a half (money resets after it)."""
    reg, ot = config.GAME_REG_ROUNDS, config.GAME_OT_HALF_ROUNDS
    return played in (reg // 2 - 1, reg - 1) or (played >= reg and (played - reg) % ot == ot - 1)


def _decision(buy: str, econ: str) -> str:
    """The buy against the option: see config.ECON_DECISIONS for the words."""
    if buy in ("pistol", "full", ""):
        return buy or "unknown"
    if econ == "last":
        return f"{buy}_last"
    return f"{buy}_{econ}"


def _buy_class(players: pd.DataFrame, is_pistol: bool, side: str) -> tuple[str, str]:
    """(class, detail) of one side's buy from its players' rows (_player_buys), by config.ECON_CLASS_METHOD: the kit
    counts (_rules_class) or the team's equipment value (_value_class). A pistol round is pistol either way. Whether the
    save pays a full buy next round is add_loss_bonus's decision, not part of the class."""
    if is_pistol:
        return "pistol", "pistol"
    if config.ECON_CLASS_METHOD == "value":
        return _value_class(players, side)
    if config.ECON_CLASS_METHOD == "player":
        return _player_class(players, side)
    return _rules_class(players, side)


def _rules_class(players: pd.DataFrame, side: str) -> tuple[str, str]:
    """The kit counts (weapon, armour, spent, kept). Judged against what the team had, not a fixed equipment line, so a
    cheap full buy (Galils after a won pistol) is full and a rich half buy is not:
      full    all but ECON_FULL_SHORT players hold a primary, all but ECON_FULL_SHORT wear armour, and at least
              ECON_FULL_RIFLES[side] of the primaries are rifles or snipers (carried guns count: they are on the field)
      eco     otherwise, the team kept its money (spent under ECON_FORCE_SPEND of its cash, spent + kept, this round)
              and fewer players hold a primary than a full buy needs; the detail is "partial" when some do (a hero
              buy, or guns carried from the round before)
      force   otherwise: it spent most of what it had, or (nearly) everyone has a gun short of a full buy (carried
              guns and armour with money kept is a half buy, not a save)"""
    n = len(players)
    primaries = int((players["weapon"] != "pistol").sum())
    rifles = int((players["weapon"] == "rifle").sum())
    armour = int(players["armour"].sum())
    need = max(n - config.ECON_FULL_SHORT, 1)
    if n and primaries >= need and armour >= need and rifles >= min(config.ECON_FULL_RIFLES[side], need):
        return "full", "full"
    spent = float(players["spent"].sum())
    cash = spent + float(players["kept"].sum())
    if primaries >= need or (cash > 0 and spent >= config.ECON_FORCE_SPEND * cash):
        return "force", "force"
    return "eco", "partial" if primaries else "eco"


def _value_class(players: pd.DataFrame, side: str) -> tuple[str, str]:
    """The team's equipment value (value: carried in plus bought, read ECON_KIT_SEC after freeze end) against CS2
    prices, no weapon counts:
      full    the equipment is ECON_VALUE_FULL or more of a full kit (ECON_KIT_PRICE[side]) for every player
      force   short of that, the team put ECON_VALUE_ALLIN or more of what it could have had (equipment + money kept)
              into equipment: it spent (nearly) everything without reaching a full kit
      eco     otherwise: it kept its money, whether or not it could have afforded a full buy; the detail is "partial"
              when some players hold a primary (a hero buy, or guns carried from the round before)"""
    n = len(players)
    value = float(players["value"].sum())
    wealth = value + float(players["kept"].sum())
    if n and value >= config.ECON_VALUE_FULL * n * config.ECON_KIT_PRICE[side]:
        return "full", "full"
    if wealth > 0 and value >= config.ECON_VALUE_ALLIN * wealth:
        return "force", "force"
    return "eco", "partial" if (players["weapon"] != "pistol").any() else "eco"


def _player_class(players: pd.DataFrame, side: str) -> tuple[str, str]:
    """How many players are bought (_bought), then what the team spent:
      full    all but ECON_FULL_SHORT players are bought
      force   short of that, the team put ECON_VALUE_ALLIN or more of what it could have had (equipment + money kept)
              into equipment
      eco     otherwise; the detail is "partial" when some players hold a primary"""
    n = len(players)
    if n and int(_bought(players, side).sum()) >= max(n - config.ECON_FULL_SHORT, 1):
        return "full", "full"
    value = float(players["value"].sum())
    wealth = value + float(players["kept"].sum())
    if wealth > 0 and value >= config.ECON_VALUE_ALLIN * wealth:
        return "force", "force"
    return "eco", "partial" if (players["weapon"] != "pistol").any() else "eco"


def _bought(players: pd.DataFrame, side: str) -> pd.Series:
    """Per player: his primary weapon and armour (gun) reach ECON_PLAYER_BOUGHT of a rifle and kevlar + helmet
    (ECON_GUN_KIT[side]), and he holds a rifle or sniper, or an SMG when ECON_SMG_COUNTS_AS_BOUGHT. Grenades and
    upgraded pistols never make a player bought: they are not in gun."""
    tiers = ("rifle", "smg") if config.ECON_SMG_COUNTS_AS_BOUGHT else ("rifle",)
    return (players["gun"] >= config.ECON_PLAYER_BOUGHT * config.ECON_GUN_KIT[side]) & players["weapon"].isin(tiers)


def build_sample_ticks(meta: pd.DataFrame, events: dict[str, pd.DataFrame], sample_hz: int) -> np.ndarray:
    """Wanted ticks: every (TICKS_PER_SEC/sample_hz) ticks within each round, plus death ticks."""
    step = max(1, config.TICKS_PER_SEC // sample_hz)
    ticks: list[int] = []
    for _, r in meta.iterrows():
        if pd.isna(r["start_tick"]) or pd.isna(r["end_tick"]):
            continue
        ticks.extend(range(int(r["start_tick"]), int(r["end_tick"]) + 1, step))
        
    # Inject exact death ticks so we don't miss round-ending kills due to sampling
    kills_df = events.get("player_death", pd.DataFrame())
    if not kills_df.empty and "tick" in kills_df.columns:
        death_ticks = kills_df["tick"].dropna().astype(int).tolist()
        ticks.extend(death_ticks)
        ticks.extend([t + 1 for t in death_ticks]) # capture state right after death
        ticks.extend([t + 2 for t in death_ticks])
        
    return np.array(sorted(set(ticks)), dtype=np.int64)
