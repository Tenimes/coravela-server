"""Step 0: is one demo's data good enough for layer 2? (design section 9, step 0)

    python -m src.layer3_reads data/<demo>.dem --check

Prints plain sections. STOP = layer 2 must not run on this demo until that is fixed (wrong nav file,
broken attribution, polygons that miss the players). PASS = checked and fine. INFO = numbers for a
human to review (round classes, staging zones, distances).
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from src import config
from src.data.nav_field import footprint_row
from src.data.nav_manager import NavManager
from src.layer2_round.geometry import ANCHORS
from src.layer2_round.tactical_map import SITES, TacticalMap

_SPLIT_KINDS = ("smoke", "flash", "he")       # kinds whose throw spots need the flight track
_NAV_SAMPLE = 1000                            # positions compared between nav_field and get_nav_distance


@dataclass
class Report:
    lines: list[str] = field(default_factory=list)
    stops: int = 0

    def section(self, title: str) -> None:
        self.lines += ["", title, "-" * len(title)]

    def info(self, text: str) -> None:
        self.lines.append(f"  INFO  {text}")

    def check(self, ok: bool, text: str) -> None:
        self.lines.append(f"  {'PASS' if ok else 'STOP'}  {text}")
        self.stops += not ok

    def text(self) -> str:
        verdict = "data OK for layer 2" if not self.stops else f"{self.stops} STOP(s): fix before running layer 2"
        return "\n".join(self.lines + ["", f"Step 0 result: {verdict}"])


def run_step0(bundle, audit: dict, tmap: TacticalMap) -> Report:
    """`audit` = pipeline.audit_demo(demo). Every check reads data only; nothing is changed."""
    rep = Report([f"Step 0 data check: {bundle.demo_path.name} ({bundle.map_name})"])
    alive = _alive_samples(bundle.mv)
    _rounds(rep, bundle, audit)
    _attribution(rep, bundle, audit)
    _players(rep, bundle)
    _polygons(rep, alive, tmap)
    _nav(rep, bundle, alive, tmap)
    _plants(rep, bundle, tmap)
    _zones(rep, bundle.map_name, tmap)
    rep.info("not checked yet: height (Z) mismatch per region, set-mining statistics (phase 2)")
    return rep


def _alive_samples(mv: pd.DataFrame) -> pd.DataFrame:
    keep = mv["is_alive"].astype(bool) & np.isfinite(mv["X"]) & np.isfinite(mv["Y"]) & np.isfinite(mv["Z"])
    return mv[keep]


# ── rounds ──────────────────────────────────────────────────────────────────

def _rounds(rep: Report, bundle, audit: dict) -> None:
    rep.section("Rounds")
    meta = bundle.meta
    rep.info("events: " + ", ".join(f"{k} {v}" for k, v in audit["events"].items()))
    rep.info(f"rounds kept: {len(meta)}; dropped: {len(audit['dropped'])}")
    for line in audit["dropped"]:
        rep.info(f"  dropped {line}")
    length = (meta["end_tick"] - meta["start_tick"]) / config.TICKS_PER_SEC
    rep.info(f"longest round: {length.max():.0f} s (round {int(meta.loc[length.idxmax(), 'round'])})")
    after_plant = [(_round_end_t(meta, c["round"]) - c["t0"]) for c in bundle.c4 if c["type"] == "planted"]
    if after_plant:
        rep.info(f"longest plant-to-round-end: {max(after_plant):.1f} s (bomb timer {config.GAME_BOMB_SEC:.0f} s)")
    rep.info(f"overtime rounds: {int(meta['is_ot'].sum())}; pistol rounds: {meta.loc[meta['is_pistol'], 'round'].tolist()}")
    for side in ("T", "CT"):
        rep.info(f"{side} buys: " + ", ".join(f"{k} {v}" for k, v in Counter(meta[f"round_type_{side}"]).items()))
    rep.info(f"knife rounds: {int(meta['knife_round'].sum())}")


def _round_end_t(meta: pd.DataFrame, rnd: int) -> float:
    row = meta.loc[meta["round"] == rnd].iloc[0]
    return (row["end_tick"] - row["start_tick"]) / config.TICKS_PER_SEC


# ── grenade attribution ─────────────────────────────────────────────────────

def _attribution(rep: Report, bundle, audit: dict) -> None:
    rep.section("Grenades: who threw them, from where")
    utils, fizzled = bundle.events.get("utility", []), bundle.events.get("fizzled", [])
    by_kind: dict[str, list[dict]] = {}
    for u in utils:
        by_kind.setdefault(u["type"], []).append(u)
    for kind, recs in sorted(by_kind.items()):
        rungs = Counter(r.get("rung") for r in recs)
        track = sum(bool(r.get("track_matched")) for r in recs) / len(recs)
        text = (f"{kind}: {len(recs)} detonations; thrower from event {rungs.get(1, 0)}, flight track "
                f"{rungs.get(2, 0)}, ledger {rungs.get(3, 0)}, unknown {rungs.get(None, 0)}; flight track found {track:.0%}")
        if kind in _SPLIT_KINDS:
            rep.check(track >= config.TACTICS_TRACK_MATCH_MIN_SHARE,
                      f"{text} (needs {config.TACTICS_TRACK_MATCH_MIN_SHARE:.0%})")
        else:
            rep.info(text)
    thrown = audit["thrown"]
    rep.info("released (grenade_thrown): " + ", ".join(f"{k} {v}" for k, v in sorted(thrown.items())))
    rep.info(f"never went off (fizzled): {len(fizzled)} " + str(dict(Counter(f['type'] for f in fizzled))))
    posed = [u for u in utils if u.get("throw") and u["throw"].get("world")]
    rep.info(f"exact release pose decoded: {len(posed) / max(len(utils), 1):.0%} of detonations")
    rep.info(f"thrower stood at the release point and held that grenade: {_thrower_ok_share(bundle.mv, posed):.0%}")
    life = [u["t_end"] - u["t"] for u in by_kind.get("smoke", []) if u.get("t_end") is not None]
    if life:
        rep.info(f"smoke lifetime (expiry events): median {np.median(life):.1f} s "
                 f"(fallback constant {config.GAME_LIFE_SEC['smoke']:.0f} s)")


def _thrower_ok_share(mv: pd.DataFrame, posed: list[dict]) -> float:
    """Independent check of the attribution: the thrower's own 8 Hz track passes near the release point
    and shows that grenade in hand shortly before."""
    rows = {k: g for k, g in mv.groupby(["round", mv["steamid"].astype(str)], sort=False)}
    lookback = config.WEAPON_HELD_LOOKBACK_SEC * config.TICKS_PER_SEC
    ok = 0
    for u in posed:
        g = rows.get((u["round"], u["thrower"]))
        if g is None:
            continue
        tick = u["throw"]["tick"]
        near = g.iloc[(g["tick"] - tick).abs().argmin()]
        close = np.hypot(near["X"] - u["throw"]["world"][0], near["Y"] - u["throw"]["world"][1]) <= config.TACTICS_THROWER_CHECK_U
        names = g.loc[(g["tick"] >= tick - lookback) & (g["tick"] <= tick), "active_weapon_name"]
        held = any(config.GRENADE_HELD_KIND.get(config.WEAPON_SHORT.get(n)) == u["type"] for n in names)
        ok += close and held
    return ok / max(len(posed), 1)


# ── players ─────────────────────────────────────────────────────────────────

def _players(rep: Report, bundle) -> None:
    rep.section("Players")
    mv, meta = bundle.mv, bundle.meta
    rep.info(f"is_connected values (0 = connected in CS2): {mv['is_connected'].value_counts().to_dict()}")
    names = mv.drop_duplicates("steamid")["name"] if "name" in mv.columns else pd.Series(dtype=str)
    rep.info(f"players with a name: {int(names.notna().sum())} of {mv['steamid'].nunique()}")
    halves = meta.groupby("half")["round"].min()
    if 1 in halves and 2 in halves:
        first, second = (_slot_map(mv, int(halves[h])) for h in (1, 2))
        moved = sum(first.get(s) != second.get(s) for s in first)
        rep.info(f"slots naming a different player after halftime: {moved} of {len(first)} "
                 "(event records carry slots, so layer 2 maps them per round)")


def _slot_map(mv: pd.DataFrame, rnd: int) -> dict[str, str]:
    first = mv[mv["round"] == rnd].drop_duplicates("slot")
    return dict(zip(first["slot"], first["steamid"].astype(str)))


# ── geometry ────────────────────────────────────────────────────────────────

def _polygons(rep: Report, alive: pd.DataFrame, tmap: TacticalMap) -> None:
    rep.section("Region polygons")
    names = tmap.sr_map.find_subregions_vectorized(alive["X"].to_numpy(), alive["Y"].to_numpy(),
                                                   alive["Z"].to_numpy() if "Z" in alive else None)
    outside = float(np.mean(names == "Unknown")) if len(names) else 0.0
    rep.check(outside <= config.TACTICS_OUTSIDE_POLYGON_MAX_SHARE,
              f"living-player samples outside every polygon: {outside:.1%} "
              f"(limit {config.TACTICS_OUTSIDE_POLYGON_MAX_SHARE:.0%})")


def _anchors(tmap: TacticalMap) -> dict[str, tuple[float, float]]:
    """The sites' and the T spawn's anchor regions (SubRegionMap.anchor_name)."""
    names = {k: tmap.sr_map.anchor_name(k) for k in ANCHORS}
    return {k: tmap.anchor_xy(n) for k, n in names.items() if n in tmap.index}


def _nav(rep: Report, bundle, alive: pd.DataFrame, tmap: TacticalMap) -> None:
    rep.section("NavMesh travel distances")
    anchors = _anchors(tmap)
    for s in SITES:
        if s not in anchors:
            rep.check(False, f"no region for site {s} (BombsiteA / BombsiteB in the editor): the site anchor is unknown")
            return
    xs, ys, zs = (alive[c].to_numpy(dtype=float) for c in ("X", "Y", "Z"))
    for s in SITES:
        f = NavManager.nav_field(bundle.map_name, anchors[s])
        d = NavManager.continuous_distance(f, xs, ys, zs)
        unreachable = float(np.mean(np.isinf(d)))
        rep.check(unreachable <= config.TACTICS_NAV_UNREACHABLE_MAX_SHARE,
                  f"site {s}: living samples with no path to the site: {unreachable:.2%} "
                  f"(limit {config.TACTICS_NAV_UNREACHABLE_MAX_SHARE:.0%})")
        if "T" in anchors:
            t_row = footprint_row(NavManager.area_table(bundle.map_name), *anchors["T"])
            rep.info(f"site {s}: T spawn to site {f.dist[t_row]:.0f} u of travel")
        _noise(rep, s, bundle, alive, d)
        _compare_pairwise(rep, s, bundle.map_name, f, xs, ys, zs, d)


def _noise(rep: Report, site: str, bundle, alive: pd.DataFrame, d: np.ndarray) -> None:
    """Distance jitter of players standing still (area-border steps): it must stay well inside the push
    and hold limits, or standing teams would look like they move."""
    step = config.TICKS_PER_SEC // config.SAMPLE_HZ
    df = alive.assign(navd=d)[["round", "steamid", "tick", "X", "Y", "navd"]]
    start = bundle.meta.set_index("round")["start_tick"]
    df = df[(df["tick"] - df["round"].map(start)) % step == 0]       # regular 8 Hz samples only (no death ticks)
    smooth = max(1, int(round(config.TACTICS_NAVD_SMOOTH_SEC * config.SAMPLE_HZ)))
    w_still = max(1, int(round(config.TACTICS_STILL_WINDOW_SEC * config.SAMPLE_HZ)))
    w_hold = max(1, int(round(config.TACTICS_COMMIT_MIN_SEC * config.SAMPLE_HZ)))
    deltas = []
    for _, g in df.groupby(["round", "steamid"], sort=False):
        navd = g["navd"].rolling(smooth, center=True, min_periods=1).median().to_numpy()
        x, y = g["X"].to_numpy(), g["Y"].to_numpy()
        if len(g) <= w_hold:
            continue
        disp = np.r_[np.full(w_still, np.inf), np.hypot(x[w_still:] - x[:-w_still], y[w_still:] - y[:-w_still])]
        still = pd.Series(disp <= config.TACTICS_STILL_DISP_U).rolling(w_hold, min_periods=w_hold).min().to_numpy()
        change = np.r_[np.full(w_hold, np.nan), np.abs(navd[w_hold:] - navd[:-w_hold])]
        deltas.append(change[(still == 1) & np.isfinite(change)])
    flat = np.concatenate(deltas) if deltas else np.array([])
    if not len(flat):
        rep.info(f"site {site}: no still windows to measure distance noise")
        return
    p95 = float(np.percentile(flat, 95))
    limit = min(config.TACTICS_RISE_U, config.TACTICS_HOLD_SPEED_U * config.TACTICS_COMMIT_MIN_SEC)
    rep.check(config.TACTICS_NAV_NOISE_MARGIN * p95 < limit,
              f"site {site}: distance noise of still players over {config.TACTICS_COMMIT_MIN_SEC:.0f} s: p95 {p95:.0f} u "
              f"x margin {config.TACTICS_NAV_NOISE_MARGIN:.0f} must stay below {limit:.0f} u ({len(flat)} windows)")


def _compare_pairwise(rep: Report, site: str, map_name: str, f, xs, ys, zs, d: np.ndarray) -> None:
    """nav_field against the established pairwise get_nav_distance on a fixed random sample."""
    table = NavManager.area_table(map_name)
    target = tuple(table.centroids[f.anchor_row])
    ok = np.flatnonzero(np.isfinite(d))
    pick = np.random.default_rng(0).choice(ok, size=min(_NAV_SAMPLE, len(ok)), replace=False)
    rel = []
    for i in pick:
        ref = NavManager.get_nav_distance(map_name, (xs[i], ys[i], zs[i]), target)
        if ref > 0:
            rel.append(abs(d[i] - ref) / ref)
    if rel:
        rep.info(f"site {site}: field vs get_nav_distance on {len(rel)} positions: median difference "
                 f"{np.median(rel):.1%} (field takes the 3D-shortest path, so it is usually a little shorter)")


def _plants(rep: Report, bundle, tmap: TacticalMap) -> None:
    rep.section("Plants")
    rows = []
    for c in bundle.c4:
        if c["type"] == "planted" and c.get("world"):
            region = tmap.nearest(c["world"][0], c["world"][1], c["world"][2] if len(c["world"]) > 2 else None)
            rows.append((c.get("zone_id"), tmap.site_of_region(region) or f"not a site ({region})"))
    rep.info(f"plants: {len(rows)}; with a plant-start event: "
             f"{sum(c.get('plant_start_t') is not None for c in bundle.c4 if c['type'] == 'planted')}")
    for (zone, site), n in sorted(Counter(rows).items(), key=lambda kv: str(kv[0])):
        rep.info(f"game bomb zone {zone} -> polygon site {site}: {n}")


def _zones(rep: Report, map_name: str, tmap: TacticalMap) -> None:
    rep.section("Site zones (please review)")
    z = tmap.site_zones()
    for s in SITES:
        rep.info(f"site {s}: {sorted(z.site[s])}")
        rep.info(f"  T entrances: {sorted(z.entry[s])};  CT-side entrances: {sorted(z.ct_entry[s])}")
        rep.info(f"  staging: {sorted(z.stage[s])}")
    rep.info(f"mid: {sorted(z.mid)}")
    names = list(tmap.names)
    matrix = NavManager.region_matrix(map_name, [tmap.anchor_xy(n) for n in names])
    rep.info("travel distance between each staging region and its neighbours (u):")
    for s in SITES:
        for r in sorted(z.stage[s]):
            i = names.index(r)
            near = ", ".join(f"{n} {matrix[i, names.index(n)]:.0f}" for n in sorted(tmap.neighbors[r]))
            rep.info(f"  {r}: {near}")
