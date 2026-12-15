"""Tunable thresholds and constants for the statemachine layer.

Reuses awpy.constants where appropriate. All gameplay-tunable numbers live here.
"""

from pathlib import Path

# ─────────────────────────── paths ───────────────────────────────────────────

BASE_DIR = Path(__file__).resolve().parent.parent
DATABASE_DIR = BASE_DIR / "database"
REGION_TO_ZONE_FILE = DATABASE_DIR / "region_to_zone.json"
REGION_CACHE_DIR = DATABASE_DIR / "region_cache"
MATCH_INFO_FILE = DATABASE_DIR / "match_info.json"   # optional: demo stem -> list of tags ("tier1", "playoffs", ...):
                                                   # the tell engine's triggers by opponent and match type
OUTPUT_DIR = BASE_DIR / "cache"          # the parsed demos (.cache), nav distances, slider settings, hand labels, exports

# ─────────────────────────── demo / timing ───────────────────────────────────

TICKS_PER_SEC: int = 64
SAMPLE_HZ: int = 8                       # THE clock: every engine samples on this grid (layer 1 and area control on
                                         # every sample; the others every STEP_* samples, so their samples always line up)
STEP_FOG: int = 2                        # the fog and the side maps: every 2nd sample (4 Hz)
STEP_TACTICS: int = 4                    # layer 2's round reading: every 4th sample (2 Hz); 1 = the full clock (4.5x the time)
#   Decided (Aurelio, 3 Nov 2026): stays at 2 Hz. At 8 Hz on 117 FUT T rounds site and fake were identical, lurkers
#   114 / 117, entry 108 / 117, commit times 0.125 s apart (median): not worth 4.5x the time.
STEP_VIEWER_COARSE: int = 4              # the viewer's overlay track of every round: every 4th sample (2 Hz)
STEP_BRIEF_TRACK: int = 2                # real-time playback of rounds (playmatch_tracks.py, play matching's page): every 2nd sample (4 Hz)

# Side-switch / overtime structure (MR12 pro CS2)
HALFTIME_ROUND: int = 12
OT_HALF_ROUNDS: int = 3                 # an overtime half (money resets at each OT half's start)
TEAM_SIZE: int = 5                      # players per side
SPECTATOR_SLOT_MIN: int = TEAM_SIZE + 1  # slots 1..TEAM_SIZE are the players; anyone else is numbered from here

# ─────────────────────────── movement thresholds ────────────────────────────

# Jump detection from Z position deltas between 8 Hz samples
JUMP_Z_THRESHOLD: float = 10.0           # units of Z rise per sample to flag jump

# ─────────────────────────── INITIAL_SETUP algorithm ────────────────────────
# Exit conditions for the INITIAL_SETUP macrostate.

# Case 1: Player reaches a terminal subregion polygon for their side
#   (loaded from database/sub_regions/<map>_subregions.json)
#   No threshold — pure polygon membership check.

# Case 2: Player displacement over last SETUP_IDLE_WINDOW_SECS seconds
#   drops below SETUP_IDLE_DISPLACEMENT_THRESHOLD → player has settled.
SETUP_IDLE_DISPLACEMENT_THRESHOLD: float = 100.0     # units — below this = idle/holding
SETUP_IDLE_WINDOW_SECS: float = 2.0                  # k1 parameter: seconds of sustained low displacement

# Case 3: Player gets a kill → exit (contact started)
#   Checked via tick-to-tick kill events.

# Case 4: Time in round exceeds SETUP_MAX_TIME_SECS → safety net exit.
SETUP_MAX_TIME_SECS: float = 25.0            # seconds after freeze-end

# Case 5: Player dies → exit.
#   Checked via is_alive going False.

# Case 6: Player takes damage → exit (contact started).
#   Checked via HP drop between consecutive samples.
SETUP_HP_DROP_THRESHOLD: int = 5             # HP loss per sample to trigger exit
# ─────────────────────────── WAITING algorithm ──────────────────────────────

WAITING_ENTRY_WINDOW_SECS: float = 1.0       # Lookback window for displacement
WAITING_ENTRY_DISP_THRESHOLD: float = 50.0   # Displacement must be < this to enter WAITING
WAITING_MAX_RADIUS: float = 150.0            # Max distance from anchor point to stay WAITING

# ─────────────────────────── ROTATING algorithm ───────────────────────────
# NavMesh distance-based site divergence.
# site_shift = delta_b - delta_a; (+) = net towards B, (-) = net towards A
# Three conditions:
#   1. |site_shift| > SHIFT
#   2. start_dist_to_origin_site < PROXIMITY  (started near the site you're leaving)
#   3. end_dist_to_target_site < TARGET_PROX  (ended near the site you're going to)

ROT_CT_SHIFT: float = 500.0          # min |site_shift| for CT (game units)
ROT_CT_PROXIMITY: float = 3000.0     # max NavMesh dist to origin site at start for CT
ROT_CT_TARGET: float = 3000.0        # max NavMesh dist to target site at end for CT
ROT_T_SHIFT: float = 800.0           # min |site_shift| for T (game units)
ROT_T_PROXIMITY: float = 3500.0      # max NavMesh dist to origin site at start for T
ROT_T_TARGET: float = 3500.0         # max NavMesh dist to target site at end for T
ROT_MIN_AVG_SPEED: float = 100.0     # min avg speed during segment to qualify

# ─────────────────────────── RUSHING algorithm ──────────────────────────────
# Fast site-approach / retake movement.  Must first be a REPOSITION cluster.

RUSHING_MIN_AVG_SPEED_T: float = 200.0   # min burst avg speed for T-side rush
RUSHING_MIN_AVG_SPEED_CT: float = 180.0  # min burst avg speed for CT-side retake
RUSHING_START_TARGET: str = "same_or_neutral"  # start side affinity: a key of RUSHING_START_OPTIONS
RUSHING_END_TARGET: str = "not_same"           # end side affinity: a key of RUSHING_END_OPTIONS
RUSHING_MIN_DURATION_SECS: float = 0.5          # minimum segment duration (seconds) to qualify as a rush
RUSHING_MERGE_GAP_SECS: float = 0.2             # two rush segments this close in time are one rush (a multi-region run)

# ─────────────────────────── Pushes (layer 2: src/layer2_round/pushes.py) ────────────
# Steady advance into ground the enemy held (area control), slower than a rush (the rush speed is the ceiling).
# Was layer 1's PUSHING macrostate; read per round now, so these are not replay sliders.
PUSH_MIN_AVG_SPEED: float = 90.0         # min avg speed (u/s) of the advance; slower is creeping or standing
PUSH_GROUND_MEMORY_SEC: float = 8.0      # look back this far (s) for who held a region before a player entered it
PUSH_MOVING_SPEED: float = 60.0          # a sample at least this fast (u/s, net) is moving: the push lasts while he moves
PUSH_PROGRESS_SEC: float = 1.0           # ... net speed = ground covered over this long (s): strafing on a spot is not
PUSH_PAUSE_SEC: float = 1.0              # a stop up to this long (s) does not end a push
PUSH_APPROACH_SEC: float = 3.0           # a push starts at most this long (s) before he enters the first taken region
PUSH_MIN_DURATION_SECS: float = 2.0      # min duration (s) of the advance
PUSH_STORY_GROUP_SEC: float = 5.0        # one side's pushes into one region starting this close (s) are one story line

# ─────────────────────────── LURKING algorithm ──────────────────────────────
LURKING_T_PREPLANT_THRESHOLD: float = 1200.0    # min Euclidean distance (u) from a T to his closest teammate to be a lurk
LURKING_CT_THRESHOLD: float = 1200.0            # min Euclidean distance (u) from a CT to his closest teammate to be a lurk
LURKING_CT_MAX_PLANTED_DIST: float = 3500.0     # max nav distance (u) from a CT to the planted bomb to count as lurking
LURKING_MAX_OFF_SITE_NAV_DIST: float = 2500.0   # max nav distance (u) from a T to the off site to count as lurking
LURKING_MIN_MAIN_SITE_NAV_DIST: float = 0.0     # min nav distance (u) from a T to the main site to count as lurking
LURKING_T_POSTPLANT_CLOSE_K: float = 500.0      # max nav distance (u) a T can be from the planted bomb to count as "close"
LURKING_T_POSTPLANT_MIN_DIST: float = 1500.0    # min nav distance (u) the farthest T must be from the planted bomb to lurk

# ─────────────────────────── CONTACT algorithm ──────────────────────────────
# Active firefight / engagement duels triggered by damage, kills, or deaths.
CONTACT_WINDOW_BEFORE_SECS: float = 0.5   # pre-engagement peek/aim window (seconds)
CONTACT_WINDOW_AFTER_SECS: float = 2.0    # sustained duel/engagement window after damage/kill (seconds)
CONTACT_MIN_HP_DROP: int = 1              # minimum damage (health + armor) of one enemy hit, taken or dealt, to trigger contact
CONTACT_INCLUDE_SHOTS: bool = True        # weapon firing can SUSTAIN contact (it never starts it)
CONTACT_INCLUDE_SPOTTED: bool = True      # include being spotted by a LIVING enemy as contact trigger (dead spotters linger ~16 s in the demo)
CONTACT_INCLUDE_SPOTTING: bool = True     # include seeing a LIVING enemy (spotting) as contact trigger
CONTACT_INCLUDE_SUPPORT: bool = True      # a teammate already in direct contact pulls nearby players into contact
CONTACT_SUPPORT_RADIUS: float = 350.0     # max XY distance (u) to a teammate in direct contact
CONTACT_SUPPORT_MAX_DZ: float = 200.0     # max height difference (u): same floor

# ─────────────────────────── MICROSTATES (second lane) ──────────────────────
# Short behaviours that overlap the macrostates (a WAITING player can also be boosted), so they get their own
# lane: one label per sample in ctx.micro / mv["microstate"], never mixed into STATE_LIST.
# ── JIGGLE_PEEK algorithm ──  out-and-back step at one spot with the view held on the same angle
JIGGLE_WINDOW_SECS: float = 1.0           # the whole out-and-back must fit in this time (s)
JIGGLE_MIN_AMPLITUDE: float = 40.0        # the player must get at least this far (u) from where the step started
JIGGLE_MAX_RETURN: float = 25.0           # ...and end within this distance (u) of the start
JIGGLE_MAX_YAW_CHANGE: float = 25.0       # view turn (deg) allowed across the step; a bigger turn is a different move
JIGGLE_MERGE_SECS: float = 1.5            # peeks this close in time are one jiggle period (s) ...
JIGGLE_MERGE_RADIUS: float = 100.0        # ... when the next one starts this close to where the period started (u)
# ── CROSS_PUTTING algorithm ──  holding the crosshair on the way in from a neighbouring region
CROSS_MIN_SECS: float = 1.0               # aim must be held at least this long (s)
CROSS_MAX_SPEED: float = 30.0             # the player stays (nearly) still while holding (u/s)
CROSS_MAX_YAW_DRIFT: float = 8.0          # view may drift at most this much (deg) while holding
CROSS_MAX_AIM_OFFSET: float = 20.0        # how far (deg) the aim may be from the line to the neighbouring region's centre
# ── ANTIFLASH_WAIT algorithm ──  holding still with the view on a wall or the floor right in front
ANTIFLASH_MAX_VIEW_DIST: float = 120.0    # every surface across the middle of the view is at most this far (u): nothing to watch
ANTIFLASH_MAX_SPEED: float = 40.0         # the player stays (nearly) still (u/s)
ANTIFLASH_MIN_SECS: float = 0.5           # for at least this long (s); a view sweeping past a wall is shorter
# ── HOLDING_FLASH algorithm ──  waiting with a flashbang out, ready to pop it (10 FUT demos: holds of 4-8 s were
# 77 % standing still and 75 % ended in a throw; holds under 0.5 s are weapon cycling, 1 % thrown)
HOLD_FLASH_WEAPONS: tuple = ("Flashbang",)  # the active weapon names that count as a flash in hand
HOLD_FLASH_MAX_SPEED: float = 60.0        # the player is (nearly) still (u/s)
HOLD_FLASH_MIN_SECS: float = 2.0          # with the flash out for at least this long (s)
# ── BOOSTING algorithm ──  BOOSTING = standing on a teammate, BOOSTING_TEAMMATE = being stood on (one shared rule)
BOOST_MAX_XY: float = 32.0                # horizontal gap (u) between the two players; stacked players overlap
BOOST_MIN_DZ: float = 40.0                # the upper player is at least this much higher (u)
BOOST_MAX_DZ: float = 80.0                # ...and at most this much (u): a standing head is about 72, a crouching one 54
BOOST_MIN_SECS: float = 0.5               # the stack must last at least this long (s)
BOOST_MAX_BASE_SPEED: float = 60.0        # the lower player is (nearly) still (u/s)

STATE_LIST = [
    "NONE",
    "INITIAL_SETUP",
    "RUSHING",
    "LURKING",
    "CONTACT",
    "REPOSITION",
    "ROTATING",
    "WAITING",
]

# The side colours, the one place for every page (src/theme writes them as CSS custom properties; radar.js reads
# those). T is a vermilion, not amber: the brand's amber (#ffc107) marks the selection and the play button, and
# must never read as "T side". T is darker than CT, so the two differ in lightness too (colour-blind safe).
SIDE_COLORS: dict = {"T": "#ff4f3a", "CT": "#5aaeff"}

# Regions on a radar (src/replay/radar.js regionWash, for every page's radar): the region editor's polygons are hand
# drawn, so no layer draws them as shapes. A shown region is one soft fill in one colour, no outline, cut to the
# radar image's floor (its opaque pixels); a layer shows only the regions that matter at that moment. src/theme
# writes these as CSS custom properties (--region-*), which radar.js reads.
REGION_FILL_ALPHA: float = 0.24     # a shown region's fill at full strength
REGION_GROUND_SHARE: float = 0.35   # area control: a side's ground (nobody there, but theirs) at this share of the fill
REGION_GROW_PX: float = 6.0         # radar px a fill reaches past its polygon, to meet walls the editor's edge stops short of
REGION_SOFTEN_PX: float = 2.5       # radar px of blur on the borders between shown regions (the walls stay sharp)
REGION_FLIP_SEC: float = 3.0        # area control: an area that changed hands this recently is named (one lost fades out)
REGION_FOG_MIN: int = 2             # fog: a region is shown from this many tenths of a chance that an enemy is there
REGION_LABEL_PX: float = 12.0       # a shown region's name, in CSS px
RADAR_LABEL_MIN_PX: float = 12.0    # the smallest name or label on a round's radar, CSS px: the reviewer grows its markers to it (review.js)

# Kept clear of the team colours (SIDE_COLORS) and of each other (a design review: PUSH read as T orange,
# RUSH and CONTACT as one red, WAIT as the health ring). CONTACT is magenta since T became vermilion: a red ring
# on a T disc would vanish.
STATE_COLORS = {
    "NONE":          "#888888",
    "INITIAL_SETUP": "#94a3b8",
    "RUSHING":       "#ff5fa2",
    "LURKING":       "#a855f7",
    "CONTACT":       "#ff2bd6",
    "REPOSITION":    "#e2e8f0",
    "ROTATING":      "#22d3ee",
    "WAITING":       "#84cc16",
}

STATE_SHORT = {
    "NONE":          "---",
    "INITIAL_SETUP": "SETUP",
    "RUSHING":       "RUSH",
    "LURKING":       "LURK",
    "CONTACT":       "CNTCT",
    "REPOSITION":    "REPO",
    "ROTATING":      "ROTAT",
    "WAITING":       "WAIT",
}

# Microstate lane: own index space (0 = NONE), sent to the page as "ms" next to the macrostate "st".
# Order = priority order of the algorithms (first claims the sample).
MICROSTATE_LIST = [
    "NONE",
    "ANTIFLASH_WAIT",
    "JIGGLE_PEEK",
    "CROSS_PUTTING",
    "HOLDING_FLASH",
    "BOOSTING",
    "BOOSTING_TEAMMATE",
]

MICROSTATE_COLORS = {
    "NONE":              "#888888",
    "ANTIFLASH_WAIT":    "#ffffff",
    "JIGGLE_PEEK":       "#ff5fa2",
    "CROSS_PUTTING":     "#4d9fff",
    "HOLDING_FLASH":     "#ffd84d",
    "BOOSTING":          "#00d4a0",
    "BOOSTING_TEAMMATE": "#00a37a",
}

MICROSTATE_SHORT = {
    "NONE":              "---",
    "ANTIFLASH_WAIT":    "AFLSH",
    "JIGGLE_PEEK":       "JIGGL",
    "CROSS_PUTTING":     "CROSS",
    "HOLDING_FLASH":     "HFLSH",
    "BOOSTING":          "BOOST",
    "BOOSTING_TEAMMATE": "BASE",
}

# ─────────────────────────── Macrostate Parameter Mapping ───────────────────
# Canonical mapping from frontend slider JSON keys to config.py constants.
PARAM_MAP: dict[str, str] = {
    # Initial setup
    "idleDisp": "SETUP_IDLE_DISPLACEMENT_THRESHOLD",
    "idleWindow": "SETUP_IDLE_WINDOW_SECS",
    "maxTime": "SETUP_MAX_TIME_SECS",
    "hpDrop": "SETUP_HP_DROP_THRESHOLD",
    # Waiting
    "waitWindow": "WAITING_ENTRY_WINDOW_SECS",
    "waitEntryDisp": "WAITING_ENTRY_DISP_THRESHOLD",
    "waitMaxRad": "WAITING_MAX_RADIUS",
    # Rotating
    "rotCtShift": "ROT_CT_SHIFT",
    "rotCtProximity": "ROT_CT_PROXIMITY",
    "rotCtTarget": "ROT_CT_TARGET",
    "rotTShift": "ROT_T_SHIFT",
    "rotTProximity": "ROT_T_PROXIMITY",
    "rotTTarget": "ROT_T_TARGET",
    "rotDistMinSpd": "ROT_MIN_AVG_SPEED",
    # Rushing
    "rushMinSpdT": "RUSHING_MIN_AVG_SPEED_T",
    "rushMinSpdCt": "RUSHING_MIN_AVG_SPEED_CT",
    "rushMinDuration": "RUSHING_MIN_DURATION_SECS",
    "rushTargetStart": "RUSHING_START_TARGET",
    "rushTargetEnd": "RUSHING_END_TARGET",
    # Lurking
    "lurkOffSiteMax": "LURKING_MAX_OFF_SITE_NAV_DIST",
    "lurkMainSiteMin": "LURKING_MIN_MAIN_SITE_NAV_DIST",
    "lurkPreplantThreshold": "LURKING_T_PREPLANT_THRESHOLD",
    "lurkPostplantCloseK": "LURKING_T_POSTPLANT_CLOSE_K",
    "lurkPostplantMinDist": "LURKING_T_POSTPLANT_MIN_DIST",
    "lurkCtThreshold": "LURKING_CT_THRESHOLD",
    "lurkCtMaxPlantedDist": "LURKING_CT_MAX_PLANTED_DIST",
    # Contact
    "contactMinHpDrop": "CONTACT_MIN_HP_DROP",
    "contactWindowBefore": "CONTACT_WINDOW_BEFORE_SECS",
    "contactWindowAfter": "CONTACT_WINDOW_AFTER_SECS",
    "contactIncludeSpotted": "CONTACT_INCLUDE_SPOTTED",
    "contactIncludeSpotting": "CONTACT_INCLUDE_SPOTTING",
    "contactIncludeShots": "CONTACT_INCLUDE_SHOTS",
    "contactIncludeSupport": "CONTACT_INCLUDE_SUPPORT",
    "contactSupportRadius": "CONTACT_SUPPORT_RADIUS",
    "contactSupportMaxDz": "CONTACT_SUPPORT_MAX_DZ",
    # Microstates
    "jigWindow": "JIGGLE_WINDOW_SECS",
    "jigMinAmp": "JIGGLE_MIN_AMPLITUDE",
    "jigMaxReturn": "JIGGLE_MAX_RETURN",
    "jigMaxYaw": "JIGGLE_MAX_YAW_CHANGE",
    "jigMergeSecs": "JIGGLE_MERGE_SECS",
    "jigMergeRadius": "JIGGLE_MERGE_RADIUS",
    "crossMinSecs": "CROSS_MIN_SECS",
    "crossMaxSpeed": "CROSS_MAX_SPEED",
    "crossMaxYawDrift": "CROSS_MAX_YAW_DRIFT",
    "crossAimOffset": "CROSS_MAX_AIM_OFFSET",
    "afViewDist": "ANTIFLASH_MAX_VIEW_DIST",
    "afMaxSpeed": "ANTIFLASH_MAX_SPEED",
    "afMinSecs": "ANTIFLASH_MIN_SECS",
    "holdFlashSpeed": "HOLD_FLASH_MAX_SPEED",
    "holdFlashSecs": "HOLD_FLASH_MIN_SECS",
    "boostMaxXy": "BOOST_MAX_XY",
    "boostMinDz": "BOOST_MIN_DZ",
    "boostMaxDz": "BOOST_MAX_DZ",
    "boostMinSecs": "BOOST_MIN_SECS",
    "boostBaseSpeed": "BOOST_MAX_BASE_SPEED",
}


# ─────────────────────────── Parameter panel (replay UI) ────────────────────
# One entry per slider key in PARAM_MAP, in display order. The replay page builds its whole Parameters
# panel from this (controls, help text, ranges, saving, loading), so adding a parameter is: a constant
# above, a PARAM_MAP line, and a line here. The starting value always comes from the constant.
# Rule: every number the Debug panel shows as a limit is exactly one of these sliders (tests enforce it).
# `help` is one plain sentence on what moving the control changes; `section` splits a group by rule.

PARAM_GROUPS: dict[str, str] = {   # algorithm -> what it detects, in priority order
    "INITIAL_SETUP": "The opening of a round. It ends at the first sign the player has started playing.",
    "WAITING": "Standing still at one spot, holding an angle. It ends when the player leaves, is hurt or fights.",
    "ROTATING": "Moving from one bombsite toward the other.",
    "RUSHING": "A fast push into a site, or a fast retake.",
    "LURKING": "A player who is alone and away from the team and the bomb.",
    "CONTACT": "A fight: damage, a kill, a death or seeing an enemy. It overrides every other state.",
    # Microstates (their own lane, shown next to the macrostate)
    "ANTIFLASH_WAIT": "Standing still with the view on a wall or the floor right in front: hiding the eyes from a flash.",
    "JIGGLE_PEEK": "A quick step out and back at one spot, with the view held on the same angle.",
    "CROSS_PUTTING": "Standing still with the crosshair held on the way in from a neighbouring region.",
    "HOLDING_FLASH": "Waiting with a flashbang out, ready to pop it.",
    "BOOSTING": "Standing on a teammate's head.",
}

RUSHING_START_OPTIONS = {          # RUSHING_START_TARGET: which side the first region must belong to
    "same_or_neutral": "Own side or neutral",
    "same": "Own side",
    "neutral": "Neutral",
    "not_enemy": "Anything but the enemy side",
    "any": "Any known region",
}
RUSHING_END_OPTIONS = {            # RUSHING_END_TARGET: which side the last region must belong to
    "not_same": "Anything but own side",
    "enemy": "Enemy side",
    "ct": "CT side",
    "t": "T side",
    "neutral": "Neutral",
    "any": "Any known region",
}


def _slider(group: str, label: str, lo: float, hi: float, step: float, unit: str, help: str,
            section: str = "") -> dict:
    return {"group": group, "label": label, "kind": "range", "min": lo, "max": hi, "step": step,
            "unit": unit, "help": help, "section": section}


def _toggle(group: str, label: str, help: str, section: str = "") -> dict:
    return {"group": group, "label": label, "kind": "checkbox", "help": help, "section": section}


def _choice(group: str, label: str, options: dict[str, str], help: str, section: str = "") -> dict:
    return {"group": group, "label": label, "kind": "select", "options": [[k, v] for k, v in options.items()],
            "help": help, "section": section}


PARAM_UI: dict[str, dict] = {
    "idleDisp": _slider("INITIAL_SETUP", "Standing-still distance", 10, 500, 10, "u",
                        "Setup ends once the player moves less than this over the idle time (they have settled)."),
    "idleWindow": _slider("INITIAL_SETUP", "Idle time", 0.5, 10, 0.25, "s",
                          "How long the player must stay within that distance."),
    "maxTime": _slider("INITIAL_SETUP", "Longest setup", 10, 115, 1, "s",
                       "Setup always ends this many seconds into the round."),
    "hpDrop": _slider("INITIAL_SETUP", "Damage that ends setup", 1, 50, 1, "HP",
                      "Setup ends when the player loses at least this much health in one sample."),
    "waitWindow": _slider("WAITING", "Time to check before holding", 0.5, 5.0, 0.5, "s",
                          "The player counts as holding after staying nearly still for this long."),
    "waitEntryDisp": _slider("WAITING", "Still means moved less than", 10, 200, 10, "u",
                             "How little the player may move during that time to count as still."),
    "waitMaxRad": _slider("WAITING", "Leaves the spot at", 50, 500, 10, "u",
                          "Holding ends when the player is farther than this from where they started holding."),
    "rotCtShift": _slider("ROTATING", "Distance closed to the target site, at least", 100, 3000, 50, "u",
                          "Walking distance gained toward the target site from the farthest to the nearest point.",
                          "CT"),
    "rotCtProximity": _slider("ROTATING", "Start: distance to the site they leave, at most", 500, 5000, 100, "u",
                              "At the farthest point the CT must still be this close (walking) to the other site.", "CT"),
    "rotCtTarget": _slider("ROTATING", "End: distance to the target site, at most", 500, 5000, 100, "u",
                           "At the nearest point the CT must be this close (walking) to the target site.", "CT"),
    "rotTShift": _slider("ROTATING", "Distance closed to the target site, at least", 100, 3000, 50, "u",
                         "Walking distance gained toward the target site from the farthest to the nearest point.", "T"),
    "rotTProximity": _slider("ROTATING", "Start: distance to the site they leave, at most", 500, 5000, 100, "u",
                             "At the farthest point the T must still be this close (walking) to the other site.", "T"),
    "rotTTarget": _slider("ROTATING", "End: distance to the target site, at most", 500, 5000, 100, "u",
                          "At the nearest point the T must be this close (walking) to the target site.", "T"),
    "rotDistMinSpd": _slider("ROTATING", "Average speed, at least", 0, 300, 10, "u/s",
                             "Slower movement between the sites is not a rotation (both sides).", "Both sides"),
    "rushMinSpdT": _slider("RUSHING", "T average speed, at least", 0, 300, 5, "u/s",
                           "A T push must average at least this speed."),
    "rushMinSpdCt": _slider("RUSHING", "CT average speed, at least", 0, 300, 5, "u/s",
                            "A CT retake must average at least this speed."),
    "rushMinDuration": _slider("RUSHING", "Shortest rush", 0.1, 5.0, 0.1, "s",
                               "Fast movement shorter than this is not a rush."),
    "rushTargetStart": _choice("RUSHING", "Must start in", RUSHING_START_OPTIONS,
                               "Which side's region the push has to start from."),
    "rushTargetEnd": _choice("RUSHING", "Must end in", RUSHING_END_OPTIONS,
                             "Which side's region the push has to end in."),
    "lurkOffSiteMax": _slider("LURKING", "Walking distance to their site, at most", 0, 5000, 100, "u",
                              "The lone T must be this close to the site they are nearest to.",
                              "T before the plant"),
    "lurkMainSiteMin": _slider("LURKING", "Walking distance to the other site, at least", 0, 5000, 100, "u",
                               "The lone T must be at least this far from the site their team is at.",
                               "T before the plant"),
    "lurkPreplantThreshold": _slider("LURKING", "Distance to nearest teammate, at least", 0, 3000, 100, "u",
                                     "A straight-line gap to the closest teammate.", "T before the plant"),
    "lurkPostplantCloseK": _slider("LURKING", "Counts as near the bomb within", 0, 5000, 100, "u",
                                   "Walking distance that decides which Ts are near the planted bomb and which are far.",
                                   "T after the plant"),
    "lurkPostplantMinDist": _slider("LURKING", "Distance from the bomb, at least", 0, 5000, 100, "u",
                                    "The farthest T from the bomb lurks only if they are at least this far away.",
                                    "T after the plant"),
    "lurkCtThreshold": _slider("LURKING", "Distance to nearest teammate, at least", 0, 3000, 100, "u",
                               "A straight-line gap to the closest teammate.", "CT after the plant"),
    "lurkCtMaxPlantedDist": _slider("LURKING", "Walking distance to the bomb, at most", 500, 6000, 100, "u",
                                    "A CT farther from the bomb than this is not lurking, just lost.",
                                    "CT after the plant"),
    "contactMinHpDrop": _slider("CONTACT", "Smallest hit that counts", 1, 25, 1, "HP",
                                "Health plus armor lost (or dealt) in one hit by an enemy.", "Evidence"),
    "contactWindowBefore": _slider("CONTACT", "Contact starts before the event", 0.0, 2.0, 0.1, "s",
                                   "Time before the first sign of a fight that is also marked contact.", "Evidence"),
    "contactWindowAfter": _slider("CONTACT", "Contact lasts after the event", 0.5, 5.0, 0.25, "s",
                                  "Time after the last sign of a fight that is still marked contact.", "Evidence"),
    "contactIncludeSpotted": _toggle("CONTACT", "Being seen starts contact",
                                     "A living enemy sees the player (from the demo's spotted data).", "Evidence"),
    "contactIncludeSpotting": _toggle("CONTACT", "Seeing an enemy starts contact",
                                      "The player sees a living enemy, even if they are not seen back.", "Evidence"),
    "contactIncludeShots": _toggle("CONTACT", "Gunfire keeps contact going",
                                   "Shots extend a fight that other evidence started. They never start one.", "Evidence"),
    "contactIncludeSupport": _toggle("CONTACT", "Nearby teammates join the fight",
                                     "A player next to a teammate who is in direct contact is in contact too.", "Teammate support"),
    "contactSupportRadius": _slider("CONTACT", "Teammate counts as nearby within", 100, 1500, 50, "u",
                                    "Straight-line distance to the teammate in contact.", "Teammate support"),
    "contactSupportMaxDz": _slider("CONTACT", "and less height apart than", 50, 500, 25, "u",
                                   "Keeps players on other floors out of the fight.", "Teammate support"),
    "jigWindow": _slider("JIGGLE_PEEK", "Whole step fits in", 0.25, 3.0, 0.25, "s",
                         "The step out and back must be over within this time."),
    "jigMinAmp": _slider("JIGGLE_PEEK", "Steps out at least", 10, 200, 5, "u",
                         "How far from the starting point the player has to get."),
    "jigMaxReturn": _slider("JIGGLE_PEEK", "Back within", 5, 100, 5, "u",
                            "How close to the starting point the player has to end up."),
    "jigMaxYaw": _slider("JIGGLE_PEEK", "View turns at most", 5, 90, 5, "deg",
                         "A bigger turn means the player changed what they are looking at."),
    "jigMergeSecs": _slider("JIGGLE_PEEK", "Next peek within", 0, 5.0, 0.25, "s",
                            "Peeks this close together are one jiggle period; 0 keeps every peek separate.",
                            "One period"),
    "jigMergeRadius": _slider("JIGGLE_PEEK", "and starting within", 25, 400, 25, "u",
                              "The next peek must start this close to where the period started (same spot).",
                              "One period"),
    "crossMinSecs": _slider("CROSS_PUTTING", "Aim held for at least", 0.25, 5.0, 0.25, "s",
                            "Shorter holds are not counted."),
    "crossMaxSpeed": _slider("CROSS_PUTTING", "Moves slower than", 0, 100, 5, "u/s",
                             "The player has to stay nearly still."),
    "crossMaxYawDrift": _slider("CROSS_PUTTING", "View drifts at most", 1, 45, 1, "deg",
                                "How much the view may wander while the aim is held."),
    "crossAimOffset": _slider("CROSS_PUTTING", "Aim off the entry by at most", 5, 60, 1, "deg",
                              "Angle between the view and the line to the centre of the neighbouring region."),
    "afViewDist": _slider("ANTIFLASH_WAIT", "Whole view blocked closer than", 16, 300, 8, "u",
                          "Farthest wall or floor across the middle of the view (crosshair, left, right, up, down). "
                          "A crosshair on a corner with open space beside it is not blocked."),
    "afMaxSpeed": _slider("ANTIFLASH_WAIT", "Moves slower than", 0, 150, 5, "u/s",
                          "The player stays where they are while hiding the eyes."),
    "afMinSecs": _slider("ANTIFLASH_WAIT", "Holds it for at least", 0.25, 3.0, 0.25, "s",
                         "A view that only sweeps past a wall is shorter than this."),
    "holdFlashSpeed": _slider("HOLDING_FLASH", "Moves slower than", 0, 250, 5, "u/s",
                              "The player stands (nearly) still with the flash out."),
    "holdFlashSecs": _slider("HOLDING_FLASH", "Flash out for at least", 0.5, 8.0, 0.25, "s",
                             "Shorter holds are switching weapons, not waiting to pop a flash."),
    "boostMaxXy": _slider("BOOSTING", "Players closer than", 5, 64, 1, "u",
                          "Horizontal gap between the two players. Stacked players overlap."),
    "boostMinDz": _slider("BOOSTING", "Upper player higher by at least", 20, 100, 2, "u",
                          "Height difference between the two players."),
    "boostMaxDz": _slider("BOOSTING", "and at most", 40, 150, 2, "u",
                          "Rules out players on different floors or stairs."),
    "boostMinSecs": _slider("BOOSTING", "Stack lasts at least", 0.25, 3.0, 0.25, "s",
                            "Shorter overlaps are jumps or collisions, not a boost."),
    "boostBaseSpeed": _slider("BOOSTING", "Lower player moves slower than", 0, 200, 5, "u/s",
                              "The player underneath normally stands still."),
}


def param_ui_specs() -> list[dict]:
    """PARAM_UI as an ordered list for the page: each entry carries its key and its current config value."""
    current = globals()
    return [{"key": key, "constant": PARAM_MAP[key], **spec, "value": current[PARAM_MAP[key]]}
            for key, spec in PARAM_UI.items()]


def apply_param_overrides(params: dict | None) -> dict[str, object]:
    """Temporarily override config values from a parameter dict, returning originals."""
    originals: dict[str, object] = {}
    if not params:
        return originals
    current_module = globals()
    for js_key, cfg_key in PARAM_MAP.items():
        if js_key in params and cfg_key in current_module:
            orig = current_module[cfg_key]
            originals[cfg_key] = orig
            # Cast to original type (bool, int, float, str)
            val = params[js_key]
            if isinstance(orig, bool):
                current_module[cfg_key] = bool(val)
            elif isinstance(orig, int):
                current_module[cfg_key] = int(val)
            elif isinstance(orig, float):
                current_module[cfg_key] = float(val)
            else:
                current_module[cfg_key] = str(val)
    return originals


def restore_param_overrides(originals: dict[str, object]) -> None:
    """Restore previously overridden config values."""
    current_module = globals()
    for cfg_key, val in originals.items():
        current_module[cfg_key] = val


# ─────────────────────────── weapon short names ─────────────────────────────
# demoparser2 returns display names (e.g. "AK-47", "USP-S", "Glock-18")

WEAPON_SHORT = {
    # Pistols
    "Glock-18": "Glock",
    "USP-S": "USP",
    "P2000": "P2000",
    "P250": "P250",
    "Five-SeveN": "Five7",
    "Tec-9": "Tec9",
    "CZ75-Auto": "CZ75",
    "elite": "D. Berettas",
    "Desert Eagle": "Deagle",
    "Dual Berettas": "Duals",
    "R8 Revolver": "R8",
    # SMGs
    "MAC-10": "MAC10",
    "MP9": "MP9",
    "MP7": "MP7",
    "MP5-SD": "MP5",
    "UMP-45": "UMP",
    "P90": "P90",
    "PP-Bizon": "Bizon",
    # Rifles
    "FAMAS": "FAMAS",
    "Galil AR": "Galil",
    "M4A4": "M4A4",
    "M4A1-S": "M4A1S",
    "m4a1_silencer": "M4A1_S",
    "AK-47": "AK",
    "AUG": "AUG",
    "SG 553": "SG",
    "SSG 08": "Scout",
    "AWP": "AWP",
    "SCAR-20": "SCAR",
    "G3SG1": "G3SG1",
    # Heavies
    "Nova": "Nova",
    "XM1014": "XM",
    "Sawed-Off": "Sawed",
    "MAG-7": "MAG7",
    "M249": "M249",
    "Negev": "Negev",
    # Utility
    "High Explosive Grenade": "HE",
    "HE Grenade": "HE",
    "Flashbang": "Flash",
    "Smoke Grenade": "Smoke",
    "Incendiary Grenade": "Inc",
    "Molotov": "Molotov",
    "Decoy Grenade": "Decoy",
    "Zeus x27": "Zeus",
    # Special
    "C4 Explosive": "C4",
    # Knives (display names vary by skin)
    "Knife": "Knife",
    "Bayonet": "Knife",
    "Butterfly Knife": "Knife",
    "Karambit": "Knife",
    "M9 Bayonet": "Knife",
    "Ursus Knife": "Knife",
    "Navaja Knife": "Knife",
    "Stiletto Knife": "Knife",
    "Talon Knife": "Knife",
    "Flip Knife": "Knife",
    "Gut Knife": "Knife",
    "Falchion Knife": "Knife",
    "Bowie Knife": "Knife",
    "Shadow Daggers": "Knife",
    "Huntsman Knife": "Knife",
    "Classic Knife": "Knife",
    "Paracord Knife": "Knife",
    "Survival Knife": "Knife",
    "Nomad Knife": "Knife",
    "Skeleton Knife": "Knife",
    "Kukri Knife": "Knife",
}


# Held-weapon icon family by short name (as produced by WEAPON_SHORT); the radar draws one icon per kind.
WEAPON_KIND: dict[str, str] = {
    **{w: "pistol" for w in ("Glock", "USP", "P2000", "P250", "Five7", "Tec9", "CZ75", "Deagle", "R8", "Duals", "D. Berettas")},
    **{w: "smg" for w in ("MAC10", "MP9", "MP7", "MP5", "UMP", "P90", "Bizon")},
    **{w: "rifle" for w in ("FAMAS", "Galil", "M4A4", "M4A1S", "M4A1_S", "AK", "AUG", "SG")},
    **{w: "sniper" for w in ("Scout", "AWP", "SCAR", "G3SG1")},
    **{w: "shotgun" for w in ("Nova", "XM", "Sawed", "MAG7")},
    **{w: "mg" for w in ("M249", "Negev")},
    "Knife": "knife", "Zeus": "zeus", "C4": "c4",
    **{w: "grenade" for w in ("HE", "Flash", "Smoke", "Inc", "Molotov", "Decoy")},
}
# Game icon file (without .svg) per short weapon name. The replay embeds the ones it finds in ICONS_DIR (CS2's own
# equipment icons, Valve's art, committed from github.com/Juknum/counter-strike-icons, cs2/panorama/images/icons/
# equipment; keep the repo private); a weapon without a file is drawn from WEAPON_KIND's silhouettes.
ICONS_DIR = DATABASE_DIR / "icons" / "equipment"
REPLAY_STATE_CHIP_SEC: float = 3.0            # the replay shows a state's label this long after it begins
WEAPON_ICON_FILE: dict[str, str] = {
    "Glock": "glock", "USP": "usp_silencer", "P2000": "p2000", "P250": "p250", "Five7": "fiveseven", "Tec9": "tec9",
    "CZ75": "cz75a", "Deagle": "deagle", "R8": "revolver", "Duals": "elite", "D. Berettas": "elite",
    "MAC10": "mac10", "MP9": "mp9", "MP7": "mp7", "MP5": "mp5sd", "UMP": "ump45", "P90": "p90", "Bizon": "bizon",
    "FAMAS": "famas", "Galil": "galilar", "M4A4": "m4a1", "M4A1S": "m4a1_silencer", "M4A1_S": "m4a1_silencer",
    "AK": "ak47", "AUG": "aug", "SG": "sg556", "Scout": "ssg08", "AWP": "awp", "SCAR": "scar20", "G3SG1": "g3sg1",
    "Nova": "nova", "XM": "xm1014", "Sawed": "sawedoff", "MAG7": "mag7", "M249": "m249", "Negev": "negev",
    "HE": "hegrenade", "Flash": "flashbang", "Smoke": "smokegrenade", "Inc": "incgrenade", "Molotov": "molotov",
    "Decoy": "decoy", "Zeus": "taser", "C4": "c4", "Knife": "knife",
}
GEAR_ICON_FILE: dict[str, str] = {"armor": "armor", "helmet": "armor_helmet", "kit": "defuser"}   # team lists
UTIL_ICON_FILE: dict[str, str] = {   # radar grenades and the bomb, by utility type (the page's embedded set is the fallback)
    "smoke": "smokegrenade", "he": "hegrenade", "flash": "flashbang", "molotov": "molotov",
    "incendiary": "incgrenade", "decoy": "decoy", "c4": "c4",
}
# The app's symbols beyond the maps above (src/app/static/components/symbol.js): every grenade at once (the support's
# role, a player's grenades) and the bomb gone off (a round ended by the explosion); the defuse is GEAR's kit
SYMBOL_ICON_FILE: dict[str, str] = {"grenades": "grenadepack2", "exploded": "planted_c4"}
FIREARM_KINDS = ("pistol", "smg", "rifle", "sniper", "shotgun", "mg")   # WEAPON_KIND values that shoot bullets
# Held grenade (WEAPON_SHORT name) -> utility record type (molotov and incendiary are one type)
GRENADE_HELD_KIND: dict[str, str] = {"Smoke": "smoke", "HE": "he", "Flash": "flash", "Molotov": "molotov",
                                     "Inc": "molotov", "Decoy": "decoy"}

# ─────────────────────────── GAME rules (CS2 competitive; not tunable) ───────
GAME_ROUND_TIME_SEC: float = 115.0            # round timer (1:55)
GAME_RUN_SPEED_U: float = 215.0               # running speed with a rifle, units per second
GAME_LIFE_SEC: dict = {"smoke": 20.0, "molotov": 7.03, "flash": 0.0, "he": 0.0, "decoy": 15.0}  # when no expiry event
GAME_BOMB_SEC: float = 40.0                   # bomb timer after the plant
# CS2's grenade carry limits per kind (molotov = molotov or incendiary) and in all: the facts store drops an
# inventory sample over them as a read glitch (src/app/compute/facts_demo.py)
GAME_GRENADE_CARRY: dict = {"smoke": 1, "he": 1, "molotov": 1, "flash": 2, "decoy": 1}
GAME_GRENADE_CARRY_TOTAL: int = 4
GAME_DEFUSE_SEC: float = 10.0                 # defuse without a kit
GAME_DEFUSE_KIT_SEC: float = 5.0              # ... with one
GAME_GRENADE_DAMAGE: tuple = ("hegrenade", "inferno", "molotov", "incgrenade", "smokegrenade", "flashbang", "decoy")  # player_hurt weapons that are not gunfire
GAME_REG_ROUNDS: int = 24                     # regulation rounds (MR12); later rounds are overtime
GAME_OT_HALF_ROUNDS: int = 3                  # rounds per overtime half (MR3)
GAME_EYE_HEIGHT_U: float = 64.0               # eye above the feet, standing
GAME_EYE_HEIGHT_DUCK_U: float = 46.0          # ... crouched
GAME_DEFAULT_PISTOL_VALUE: int = 200          # the free pistol a player gets after a death (Glock, USP-S, P2000)
LOSS_BONUS_BASE: int = 1400                   # CS2 loss bonus: 1400 at the first level ...
LOSS_BONUS_STEP: int = 500                    # ... plus this per level ...
LOSS_BONUS_MAX: int = 3400                    # ... up to this (the counter itself keeps counting past 4)
LOSS_WIN_DROP: int = 1                        # a win takes the counter down this much ...
LOSS_WIN_DROP_AFTER_LOSS: int = 2             # ... or this much when the side lost the round before: the game's own
                                              # counter (t/ct_losing_streak) on 10 FUT demos, 387 of 392 rounds
ECON_FULL_BUY: dict = {"T": 22000, "CT": 23000}   # a team full buy (rifles, armour, grenades): the 10th percentile of
                                                  # full-buy equipment on 10 FUT Ancient demos (T 22,090, CT 22,720)
ECON_DECISIONS: dict = {                      # decision_<side> -> plain words for reports
    "pistol": "pistol round",
    "bonus": "bonus round after a won pistol",
    "full": "full buy",
    "force_full": "half buy with full-buy money",
    "force_save": "force, though saving would have given a full buy",
    "force_broken": "force: saving would not have given a full buy either",
    "force_last": "force on the half's last round",
    "eco_full": "save with full-buy money",
    "eco_save": "eco, to full buy next round",
    "eco_broken": "eco, still short of a full buy next round",
    "eco_last": "eco on the half's last round",
    "unknown": "unknown",
}

# ─────────────────────────── VIEWER (the coach page; not tunable) ───────────
VIEWER_LOADOUT_SEC: float = 3.0               # each round's kit is read this long after freeze end (buys done, no grenade out yet)
VIEWER_COARSE_HZ: int = SAMPLE_HZ // STEP_VIEWER_COARSE   # the overlays' track of every round: samples per second (from the clock)
BRIEF_TRACK_HZ: int = SAMPLE_HZ // STEP_BRIEF_TRACK       # the playback track (playmatch_tracks.py): samples per second (from the clock)
VIEWER_READ_MIN_N: int = 8                    # reads on fewer rounds are not listed
VIEWER_READ_LIFT: float = 0.15                # cues adding less than this over their own base rate are folded under "weaker"
VIEWER_SPOT_SHARE: float = 0.1                # utility view: a spot is labelled when this share of the rounds has a grenade there
VIEWER_PLANT_HIT_SEC: float = 1.5            # a hit read this close to the plant is the plant itself
VIEWER_DEFAULT_MIN_SEC: float = 3.0           # a commit earlier than this after freeze end is a hit from spawn (no default step)
VIEWER_PLAY_MIN_N: int = 4                    # plays seen fewer times are folded under the list
VIEWER_WHERE_MIN_SHARE: float = 0.1            # 'where they are' lists a player's places held in this share of the rounds
VIEWER_LINEUPS_DRAWN: int = 10              # a player's grenade spots drawn on the map (most used first)
VIEWER_STANDIN_ROUNDS: int = 5                # a non-roster player on the team's side this many rounds is shown as a stand-in

# ─────────────────────────── DEMO EXTRACTION (layer-2 data) ─────────────────
# Used once while parsing (src/parsing, src/events, src/data); changing one needs a cache rebuild.
ROUND_MAX_SEC: float = 170.0                  # longer freeze-end -> round-end gap = broken event pairing
ROUND_COUNTER_MAX_STALLS: int = 2             # rounds_played not rising on more consecutive rounds = a broken
                                              # counter (a restore or a knife round stalls it once or twice)
ECO_SNAPSHOT_FALLBACK_SEC: float = 10.0       # no freeze-end snapshot: best equipment value in the first N s
# The buy class (round_info.add_round_economy) is worked out on every load from the cached samples: no rebuild needed.
ECON_KIT_SEC: float = 3.0                     # each player's weapons, armour and money are read this long after freeze
                                              # end: guns dropped to teammates at freeze end are picked up by ~2 s
ECON_FULL_SHORT: int = 1                      # full buy: at most this many players without a primary weapon, and at most
                                              # this many without armour ...
ECON_FULL_RIFLES: dict = {"T": 3, "CT": 3}    # ... and at least this many rifles or snipers among them: two SMGs
                                              # beside three rifles, all armoured, is a full buy on either side
                                              # (Aurelio's call, 3 Nov: FUT's T round 3 vs MOUZ, IEM m1, read force at 4)
ECON_FORCE_SPEND: float = 0.7                 # not a full buy: spending this share of the team's cash or more is a force,
                                              # less is an eco (10 FUT demos: forces spent 0.7-1.0, saves 0-0.62)
ECON_CLASS_METHOD: str = "rules"              # "rules": the kit counts above; "value": the team's equipment against what
                                              # a full kit costs (ECON_VALUE_*); "player": how many players are bought
                                              # (ECON_PLAYER_*). Comparison: designs/buy_class_value.md
ECON_KIT_PRICE: dict = {                      # one player's full kit at CS2 prices: rifle (AK-47 2700 / M4A1-S 2900),
    "T": 2700 + 1000 + 1200 + GAME_DEFAULT_PISTOL_VALUE,         # kevlar + helmet 1000, the four grenades (smoke 300,
    "CT": 2900 + 1000 + 1300 + 400 + GAME_DEFAULT_PISTOL_VALUE,  # flash 200, HE 300, molotov 400 / incendiary 500),
}                                             # the CT defuse kit 400, the pistol: T 5100, CT 5800 (the per-player mode
                                              # of equipment on full buys in the 10 FUT demos: T 5000-5250, CT 5750)
ECON_VALUE_FULL: float = 0.56                 # "value": team equipment ECON_KIT_SEC after freeze end at this share of
                                              # five full kits or more is a full buy. The density minimum between the
                                              # force and full clusters, 412 non-pistol team-rounds of the 10 FUT demos
                                              # (both teams; Gaussian kernel 0.03-0.05 wide: 0.565-0.56; Otsu 0.605)
ECON_VALUE_ALLIN: float = 0.72                # "value", short of a full buy: equipment at this share of what the team
                                              # could have had (equipment + money kept) or more is a force, less an eco
                                              # (same rounds: none between 0.63 and 0.80; kernel minimum 0.72-0.735)
ECON_GUN_PRICE: dict = {                      # CS2 prices of the primary weapons (short names, WEAPON_SHORT)
    "AK": 2700, "M4A1S": 2900, "M4A1_S": 2900, "M4A4": 3100, "Galil": 1800, "FAMAS": 2050, "AUG": 3300, "SG": 3000,
    "AWP": 4750, "Scout": 1700, "SCAR": 5000, "G3SG1": 5000,
    "MAC10": 1050, "MP9": 1250, "MP7": 1500, "MP5": 1500, "UMP": 1200, "P90": 2350, "Bizon": 1400,
    "Nova": 1050, "XM": 2000, "Sawed": 1100, "MAG7": 1300, "M249": 5200, "Negev": 1700,
}
ECON_ARMOUR_PRICE: dict = {"kevlar": 650, "helmet": 1000}   # kevlar alone, kevlar and helmet
ECON_GUN_KIT: dict = {                        # "player": a rifle and kevlar + helmet, what a bought player's gun and
    "T": ECON_GUN_PRICE["AK"] + ECON_ARMOUR_PRICE["helmet"],       # armour are judged against (T 3700, CT 3900)
    "CT": ECON_GUN_PRICE["M4A1S"] + ECON_ARMOUR_PRICE["helmet"],
}
ECON_PLAYER_BOUGHT: float = 0.52              # "player": a player is bought when his primary weapon and armour reach
                                              # this share of ECON_GUN_KIT[side] (grenades and pistols never count).
                                              # The trough between kevlar-only SMGs (CT MP9 0.49) and helmeted ones
                                              # (T MAC-10 0.55, CT MP9 0.58): 2 of 2,060 non-pistol player-rounds of the
                                              # 10 FUT demos in 0.49-0.55, kernel 0.01 minimum 0.52. Only 0.50-0.55 is
                                              # stable: designs/buy_class_value.md
ECON_SMG_COUNTS_AS_BOUGHT: bool = True        # "player": an SMG (or shotgun, MG) past that line is a bought player;
                                              # False: only rifles and snipers are (calls 3 rifles + 2 SMGs a force)
UTIL_PROJECTILE_MATCH_TICKS: int = 3          # a grenade's flight track may end this many ticks before it pops
UTIL_RELEASE_CLAIM_TICKS: int = 32            # a flight's first row this far after a release still used it up
                                              # (it shows a few ticks late; drawing the next grenade of the
                                              # same kind takes longer than 0.5 s, so no earlier release fits)
UTIL_PROJECTILE_MATCH_U: float = 160.0        # a molotov track must end this close to where the fire starts
                                              # (measured: the fire lands up to 128 u below the last air point)
UTIL_TRACK_GAP_TICKS: int = 64                # a reused entity id with a gap this long is a new grenade
UTIL_TRACK_JUMP_U_PER_TICK: float = 64.0      # ... and so is one whose next row is further than this per tick
                                              # (a grenade flies at most ~1100 u/s = ~17 u/tick at 64 tick)
UTIL_AFTER_END_MAX_SEC: float = 7.0           # a grenade this long after a round's end belongs to no round: the
                                              # restart delay (mp_round_restart_delay) is 7 s, so later ticks fall in
                                              # a dropped round or the next round's warmup gap
WEAPON_HELD_LOOKBACK_SEC: float = 4.0         # last-resort thrower: held that grenade within N s of the throw
TRANSFER_BEFORE_TICKS: int = 96               # a pickup is a transfer when another player lost the item this many ticks before
TRANSFER_AFTER_TICKS: int = 2                  # ... (inventories compared then and this many ticks after the pickup)
TRANSFER_MAX_DIST_U: float = 600.0             # ... standing at most this far from the picker (a drop lands close)
BLIND_MIN_SEC: float = 0.5                    # a flash blind shorter than this is dropped (a flash seen from the side)
AREA_Z_TOL_U: float = 64.0                    # a position is inside a nav area if within this height of it
VIEW_RAY_RANGE_U: float = 300.0               # view rays are traced this far; must cover the afViewDist slider's maximum
VIEW_SURFACE_SPACING_U: float = 8.0           # the map's collision surface is sampled as points about this far apart
VIEW_RAY_STEP_U: float = 6.0                  # a ray hits where a surface point lies within one step of it
VIEW_SPREAD_YAW_DEG: float = 30.0             # the view is the crosshair ray plus rays this far left and right ...
VIEW_SPREAD_PITCH_DEG: float = 20.0           # ... and this far up and down (about 2/3 of CS2's 90 x 59 deg field of view)

# ─────────────────────────── FOG OF WAR (src/layer2_round/fog.py) ─────────────────────
# Footsteps come from the demo's player_sound events, whose radius for a step is 1100 (FOG_SOUND_RANGE_U["step"]
# matches). The shot and throw ranges are still placeholders until the table from CS2's sound event files arrives.
WALK_HOPS: int = 6                             # walking distance (src/data/walk.py): a straight shortcut may skip this many nav links
WALK_SHORTCUT_U: float = 600.0                 # ... and run at most this far
WALK_EYE_Z_U: tuple = (18.0, 48.0)             # ... clear of the collision mesh at these heights above the floor (knee, chest)
WALK_FLOOR_STEP_U: float = 24.0                # ... with floor under it every this many units
WALK_FLOOR_DROP_U: float = 40.0                # ... no more than this below the line's floor height (stairs, slopes)
WEAPON_EVENT_ALIASES: dict = {               # kill-feed weapon ids whose letters differ from the display name
    "m4a1_silencer": "m4a1s", "m4a1": "m4a4", "usp_silencer": "usps", "deagle": "deserteagle", "glock": "glock18",
    "hkp2000": "p2000", "elite": "dualberettas", "cz75a": "cz75auto", "taser": "zeusx27", "revolver": "r8revolver",
    "bizon": "ppbizon", "sg556": "sg553"}
FOG_STEP_SEC: float = STEP_FOG / SAMPLE_HZ    # the fog is updated every this many seconds (from the clock)
FOG_RUN_SPEED_U: float = 250.0                 # the wave's speed: the game's top running speed (knife), on walking distances
                                               # (src/data/walk.py; 340 was needed on the centre-to-centre graph, 1.21x long)
FOG_SILENT_SPEED_U: float = 135.0              # ... and within earshot of the side, where running would be heard: walking
                                               # (CONTROL_STEP_SPEED_U; designs/night_2026-11-03_findings.md has the test)
FOG_SCOUT_W: float = 0.5                       # the scouted fog (fog.scouted_belief, a second belief beside the fog, never in
                                               # it): weight of where scouting expects each enemy (his rounds in OTHER demos);
                                               # 0 = the scouted belief is the fog
FOG_SCOUT_FLOOR: float = 0.05                  # ... a region's weight never goes below this: scouting never rules a place out
FOG_SCOUT_BIN_SEC: float = 10.0                # ... his usual regions per this much round time
FOG_SCOUT_SMOOTH: float = 20.0                 # ... over all his rounds, smoothed by this many samples spread over every region
FOG_SCOUT_ROUND_SMOOTH: float = 20.0           # ... each past round smoothed toward all of them by this many samples
FOG_SCOUT_ROUTE_TAU: float = 0.5               # ... his role this round is uncertain: each past round weighs by how well it
                                               # matches where the side saw him so far, its log-likelihood times this (0 = off)
FOG_SCOUT_ROUTE_EVERY_SEC: float = 1.0         # ... one sighting counted per this many seconds of being in sight
FOG_SCOUT_ROLE_WEAPONS: tuple = ("AWP",)       # ... the AWPer's role: rounds he held one of these
FOG_SCOUT_ROLE_SEC: float = 1.0                # ... for at least this many seconds
FOG_SCOUT_ROLE_W: float = 2.0                  # ... once the side saw him with it, his AWP rounds weigh this many times more
                                              # Picked on 3 demos by log score (likelihood on the truth rewards overconfidence:
                                              # W = 1 scores best on it and worse than the fog on log score), checked on the other
                                              # 7, enemies with a scouted past: likelihood on the truth 14.92 to 16.66 %, top 1
                                              # 20.39 to 22.10 %, regions possible identical; the route adds about 0.15 points of
                                              # each, the AWP role nothing measurable
FOG_AGE_BANDS: tuple = (10.0, 30.0)            # where an unseen enemy is likely, by how long ago the wave could reach a spot: time
                                              # since he could be anywhere new (< 10 s, 10-30 s, more) ...
FOG_AGE_TABLE: tuple = ((0.08, 0.30, 1.43, 1.84, 1.53, 1.29, 1.06, 0.90, 1.08, 0.93),
                         (0.35, 0.64, 1.05, 1.08, 1.19, 1.21, 1.29, 1.19, 1.19, 0.75),
                         (0.55, 0.68, 0.67, 0.72, 0.72, 0.96, 1.18, 1.47, 1.56, 0.85))
                                              # ... per band, 10 weights over the share of that time the spot has been reachable
                                              # (0 = the wave's edge, at full sprint; 1 = since he was last pinned); () = off.
                                              # Measured on 3 FUT demos (where enemies stood against the even spread), checked on
                                              # the other 7: likelihood on the truth 14.77 to 15.24 %, top 1 19.95 to 20.70 %
FOG_PRESENCE_U: float = 400.0                  # floor this near a living player of the side counts as watched
FOG_SOUND_RANGE_U: dict = {"step": 1100.0, "shot": 3000.0, "throw": 800.0}   # heard within this distance: step and throw
                                              # are the demo's own player_sound radii (footstep 1100, grenade pulled 800);
                                              # gunfire makes no player_sound, its 3000 is still a placeholder
FOG_SOUND_W: dict = {"step": 0.3, "shot": 0.75, "throw": 0.3, "killer": 0.9}  # how much of his likelihood a cue moves
FOG_CHAOS_W: float = 1.0                       # footsteps heard only by ears with a shot near them count this much (off:
                                               # any masking lowered the likelihood on the truth held out, findings 11-03)
FOG_CHAOS_SEC: float = 1.0                     # a shot this recent ...
FOG_CHAOS_RADIUS_U: float = 1000.0             # ... and this near the listener drowns footsteps
FOG_CUE_EVERY_SEC: float = 1.0                 # a running player makes one footstep cue at most this often
SIDE_MAP_LABELS: tuple = ("ours", "enemy", "contested", "likely enemy", "maybe enemy", "safe", "open")
                                              # each side's map (layer2_round/side_map.py): its own players are exact,
                                              # the enemies are what the fog gives it
SIDE_MAP_STYLE: dict = {"ours": ("own", 0.35), "enemy": ("enemy", 0.6), "contested": ("red", 0.5),
                         "likely enemy": ("enemy", 0.35), "maybe enemy": ("enemy", 0.12), "safe": ("own", 0.12),
                         "open": ("dark", 0.45)}   # the replay's T map / CT map: whose colour and how strong
DRAFT_SAMPLE_TICKS: int = 32                   # region drafts from demos (tools/draft_regions.py): a sample every this many ticks
DRAFT_CELL_U: float = 64.0                     # ... the floor cut into cells this wide ...
DRAFT_FLOOR_U: float = 160.0                   # ... and into height bands this tall (two floors of Nuke are different cells)
DRAFT_MIN_CELLS: int = 4                       # ... a piece of one place name smaller than this many cells is dropped
DRAFT_Z_PCT: float = 2.0                       # ... a region's height range: its samples' 2nd to 98th percentile ...
DRAFT_Z_MARGIN_U: float = 40.0                 # ... widened by this
GAPS_MIN_SAMPLES: int = 40                     # the report's gaps (layer3_reads/gaps.py): a region and time with an enemy
GAPS_MIN_ROUNDS: int = 3                       # ... in this many fog samples and surprised in this many rounds ...
GAPS_MIN_SHARE: float = 0.5                    # ... where at least this share of the enemy's time there was a surprise
GAPS_TOP: int = 6                              # ... the most surprising this many, per side
GAPS_KILL_SEC: float = 5.0                     # ... and whether the surprising side killed within this long of it
GAPS_WATCH_GAP: float = 0.2                    # ... an area their CTs watch at least this much less than the other teams' ...
GAPS_WATCH_Q: float = 0.1                      # ... at this false-discovery rate (Mann-Whitney over rounds, BH over cells) ...
GAPS_WATCH_MIN_ROUNDS: int = 8                 # ... with this many rounds on each side of the comparison
GAPS_FROM_SEC: float = 30.0                    # ... from this round second: before it every player walks to his spot, and the
                                              # fog cannot know whose spot is A (every round, T's map: CTs on A at 0:06);
                                              # 15 s left the walk in: 51-58 % of the 0:15-0:30 surprises (gaps.py)
SIDE_MAP_PIN: float = 0.9                      # an enemy is known in a region when the fog gives it this much of him
SIDE_MAP_LIKELY: float = 0.5                   # ... likely there when the enemies' likelihood over it reaches this
SIDE_MAP_EXPECT: float = 0.8                  # an enemy is a surprise where he really is when the regions the side gave
                                              # him more likelihood already hold this much of it (outside its 80 % guess)
SIDE_MAP_BIN_SEC: float = 15.0                 # surprises are counted per region and this much round time
SIDE_MAP_BINS: int = 12                        # ... over this many bins (the last one takes the rest of the round)
SIDE_MAP_HABIT_FLOOR: float = 0.02            # the usual game weighs the fog by the share of enemies that stood there, plus this
SIDE_MAP_HABIT_W: float = 0.75                 # ... and how far the habit replaces the fog's floor prior (1 = all the way): best log
                                              # score on 3 demos, checked on the other 7 (day findings)
FOG_CHECK_MOMENTS: int = 20                    # the validation: moments drawn over the demos (quiet, fakes, executes)
FOG_CHECK_QUIET_SEC: float = 35.0              # a quiet default is read at this round second (no kill, no site entered yet)
FOG_CHECK_EXECUTE_MIN_SEC: float = 25.0        # an execute counts when the first T walks onto a site this late or later
FOG_CHECK_EXECUTE_LEAD_SEC: float = 4.0        # ... and is read this long before he does
FOG_CHECK_FAKE_AFTER_SEC: float = 2.0          # a fake is read this long after its second grenade lands on the other site
FOG_CHECK_WATCH_SEC: float = 3.0               # the analyst is told the regions the CTs looked at in this last stretch
FOG_CHECK_SEEN_MAX: int = 20                   # at most this many of the latest sightings ...
FOG_CHECK_SOUNDS_MAX: int = 25                 # ... and sounds are listed per moment

# ─────────────────────────── TELL ENGINE (src/layer3_reads/) ───────────────────────
TELLS_ROSTER_MIN: int = 3                      # a round is the team's T round when this many of its players play T
TELLS_HELD: dict = {"Smoke Grenade": "smoke", "Molotov": "molotov", "Incendiary Grenade": "molotov",
                    "Flashbang": "flash", "High Explosive Grenade": "he", "AWP": "awp", "C4 Explosive": "bomb"}  # in hand, seen
TELLS_MOMENT_SEC: float = 5.0                  # the baseline learns from a moment every this many seconds of their rounds
TELLS_CLASSES: tuple = ("push", "fight", "rotate", "lurk", "plant")   # what the open search predicts (a grenade is a cue,
                                                                      # never an outcome: nobody defends against one)
TELLS_LEAD_SEC: dict = {"push": 0.0, "fight": 2.0, "rotate": 0.0, "lurk": 0.0, "plant": 8.0}    # the next event counts
                                               # from this long after the cue (a fight under way, a plant already decided)
TELLS_HORIZON_SEC: dict = {"push": 30.0, "fight": 25.0, "rotate": 30.0, "lurk": 40.0, "plant": 45.0}   # ... up to this
                                               # long after it: later is a new phase of the round, not what the cue said
TELLS_FRESH_SEC: float = 10.0                  # a cue counts as fresh (the CTs have it in mind) this long after it happens
TELLS_NEAR_SEC: float = 5.0                    # another cue up to this long after it goes with it (execute grenades land in
                                               # any order within a few seconds)
TELLS_BASELINE_L2: float = 0.01               # penalty of the CTs'-knowledge baseline model (softmax regression)
TELLS_ROOT_MAX_P: float = 0.2                  # a cue's direction is kept when its p is below this
TELLS_JUDGE_MIN_ROUNDS: int = 8                # a cue needs this many rounds to be searched (a p on fewer takes too few values)
TELLS_MIN_HITS: int = 3                        # a "goes there" tell needs this many rounds that went there
TELLS_SPLIT_MIN_ROWS: int = 5                  # an exception (reads and search) needs this many rounds in it and outside it
TELLS_SPLIT_GAP: float = 0.3                   # ... and this big a difference in how often the answer comes
TELLS_SPLIT_ALPHA: float = 0.05                # ... and Fisher's p below this over the conditions tried (Bonferroni)
TELLS_LEAD_Q: float = 0.2                      # the page lists a tell as a lead to check up to this false-discovery rate
TELLS_WORKERS: int = 2                         # processes the null searches are spread over
TELLS_NULL_RUNS: int = 250                     # shuffled searches behind each chance and false-discovery rate
# Reads (src/layer3_reads/tells/reads.py): fixed coach questions, answered for the team and for the other teams of the same matches
TELLS_READ_KINDS: tuple = ("smoke", "molotov", "flash")   # grenades a read can start from
TELLS_READ_MIN_ROUNDS: int = 5                 # a read is answered with at least this many of the team's rounds
TELLS_READ_SOLID_ROUNDS: int = 8               # fewer rounds than this: the page marks the read "few rounds"
TELLS_READ_MAP_MIN: int = 2                    # a match counts toward "holds in k of m maps" with this many of the read's rounds
TELLS_READ_EARLY_SEC: float = 30.0             # a cue this early (1:25 on the clock) is "early" in the exception menu
TELLS_READ_LATE_SEC: float = 65.0              # the swing question asks at this second (0:50 on the clock)
TELLS_READ_FIELD_Q: float = 0.1                # team vs the other teams: false-discovery rate over the reads compared
TELLS_READ_FIELD_GAP: float = 0.15             # ... and at least this big a difference to say "unlike other teams"
TELLS_READ_DRAWS: int = 20000                  # posterior draws behind each team-vs-field comparison
TELLS_READ_PRIOR_CLIP: tuple = (0.02, 0.98)    # a read's base rate is kept inside this before shrinking (a rate of 0 or 1 has no prior)

# ─────────────────────────── AREA CONTROL (src/data/visibility.py, src/data/control.py) ──
# Who can shoot into each area, who can reach it first and what each side knows, at every sample.
# Geometry (the first three) is cached per map; the rest is applied per sample. Starting values, checked
# on real kills (designs/area_control_design.md).
CONTROL_GRID_U: float = 48.0                  # the floor is sampled as points this far apart inside each nav area
CONTROL_BODY_HEIGHT_U: float = 40.0           # a body is seen at eye height or at this height (crouched chest)
CONTROL_SIGHT_MAX_U: float = 6000.0           # sightlines longer than this are not traced (beyond any duel on a map)
CONTROL_Z_WEIGHT: float = 3.0                 # placing a player on a floor point, height counts this much more (same level)
CONTROL_NEAR_POINTS: int = 4                  # his sightlines are traced to what the floor points around him see
CONTROL_WEAPON_RANGE_U: dict = {              # kind -> (full threat up to, no threat beyond), game units
    "sniper": (6000.0, 6000.0), "rifle": (1800.0, 3600.0), "mg": (1500.0, 3000.0),
    "smg": (900.0, 2000.0), "pistol": (700.0, 1600.0), "shotgun": (250.0, 700.0)}
CONTROL_SWITCH_W: float = 0.6                 # holding a knife, grenade or the bomb: his last gun, at this weight
CONTROL_FIRST_GUN_SEC: float = 15.0           # before he draws a gun, the one he first draws if within this long (bought)
CONTROL_FOV_DEG: float = 50.0                 # half-angle he covers without turning (CS2 shows ~106 deg wide)
CONTROL_TURN_W: float = 0.1                   # threat behind him (180 deg), falling linearly from the edge of the view;
                                              # below CONTROL_HELD, so an angle he is not facing is not held
CONTROL_RUN_SPEED_U: float = 160.0            # moving faster than this: shots are inaccurate ...
CONTROL_RUN_W: float = 0.6                    # ... threat at this weight
CONTROL_SMOKE_RADIUS_U: float = 144.0         # a smoke blocks sight within this radius of its centre ...
CONTROL_SMOKE_LIFT_U: float = 40.0            # ... a centre this far above where it went off ...
CONTROL_SMOKE_BLOOM_SEC: float = 0.5          # ... from this long after it went off until it fades (on 731 kills with a
                                              # smoke up: blocks 54 of the 84 the game marks as through smoke, 30 of 647 others)
CONTROL_BLIND_SHARE: float = 0.3              # a flashed player is out for this first share of his blind time (the game
                                              # flags a killer as blind mostly in the first quarter of it)
CONTROL_FIRE_RADIUS_U: float = 128.0          # a molotov's fire covers the floor within this radius ...
CONTROL_FIRE_HEIGHT_U: float = 64.0           # ... and this far above or below where it burns
CONTROL_HELD: float = 0.15                    # an area is held by fire when a side's mean threat over it reaches this
                                              # (800 kills: the victim's area held by the killer's side 81 %, his
                                              # teammates' other areas 14 %; at 0.35: 60 % and 8 %)
CONTROL_BLOCK: float = 0.9                    # a nav area under this much mean enemy threat cannot be walked through ...
CONTROL_CROSS_SLOW: float = 3.0               # ... under less, crossing it is (1 + this x threat) times slower
CONTROL_GROUND_HORIZON_SEC: float = 4.0       # ground only where the side can be within this long (a coach review: far
                                              # spawns and empty corners read as control otherwise)
CONTROL_REACH_MARGIN_SEC: float = 1.0         # reaching an area this much sooner than the enemy makes it territory
CONTROL_TERRITORY_SHARE: float = 0.5          # ... when this share of its floor is one side's
CONTROL_DENY_SHARE: float = 0.5               # this share of an area's floor on fire: denied to both
CONTROL_MEMORY_SEC: float = 20.0              # an area a side held stays its ground this long unless challenged
CONTROL_SEALED: bool = True                   # an area nobody holds, whose every way in is one side's, is that side's ground
CONTROL_SEAL_MIN_HELD: int = 1                # ... when at least this many of its neighbours are held (not only ground)
CONTROL_DEFAULT_SEC: float = 20.0             # an area keeps its editor side's ground (affinity) where the engine says none, until the other side takes it, at most this long
CONTROL_MEMORY_SEED_SEC: float = 1.0          # ... once the side held it this long (a glimpse leaves no memory)
CONTROL_MIN_RUN_SEC: float = 0.5              # a label shorter than this keeps the one before it (no flicker)
CONTROL_CHECK_FROM_SEC: float = 8.0           # src/tools/control_check.py draws moments from this long after freeze end ...
CONTROL_CHECK_PER_ROUND: int = 3              # ... this many candidates per round
CONTROL_SCOUT_AT_SEC: float = 20.0            # the scouting report's map control moment: 20 s after freeze end (1:35)
CONTROL_CAUSE_AFTER_SEC: float = 0.25         # a cause may come this long after a change (the label lags a kill by a sample)
CONTROL_CHECK_LAST_SEC: float = 2.0           # src/tools/control_check.py: no moment in the last seconds of a round ...
CONTROL_CHECK_MIN_ROUND_SEC: float = 13.0     # ... nor from a round shorter than this
CONTROL_CHANGE_MIN_SEC: float = 2.0           # the replay lists a change of hands only when the new holder keeps it this long
CONTROL_SEEN_SEC: float = 5.0                 # a side knows an area it saw or heard within this long ...
CONTROL_KNOWN_SHARE: float = 0.5              # ... the replay's T info / CT info shows an area as seen from this share of it
CONTROL_STEP_SPEED_U: float = 135.0           # moving faster than this makes footsteps (walking and crouching do not) ...
CONTROL_STEP_HEAR_U: float = 1000.0           # ... heard by an enemy this close
CONTROL_SHOT_SEC: float = 0.5                 # a shot is heard for this long ...
CONTROL_SHOT_HEAR_U: float = 3000.0           # ... by an enemy this close
CONTROL_HEARD_RADIUS_U: float = 150.0         # a sound tells a side the floor within this radius of the player
# One label per area and sample (codes = positions): held = a player in it or a side's fire over it; ground = nobody
# covers it but only that side can get there first (every way in is held, or it is that much closer); contested =
# both sides; fire = a molotov burns most of it.
CONTROL_LABELS: tuple = ("none", "T", "CT", "T ground", "CT ground", "contested", "fire")
# contested is a light grey, not red: red would read as the T side's vermilion; fire is the molotov's orange
CONTROL_COLORS: dict = {"none": "#00000000", "T": SIDE_COLORS["T"] + "cc", "CT": SIDE_COLORS["CT"] + "cc",
                        "T ground": SIDE_COLORS["T"] + "55", "CT ground": SIDE_COLORS["CT"] + "55",
                        "contested": "#e6e8ebcc", "fire": "#ff9a1faa"}

# ─────────────────────────── TACTICS (team tactical patterns, src/layer2_plays) ──
# Layer above the macrostates: learns a team's T-side playbook (utility set plays, shapes) across
# many rounds and reads each round against it. Every value is a starting GUESS to be calibrated on
# real demos (src/layer2_round/README.md, "Calibration").

TACTICS_SAMPLE_HZ: int = SAMPLE_HZ // STEP_TACTICS    # positions are thinned from the clock to this rate
POS_MIN_LEG_SEC: float = 2.0                  # a route's leg shorter than this is passing through (src/layer2_round/positions.py)
SETUP_TIMES: tuple = (15.0, 30.0, 45.0)       # setups are read at these round seconds (src/layer3_reads/setups.py) ...
SETUP_CUT_MOVES: float = 4.0                  # ... rounds whose five positions are at most this many moves apart are one setup ...
SETUP_MIN_ROUNDS: int = 3                     # ... and a setup needs this many rounds
SETUP_MIN_ALIVE: int = 4                      # ... read only in rounds with this many of the side alive at that moment
SETUP_REPORT_TOP: int = 3                     # the report shows this many setups per side and moment
TACTICS_ROSTER_MIN_OVERLAP: int = 3           # players in common that identify the same team across demos

# Utility lineups: grenades that land (and were thrown) close together are one lineup ("token").
TACTICS_LINEUP_LAND_EPS: dict = {"smoke": 150.0, "molotov": 200.0, "flash": 400.0, "he": 300.0}  # mean spread
TACTICS_LINEUP_THROW_WEIGHT: float = 0.5      # throw-spot distance counts half as much as landing distance
TACTICS_LINEUP_MIN_ROUNDS: int = 3            # a lineup becomes a token only if thrown in this many rounds
TACTICS_KIND_WEIGHT: dict = {"smoke": 1.0, "molotov": 0.8, "flash": 0.5, "he": 0.3}  # weight in set similarity

# Set plays: tokens thrown close together on purpose, found without any anchor.
TACTICS_PAIR_WINDOW_SEC: float = 15.0         # grenades within this many seconds of a burst's first throw
TACTICS_PAIR_MIN_ROUNDS: int = 3              # a pair must be thrown together in at least this many rounds
TACTICS_PAIR_MIN_CONDITIONAL: float = 0.5     # ... and each token must come with the other this often
TACTICS_PAIR_MAX_PVALUE: float = 0.05         # ... and more often than chance (hypergeometric test) ...
TACTICS_PAIR_ALWAYS_SHARE: float = 0.8        # ... or each comes with the other this often (a pair thrown together in
                                              # every round cannot beat chance: the test gives p = 1 at 12 of 12)
TACTICS_SET_LINK_JACCARD: float = 0.4         # bursts at least this similar (average linkage) are one set play
TACTICS_SET_CORE_SHARE: float = 0.6           # token is in the core if present in this share of the set's bursts
TACTICS_SET_MATCH_SHARE: float = 0.66         # a round runs the set if it threw this share of the core
TACTICS_SET_MIN_TOKENS: int = 2               # a set needs at least this many tokens (and a match this many throws)
TACTICS_SET_MIN_ROUNDS: int = 3               # a set must be seen in at least this many rounds
TACTICS_SET_MERGE_JACCARD: float = 0.75       # two found sets with cores this similar are one set

# Shapes and variants: tolerance is counted in region-to-region moves along the connections graph.
TACTICS_MOVE_CAP: int = 3                     # one player counts at most this many hops in a shape distance
TACTICS_VARIANT_CUT_MOVES: float = 2.0        # shapes closer than this (average linkage) are one variant
TACTICS_VARIANT_MIN_ROUNDS: int = 3           # smaller groups join the nearest big one (if there is one)
TACTICS_PROFILE_WINDOW_SEC: float = 60.0      # position profile of rounds without a set play: first N seconds
TACTICS_PROFILE_CUT: float = 0.8              # profiles closer than this (earth mover's hops) are one type
TACTICS_PROFILE_UNITS: int = 20               # profiles are compared in 1/N units of mass
TACTICS_MIN_DEMOS: int = 2                    # a staging template needs rounds from this many demos (one match is one opponent)
TACTICS_POST_PLANT_SETTLE_DELAY_SEC: float = 5.0   # post-plant positions are read this long after the plant (the planter moves off)

# Round reading:
TACTICS_DEAD_PRESENCE_SEC: float = 3.0        # a dead player still counts where he died for this long
TACTICS_COMMIT_MIN_SEC: float = 3.0           # a hold = the group's site distance barely changing for this long
TACTICS_CAUSE_WINDOW_SEC: float = 8.0         # an event this soon before a change is reported as "after ..."

# Layer 2 (designs/coravela_layer2_utility_position_design.md). Site zones:
TACTICS_STAGE_HOPS: int = 2                   # staging = regions up to this many steps before a T entrance ...
TACTICS_STAGE_CT_CLEAR_HOPS: int = 2          # ... and at least this many steps from CT spawn
# Position stillness and NavMesh distance smoothing:
TACTICS_STILL_WINDOW_SEC: float = 0.5         # "still" = moved at most TACTICS_STILL_DISP_U over this window
TACTICS_STILL_DISP_U: float = 12.0
TACTICS_PREP_MIN_SEC: float = 1.0             # still at the throw spot this long before the release = lineup prep, else a quick throw
TACTICS_NAVD_SMOOTH_SEC: float = 0.5          # running median of each player's site distance before differencing
TACTICS_RISE_U: float = 150.0                 # a push: the group gets this much nearer to the site ...
TACTICS_HOLD_SPEED_U: float = 45.0            # a hold: the group's site distance changes slower than this (u/s)
# Who counts, and how many make a group (design section 3):
TACTICS_PRESENT_GAP_SEC: float = 0.3          # a player is present when a sample of him exists this close
TACTICS_NEED_SHARE: float = 0.6               # need = this share of the living Ts (rounded up) ...
TACTICS_NEED_MIN: int = 2                     # ... at least this many (one player never makes a presence hit) ...
TACTICS_NEED_MAX: int = 3                     # ... at most this many (also: d3 = the 3rd nearest player)
TACTICS_NEED_SITE_DELTA: int = 1              # on the site proper one fewer is enough (the last may be at the door)
TACTICS_CONTACT_MIN_PRES: int = 2             # bodies for a site fight, a pressure, a door arrival
# Site states (control / pressure / hit) and episodes:
TACTICS_RISE_WINDOW_SEC: float = 3.0          # a push is measured over this window
TACTICS_HIT_MIN_SEC: float = 2.0              # shorter is a peek, not a hit
TACTICS_HIT_MERGE_SEC: float = 4.0            # hits this close are one hit (re-entry after a smoke)
TACTICS_HIT_REFORM_SEC: float = 40.0          # same-site hits this close are one attempt ("re-hit")
TACTICS_CONTROL_MIN_SEC: float = 4.0          # entrance presence this long without a hit = control
TACTICS_CONTACT_PAD_SEC: float = 2.0          # a damage / kill record counts as contact for this long
TACTICS_DOOR_LOOKBACK_SEC: float = 15.0       # how far back a hit's door arrival and entry path are searched
TACTICS_W_SET: float = 2.0                    # primary attempt score: a full set play weighs like two bodies ...
TACTICS_W_BOMB: float = 2.0                   # ... the bomb like two ...
TACTICS_W_PLANT: float = 3.0                  # ... a plant like three
# Commit, rush, pace:
TACTICS_UNSHIFT_SPEED_U: float = 120.0        # no hold: the final approach = site distance falling faster than this
TACTICS_UNSHIFT_MIN_SEC: float = 1.0          # ... over windows this long (read backwards from the hit)
TACTICS_APPROACH_GAP_SEC: float = 2.0         # pauses allowed inside that approach
TACTICS_RUSH_FACTOR: float = 1.6              # rush: on site before this x (T spawn distance / run speed) ...
TACTICS_RUSH_MAX_UTIL: int = 1                # ... with at most this many smokes / molotovs landed
TACTICS_PRE_WINDOW_START_SEC: float = 10.0    # spawn exit done: roles and commit read from here
TACTICS_PACE_PRINT_SEC: float = 10.0          # pace printed when the hit is this far from the team median
TACTICS_LAG_SLACK_SEC: float = 5.0            # a set belongs to a hit landing up to this long after it
TACTICS_PROVISIONAL_STAPLE_SHARE: float = 0.8   # a lineup thrown in this share of rounds is a staple (no site vote)
TACTICS_STAPLE_MIN_ELIGIBLE: int = 60          # decided staples (site independence) need this many buy rounds with an attempt
TACTICS_STAPLE_SITE_DELTA_UB: float = 0.25     # ... the interval of P(token | A) - P(token | B) lies within +- this ...
TACTICS_STAPLE_CI_Z: float = 1.645             # ... at 90 % (two-sided) ...
TACTICS_STAPLE_DECOUPLE_SEC: float = 20.0      # ... and the token is thrown this far from the commit (median), unlike execute smokes
# Prior presence at the other site, "loud", mid, "after X":
FAKE_TEAM_MIN: int = 3                        # a fake with this many players at the other site is a whole-team fake, one or two a lurker fake
FAKE_MIN_SEC: float = 2.0                     # ... a player counts at a site after this long in its staging / entrances
TACTICS_PRIOR_MIN_SEC: float = 4.0            # a staging stay this long counts as a prior position
TACTICS_PRIOR_LOUD_MIN_SEC: float = 2.0       # ... or this long when it was loud
TACTICS_LOUD_MIN_PLAYERS: int = 2             # loud: this many running inside the other site's entrance ...
TACTICS_LOUD_SPEED_SHARE: float = 0.8         # ... at this share of run speed ...
TACTICS_LOUD_ARRIVAL_SEC: float = 3.0         # ... who were already there this long before (not the arrival run)
TACTICS_LOUD_MIN_SHOTS: int = 3               # or this many shots from there ...
TACTICS_LOUD_SHOT_WINDOW_SEC: float = 3.0     # ... within this window with nobody hit or seen
TACTICS_CAUSE_MIN_DAMAGE: float = 20.0        # damage worth reporting as "after X"
TACTICS_MID_FIGHT_GAP_SEC: float = 10.0       # mid kills / deaths this close are one fight ...
TACTICS_MID_FIGHT_MIN_EVENTS: int = 2         # ... printed when it has this many
TACTICS_BOMB_DROP_HOPS: int = 1               # a dropped bomb counts in its region and regions this close
# Roles:
TACTICS_ENTRY_PAD_SEC: float = 2.0            # a site entry this close to the first door duel wins "entry"
TACTICS_TRADE_SEC: float = 3.0                # a kill on the entry's killer this soon is a trade
TACTICS_TRADE_NEAR_U: float = 1000.0          # a death is tradeable when a living teammate is this close in travel (region
                                              # to region, NavMesh): about TACTICS_TRADE_SEC of running at 250 u/s plus a peek,
                                              # set by that reasoning, not fitted on the rounds it is reported on
TACTICS_LURK_SEP_NAV_U: float = 900.0         # lurker: this far (travel) from the pack and from other loners ...
TACTICS_LURK_MIN_SEC: float = 8.0             # ... for this long in total ...
TACTICS_LURK_MIN_ALIVE: int = 3               # ... while this many Ts are alive
TACTICS_LURK_MAX: int = 2                     # at most this many lurkers per round
TACTICS_OTHER_SITE_MIN_SHARE: float = 0.5     # "<O> player": this share of the pre-commit time at the other site ...
TACTICS_OTHER_SITE_SEP_SHARE: float = 0.5     # ... and this share far (LURK_SEP_NAV_U) from the pack
TACTICS_OTHER_SITE_MAX_NAMED: int = 2         # more players than this are counted, not named
# Round reading and wording:
TACTICS_SAVE_MIN_ALIVE: int = 2               # no site hit: a save leaves this many alive ...
TACTICS_SAVE_QUIET_SEC: float = 20.0          # ... with no contact in the last N s
TACTICS_CONTACT_PLAY_SEC: float = 3.0         # first smoke this close before the hit (or after first contact) = contact play
TACTICS_PREFIX_MAX: int = 2                   # items printed before the main clause
TACTICS_UTIL_PRINT_EXTRA: int = 2             # smokes / molotovs printed besides the set's grenades
TACTICS_PUSH_PRINT_MAX: int = 2               # T pushes (pushes.story lines) printed per round, most players first
TACTICS_LINE_MAX_CHARS: int = 240             # longer lines drop details (extra grenades first)
# Plays (src/layer3_reads/plays.py): recurring attempts matched on utility, commit positions and the order of areas taken.
TACTICS_PLAY_W_UTILITY: float = 0.4           # weight of the recurring lineups thrown in the attempt ...
TACTICS_PLAY_W_POSITIONS: float = 0.4         # ... of where the players stood at the commit ...
TACTICS_PLAY_W_PHASES: float = 0.2            # ... and of the order of areas taken before it
TACTICS_PLAY_CUT: float = 0.4                 # attempts closer than this (average linkage) are one play
TACTICS_PLAY_LANE_COST: float = 0.25          # two commit regions of one lane (Lower T and Ramp both feed Ramp) cost this ...
TACTICS_PLAY_POS_SCALE_U: float = 1500.0      # ... other pairs their travel distance over this (at most 1)
TACTICS_PLAY_OTHER_LANE_COST: float = 0.75    # two regions of different lanes (Cave vs Ramp) cost at least this
TACTICS_PLAY_FIRST_IGNORE: tuple = ("position", "contact")   # prior grades that do not make "A first" a different play
TACTICS_PLAY_MIN_ROUNDS: int = 3              # a play needs this many rounds (and TACTICS_MIN_DEMOS demos)
TACTICS_FOLD_NAME_SHARE: float = 0.5          # leave-one-out: a fold play / template takes the name of the full one holding this share of its rounds
# Strats (src/layer3_reads/strats.py): the scouting report's plays, grouped by what the five DO (fake, rush, tempo, the
# lane they enter by), described by who stands where, mid control, lurks and timings; grenades are evidence, never the key.
# The two hit times were read off FUT's 54 T rounds on Ancient, grouped by a coach and an analyst: re-check per map.
TACTICS_UTIL_LATE_SEC: float = 20.0          # no plant: a grenade this long after the hit is the fight after it, not the execute
TACTICS_UTIL_SHOW_SHARE: float = 0.25        # a play's grenade shows in its list when thrown in this share of its rounds (the rest fold)
TACTICS_UTIL_DEFAULT_SHARE: float = 0.4      # a setup grenade thrown in this share of ALL their rounds is their default, listed once
TACTICS_UTIL_DRAW: int = 10                   # a play's map draws this many of its grenade groups (the most thrown)
TACTICS_UTIL_BLIND_SEC: float = 1.0           # a flash blinded a CT when he stayed blind this long (shorter = a miss)
TACTICS_STRAT_FAST_HIT_SEC: float = 28.0      # site hit this soon after freeze end (clock 1:27) = a fast execute ...
TACTICS_STRAT_LATE_HIT_SEC: float = 48.0      # ... later than this (clock 1:07) = a slow / late take; between = a default
TACTICS_STRAT_RUSH_MAX_EXEC: int = 2          # a fast hit with at most this many execute grenades is a rush
TACTICS_STRAT_MIN_ROUNDS: int = 2             # a strat needs this many rounds; fewer is a one-off
TACTICS_STRAT_SCRAMBLE_MEN: int = 2           # this many Ts alive or fewer at the commit: a scramble, never grouped into a play
TACTICS_STRAT_UNEVEN_GAP: int = 2             # a man gap this big at the commit keeps the round in its play but out of its win rate
TACTICS_STRAT_SHOW_SHARE: float = 0.5         # a player's spot, a lurk or a grenade is printed for a strat from this share of its rounds
TACTICS_STRAT_TELL_SHARE: float = 0.5         # a pre-commit grenade is a tell of a strat in this share of its rounds ...
TACTICS_STRAT_TELL_MIN: int = 3               # ... and at least this many of them ...
TACTICS_STRAT_TELL_LIFT: float = 0.4          # ... and this much more often than in the team's other attempts
TACTICS_STRAT_SITE_TELL_MIN: int = 4          # a thrower's early grenade is listed from this many attempts ...
TACTICS_STRAT_SITE_TELL_SHARE: float = 0.8    # ... and calls the site when this share of them went to one site (and the
                                              # split beats the team's own, Benjamini-Hochberg at TACTICS_HABIT_FDR_Q)
# Reactions (src/layer3_reads/reactions.py): what the T side does differently after a situation (a lost pistol, a lost opening duel).
TACTICS_REACT_MIN_ROUNDS: int = 3             # a situation needs this many rounds with and without it, and the choice this many with it
TACTICS_REACT_MIN_LIFT: float = 0.25          # ... and a share at least this much higher with the situation than without
TACTICS_REACT_Q: float = 0.05                 # Benjamini-Hochberg per situation over every pair tried: "stated" below this ...
TACTICS_REACT_LEAN_Q: float = 0.12            # ... "leaning" below this. Halved from the habits' 0.10 / 0.25: with one family
                                              # per situation, shuffled situations on FUT gave a stated line on 16 % of pages
                                              # and any line on 40 %; at 0.05 / 0.12, 12 % and 20 %
TACTICS_REACT_BUY_SEC: float = 20.0           # a player's main gun is the one he holds most in this many seconds after freeze end
# Prediction score (src/layer3_reads/site_prediction.py): leave one demo out, predict the held-out rounds' site.
TACTICS_PREDICT_MIN_ROUNDS: int = 5           # a specific count (buy + previous round + CT setup) is used from this many training rounds
TACTICS_PREDICT_PRIOR_ROUNDS: float = 4.0     # ... each count smoothed towards the team's share with this many pseudo-rounds
TACTICS_PREDICT_CLIP: float = 0.05            # probabilities are clipped to [this, 1 - this] for the log loss
# Live read (src/layer3_reads/live_prediction.py): the site from what the CTs can know at a moment of the round (fog of war).
TACTICS_LIVE_CHECKPOINTS_SEC: tuple = (15.0, 25.0, 35.0, 45.0)   # seconds after freeze end: clock 1:40, 1:30, 1:20, 1:10
TACTICS_LIVE_W_LANDED: float = 1.0            # weight of a grenade landed on a site's side ...
TACTICS_LIVE_W_CONTACT: float = 2.0           # ... and of a T seen or a fight there (a body is stronger evidence than a smoke)
TACTICS_AUDIT_SLACK_SEC: float = 2.0          # audit: a commit read this much after the hit is still the same moment (2 Hz timeline)
TACTICS_CARRIER_PLANT_LOOKBACK_SEC: float = 1.0   # no carrier at the commit or early: the one holding the bomb this long before the plant
# Round story (src/layer2_round/round_story.py): the round as phases (area control, the commit, the execute) with every grenade.
TACTICS_STORY_CONTROL_SEC: float = 3.0        # an area (Mid, an entrance, a site) is held after a T stays in it this long
TACTICS_STORY_MERGE_SEC: float = 3.0          # ... and two holds of one area this close together are one
TACTICS_STORY_HOLD_SEC: float = 8.0           # a hold with no grenade, fight or second player is printed only from this long
TACTICS_STORY_UTIL_LEAD_SEC: float = 8.0      # a grenade landing in an area this long before the hold belongs to it
TACTICS_STORY_EXEC_LEAD_SEC: float = 10.0     # grenades into the attacked site thrown this long before the commit = the execute
TACTICS_STORY_EXEC_HOPS: int = 1              # ... landing on the site, its entrances, or regions this many steps from it (B Short)
TACTICS_STORY_BLIND_MATCH_SEC: float = 0.3    # a blind this close to one of the thrower's flashes popping is that flash's
TACTICS_STORY_SUPPORT_SEC: float = 3.0        # a teammate's flash popping this long before a player enters an area supports him
TACTICS_STORY_CLEAR_SEC: float = 3.0          # a killer alive this long after his kill (no CT left) cleared the area; a flash
                                              # popping up to this long after a hold starts supported him
TACTICS_STORY_HOLD_WINDOW_SEC: float = 2.0    # a player holds an area when, across this window, he moved ...
TACTICS_STORY_HOLD_DISP_U: float = 200.0      # ... at most this far (running covers ~500 u in 2 s, a jiggle peek < 150 u)
TACTICS_STORY_CT_PAD_SEC: float = 5.0         # CT evidence (a fight, a blind, a sighting, a CT track) this long before a hold counts for it
TACTICS_STORY_KILL_MATCH_SEC: float = 1.0     # a kill and the CT death record this close in time are the same event
TACTICS_STORY_POSTPLANT_SEC: float = 10.0     # post-plant positions are read this long after the plant
# Step 0 (python -m src.layer3_reads --check): limits that STOP the run when the data is not good enough.
TACTICS_TRACK_MATCH_MIN_SHARE: float = 0.90   # smokes/flashes/HEs whose flight track was found (throw spots)
TACTICS_OUTSIDE_POLYGON_MAX_SHARE: float = 0.02   # living-player samples outside every region polygon
TACTICS_NAV_UNREACHABLE_MAX_SHARE: float = 0.01   # living-player samples with no NavMesh path to a site
TACTICS_NAV_NOISE_MARGIN: float = 2.0         # push / hold limits must exceed this x the distance noise of still players
TACTICS_THROWER_CHECK_U: float = 64.0         # thrower check: the thrower stood this close to the release point

# ─────────────────────────── VALIDATION (layer-2 labels, src/layer2_round/label_score.py; design section 9) ──
TACTICS_VALID_TOL_SEC: dict = {"hit_t": 4.0, "commit_t": 6.0, "set_up_t": 6.0}   # a time agrees within this
TACTICS_VALID_MIN_N: int = 30                 # fewer events: reported with the interval, never certified
TACTICS_VALID_CI_Z: float = 1.96              # Wilson interval at 95 %
TACTICS_IRR_MIN_AGREEMENT: float = 0.80       # labellers agreeing less on a field: the field leaves pass/fail
TACTICS_IRR_MARGIN: float = 0.05              # the engine must reach the labellers' agreement minus this
# field -> (point estimate X, Wilson lower bound Y) the hold-out must reach; lurkers / set play are (precision, recall)
TACTICS_VALID_PASS: dict = {
    "primary_site": (0.97, 0.92), "hit_t": (0.85, 0.77), "commit_t": (0.80, 0.72), "entry": (0.85, 0.77),
    "lurkers_precision": (0.85, 0.0), "lurkers_recall": (0.70, 0.0),
    "set_play_precision": (0.95, 0.87), "set_play_recall": (0.80, 0.68),
    "other_first_recall": (0.70, 0.0),
}
TACTICS_VALID_FALSE_FIRST_MAX: float = 0.05   # "other site first" claimed in rounds labelled none / control

# ─────────────────────────── HABITS (team playbook objects, src/layer3_reads/habits.py; design K) ──
TACTICS_HABIT_MIN_ROUNDS: int = 12            # a habit is tested only with this many rounds ...
TACTICS_HABIT_MIN_DEMOS: float = 2.5          # ... from this many effective demos n^2 / sum m_d^2 (30 + 1 + 1 rounds are 1.1,
                                              # 12 + 12 + 8 are 2.9: real demos are uneven, so 3 would drop most 3-demo habits)
TACTICS_HABIT_FDR_Q: float = 0.10             # stated when it beats its baseline at this false discovery rate (BH per family) ...
TACTICS_HABIT_MIN_LIFT: float = 0.10          # ... by at least this much (share minus baseline): smaller is not worth a coach's time
TACTICS_HABIT_LEAN_P: float = 0.05            # not stated, but a one-test p-value this low (and the lift above): shown as "leaning",
                                              # with its counts, for a coach to check in the replay (a missed habit costs hours)
TACTICS_HABIT_ICC_PRIOR: float = 0.2          # rounds of one match are alike: the ICC is shrunk towards this ...
TACTICS_HABIT_ICC_PRIOR_DEMOS: float = 8.0    # ... with the weight of this many demos. Placeholder: calibrate both on a corpus of demos
TACTICS_PLANT_SPOT_EPS_U: float = 150.0       # plant spots per site: average-linkage cut on the plant position

# ─────────────────────────── CT SIDE (src/layer2_round/ct_round.py; design C, fixed a priori: no CT labels) ──
TACTICS_CT_SETTLE_RADIUS_U: float = 150.0     # settled: stayed within this of one point ...
TACTICS_CT_SETTLE_SEC: float = 3.0            # ... for this long, after leaving CT spawn and before the first contact
TACTICS_CT_ROTATE_U: float = 800.0            # rotation: travel distance to the other site falls this much ...
CT_SETUP_HOLD_RADIUS_U: float = 250.0        # a CT's spot (ct_round.hold): his first stop within this of one point ...
CT_SETUP_HOLD_SEC: float = 3.0               # ... for this long after leaving CT spawn ...
CT_SETUP_HOLD_MAX_SEC: float = 40.0          # ... before this (FUT: the last CT holds by 13.5 s median, 17 s in 9 rounds of 10)
CT_SETUP_OFF: int = 1                        # CT setups (layer3_reads/ct_setups.py): a round joins a setup with this many players in another area
CT_SETUP_BUYS: dict = {"full": ("full",), "short": ("force", "eco", "pistol")}   # ... read per attackers' buy
CT_SETUP_REPORT_TOP: int = 4                 # ... the report shows this many per buy
CT_STORY_SETUP_SEC: float = 20.0             # the CT history's setup: every living CT's region when the last one settled (or now) ...
CT_STORY_SETUP_MAX_SEC: float = 30.0         # ... but no later than this
CT_STORY_TRIGGER_SEC: float = 5.0            # the CT history ties a rotation to the last T event this long before it
CT_STORY_MAX_FIGHTS: int = 8                  # ... and lists at most this many fights
# CT pushes (src/layer2_round/ct_pushes.py, designs/ct_pushes_design.md): a CT entering T territory (a region the region
# editor labels T; contested and CT regions never count) before the T hit.
CT_PUSH_MIN_DEPTH_U: float = 250.0           # ... reaching this NavMesh distance from his setup spot (his hold, or where he stood before)
CT_PUSH_MIN_SEC: float = 1.0                 # ... staying in T territory at least this long (a 2 Hz track: 3 samples)
CT_PUSH_GAP_SEC: float = 2.0                 # ... a step back onto other ground up to this long does not end it (jiggle peeks are one push)
CT_PUSH_GROUP_SEC: float = 5.0               # group push: 2+ CTs whose pushes overlap or start this close ...
CT_PUSH_GROUP_U: float = 1000.0              # ... and whose deepest points lie this close (NavMesh)
CT_PUSH_OUTCOME_SEC: float = 2.0             # its outcome: the first kill or death of a pusher up to this long after it ends
TACTICS_CT_ROTATE_WINDOW_SEC: float = 15.0    # ... within this window (800 u is a real rotation, not a reposition)
TACTICS_CT_PUSH_MIN: int = 2                  # anti-eco push: this many CTs settle or peek on the T side (one is a peek)
TACTICS_CTSCOUT_ANCHOR_SHARE: float = 0.7     # their CT side: a player placed in one area this often is its anchor ...
TACTICS_CTSCOUT_MIN_ROUNDS: int = 8           # ... over at least this many rounds with a position
TACTICS_CTSCOUT_POS_SEC: tuple[float, float] = (15.0, 30.0)   # a CT's position: his majority area in this window
TACTICS_CTSCOUT_PISTOL_SEC: tuple[float, float] = (5.0, 15.0)  # their CT pistol spots: before most pistol fights
TACTICS_CTSCOUT_HIT_SEC: float = 15.0        # your plant: a CT rotation counts when it comes this close to the plant
# Deductions (layer3_reads/deductions.py): a comparison of rounds with and without a condition, as a coach's sentence
TACTICS_DEDUCE_MIN_ROUNDS: int = 6            # each side of a comparison needs this many rounds
TACTICS_DEDUCE_PLAY_MIN: int = 12             # a play needs this many decided rounds for its causes to be read
TACTICS_DEDUCE_MIN_GAP: float = 0.25          # the win rates must differ by at least this much
TACTICS_DEDUCE_Q: float = 0.05                # Benjamini-Hochberg over every comparison tried: a read below this ...
TACTICS_DEDUCE_LEAN_Q: float = 0.12           # ... a lean below this (FUT, 200 shuffled pages: a read on 4 %, a lean on 7.5 %)
TACTICS_DEDUCE_TELL_LEAD_SEC: float = 10.0   # a position tell is read only up to this long before the commit (time to rotate)
TACTICS_ECON_WEALTH_BANDS: tuple = (10000, 17000, 23000)   # team equipment + money at freeze end: what they could spend
CARD_WAY_OUT_SEC: float = 25.0                # a player card's way out of spawn: his route's stays that start before this
TACTICS_ECON_GUN_SEC: float = 40.0           # a force's guns: the best one each player held by this time (or his death)
TACTICS_PRESSURE_SHUFFLES: int = 2000         # within-match shuffles for the after-a-loss timing test
TACTICS_PRESSURE_LEAD: int = 3               # a score situation: ahead by this many rounds or more
TACTICS_PRESSURE_STREAK: int = 2             # ... or after this many rounds in a row lost (or won)
TACTICS_DEDUCE_POWER: float = 0.8           # "what these rounds can find": the gap found this often ...
TACTICS_DEDUCE_POWER_SHARE: float = 0.3     # ... for a condition in this share of the rounds ...
TACTICS_DEDUCE_POWER_MORE: int = 3          # ... and with this many times the demos, for comparison
# Player habits (layer3_reads/player_habits.py): one player against his teammates, both sides
TACTICS_PLAYER_HABIT_Q: float = 0.05          # Benjamini-Hochberg over everything tried for the player: stated below this ...
TACTICS_PLAYER_HABIT_LEAN_Q: float = 0.12     # ... leaning below this (a "less often" claim is never only leaning)
TACTICS_PLAYER_HABIT_MIN_GAP: float = 0.10    # his share minus his teammates' must be at least this
TACTICS_PLAYER_HABIT_RUNS: int = 2000         # relabellings of the players inside each match per test (smallest p 1 / 2001)
TACTICS_PLAYER_HABIT_SEED: int = 0            # ... drawn from this seed, so a page is the same on every run
TACTICS_PLAYER_HABIT_MIN_ROUNDS: int = 8      # each side of a comparison needs this many rounds (or events)
TACTICS_PLAYER_HABIT_REGION_MIN: int = 12     # a region is tried when the team stood there (all players) this often
TACTICS_PLAYER_HABIT_TIME_BINS: tuple = ((0.0, 20.0), (20.0, 40.0), (40.0, 60.0))   # T regions: seconds after freeze
                                              # end, read only before the commit
TACTICS_PLAYER_HABIT_CT_BUYS: dict = {"pistol rounds": ("pistol",), "ecos and forces": ("eco", "force"),
                                      "full buys": ("full",)}   # CT areas are read per buy group
TACTICS_PLAYER_HABIT_POWER_SHARE: float = 0.2  # "what these rounds can find": the gap for a one-in-five share
# The coach's brief: when a counted line is strong enough to reach it (the sections below show every count)
TACTICS_BRIEF_RULES: dict = {
    "strong_min": 8, "strong_share": 0.8,     # a rarer play worth a line: this many rounds, won this often (5 of 5 among
                                              # nine plays is chance)
    "killer_min": 5, "killer_share": 0.4,     # "their entry dies most at X": this many deaths there, this share of his deaths
                                              # (3 let A Main's spot change with each half of FUT's demos)
    "buy_share": 0.7,                         # an eco line: one site this often; a buy that follows another this often
    "plant_share": 0.6,                       # a plant-spot line: one spot this often
    "up_share": 0.25, "forward_share": 0.4,   # CT: up past the T entrances / early, share of rounds
    "mid_share": 0.2, "awp_share": 0.25,      # CT: first duel in mid / AWP on full buys, share of rounds
    "retake_min": 5, "retake_gap": 0.2,       # CT: a weaker retake site, over this many retakes each, this far below the other,
    "retake_p": 0.1,                          # ... and Fisher's exact test below this ("Plant A" flipped to "Plant B" between halves)
    "fate_min": 5,                            # a play's "if their entry dies" line: this many such rounds
    "fate_share": 0.4,                        # ... "killing the entry is not enough": they still plant this often
    "tempo_share": 0.5,                       # a play's timing in the decision: one tempo this often, else "no fixed timing"
    "area_tie": 0.8,                          # CT: "A or B" when his second area has this share of his first
    "hold_tie": 0.8,                          # retake: every post-plant hold with this share of the top one is named
    "pistol_min": 3,                          # CT pistol: a player's spot named when he stood there in this many pistols
    "force_share": 0.4, "save_share": 0.2,    # after a lost gun round: "expect a force" this often, saving at most this
    "util_share": 0.45,                       # CT: an early grenade in the T brief when thrown in this share of CT rounds
    "min_rounds": 6,                          # a counted fact (a play, pistols, forces, plants) reaches the plan with this many
    "after_pistol_min": 4,                    # a line on the round after a pistol: this many (two pistols a match, so few)
    "site_share": 0.55,                       # "play X-heavy": one site in this share of their site hits (overall, early, late)
    "rifle_share": 0.5,                       # their force is "rifles" when this share of its players held one, else "pistols and SMGs"
    "push_share": 0.35,
    "duel_share": 0.5,                        # a lone player "wins his duels" above this share of his opening duels
    "t_save_share": 0.2,                      # "they don't save": a T alive at the end of at most this share of rounds lost without a plant                       # "on your ecos they wait": they pushed up in at most this share of your ecos
    "few_demos": 3,
    "halves_demos": 6,                        # with this many demos, each line says whether a plan from either half alone has it                           # under this many matches the brief warns: what they did, not yet a habit
    "keys_max": 12,                           # round chips kept per tested line, spread over the demos
    "absence_min": 60,                        # "no early grenade gives the site away" needs this many rounds to mean anything
}
# Start dates of the events in demo file names ("<event>_<team>-vs-<team>-m<N>-<map>"), so the report can put the demos
# in date order and name the latest lineup (esports.net's 2026 CS2 calendar, read 3 Nov 2026). An event missing here is
# shown without a date, after the dated ones.
EVENT_DATES: dict[str, str] = {
    "iem-cologne-major-2026": "2026-06-02",
    "blast-bounty-2026-s2": "2026-07-20",
    "ewc-2026": "2026-08-12",
    "blast-open-porto-2026": "2026-08-24",
}
TACTICS_CTSCOUT_TRIGGER_SEC: float = 15.0    # a CT rotation counts as a reaction to the Ts' first show on a site this soon
TACTICS_CTSCOUT_ROTATE_U: float = 1200.0     # ... and moves him this much closer to that site, from and to the CT side
TACTICS_CTSCOUT_ADJUST_Q: float = 0.10        # CT adjustments after a lost site: stated below this false discovery rate ...
TACTICS_CTSCOUT_ADJUST_LEAN_Q: float = 0.25   # ... leaning below this (100 shuffles of FUT's rounds: 11 % / 23 % of pages)
TACTICS_CTSCOUT_RETAKE_MIN: int = 3           # a retake grenade is listed when seen in this many planted rounds of a site
TACTICS_CTSCOUT_SHOW_EARLY: int = 8           # early CT grenades listed
TACTICS_CTSCOUT_SHOW_RETAKE: int = 4          # retake grenades listed per site
TACTICS_CTSCOUT_EARLY_UTIL_SEC: float = 40.0  # their CT grenades before this are the early ones (before most hits)
TACTICS_CTSCOUT_FORWARD_SEC: float = 25.0     # forward: alive on the T side before this (CTs who take space early)
TACTICS_CTSCOUT_TEAM_FORWARD: int = 2         # ... this many of them forward together is a team play forward
TACTICS_CTSCOUT_FORWARD_MIN_SEC: float = 2.0  # ... for at least this long (one 2 Hz sample on the edge is a peek)
# Tuning (design section 9 step 4): at most these five knobs, one at a time, in this order, on a 3-value grid
TACTICS_TUNE_GRID: dict = {
    "TACTICS_NEED_SHARE": (0.5, 0.6, 0.7), "TACTICS_RISE_U": (100.0, 150.0, 200.0),
    "TACTICS_HOLD_SPEED_U": (30.0, 45.0, 60.0), "TACTICS_HIT_MIN_SEC": (1.0, 2.0, 3.0),
    "TACTICS_CONTROL_MIN_SEC": (3.0, 4.0, 6.0),
}
TACTICS_STABILITY_MIN_SHARE: float = 0.70     # sets / habits fitted on the first half of the demos that must reappear on the second

# ─────────────────────────── CLUTCHES (src/layer3_reads/clutches.py: one player left against 1+ enemies) ──
CLUTCH_MIN_SEC: float = 2.0                   # a clutch shorter than this (he died or won at once) gets no plan: no time to choose
CLUTCH_STILL_SPEED_U: float = 30.0            # still: slower than this (u/s; a shift-walk is about 115)
CLUTCH_WAIT_SHARE: float = 0.5                # waited: still for at least this share of the clutch
CLUTCH_HUNT_U: float = 500.0                  # hunted: his own steps took him this much travel distance closer to the nearest enemy (fell back: farther)
CLUTCH_SITE_CLOSE_U: float = 600.0            # went for a site / the bomb: his travel distance to it fell by this much ...
CLUTCH_SITE_REACH_U: float = 400.0            # ... or (T, with the bomb) he got this close to a site's centre
CLUTCH_SAVE_AWAY_U: float = 600.0             # saved: he ended this much farther from the sites (T) or the bomb (CT) than he started
CLUTCH_BOMB_REACH_U: float = 100.0            # at the bomb: within this travel distance of it (the game lets a defuse start from about 62 u)
CLUTCH_BOMB_STRAIGHT_U: float = 250.0         # near the bomb (nav areas this close by their centres) his distance to it is the straight line
CLUTCH_TAP_MIN_SEC: float = 1.0               # a stop on the bomb this long or longer counts (shorter is crossing the site or checking an angle)
CLUTCH_GUARD_U: float = 800.0                 # T after the plant: guarded the bomb when his median travel distance to it stayed under this
CLUTCH_FIGHT_GAP_SEC: float = 3.0             # damage and kills this close together are one fight
CLUTCH_FOG_KNOWN_SHARE: float = 0.5           # he knew where an enemy was when his side's fog put this share on the enemy's real region
CLUTCH_LONG_ODDS: int = 3                     # odds bands 1v1, 1v2, and this many enemies or more
CLUTCH_SHOW_MIN_N: int = 3                    # a tendency is weighed from this many of his clutches in its situation (and the field's)
CLUTCH_SEEN_SHARE: float = 0.6                # ... and shown as "seen" (counts, no habit) when it takes this share of them

# ─────────────────────────── Play matching (layer3_reads/playmatch, designs/play_match_design.md) ─────────────
# v7 (the founder's decision, 2026-11-17): only the OPENING is matched, the planned part of a round. Two rounds are
# aligned from freeze end (both at t = 0) up to the plant at the latest; S is how long and how distinctively they stay
# together from there, the split time t* where the running score peaks. Utility and the buy are reported, never scored.
PLAYMATCH_HZ: float = 1.0                    # a path keeps its region this often (one alignment step)
PLAYMATCH_REGION_SCALE_U: float = 1000.0     # travel distance between two regions at which they count as fully different
# Timing tolerance (v7): the DTW band grows with the round clock, BAND_START_SEC at freeze end to BAND_MAX_SEC by
# BAND_FULL_AT_SEC (linear): early everyone leaves spawn on the same beat, later the same call is run a few seconds
# apart. Within the band a second drifted costs |dt| / ALIGN_TIME_SCALE_SEC: at 20 the band's outer edge (8 s) costs
# THETA, so a route run 8 s late adds nothing and 4 s late half (v6's 10 made anything past 4 s late a loss).
PLAYMATCH_BAND_START_SEC: float = 3.0
PLAYMATCH_BAND_MAX_SEC: float = 8.0
PLAYMATCH_BAND_FULL_AT_SEC: float = 40.0
PLAYMATCH_ALIGN_TIME_SCALE_SEC: float = 20.0
# A second of the alignment is "together" when its cost (region + timing, in [0, 1]) is under THETA: it adds
# w_k * (THETA - cost) to the running score. See the design doc, section 2, for how the value was read off FUT T.
PLAYMATCH_ALIGN_THETA: float = 0.4
# v5 (design doc section 2): a second's gain is the SUM over the kept player pairs of w (THETA - cost), divided by
# FULL_TEAM_KEPT (a full match keeps 4 of 5), so two matching survivors earn half what four do; a second in which
# fewer than MIN_ALIVE_ALIGN players of either round are alive gains nothing.
PLAYMATCH_FULL_TEAM_KEPT: int = 4
PLAYMATCH_MIN_ALIVE_ALIGN: int = 3
# v7 quorum: a second gains only when at least QUORUM kept player pairs are together in it (cost under THETA); with fewer
# only its negative part counts. Without it two players together on rare ground outscored three apart on common ground
# (apart there costs ~0.01-0.1 a second at its low weight): the diagnosis of the founder's shifted matches, 2026-11-17.
PLAYMATCH_QUORUM: int = 3
# v7 rule A, inside the score: the opening ends at the first second either round has fewer than MIN_ALIVE_START alive
# (the founder's v6 labels: with three alive the "play" is a retake, a save or two survivors' coincidence). Rule C
# (rules.py): on T a match lasts MIN_STRETCH_SEC_T or more (t* on the shorter clock; "too short and chaotic"); CT keeps
# short ones (its Same pairs were often 5-11 s holds).
PLAYMATCH_MIN_ALIVE_START: int = 4
PLAYMATCH_MIN_STRETCH_SEC_T: float = 12.0
PLAYMATCH_MIN_STRETCH_SEC_CT: float = 0.0
# Distinctiveness (weights.py, design doc section 2): the share p of the side's living players in a region per time bin,
# over every round of the side in the run (team and field). Weight 0 where at least COMMON_P of the side stand (spawn
# and its exits: FUT T's median in the first 10 s is 0.17), 1 at RARE_P or rarer (~ the 10th percentile after 20 s),
# linear in log p between.
PLAYMATCH_WEIGHT_BIN_SEC: float = 5.0
PLAYMATCH_WEIGHT_COMMON_P: float = 0.15
PLAYMATCH_WEIGHT_RARE_P: float = 0.015
PLAYMATCH_PAGE_LEAD_SEC: float = 3.0          # the review page starts each pane this long before its own stretch
PLAYMATCH_UTIL_TIME_SCALE_SEC: float = 10.0  # reported utility: two grenades this far apart in time differ fully in time
PLAYMATCH_PAIR_LIST_MIN_S: float = 0.5       # pairs scoring at least this are listed on the review page
# v5 grouping (design doc section 3): at a cut c, a group is a centre and its neighbours (S >= c) that also match at
# least GROUP_MIN_SHARE of the group's other members at c.
PLAYMATCH_GROUP_MIN_SHARE: float = 0.5
PLAYMATCH_GROUP_CUT_STEP: float = 0.1        # the page's cuts: the groups are built at every this much S (its slider's step)
# v7 merge: a smaller group joins a larger one when every node of it matches the larger group's centre at S >= cut x
# MERGE_RELAX and at least GROUP_MIN_SHARE of its members at that S (the same play split by the greedy centre pick).
PLAYMATCH_MERGE_RELAX: float = 0.8
# v7 chance (null.py, design doc section 3c): a group of n rounds is a play only when its mean S to its centre beats
# c(n), the score at which fewer than CHANCE_GROUPS groups of that size are expected by chance over the whole run
# (the strictness knob; 1.0: on FUT the founder's labels contradict no value tried, 0.5 to 5, design doc section 3c).
# The page still shows the groups under c(n), greyed. The null: each team round against rounds that
# should not share its plan, NULL_PSEUDO pseudo-rounds (five of the team's players, each from another round), and the
# field's (opponents' rounds on the side) only when NULL_KINDS names it; per centre NULL_DRAWS draws of a
# null pool of the team's size, the best n - 1 S in each; NULL_SEED fixes them. NULL_KINDS: which rounds the null holds
# ("field", "pseudo"); pseudo only (the founder, 2026-11-17): c(n) asks "more alike than chance", while the field
# answers another question, "theirs or the map's standard" (field.py's badge). With the field in it, c(n) on FUT's
# Ancient T was the bar of "more alike than the standard" and left one play (design doc section 3c).
PLAYMATCH_NULL_KINDS: tuple = ("pseudo",)
PLAYMATCH_CHANCE_GROUPS: float = 1.0
PLAYMATCH_NULL_PSEUDO: int = 100
PLAYMATCH_NULL_DRAWS: int = 400
PLAYMATCH_NULL_SEED: int = 7
# Where the page's slider starts until a cut is chosen, per side (v6, from the founder's 120 labels); v7's chance
# threshold c(n) decides which groups are plays at every cut.
PLAYMATCH_PAGE_MIN_S_T: float = 0.5
PLAYMATCH_PAGE_MIN_S_CT: float = 1.0
# Theirs or the map's standard (field.py, design doc section 3b): each group matched against the field (the opponents'
# rounds on the same side, same score and rules, the centre and GROUP_MIN_SHARE of the members); "theirs" when
# the one-sided test exact within matches (the indicators' match_p), Benjamini-Hochberg over the cut's groups, is at
# most FIELD_Q. Information, never a filter.
# The page shows up to FIELD_EXAMPLES field occurrences a group, and embeds only those field rounds.
PLAYMATCH_FIELD_Q: float = 0.05
PLAYMATCH_FIELD_EXAMPLES: int = 3
# The label set (design doc section 4b; label_set.py): matches the founder labels by eye on the page's Label view, so
# the score and the thresholds are checked on his eye (fit.py). v7, 40 a side: the TOP best counted (at or above the
# page cut and passing the rule), NEAR around the thresholds (half: a centre and a member of the groups whose statistic
# lies closest to their c(n), above and under it; half within NEAR_S of the page cut, counted and not), BELOW the rest
# not counted, LATE whose two rounds part LATE_SEC or more apart on their clocks (what the band lets through); no round
# in more than ROUND_MAX pairs; drawn and shown in an order fixed by SEED.
PLAYMATCH_LABEL_TOP: int = 12
PLAYMATCH_LABEL_NEAR: int = 14
PLAYMATCH_LABEL_NEAR_S: float = 0.25
PLAYMATCH_LABEL_BELOW: int = 7
PLAYMATCH_LABEL_LATE: int = 7
PLAYMATCH_LABEL_LATE_SEC: float = 3.0
PLAYMATCH_LABEL_ROUND_MAX: int = 3
PLAYMATCH_LABEL_SEED: int = 2026
# fit.py on labels made before v7 (unanchored stretches): only those whose stretches start within this of freeze end in
# both rounds are openings, and rescored as such.
PLAYMATCH_FIT_ANCHORED_START_SEC: float = 5.0
# A pair's sentence (words only, never the score): a kept route is "the same" up to PLAYMATCH_SAME_MAX mean cost per
# second over the shared part (about 1 s off the other's clock throughout), "close" under PLAYMATCH_ALIGN_THETA, else
# different; a grenade lands "on the same spot" up to PLAYMATCH_SAME_MAX (its landing regions' cost: ~100 u).
PLAYMATCH_SAME_MAX: float = 0.1

# ─────────────────────────── Formation matching (playmatch/formation*.py, designs/formation_design.md) ──────────
# A tactic read as where the team stands: living players per coarse area each second (identity ignored), compared by
# the formation at the setup moment, the order of the formations held in the opening and each player's areas in order
# (never the clock).
FORMATION_SCALE_U: float = 2500.0            # travel between two areas' anchors at which moving a player there costs 1
FORMATION_HOLD_SEC: float = 3.0              # a formation enters the sequence when held this long
FORMATION_SEQ_MAX_SEC: float = 70.0          # the opening read for the sequence ends here at the latest
# The setup moment (formation_setup.py): T, the first team hit's start (door or hit, the earlier) less SETUP_LEAD_SEC;
# CT, the moment the last CT held his spot (ct_round.hold); without either, the team's slowest SLOW_WINDOW_SEC (mean
# speed of the living) from SLOW_FROM_SEC to the first death; failing that, SETUP_FALLBACK_SEC. Never past the plant.
FORMATION_SETUP_LEAD_SEC: float = 3.0
FORMATION_SLOW_FROM_SEC: float = 10.0
FORMATION_SLOW_WINDOW_SEC: float = 3.0
FORMATION_SETUP_FALLBACK_SEC: float = 35.0
# Every player dead before the setup moment still counts in it (he was part of the plan), at his role's spot: his last
# stretch of HOLD_SEC or longer below HOLD_SPEED_U (outside his spawn) before dying, else where he died. In the setup
# distance he weighs DEAD_WEIGHT against a living player's 1 (where he would have stood is less certain); the round is
# flagged and its setup named "3 Ramp, 2 Cave (1 dead before the hit)".
PLAYMATCH_SETUP_HOLD_SEC: float = 2.0
PLAYMATCH_SETUP_HOLD_SPEED_U: float = 60.0
PLAYMATCH_SETUP_DEAD_WEIGHT: float = 0.5
# combined distance = W_SETUP x setup + W_SEQ x sequence + W_ROUTE x route (each player's areas in order to the setup
# moment, players paired blind to who, formation_route.py). HYBRID False: back to the formation-only weights (v1).
FORMATION_HYBRID: bool = True
FORMATION_W_SETUP: float = 0.5
FORMATION_W_SEQ: float = 0.25
FORMATION_W_ROUTE: float = 0.25
FORMATION_ONLY_W_SETUP: float = 0.6
FORMATION_ONLY_W_SEQ: float = 0.4
# Types (formation_types.py): k-medoids with a novelty threshold lambda (a round joins its nearest medoid within
# lambda, else opens a type), at every lambda of the grid (the page's slider); a lone round joins the nearest type
# within FOLD_RELAX x lambda. The page opens at the lambda read from the null: LAMBDA_Q of the team rounds' combined
# distances to pseudo-rounds lie under it (0.01: about one chance neighbour per round over a run of ~100 rounds; FUT T
# 0.18; at 0.05 it was 0.26 and the biggest types mixed A and B setups).
FORMATION_LAMBDA_MIN: float = 0.04
FORMATION_LAMBDA_MAX: float = 0.40
FORMATION_LAMBDA_STEP: float = 0.01
FORMATION_LAMBDA_Q: float = 0.01
FORMATION_FOLD_RELAX: float = 1.25
FORMATION_MAX_ITER: int = 50
# Chance (pseudo-rounds: five of the team's players, each from another round, each at his own round's setup moment):
# a member is in a type's core when it is closer to the medoid than all but CHANCE_Q of the pseudo-rounds are (the
# medoid's own bar: a formation chance makes often, like a default spread, keeps a small core).
FORMATION_NULL_PSEUDO: int = 400
FORMATION_NULL_SEED: int = 11
FORMATION_CHANCE_Q: float = 0.01
# The page plays two rounds (or a type's first 4) synced at the hit: each pane from its own setup moment less this,
# so all reach their setup moments at the same instant.
PLAYMATCH_SYNC_LEAD_SEC: float = 10.0
# The overlay (src/report/overlay.js, on the formation and indicator pages): every round of a type on one radar, both
# sides. From round start (the default) every round whole, freeze end to its end, each round's dots ringed for
# OVERLAY_RING_SEC when it reaches its setup moment; synced at the hit, each at seconds from its own setup moment,
# OVERLAY_FROM_SEC to OVERLAY_TO_SEC (the page's range can change both). Each player trails his last
# OVERLAY_TRAIL_SEC, a death's cross stays OVERLAY_DEATH_SEC, then he is gone; a kill's line stays OVERLAY_KILL_SEC;
# while one round is lit the others show at OVERLAY_FADE (a slider on the page).
OVERLAY_FROM_SEC: float = -20.0
OVERLAY_TO_SEC: float = 10.0
OVERLAY_TRAIL_SEC: float = 3.0
OVERLAY_DEATH_SEC: float = 3.0
OVERLAY_RING_SEC: float = 1.2
OVERLAY_KILL_SEC: float = 1.5
OVERLAY_FADE: float = 0.2

# ─────────────────────────── TRIGGERS (src/layer2_round/triggers/; designs/triggers_design.md) ─────────────────────
# Extraction only: every trigger of the proposal (T1, T2 and C rows), no test and no choice. Trades use
# TACTICS_TRADE_SEC, the 0:50 checkpoint (K1) TELLS_READ_LATE_SEC.
TRIGGER_GROUPS: tuple = ("A", "B", "Mid")      # a trigger's place is one of these tactical-map groups (T_spawn never)
TRIGGER_SITE_CALL_KINDS: tuple = ("smoke", "molotov")   # U1 / U5: the grenades that call a site
TRIGGER_SITE_CALL_SKIP_STAPLES: bool = True    # U1: a lineup thrown in TACTICS_PROVISIONAL_STAPLE_SHARE of the match's
                                               # buy rounds (default_utility) calls nothing
TRIGGER_BURST_KINDS: tuple = ("smoke", "molotov", "flash", "he")   # U2: the grenades an execute burst counts
TRIGGER_BURST_MIN: int = 3                     # U2: this many T grenades in one group ...
TRIGGER_BURST_SEC: float = 6.0                 # ... within this many seconds
TRIGGER_BLIND_MIN_SEC: float = 1.0             # U3 / C5: a CT blinded this long by a T flash (BLIND_MIN_SEC keeps 0.5)
TRIGGER_LULL_SEC: float = 20.0                 # U4: this long without a T grenade, after the first one
TRIGGER_MID_SMOKE_KIND: str = "smoke"          # U6: the Mid grenade that anchors a default
TRIGGER_GRENADE_TIME: str = "perceived"        # "perceived": a grenade's time is the first of its throw heard, its
                                               # flight seen over CT ground, its landing (fog, rule R5); "land": landing
TRIGGER_FIGHT_MIN_DEATHS: int = 2              # C4: this many deaths (either side) in one group ...
TRIGGER_FIGHT_SEC: float = 5.0                 # ... within this many seconds
TRIGGER_FLASH_KILL_SEC: float = 3.0            # C5: a T kills a CT this soon after a T flash blinded him
TRIGGER_MEN_DIFF: int = 2                      # M1: the Ts' man difference first reaches + / - this
TRIGGER_SIGHT_SOURCE: str = "spotted"          # I1 / I2 / I3 / CT4 / B1: "spotted" = the demo's spotted-by list,
                                               # living spotters (AGENTS 1.9); "control" = area control's `spots`
TRIGGER_SIGHT_GAP_SEC: float = 0.5             # two sightings of one player this close are one (spotted-by is fragmented)
TRIGGER_PAIR_SEEN_SEC: float = 3.0             # I2: two different Ts first seen in one group within this many seconds
TRIGGER_QUIET_SEC: float = 40.0                # I4: no T seen and no duel by this second
TRIGGER_SOUND_MODEL: str = "game"              # S1-S3, I3: "game" = heard within the sound's own player_sound radius
                                               # (shots: CONTROL_SHOT_HEAR_U); "fog" = fog.heard_by (FOG_SOUND_RANGE_U)
TRIGGER_RUNNERS_MIN: int = 3                   # S1: footsteps of this many different Ts heard in one group ...
TRIGGER_RUNNERS_SEC: float = 4.0               # ... within this many seconds
TRIGGER_FROM_SEC: float = 10.0                 # V1 / V2: the team's pace counts from this second (the spawn walk out)
TRIGGER_SLOW_SPEED_U: float = 120.0            # V1: every living T slower than this (u/s) ...
TRIGGER_SLOW_SEC: float = 3.0                  # ... for this many seconds
TRIGGER_RUN_SPEED_U: float = 170.0             # V2: a T faster than this (u/s) is running
TRIGGER_GO_MIN: int = 3                        # V2: this many Ts running ...
TRIGGER_GO_QUIET_SEC: float = 3.0              # ... after this many seconds with at most TRIGGER_GO_QUIET_MAX running
TRIGGER_GO_QUIET_MAX: int = 1
TRIGGER_BUY_SEC: float = 1.0                   # E2 / E3 / E5: inventories read at this second
TRIGGER_UTIL_BANDS: tuple = (12, 18)           # E3: T grenades bought, "low" up to the first, "mid" up to the second,
                                               # "high" above (FUT T's terciles, 117 rounds)
TRIGGER_FAST_CONTACT_SEC: float = 20.0         # K2: the first duel at or before this second
TRIGGER_CT_STACK_SEC: float = 20.0             # CT1: living CTs per site group counted at this second ...
TRIGGER_CT_STACK_MIN: int = 3                  # ... this many in one is a stack
TRIGGER_CT_FORWARD_SEC: float = 30.0           # CT3: a CT forward before this second ...
TRIGGER_CT_FORWARD_MODE: str = "no_ct_spots"   # ... in which regions (open question 4): "staging" = both staging zones
                                               # (ct_scout.beyond), "no_ct_spots" = without TRIGGER_CT_SPOTS, "deep" =
                                               # TRIGGER_CT_DEEP only
TRIGGER_CT_SPOTS: dict = {"de_ancient": ("Mid-Donut", "Dark", "Donut")}    # CT spots inside the staging zones, per map
TRIGGER_CT_DEEP: dict = {"de_ancient": ("Lower-T", "Ruins", "A-Left-Hall", "A-Right-Hall", "Outside-A")}
TRIGGER_BOMB_DROP_FROM_SEC: float = 15.0       # B2: a bomb drop counts from this second (spawn passes come before)
TRIGGER_DROP_DEATH_SEC: float = 0.3            # B2 / B3: a drop this close to the carrier's death is his death, not a pass

# ─────────────────────────── INDICATORS (src/layer3_reads/indicators/; designs/indicators_design.md) ───────────────
# "Every time X happens, they run Y" and "Y has X": the full (X, Y) table, P(Y | X) and P(X | Y), Y at three levels
# (the formation type, its family, the plant site), X anything the OTHER team can perceive strictly before the round's
# setup moment. Information only: nothing is filtered by chance.
INDICATOR_MIN_N: int = 2                     # an indicator is searched once it occurs in this many of the team's rounds
INDICATOR_MIN_K: int = 2                     # an (X, Y) pair is a row of the table from this many rounds with both
INDICATOR_PAGE_MIN_K: int = 4                # the page's default filter: min k, and either ratio at least this
INDICATOR_PAGE_MIN_RATIO: float = 0.8
INDICATOR_TIME_BIN_SEC: float = 10.0         # grenades, the first contact and the first footstep heard: time bins
INDICATOR_QUIET_SEC: tuple = (20.0, 30.0)    # "no footstep of theirs heard yet" at these seconds
INDICATOR_STEPS_MAX: int = 3                 # footsteps heard in an area: 1, 2, ..., this many or more different players
INDICATOR_BIG_FIGHT_KILLS: int = 3           # the previous round's kill difference that makes a big fight won / lost
INDICATOR_SAVED_BINS: tuple = (1, 3)         # their players alive at the previous round's end: 0, 1-2, 3+
INDICATOR_FAST_SETUP_SEC: float = 20.0       # a round "set up fast": its setup moment at or before this second
INDICATOR_SPLIT_MIN: int = 3                 # a play's eco version gets its own card from this many rounds
INDICATOR_BY_SEC: tuple = (20.0, 30.0, 40.0, 50.0, 60.0, 70.0)   # tree.py: "by t" cumulative thresholds
INDICATOR_ABSENT_SEC: tuple = (20.0, 30.0, 40.0)   # tree.py's absences: "no X by t" at these seconds (and before they are set)
INDICATOR_ABSENT_MIN_SHARE: float = 0.2      # ... for a sign X the other side perceives in at least this share of the rounds
# what tells them apart (indicators/apart.py): a second sign splitting a listed row's rounds into the play and not
INDICATOR_APART_PYX: tuple = (0.6, 0.9)      # the rows asked: P(Y | X) within this range ...
INDICATOR_APART_MIN_K: int = 6               # ... and at least this many rounds with X and Y
INDICATOR_APART_MIN_SIDE: int = 2            # each side of a split: at least this many rounds (and on the matches left out)
INDICATOR_APART_SCREEN: int = 25             # candidates by the pooled test kept for the exact within-match check
INDICATOR_APART_HELD_POINTS: float = 0.15    # kept when, on matches left out, the side meant to be the play was it this much more often
INDICATOR_APART_SAME_SHARE: float = 0.5      # ... and the folds picked the same second sign in this share of them
INDICATOR_APART_NULL_RUNS: int = 100         # the pick redone on the plays shuffled within each match this many times ...
INDICATOR_APART_FAMILY_P: float = 0.10       # ... kept when at most this share of them found as strong a second sign
# tendencies (indicators/tendencies.py): a context (score, streak, last round, half, buy) against a behaviour
INDICATOR_TEND_MIN_SIDE: int = 5             # rounds in the context and out of it, at least
INDICATOR_TEND_MIN_K: int = 3                # rounds with the behaviour, at least
INDICATOR_TEND_Q: float = 0.10               # "holds up": BH q at most this ...
INDICATOR_TEND_HELD_POINTS: float = 0.10     # ... and on matches left out the direction by this many points or more
INDICATOR_TEND_CORR: float = 0.3             # two contexts whose rounds correlate this much are one group on the page
INDICATOR_TEND_LEAN_P: float = 0.2           # "a lean": its own p at most this (and the matches left out agree)
INDICATOR_TEND_STRAT_P: float = 0.05         # a context explains another when, within its levels, the other's p rises above this
INDICATOR_TEND_PAGE_TOP: int = 5             # the page lists this many tendencies at first
INDICATOR_SIG_BAR: float = 0.8              # tree pruning: below this P(X | Y) a node's children lose that Y's signature column
INDICATOR_TREE_GAIN: float = 0.1            # a play card shows a narrower sign when its P(Y|X) beats its parent's by this
INDICATOR_GAP_BINS: tuple = (1, 2, 4)        # rounds since a family or type was last played: 1, 2-3, 4+ (history.py)
INDICATOR_NULL_RUNS: int = 200               # chance: the Ys shuffled among each match's rounds this many times
INDICATOR_NULL_SEED: int = 17
INDICATOR_ORDER_RUNS: int = 1000             # the round-history signs' luck check: the rounds' order shuffled within each half
INDICATOR_HELDOUT_ORDER_RUNS: int = 300      # ... and this many of those shuffles in each leave-one-match-out fold (heldout.py)
# The tell score (trust.py): (L - P(Y)) / (1 - P(Y)), L the SCORE_LOWER quantile of the Beta posterior of P(Y|X)
# with PRIOR_ROUNDS average rounds as its prior (its mean, p_hat, is the rate to expect: held out by match the rows
# delivered p_hat, not k / n_X); the badge: Strong from SCORE_STRONG, Maybe from SCORE_MAYBE. Chosen on the matches
# left out (heldout.py; designs/indicators_design.md, "Held out"): this score's top rows held up better than the
# first one's (gain x (1 - q) x matches / 5 x warning / 20 s).
INDICATOR_SCORE_PRIOR_ROUNDS: float = 5.0
INDICATOR_SCORE_LOWER: float = 0.10
INDICATOR_SCORE_STRONG: float = 0.15
INDICATOR_SCORE_MAYBE: float = 0.05
# ... and gated on holding up across matches (heldout.consistency): the matches where the play came more often than
# its normal rate in the other matches, at least this many and this share of the matches where the sign showed.
INDICATOR_HELD_STRONG_MATCHES: int = 3
INDICATOR_HELD_STRONG_SHARE: float = 2 / 3
INDICATOR_HELD_MAYBE_MATCHES: int = 2
INDICATOR_HELD_MAYBE_SHARE: float = 0.5
# The badge is also gated on luck: Strong needs q at most STRONG_MAX_Q, Maybe at most MAYBE_MAX_Q (a coach's
# hypothesis: its own p). MAYBE_MAX_Q was 0.25: on the matches left out those Maybe rows of FUT's CT side showed the
# play 31% of the time against 27% normally (nothing), at 0.15 57% against 20% (T: 59% -> 63%).
# A play card shows at most PAGE_CARD_MAX signs at first.
INDICATOR_STRONG_MAX_Q: float = 0.10
INDICATOR_MAYBE_MAX_Q: float = 0.15
# ... and on being right often enough (the founder: not "4 of 31 because normally it is 4%"): Strong and Maybe need
# P(Y|X) at least MIN_PYX and the absolute gain p_hat - P(Y) at least MIN_POINTS, besides the relative-gain score.
INDICATOR_MIN_PYX: float = 0.5
INDICATOR_MIN_POINTS: float = 0.15
# The app's badge filter splits Weak by the sign's own rate P(Y|X) (k of n): under the first cut "Weak, low", from it
# "Weak, mid", from the second "Weak, high" (a 6 of 6 or 13 of 15 that missed a check, apart from a 4 of 8). Filter
# only: the badge and the search do not change
INDICATOR_WEAK_GRADES: tuple = (0.6, 0.8)
INDICATOR_PAGE_CARD_MAX: int = 8
# Against the other teams (field.py): FUT-specific when the team's P(Y|X) beats the field's (one-sided Fisher, BH over
# the level's rows) at q <= FIELD_Q and by FIELD_POINTS or more; map standard when the field's is within
# FIELD_SAME_POINTS or higher with FIELD_MIN_X field rounds with X; else unclear. A row shows FIELD_EXAMPLES rounds.
INDICATOR_FIELD_Q: float = 0.10
INDICATOR_FIELD_POINTS: float = 0.15
INDICATOR_FIELD_SAME_POINTS: float = 0.10
INDICATOR_FIELD_MIN_X: int = 4
INDICATOR_FIELD_EXAMPLES: int = 5
# The page's defaults (each has a visible toggle): a sign shows from this much warning before the moment they are
# set, from this many rounds with the play, and when it is not there in nearly every round (P(X) under this).
INDICATOR_PAGE_MIN_LEAD_SEC: float = 10.0
INDICATOR_PAGE_MAX_PX: float = 0.9
# The page's round reviewer (src/report/review.js): a round opens this long before its sign (without one, before its
# setup moment); the sign's people (who perceived it, who gave it away) are ringed this long from the sign.
INDICATOR_REVIEW_LEAD_SEC: float = 5.0
INDICATOR_REVIEW_MARK_SEC: float = 2.0
# The reviewer with several rounds on one radar (review.js `together`, the app's replay): past this many rounds the
# markers are drawn light (a flat view cone, no shadow, no trail), so fifteen rounds stay readable and quick.
REVIEW_LIGHT_ROUNDS: int = 4
# Highlights (src/report/highlights.py, drawn by src/viewer/static/highlight.js in the reviewer and the coach viewer):
# a sign's grenade, kill, sighting, sound or move stays highlighted INDICATOR_REVIEW_MARK_SEC after it; Focus dims
# everything else for this long around its moment (half before, half after); a jump lands this long before it. A
# sign's grenade is the round's grenade of that thrower and kind landing nearest its time, within this many seconds.
HIGHLIGHT_FOCUS_SEC: float = 3.0
HIGHLIGHT_JUMP_LEAD_SEC: float = 2.0
HIGHLIGHT_NADE_MATCH_SEC: float = 1.5
# a reviewer round with more highlights than this shows only the picked one until "All signs in this round" is ticked
# (the coach viewer always waits for a pick: a round there carries every sign's highlights)
HIGHLIGHT_PICK_OVER: int = 6
# its scoreboard line for a sign from before the round (score, streak, timeout, ...): the score and this many results
INDICATOR_REVIEW_LAST_ROUNDS: int = 5
# The coarse level (levels.py): a type's family from its medoid's setup formation (the dead at their role's spot):
# a stack when this many of its players stand in one editor group (A, B, Mid), "default spread" when every one of
# the three holds a player, else "other"; a stack's name lists its group's areas holding this share of its players.
INDICATOR_FAMILY_STACK_MIN: int = 3
INDICATOR_FAMILY_AREA_SHARE: float = 0.2
# Players (src/layer3_reads/players/, designs/formation_design.md section 12): each player's spot at his team's setup
# moment, by steamid. A player is read (his own levels on the indicator page) from this many rounds; "forward" (CT)
# is this many seconds or more alive up on the T side past its entrances (ct_scout.beyond) between freeze end and
# the setup moment.
PLAYER_SETUP_MIN_ROUNDS: int = 10
PLAYER_SETUP_FORWARD_SEC: float = 2.0
# CT cards (src/layer2_round/ct_holds.py, src/layer3_reads/players/ct_cards.py; formation_design.md section 13): a
# hold is this long or longer alive within CT_SETUP_HOLD_RADIUS_U of one point; a player's spot in a round is his
# longest hold in his window (in a transit area from PLAYER_TRANSIT_SPOT_SEC; never stopped: where his window ended):
# to his own first duel, capped at the Ts' hit ("own"), or to the round's first contact ("round": 18 s median on FUT,
# too early for many CTs). An area is transit when fewer than
# PLAYER_TRANSIT_HELD_SHARE of the CTs' visits to it (team and field, before first contact) hold there, read from at
# least PLAYER_TRANSIT_MIN_VISITS visits. A duel's result: his kills and death up to PLAYER_DUEL_SEC after his first
# contact. A card shows a split (lineup, buy, match) from PLAYER_CARD_MIN_ROUNDS rounds; fewer are listed, unread.
PLAYER_HOLD_MIN_SEC: float = 4.0
PLAYER_SPOT_END: str = "own"
PLAYER_TRANSIT_HELD_SHARE: float = 0.3
PLAYER_TRANSIT_MIN_VISITS: int = 30
PLAYER_TRANSIT_SPOT_SEC: float = 8.0           # a stay in a transit area is a spot from this long (Red Room)
PLAYER_DUEL_SEC: float = 3.0
PLAYER_CARD_MIN_ROUNDS: int = 5
# The cards against the field (ct_cards.versus): a team rate (a player's or the team's push rate at an area, the share
# of rounds someone holds it) against the field's, its luck check exact within matches (each match deals its Ys at
# random among its own team and field units: indicators' search.match_p, both tails, p twice the smaller), BH over
# every comparison on the page. "FUT-specific" at q <= PLAYER_FIELD_Q with a gap of PLAYER_FIELD_POINTS or more the
# same way as within the matches; "like other teams" within PLAYER_FIELD_SAME_POINTS with PLAYER_FIELD_MIN_N units or
# more on both sides; else "unclear".
PLAYER_FIELD_Q: float = 0.10
PLAYER_FIELD_POINTS: float = 0.10
PLAYER_FIELD_SAME_POINTS: float = 0.05
PLAYER_FIELD_MIN_N: int = 20
TIMEOUT_STEP_TICKS: int = 32                 # events/timeouts.py: the timeout flags read every this many ticks
# Event outcomes in the indicator search (src/layer3_reads/indicators/events_y.py): in a round without the event, X
# counts before (capped by the window end) the event's own start times spread over those rounds ("matched"), its
# median start ("median") or the window end alone ("window")
EVENTY_NO_EVENT_CUT: str = "matched"
# ─────────────────────────── FINDINGS: READS AND LAWS (the rest of FINDINGS_ is the next block) ──────────────────────
# Reads and the map's laws (section 2.B and 4; findings/signs.py, laws.py, reads.py). The states a read predicts:
# the scouted CTs' living players per group at their setup (group, at least, at most), the scouted Ts' hit within
# SOON or not for QUIET seconds after the checkpoint (and the site, a plan change). A law needs LAW_MIN_ROUNDS field
# rounds with the sign and without it; a team-only read SCAN_MIN_ROUNDS on each side and FINDINGS_LAW_P (one-sided
# Fisher) before it is picked again without each match: it passes when the same sign is picked in PICK_SHARE of the
# folds and the left-out rounds beat the state's base rate by FINDINGS_MIN_GAIN. Laws and reads whose signs share
# ROOT_OVERLAP of their rounds (Jaccard) are one card. A departure: the team against the pool in the law's cell,
# Fisher two-sided, BH over the laws at READ_MAX_Q (the laws' confirmations are corrected the same way).
FINDINGS_READ_DEFENDERS: tuple = (("B", 3, None), ("A", 2, None), ("Mid", 2, None), ("A", None, 1), ("B", None, 2))
FINDINGS_READ_SOON_SEC: float = 15.0
FINDINGS_READ_QUIET_SEC: float = 30.0
FINDINGS_LAW_MIN_ROUNDS: int = 8
FINDINGS_SCAN_MIN_ROUNDS: int = 6
FINDINGS_PICK_SHARE: float = 0.7
FINDINGS_ROOT_OVERLAP: float = 0.6
FINDINGS_READ_MAX_Q: float = 0.10
# A round is still open at a checkpoint with fewer than OPEN_KILLS deaths by then (more and the kills decide it). A read
# never takes its sign from the ground its state counts (a group's defenders, a site: signs.on_ground). An absence is a
# sign only for the kinds of ABSENCE_SIGNS, the ones the reader cannot miss (the kill feed, his own side's fights).
# A read must also hold within the buy: its luck check exact within match x the scouted side's buy (full or not) at
# FINDINGS_CONFIRM_P; a state the buy itself moves on the map is checked as a law of the buy (reads.buy_laws).
FINDINGS_OPEN_KILLS: int = 3
FINDINGS_ABSENCE_SIGNS: tuple = ("kill", "fight")
# A read whose state counts the scouted side's players in a group must beat the removal model: its luck check exact
# within match x the players heard away from the group by W (capped at REMOVAL_CAP), with under REMOVAL_MAX_SHARE of
# its gain given by that model alone, else heard players simply cannot be there. The removal model itself is one counting card per map (COUNT_READ: map -> (group, W, areas, their words)):
# REMOVAL_CAP or more heard there means at most REMOVAL_CAP - 1 in the group, none heard means REMOVAL_CAP or more.
FINDINGS_REMOVAL_CAP: int = 3
FINDINGS_REMOVAL_MAX_SHARE: float = 0.5
FINDINGS_COUNT_READ: dict = {"de_ancient": ("B", 15.0, ("Middle", "Connector", "Donut"), "in Mid and Donut")}
# ─────────────────────────── FINDINGS (src/layer3_reads/findings/; designs/indicators_v2_design.md) ──────────────────
# The gate of a card (section 1): a reader's checkpoint W, the rounds still open at W (the T hit this long after W, or
# never), the median lead a T-side read needs; the gain over the team's otherwise rate, the shrunk rate of a "they do"
# card (at least) and of a "they do not" card (at most); the rounds with X (a named hypothesis: fewer), the matches in
# the direction (share and count). The pace Ys: a hit by FAST, no hit before SLOW (seconds since freeze end).
FINDINGS_CHECKPOINTS_SEC: tuple = (15.0, 20.0, 25.0)
FINDINGS_MIN_LEAD_SEC: float = 5.0
FINDINGS_USEFUL_LEAD_SEC: float = 10.0
FINDINGS_MIN_GAIN: float = 0.20
FINDINGS_MIN_RATE: float = 0.55
FINDINGS_MAX_RATE_NOT: float = 0.15
FINDINGS_MIN_ROUNDS: int = 8
FINDINGS_MIN_ROUNDS_NAMED: int = 6
FINDINGS_MIN_MATCH_SHARE: float = 0.7
FINDINGS_MIN_MATCHES: int = 5
FINDINGS_FAST_HIT_SEC: float = 25.0
FINDINGS_SLOW_HIT_SEC: float = 60.0
# The situations (section 2.A, frame.py's CONTEXTS by id): known to both sides before the round; the ones that read
# the round order are also checked by the order shuffle (frame.SEQUENCE).
FINDINGS_CONTEXTS: tuple = ("pistol", "round2", "won_last", "lost_last", "won2", "lost2", "ahead", "behind",
                            "ahead3", "behind3", "own_timeout", "their_timeout", "other_cheap", "own_not_full",
                            "second_half", "match_point", "prev_A", "prev_B", "prev_A_t_won", "prev_A_t_lost",
                            "prev_B_t_won", "prev_B_t_lost")
# Statistics (section 4.5, 5): every rate is shrunk toward the field's rate in the same cell with this many rounds'
# weight (the team's otherwise rate when the field has fewer than FINDINGS_PRIOR_FIELD_MIN rounds there); the weight
# is fitted from the between-team spread (beta-binomial, method of moments) once a map has FINDINGS_PRIOR_FIT_TEAMS
# teams. A map's law: pooled one-sided Fisher at FINDINGS_LAW_P, confirmed on the team at FINDINGS_CONFIRM_P. The
# field "shows the effect" (theirs / the map's) at FINDINGS_FIELD_P within its matches, with FINDINGS_MIN_GAIN; the
# team "breaks" the map's when its rate in the cell differs from the field's at FINDINGS_FIELD_P (Fisher, two-sided).
FINDINGS_PRIOR_ROUNDS: float = 8.0
FINDINGS_PRIOR_FIELD_MIN: int = 8
FINDINGS_PRIOR_FIT_TEAMS: int = 15
FINDINGS_LAW_P: float = 0.01
FINDINGS_CONFIRM_P: float = 0.05
FINDINGS_FIELD_P: float = 0.05
FINDINGS_PAGE_MAX: int = 12
# Situations (kind A, findings/situations.py): the grid's T Ys add a hit by MID_HIT (the pace threshold's check, so
# a story is not the threshold's pick); the CT Ys are the defenders per group at the setup, (group, count, ">=" or
# "<="). A cell is asked with at least GRID_MIN_ROUNDS rounds with the context and without it; a single cell is a
# card at BH q GRID_Q over the grid. The order shuffle (the contexts that read the round order): ORDER_RUNS shuffles
# of the rounds within each half.
FINDINGS_MID_HIT_SEC: float = 35.0
FINDINGS_CT_STACKS: tuple = (("B", 3, ">="), ("A", 2, ">="), ("Mid", 2, ">="), ("Mid", 3, ">="), ("A", 1, "<="))
FINDINGS_GRID_MIN_ROUNDS: int = 6
FINDINGS_GRID_Q: float = 0.10
FINDINGS_ORDER_RUNS: int = 3000
FINDINGS_ORDER_SEED: int = 5
# The declared stories (section 5): id -> (side, words, members (context, Y, +1 the Y more often / -1 less often)).
# Declared, never found: a story's p is its smallest member's (in the declared direction) times its members; a card
# at STORY_P or under.
FINDINGS_STORIES: dict = {
    "pace_momentum": ("T", "momentum sets their pace: winning, they play slow and adapt; after a lost B hit, fast",
                      (("won2", "fast", -1), ("prev_B_t_lost", "fast", 1), ("won2", "plan_change", 1))),
    "site_previous": ("T", "the round before sets their site: they go back to a site that worked, leave one that "
                      "failed", (("prev_A_t_won", "hit_A", 1), ("prev_B_t_won", "hit_B", 1),
                                 ("prev_A_t_lost", "hit_A", -1), ("prev_B_t_lost", "hit_B", -1))),
    "ct_numbers_buy": ("CT", "the Ts' buy sets their numbers: against a cheap T buy they stack B",
                       (("other_cheap", "stack_B3", 1), ("other_cheap", "stack_A1", 1))),
}
FINDINGS_STORY_P: float = 0.05
# Habits (kind C, findings/habits.py, section 2.C): the list asked; an early push / grenade by EARLY_PUSH / EARLY_UTILITY
# seconds; what a push got: kills and deaths by HABIT_OUTCOME. A habit is a card from FINDINGS_MIN_ROUNDS rounds in
# FINDINGS_MIN_MATCHES matches, at least HABIT_MIN_RATE of his opportunities (a rate to plan on: a habit of one round
# in ten is not one), when it is HABIT_MIN_SHARE of his opportunities or HABIT_TEAM_SHARE of the team's
# rounds with it. A spot's repeat (same spot as his previous round, against the order shuffled within each match):
# a lead at BH q REPEAT_Q over the players asked.
FINDINGS_HABITS: tuple = ("ct_spot", "ct_awp_spot", "ct_early_push", "ct_opening_duel", "t_entry", "t_lurk",
                          "t_opening_death", "early_grenade", "team_utility", "team_round_play", "spot_repeat")
FINDINGS_EARLY_PUSH_SEC: float = 30.0
FINDINGS_EARLY_UTILITY_SEC: float = 15.0
FINDINGS_HABIT_OUTCOME_SEC: float = 40.0
FINDINGS_HABIT_MIN_SHARE: float = 0.6
FINDINGS_HABIT_MIN_RATE: float = 0.25
FINDINGS_HABIT_TEAM_SHARE: float = 0.7
FINDINGS_REPEAT_Q: float = 0.10
FINDINGS_REPEAT_RUNS: int = 2000
# The coach's hypotheses (kind D, findings/hypotheses.py): each tested alone in its stated direction, borne out at this p.
FINDINGS_HYPOTHESIS_P: float = 0.05
# The coach's questions (findings/questions*.py; designs/coach_questions.md): the fixed list per Indicators tab, each
# one share against the other teams' (or the team's own otherwise). Under MIN_ROUNDS in the situation nothing is
# claimed. A Finding: q at most Q within the tab's questions of one side, a difference of MIN_GAIN, the direction in
# MIN_MATCH_SHARE of the matches once MIN_MATCHES can say; a Lead: p at most LEAD_P alone with the same difference.
QUESTIONS_MIN_ROUNDS: int = 6
QUESTIONS_Q: float = 0.10
QUESTIONS_LEAD_P: float = 0.10
QUESTIONS_MIN_GAIN: float = 0.15
QUESTIONS_MIN_MATCH_SHARE: float = 0.7
QUESTIONS_MIN_MATCHES: int = 3
QUESTIONS_EARLY_SEC: float = 20.0            # "early": a push in the first seconds of the round
QUESTIONS_STACK_MIN: int = 4                 # a stack: this many living players in one group at the setup
QUESTIONS_THREE_B: int = 3                   # "three on B" / "two Mid": the CT numbers asked about
QUESTIONS_TWO_MID: int = 2
QUESTIONS_FULL_UTILITY: int = 15             # a full-utility gun round: grenades carried by the five
QUESTIONS_ECO_HURT_KILLS: int = 2            # an eco that hurts: kills in the round
QUESTIONS_EARLY_UTILITY_SEC: float = 15.0    # CT early utility: N grenades of theirs by this
QUESTIONS_EARLY_UTILITY_N: int = 3
QUESTIONS_DENY_SEC: float = 25.0             # T utility denied: N CT grenades on the plan's side by this
QUESTIONS_DENY_N: int = 2
QUESTIONS_MAN_DOWN_SEC: float = 30.0         # down a man: fewer alive than the other side at this moment
QUESTIONS_LATE_CHANGE_SEC: float = 60.0      # a late plan change: after this
QUESTIONS_LATE_ROUND_SEC: float = 80.0       # a late round: still going at this
QUESTIONS_FLASHED_MIN: int = 2               # flashes that land: enemies blinded in the round
QUESTIONS_PUSH_KILL_SEC: float = 3.0         # a push's kill or death: within the push, or this long after it
QUESTIONS_LAST_HALF_ROUND: int = 12          # the regulation half's last round
# ─────────────────────────── T ROTATIONS (src/layer2_round/t_rotations.py; designs/t_rotations_design.md) ──────────
# (prefix TROT_: ROT_ is layer 1's Rotating macrostate.) A rotation: MIN_PLAYERS Ts held one group's approach (A or
# B: staging + entrances + site; Mid: the mid regions) together for SETUP_SEC, from SETUP_FROM_SEC on; then that many
# of them left it for the other site's approach before the plant, each one's NavMesh distance to that site falling
# PROGRESS_U or more from his departure (read back from his arrival while the distance rises by DEPART_TOL_U steps, up
# to a DEPART_HOLD_SEC hold) to his arrival, within MOVE_MAX_SEC, the departures within SYNC_SEC of each other. A
# lurker's walk is one or two players: never one.
TROT_MIN_PLAYERS: int = 3
TROT_SETUP_SEC: float = 5.0
TROT_SETUP_FROM_SEC: float = 15.0
TROT_PROGRESS_U: float = 1000.0
TROT_DEPART_TOL_U: float = 150.0
TROT_DEPART_HOLD_SEC: float = 8.0
TROT_MOVE_MAX_SEC: float = 45.0
TROT_SYNC_SEC: float = 15.0
# A fake (t_rotations.py): the Ts worked one site from MIN_START_SEC on (a site call there, staples and the map's
# opening utility left out, or a firearm duel in its entrances), then hit the other within MAX_GAP_SEC of the last
# of it, with no hit at the first. Earlier, the opening utility of nearly every round on Ancient (the B Frontside
# molotov at 1:41-1:44) is no work. The map's opening utility: lineups thrown before MIN_START_SEC in OPENER_SHARE or
# more of the buy rounds of both the scouted team and the field (src/layer3_reads/rotations/openers.py). A touch of
# the other site (any of these) and a hit more than MAX_GAP_SEC after its last is "a late call after a default".
PLAY_FAKE_MIN_START_SEC: float = 15.0
PLAY_FAKE_MAX_GAP_SEC: float = 35.0
PLAY_FAKE_OPENER_SHARE: float = 0.25
# What the Ts knew (src/layer2_round/t_rotation_cues.py): the clock cues, as the time left (s) on the round clock.
TROT_CUE_CLOCK_SEC: tuple = (75.0, 60.0, 45.0, 30.0)
# ─────────────────────────── PLAN CHANGES (src/layer2_round/plan_changes.py; designs/plan_changes_design.md) ─────────
# T: the plan is the first site committed to. A stack: STACK_MIN or more of the side in one site's approach and at
# most STACK_OTHER_MAX in the other's (the setup formation, or TROT_MIN_PLAYERS set up there); anything else commits
# to nothing. The change's time is the movers' (the TROT_ rules above).
PLAN_T_STACK_MIN: int = 3
PLAN_T_STACK_OTHER_MAX: int = 1
# CT: MIN_PLAYERS or more CTs who held one site leave it for the other, each his NavMesh distance to it falling
# PROGRESS_U within MOVE_MAX_SEC, the departures within SYNC_SEC of each other, before the plant (after it: a retake).
PLAN_CT_MIN_PLAYERS: int = 2
PLAN_CT_PROGRESS_U: float = 1000.0
PLAN_CT_MOVE_MAX_SEC: float = 30.0
PLAN_CT_SYNC_SEC: float = 10.0
# The search with Y = the plan change (src/layer3_reads/rotations/): a round without one is read up to its plant or its
# end; a CT round also never past the moment fewer than PLAN_CT_MIN_PLAYERS CTs are alive (no change can be made after).
# ─────────────────────────── APP PIPELINE (src/app/pipeline: team creation, demo intake, background jobs) ─────────────
# Two demo teams are one team when they share this many players (a stand-in or two leaves the core together); a
# player outside the usual five is proposed as a stand-in once he played VIEWER_STANDIN_ROUNDS rounds for the team.
APP_TEAM_SAME_PLAYERS: int = 3
APP_JOB_WORKERS: int = 1                       # jobs run at once (one per team at most): the builders are heavy
APP_JOB_LOG_LINES: int = 60                    # the job's log tail kept for the page
APP_JOB_WRITE_SEC: float = 1.0                 # a running job's file is rewritten at most this often (the page polls each 1 s)
APP_JSON_REPLACE_TRIES: int = 8                # Windows refuses to replace a file a reader has open for that instant: tries,
APP_JSON_REPLACE_WAIT_SEC: float = 0.1         # ... waiting this much longer before each (about 3.6 s in all)
# Rough seconds of each step for 10 demos on the founder's laptop (FUT, caches warm; the formations as measured once
# they stopped running the indicator search again): the progress bar's weights and the steps' shares of the cores,
# grown with the map's demo count by APP_JOB_STEP_EXP; a new demo's first parse costs about APP_JOB_PARSE_SEC.
APP_JOB_STEP_SEC: dict = {"plan_changes": 31.0, "indicators_T": 197.0, "indicators_CT": 137.0, "formation_T": 35.0,
                          "formation_CT": 30.0, "playmatch_T": 4.0, "playmatch_CT": 4.0, "ct_pushes": 37.0,
                          "overview": 40.0, "replay_rounds": 40.0, "prepare": 60.0}
APP_JOB_PARSE_SEC: float = 60.0
APP_JOB_CACHED_SEC: float = 3.0
# ─────────────────────────── APP INTAKE (src/app/pipeline/upload.py, unpack.py, demo_header.py, matches.py) ──────────
# Every upload is hostile until proven a CS2 demo. The request: Content-Length required and at most UPLOAD_MAX_BYTES,
# streamed to disk, at most UPLOAD_MAX_PARTS parts, each part's headers at most UPLOAD_HEADER_MAX bytes; a connection
# silent for UPLOAD_IDLE_SEC is dropped; UPLOAD_MAX_CONCURRENT uploads stream at once; a new upload waits for none:
# with JOB_MAX_ACTIVE jobs queued or running (JOB_MAX_ACTIVE_PER_TEAM for one team) it is refused (429).
APP_UPLOAD_MAX_BYTES: int = 10 * 1024 ** 3
APP_UPLOAD_MAX_PARTS: int = 64
APP_UPLOAD_HEADER_MAX: int = 16 * 1024
APP_UPLOAD_IDLE_SEC: float = 120.0
# python -m src.app --share https://<tunnel>: the app also answers that one address (an ngrok tunnel); with this
# environment variable set, every request needs that password (HTTP Basic, any user name), at least this many characters
APP_SHARE_PASSWORD_ENV: str = "CORAVELA_SHARE_PASSWORD"
APP_SHARE_PASSWORD_MIN: int = 12
# The app's login (src/app/users.py): users in this file of the workspace or served bundle; with any, every request
# needs one (the login page's session, or HTTP Basic). A new user's login works this many days unless told otherwise; the hash's PBKDF2 rounds.
APP_USERS_FILE: str = "users.json"
APP_SESSIONS_FILE: str = "sessions.json"     # the login form's sessions (the token's hash), beside the users
APP_SESSION_DAYS: int = 7                    # a login lasts this long (or until logout, or the user expires)
APP_LOGIN_FAIL_PAUSE_SEC: float = 1.0       # a wrong login waits this long before answering (slows guessing)
APP_USERS_DAYS: int = 7
APP_USERS_PBKDF2_ROUNDS: int = 200_000
# python -m src.app --serve <bundle> (src/app/DEPLOY.md): a round asked with the bundle's version is kept this long by
# the browser without asking again (a year: a new publish is a new version, so a kept round is never stale)
APP_SERVE_ROUND_MAX_AGE_SEC: int = 365 * 24 * 3600
APP_UPLOAD_MAX_CONCURRENT: int = 2
APP_JOB_MAX_ACTIVE: int = 8
APP_JOB_MAX_ACTIVE_PER_TEAM: int = 2
# Disk: a team's folder (demos, results) plus its uploads waiting in jobs stays under TEAM_QUOTA_BYTES; an upload that
# would leave less than DISK_RESERVE_BYTES free on the workspace's disk is refused (507).
APP_TEAM_QUOTA_BYTES: int = 50 * 1024 ** 3
APP_DISK_RESERVE_BYTES: int = 5 * 1024 ** 3
# Unpacking one upload (its own process): everything written at most UNPACK_MAX_TOTAL_BYTES (and the team's quota
# left), at most UNPACK_MAX_FILES entries over all its archives, one demo at most DEMO_MAX_BYTES; an archive (or one
# member, where the format tells its packed size) unpacking to more than UNPACK_MAX_RATIO times its packed size, past
# UNPACK_RATIO_FLOOR bytes, is a bomb. An archive may hold archives UNPACK_MAX_NESTING levels deep (1: a .rar inside
# the uploaded .zip, never a .zip inside that .rar). All counted while the bytes are written, not taken from headers.
# The unpack process gets at most UNPACK_MEMORY_MB of address space and UNPACK_CPU_SEC of CPU (Linux; not Windows).
APP_UNPACK_MAX_TOTAL_BYTES: int = 24 * 1024 ** 3
APP_UNPACK_MAX_FILES: int = 200
APP_DEMO_MAX_BYTES: int = 2 * 1024 ** 3
APP_UNPACK_MAX_RATIO: float = 20.0
APP_UNPACK_RATIO_FLOOR: int = 16 * 1024 ** 2
APP_UNPACK_MAX_NESTING: int = 1
APP_UNPACK_MEMORY_MB: int = 3072
APP_UNPACK_CPU_SEC: int = 1800
APP_UNPACK_SEC_PER_GB: float = 20.0           # the unpack step's progress weight
# Two demos are maps of one match when both their teams are the same (APP_TEAM_SAME_PLAYERS each) and they were
# recorded within MATCH_GAP_SEC of each other (the archive's file times; without times, when they came in one archive).
APP_MATCH_GAP_SEC: float = 4 * 3600.0
# POST {"paths": [...]}: demos already on this machine, referenced. For the local app and the fixture only: a hosted
# server must set this False (it lets a client point the server at any .dem file on its disk).
APP_LOCAL_PATHS: bool = True
# ─────────────────────────── APP OVERVIEW (src/app/compute/: roles.py, pace.py, map_overview.py) ─────────────────────
# Roles are named only from enough rounds (MIN_ROUNDS on the side) and only to the team's leader in each, when his
# share clears the bar: AWPer = rounds with an AWP (economy.t_awps' rule: his active weapon before the plant, a pick-up
# after a teammate's AWP died not counted) over his rounds; entry = the team's entries (layer 2's round_roles) over the
# T rounds with a site attempt he played; lurker = rounds lurking (round_roles) over his T rounds; anchor = a CT whose
# card's main area (the CT cards' holds) is on a site's side (role A or B, not Mid), held in ANCHOR_MIN_SHARE of rounds.
APP_ROLE_MIN_ROUNDS: int = 10
APP_ROLE_AWP_MIN_SHARE: float = 0.35
APP_ROLE_ENTRY_MIN_SHARE: float = 0.25
APP_ROLE_LURK_MIN_SHARE: float = 0.2
APP_ROLE_ANCHOR_MIN_SHARE: float = 0.5
# Pace (T): the team left spawn when SPAWN_LEFT_PLAYERS of its living players stand outside T spawn; a hit (layer 2's
# primary attempt, one-man hits left out) is fast up to TACTICS_STRAT_FAST_HIT_SEC (the strats' fast execute), slow
# from SLOW_HIT_SEC (0:50 left on the round clock), normal between; a round with no team hit is counted apart.
APP_PACE_SPAWN_LEFT_PLAYERS: int = 3
APP_PACE_SLOW_HIT_SEC: float = 65.0
APP_PACE_SAME_SEC: float = 5.0             # the team's median hit within this of the other teams' reads "about as fast"
# --- app phase 2: perf ---
# How much of a job runs at once (src/app/pipeline/parallel.py): demos parsed and prepared side by side, then the
# builders (maps, sides) side by side, each step once the steps it reads have ended. 0 = one per core, at most one per
# APP_PIPELINE_WORKER_GB of the machine's memory (a demo's first parse peaked at 1.6 to 2.9 GB on the FUT demos). The
# results are the same for every value; 1 runs everything one at a time, as before.
APP_PIPELINE_WORKERS: int = 6
APP_PIPELINE_WORKER_GB: float = 3.0
# How each step's time grows with the map's demos (time ~ demos ** exponent), fitted on FUT at 3, 5 and 10 demos (20
# Nov 2026): the progress bar's weights and the share of cores each running step's own loops get. The indicators grow
# fastest (each player level is searched again without each match). Absent: 1.
APP_JOB_STEP_EXP: dict = {"indicators_T": 1.8, "indicators_CT": 1.6, "formation_T": 1.3, "formation_CT": 1.35,
                          "playmatch_T": 1.4, "playmatch_CT": 1.4, "ct_pushes": 1.35, "overview": 1.15,
                          "plan_changes": 1.0, "replay_rounds": 1.0, "prepare": 1.0}
# --- app phase 2: movement ---
# src/app/compute/movement.py: how the team moves, each number next to the other teams'. Rounds are read up to the plant.
APP_JOB_STEP_SEC["movement"] = 45.0          # the pipeline's movement step (src/app/pipeline/build.py), as the others
APP_MOVE_BIN_SEC: float = 5.0                # spread and ground are read every this many seconds ...
APP_MOVE_CLOCK_SEC: float = 90.0             # ... up to this far into the round
APP_MOVE_MIN_ALIVE: int = 4                  # spread and shape only with this many players alive
APP_MOVE_PACK_U: float = 1000.0              # one group: players within this on foot of each other (region matrix), chained
APP_MOVE_SHAPE_AT_SEC: tuple = (20.0, 40.0, 60.0)   # pack / split / spread out read at these moments
APP_MOVE_EARLY_SEC: float = 20.0             # a key area taken early: its first player there by this
APP_MOVE_SPREAD_AT_SEC: float = 30.0         # the spread and ground the findings quote (one of the bins)
APP_MOVE_LANE_SEC: float = 20.0              # each player's lane: where he stood this far in
APP_MOVE_STILL_FROM_SEC: float = 10.0        # the stop: from this far in (or when they left spawn, if later) ...
APP_MOVE_STILL_SPEED: float = 150.0          # ... no more than STILL_MOVING living players faster than this (u/s: a run,
APP_MOVE_STILL_MOVING: int = 1               # not a shift-walk) ...
APP_MOVE_STILL_SEC: float = 3.0              # ... for this long
APP_MOVE_DEFAULT_WAIT_SEC: float = 8.0       # T: a default then a hit when the stop came this long or more before the hit
APP_MOVE_PHASES_SEC: tuple = (30.0, 60.0)    # the heat maps' phases: up to the first, up to the second, after
APP_MOVE_HEAT_CELL_PX: int = 32              # a heat cell, radar pixels (of 1024)
APP_MOVE_HEAT_MIN_SEC: float = 0.05          # a cell is kept when either side spent this many player-seconds a round there
APP_MOVE_HEAT_REGIONS: int = 3               # per phase, the regions with the largest gaps in time spent listed (each way) ...
APP_MOVE_HEAT_ROUND_SEC: float = 1.0         # ... each with the team's rounds that spent this many player-seconds there
APP_MOVE_MIN_ROUNDS: int = 8                 # a finding needs this many rounds on both sides of the comparison
APP_MOVE_SAME_SEC: float = 3.0               # findings: gaps under these read "about the same" (seconds, shares, units,
APP_MOVE_SAME_SHARE: float = 0.1             # regions) ...
APP_MOVE_SAME_U: float = 300.0
APP_MOVE_SAME_REGIONS: float = 2.0
APP_MOVE_FINDING_Z: float = 2.0              # ... and a kept gap is this many standard errors (movement_words.py)
APP_MOVE_FINDINGS: int = 5                   # the findings listed, largest first
# --- app phase 2: economy ---
# src/app/compute/economy*.py. The buy classes are the parser's (round_info: pistol / eco / force / full) with one
# split: an eco on which the team still spent HALF_SPEND of its cash or more (armour, a few guns, the rest kept) is a
# half buy. What the other side can work out before a buy (economy_ledger.py): the score, the loss bonus, last round's
# result, its kills (by weapon) and survivors with the gear they kept, and the money estimated from those by the game's
# rewards below (CS2, checked Nov 2026), player by player (economy_money.py), starting from START_MONEY a player each
# half (OT_START_MONEY in overtime) plus the free pistol, capped at MAX_MONEY; a survivor carries in his guns and
# grenades left (KEPT_PRICE), a defuse kit and his armour while it is ARMOUR_KEPT or more.
APP_ECON_HALF_SPEND: float = 0.3
APP_ECON_START_MONEY: int = 800
APP_ECON_OT_START_MONEY: int = 12500
APP_ECON_MAX_MONEY: int = 16000                # a player's cap
APP_ECON_WIN_REWARD: dict = {"ct_killed": 3250, "bomb_exploded": 3500, "t_killed": 3250, "bomb_defused": 3500,
                             "time_ran_out": 3250, "target_saved": 3250}   # round_end reason -> each winner's reward
APP_ECON_KEPT_PRICE: dict = {                 # a survivor's pistol and grenades (short names), for the gear he keeps
    "Glock": 200, "USP": 200, "P2000": 200, "P250": 300, "Five7": 500, "Tec9": 500, "CZ75": 500, "Deagle": 700,
    "R8": 600, "Duals": 300, "D. Berettas": 300, "Zeus": 200,
    "Smoke": 300, "Flash": 200, "HE": 300, "Molotov": 400, "Inc": 500, "Decoy": 50, "kit": 400}
APP_ECON_SIDE_ONLY: dict = {                  # what only one side can buy: held by the other side, it was picked up
    "T": ("AK", "Galil", "SG", "G3SG1", "Tec9", "MAC10", "Molotov", "Glock"),
    "CT": ("M4A4", "M4A1S", "M4A1_S", "FAMAS", "AUG", "SCAR", "MP9", "Five7", "Inc", "USP", "P2000")}
APP_ECON_ARMOUR_KEPT: int = 70                 # a survivor's armour counts as kept from this much on (of 100)
APP_ECON_PLANT_LOSS: int = 800                 # each T, a round lost after the plant
APP_ECON_OBJECTIVE: int = 300                  # the planter, the defuser
APP_ECON_KILL_DEFAULT: int = 300               # a kill's reward, unless its weapon (the kill event's name) is below
APP_ECON_KILL_REWARD: dict = {"awp": 100, "cz75a": 100, "mac10": 600, "mp9": 600, "mp7": 600, "mp5sd": 600,
                              "ump45": 600, "bizon": 600, "p90": 300, "nova": 900, "sawedoff": 900, "mag7": 900,
                              "xm1014": 600, "taser": 0, "planted_c4": 0, "world": 0, "knife": 1500}
# The prediction (economy_predict.py): a table of the buy per situation (the money as the other side can estimate it,
# in bands of a full buy, and last round's result), a cell read only from CELL_MIN rounds or more, else the coarser
# cell. A rate is "more" or "less" than the other teams' when the gap could hardly be chance (one-sided
# test under CHANCE) and both have MIN_N rounds; fewer rounds say "too few rounds".
APP_ECON_CELL_MIN: int = 5
APP_ECON_BANDS: tuple = (0.5, 0.75, 1.0)       # the estimated money as a share of a full buy (ECON_FULL_BUY): the
                                              # table's money bands, picked among 7 tables on the same 10 FUT demos
                                              # (both teams, both sides, one match left out at a time): these bands
                                              # with last round's result called 337 of 412 buys, the plain guess 318,
                                              # the full / save / broken option 312, the best of the 7 343 (+ last
                                              # round's buy; kept: the gap is within what one match changes)
APP_ECON_MIN_N: int = 5
APP_ECON_CHANCE: float = 0.05
APP_ECON_BREAK_MIN: int = 2                    # a broken pattern is listed from this many rounds
APP_JOB_STEP_SEC["economy"] = 20.0             # the pipeline's economy step (progress weight, 10 demos)
# --- app phase 2: saves ---
# src/app/compute/saves.py (module doc): a player alive at the end of a lost round saved when his last stretch without
# damage dealt and without coming APPROACH_U closer to the objective (the planted site, else the nearer site) lasted
# MIN_SEC and ended FAR_U or farther from it. Retakes and post-plant holds: src/app/compute/saves_plant.py.
APP_SAVE_APPROACH_U: float = 300.0
APP_SAVE_MIN_SEC: float = 5.0
APP_SAVE_FAR_U: float = 800.0
APP_SAVE_AWAY_U: float = 600.0                # caught saving: he died after falling back this much in the stretch,
APP_SAVE_LATE_SEC: float = 30.0               # ... outnumbered two to one or by two, or with this little time left
APP_RETAKE_TOGETHER_SEC: float = 5.0          # a retake came together when every CT stepped on the site this close after the first
APP_POSTPLANT_LOOK_SEC: float = 10.0          # the Ts' post-plant spots are read this long after the plant
APP_JOB_STEP_SEC["saves"] = 35.0              # the pipeline's step weight (seconds for 10 demos, warm caches)
# Setup timeline (src/layer2_round/setup_timeline.py): method 2 for the T side's setups, built without the hit detector.
# A player holds when he stays alive within SETUP_TL_HOLD_RADIUS_U of one point for SETUP_TL_MIN_HOLD_SEC or more
# (ct_holds.holds: small moves and jiggles allowed); a set is SETUP_TL_MIN_PLAYERS or more living Ts holding at the
# same time inside one site's approach for SETUP_TL_MIN_SET_SEC or more, read up to the plant; sets at one site less
# than SETUP_TL_MERGE_SEC apart are one setup.
SETUP_TL_MIN_PLAYERS: int = 3
SETUP_TL_MIN_HOLD_SEC: float = 3.0
SETUP_TL_HOLD_RADIUS_U: float = 250.0
SETUP_TL_MIN_SET_SEC: float = 1.0
SETUP_TL_MERGE_SEC: float = 3.0
# The setup cross-check (src/layer3_reads/setup_check/): T grenades count as work on an earlier setup's site when
# thrown from this long before the setup starts to formation matching's setup moment (the opening utility, thrown
# before PLAY_FAKE_MIN_START_SEC, left out), landing on the site or in its door.
SETUPCHECK_UTIL_LEAD_SEC: float = 5.0
# The Ask chat (designs/chat_design.md): an LLM turns a coach's question into typed queries over the team's facts
# (results/general/facts.json), the code counts, the LLM writes every number as a reference to a result cell,
# src/app/chat/render.py prints it, src/app/chat/verify.py refuses free digits and quantity words. CHAT_FEW_ROUNDS
# only adds a "wide interval" warning, it never hides a result.
CHAT_MODEL: str = "claude-haiku-5-5"
CHAT_API_KEY_ENV: str = "ANTHROPIC_API_KEY"
CHAT_MAX_TOKENS: int = 2048                   # per model call
CHAT_MAX_STEPS: int = 10                      # data tool calls per question before the loop gives up (typical: 2-4; a lookup
                                              # fixed once or twice and a search beside it take a few more)
CHAT_MAX_REJECTED: int = 5                    # queries refused before running (a malformed spec, a refused lookup) that do not
                                              # count as CHAT_MAX_STEPS steps; past them they do
CHAT_VERIFY_RETRIES: int = 2                  # retries after a bad ref or a refused word (each: one model call more)
CHAT_CI_LEVEL: float = 0.95                   # Wilson interval on every share and rate
CHAT_ROUND_DIGITS: int = 3                    # results' numbers are rounded once, in the query engine
CHAT_ROWS_MAX: int = 50                       # rows a query returns (the rest counted, not listed)
CHAT_FEW_ROUNDS: int = 5                      # under this many rounds a result warns that its interval is wide
# a filtered or grouped rate / share also carries its baseline (query.py, column `base`): the same measure with every
# round filter dropped but these round columns, the question's scope (the rest is the condition the coach asked about)
CHAT_BASE_SCOPE: tuple = ("side", "map", "buy", "post_pistol", "pistol", "ot")
# The findings on a rate / share against its baseline (src/app/chat/findings.py): each row's own Fisher test against
# the rest of its base's rounds, Benjamini-Hochberg adjusted over the result's rows (column p_row). A row LEADS when
# p_row < CHAT_FINDING_P and |value - base| >= CHAT_FINDING_GAP; it sits AT its base when the gap is under
# CHAT_FINDING_GAP; between the two it is off its base but within luck.
CHAT_FINDING_P: float = 0.1
CHAT_FINDING_GAP: float = 0.1                 # a fraction: 0.1 = ten percentage points
# confounds: a result's rounds against its base's. The buy mix warns when the share of these buys (a round column of
# CHAT_FINDING_BUY_COLS) differs by CHAT_FINDING_MIX_GAP or more, and adds each row's rate on rounds where every such
# column is CHAT_FINDING_FULL_BUY; one value of CHAT_FINDING_DOMINANT_COLS warns when it holds more than half of the
# rounds (at least CHAT_SIMILAR_DOMINANT_MIN) and CHAT_FINDING_MIX_GAP more of them than of the base's
CHAT_FINDING_WEAK_BUYS: tuple = ("eco", "force", "half")
CHAT_FINDING_FULL_BUY: str = "full"
CHAT_FINDING_BUY_COLS: tuple = ("buy", "opp_buy")
CHAT_FINDING_MIX_GAP: float = 0.1
CHAT_FINDING_DOMINANT_COLS: tuple = ("opponent", "match")
CHAT_HISTORY_TURNS: int = 4                   # earlier questions (each with its answer's text) sent with a new one; older ones dropped
CHAT_MAX_MESSAGES: int = 40                   # a request's history, newest last (POST /api/teams/<id>/chat)
CHAT_MAX_CHARS: int = 8000                    # one message
CHAT_MAX_TOTAL_CHARS: int = 60000             # the whole history
CHAT_NEAR_MISSES: int = 3                     # closest values / names a rejected query suggests
CHAT_NEAR_MISS_CUTOFF: float = 0.6            # difflib similarity a suggestion needs
CHAT_TRUNCATION_RETRIES: int = 1              # shorter answers asked for after a reply cut off at CHAT_MAX_TOKENS (own budget)
CHAT_WHY_LIST_MAX: int = 12                   # rows / columns / round keys a refused reference's `why` lists (render.py)
CHAT_EXTRA_DIGITS: int = 2                    # decimals a value column may gain so two rows do not print alike (render.py)
CHAT_CHI2_MIN_EXPECTED: float = 5.0           # under this expected count the chi-square p is noted as approximate
CHAT_FLAG_NAME_MAX: int = 40                  # characters of a group_by exists flag's name (query.py)
CHAT_QUANTILES_MAX: int = 9                   # quantiles one query may ask for (query.py)
CHAT_SCHEMA_AMONG_SHARE: float = 0.75         # a value list is named "among <col>" only when it holds this share of that column's
CHAT_SCHEMA_VALUES_CHARS: int = 400          # a categorical value list longer than this is only counted in the prompt (the schema tool lists it)
# The claim audit (src/app/chat/audit.py, designs/chat_design.md section 4c): after an answer passes the checker, one
# more model call lists its claims in words, each supported / contradicted / unsupported by this turn's result cells;
# the code checks every cited cell and span. A contradicted claim sends the answer back (its own budget); an
# unsupported one is only flagged on the page. A failing audit never blocks the answer (`audit_ok: false`).
CHAT_AUDIT: bool = True
CHAT_AUDIT_MODEL: str | None = None           # None: CHAT_MODEL
CHAT_AUDIT_MAX_TOKENS: int = 4096             # the audit's reply (the claims as JSON: ~80 tokens a claim); cut off = failed
CHAT_AUDIT_RETRIES: int = 1                   # corrected answers asked for after a contradicted claim
CHAT_AUDIT_CODE_CHARS: int = 1500             # a lookup's program up to this long is shown to the audit whole; a longer one
                                              # only as its columns' sources (still whole when a column has none)
# The prompt cache (src/app/chat/llm.py): the fixed prefix (tools, system prompt with the schema) is written once and
# read at a tenth of the price or less; "5m" or "1h" (a 1h write costs more, 1.6x a 5m one on Sonnet 5.5, and pays
# off when the coach's questions come more than 5 minutes apart but at least twice an hour). The loop's own messages
# are always cached for 5 minutes (a breakpoint on the newest message at every step).
CHAT_CACHE_TTL: str = "5m"
# What the chat costs (src/app/chat/budget.py): Anthropic's list prices in USD per million tokens, from
# https://platform.claude.com/docs/en/about-claude/pricing (read 2026-12-01; Haiku 5.5: prompts up to 100k tokens,
# which every Ask call is). A model missing here is priced at the highest of each kind. The day's spend is kept in
# the workspace's chat_usage.json; past CHAT_DAILY_USD_CAP (None: no cap) the API answers 429 instead of calling the
# model, until the next local day.
CHAT_PRICES: dict = {
    "claude-sonnet-5-5": {"input": 2.0, "output": 10.0, "cache_write_5m": 2.5, "cache_write_1h": 4.0, "cache_read": 0.10},
    "claude-haiku-5-5": {"input": 0.10, "output": 0.50, "cache_write_5m": 0.125, "cache_write_1h": 0.20,
                         "cache_read": 0.01},
}
CHAT_DAILY_USD_CAP: float | None = None
# The questions a day the chat answers, all teams together (the client's allowance; the page shows what is left,
# never a price). Past it the API answers 429 until the next local day; None: no limit. CHAT_DAILY_USD_CAP stays the
# server's own safety net, never shown.
CHAT_DAILY_QUESTIONS: int | None = 50
CHAT_MOMENT_BEFORE_SEC: float = 10.0          # a replay moment's facts list what happened this long before it (moment.py)
CHAT_SPAN_MAX_SEC: float = 60.0               # the longest interval of a replay the coach can ask about (moment.py)
CHAT_SPAN_STEP_SEC: float = 0.5               # an interval's players are located this often for the regions they passed
CHAT_MOMENT_MAX_SEC: float = 600.0            # a moment's t (seconds since freeze end) beyond this is no moment of a round
# The tactical board (src/app/chat/board.py, designs/chat_design.md 5d): what one board may hold (over a limit it is
# sent back to the model, never trimmed), how far apart tokens in one region stand, and how much of a NavMesh route's
# zigzag between area centres is smoothed away (Ramer-Douglas-Peucker tolerance).
CHAT_PLAYS_MAX: int = 12                      # the plays offered per side in the board's picker (board_user.py), biggest first
CHAT_PLAY_MIN_ROUNDS: int = 2                 # a formation type of fewer rounds is no play to offer
CHAT_BOARD_MAX_FRAMES: int = 6
CHAT_BOARD_MAX_TOKENS: int = 10               # per frame
CHAT_BOARD_MAX_ARROWS: int = 6                # per frame
CHAT_BOARD_MAX_UTILITY: int = 8               # per frame
CHAT_BOARD_MAX_NOTES: int = 4                 # per frame
CHAT_BOARD_LABEL_CHARS: int = 24              # a frame's label
CHAT_BOARD_NOTE_CHARS: int = 48               # a note's text
CHAT_BOARD_CAPTION_CHARS: int = 140
CHAT_BOARD_SPREAD_U: float = 110.0            # game units between tokens standing in one region
CHAT_BOARD_SPREAD_GRID: tuple = (0.25, 60)    # candidate spots a region is searched on: SPREAD_U x this, or its extent / this, the larger
CHAT_BOARD_SPREAD_EDGE: tuple = (0.4, 0.6)    # a spot keeps from the region's edge this x the gap, or this x its deepest point, the less
CHAT_BOARD_SPREAD_SHRINK: float = 0.75        # too few spots: the gap shrinks by this, until ...
CHAT_BOARD_SPREAD_MIN_U: float = 8.0          # ... below this many game units (then spots repeat)
CHAT_BOARD_SIMPLIFY_U: float = 40.0           # game units a walked route may stray from the area centres it passes
CHAT_BOARD_HOOK_COS: float = -0.17            # a route's end turning back more than about 100 degrees is a hook, dropped
# The board as a round (src/app/chat/board_round.py): each frame held, then the tokens walk to the next one at a
# rifle's running pace (a lurk at walking pace), their grenades thrown on arrival, the round running on after the last.
CHAT_BOARD_HOLD_SEC: float = 3.0              # a frame held before its tokens walk on (covers the grenades' flight)
CHAT_BOARD_MIN_MOVE_SEC: float = 2.0          # the shortest step from one frame to the next
CHAT_BOARD_END_SEC: float = 5.0               # the round runs this long after the last frame
CHAT_BOARD_RUN_U_S: float = 225.0             # running with a rifle (game units per second)
CHAT_BOARD_WALK_U_S: float = 120.0            # walking (shift), a lurk's walk
CHAT_BOARD_THROW_U_S: float = 700.0           # a grenade's flight speed, for its time in the air ...
CHAT_BOARD_FLIGHT_SEC: tuple = (0.5, 2.0)     # ... kept within these seconds
CHAT_BOARD_STAGGER_SEC: float = 0.3           # one frame's grenades thrown this far apart
# Situation search (src/app/analyst/similar.py, designs/analyst_design.md section 4): a board, a replay moment or
# interval, a play or a round moment -> the nearest real moments, one per round. Distance = the formation distance
# (formation.py's EMD over the areas, NavMesh travel between their anchors; mean over the sides the query shows, a
# moment's other side weighing W_OTHER_SIDE) + W_UTIL x utility (the asking side's grenades) + W_TIME x |clock
# difference| / TIME_SCALE_SEC + W_MEN x men-alive difference / TEAM_SIZE. Only like with like (similar_filter.py):
# the same phase (before / after the plant), the same buy, no pistol or post-pistol round unless asked.
CHAT_SIMILAR_STEP_SEC: float = 1.0            # candidate moments this far apart (a multiple of 1 / PLAYMATCH_HZ, the plays' grid)
CHAT_SIMILAR_WINDOW_SEC: float = 20.0         # ... within this of the query's clock (a query without a clock: the whole round)
CHAT_SIMILAR_W_UTIL: float = 0.3              # weight of the utility cost (0..1: same kind and area 0, same kind other area UTIL_OTHER_AREA, missing / extra 1)
CHAT_SIMILAR_W_UTIL_MOMENT: float = 0.15      # ... for a replay moment or interval: its grenades came with it (the coach did not choose them), so they rank less than a board's drawn ones
CHAT_SIMILAR_W_OTHER_SIDE: float = 0.5        # a moment's other side (not the asking team's) in formation and men: it came with the moment; the question is about the asking team
CHAT_SIMILAR_UTIL_OTHER_AREA: float = 0.5     # a grenade of the right kind landing in another area
CHAT_SIMILAR_UTIL_BEFORE_SEC: float = 15.0    # a moment's grenades: landed this long before it ...
CHAT_SIMILAR_UTIL_AFTER_SEC: float = 5.0      # ... to this long after it (an interval: the ones landed in it)
CHAT_SIMILAR_W_TIME: float = 0.1              # weight of |clock difference| / TIME_SCALE_SEC
CHAT_SIMILAR_TIME_SCALE_SEC: float = 20.0
CHAT_SIMILAR_W_MEN: float = 1.0               # weight of the men-alive difference over TEAM_SIZE (mean over the sides shown): 4v2 against 4v4 costs 0.2
CHAT_SIMILAR_CLOSE_SCALE: float = 0.2         # closeness = exp(-distance / this): one of five moved A site -> B site (0.2) is 0.37
CHAT_SIMILAR_K_MAX: int = 50                  # rounds one search returns at most
CHAT_SIMILAR_MEMO_MAX: int = 4096             # a team index's memo of query formations' distances is cleared past this many (memory, not results)
# Team profiles and opponent search (src/app/analyst/profiles.py, designs/analyst_design.md 5): one profile per team
# and side, features standardised across the teams in the data (z), distance = the weighted mean |z difference|,
# each feature's part of it returned. A family's weight is shared equally by its features on that side; in a pair a
# feature's weight is scaled by m / (m + CHAT_PROFILE_PRIOR_N), m the fewer rounds behind it of the two teams, so a
# feature read off a handful of rounds counts less. With ~11 rounds per opponent and side most profiles are thin.
CHAT_PROFILE_STYLE_BUYS: tuple = ("force", "full")   # the rounds style features read (economy reads every round)
CHAT_PROFILE_MIN_ROUNDS: int = 20             # a profile (a team on one side) from fewer rounds is flagged thin
CHAT_PROFILE_MIN_FEATURE_N: int = 5           # a feature read off fewer rounds is flagged thin
CHAT_PROFILE_PRIOR_N: float = 5.0
CHAT_PROFILE_CLOSENESS_SCALE: float = 1.0     # closeness = exp(-distance / this): 1 the same, 0.37 a mean SD apart
CHAT_PROFILE_WHY_N: int = 3                   # features named as "why alike" and "why different"
CHAT_PROFILE_ALIKE_MIN: float = 0.5           # closeness a team needs to "play like" the target (0.5: under 0.7 of a
                                              # mean SD apart); when no candidate reaches it, or every one is thin,
                                              # similar_teams' first warning says so and the narrator leads with it
CHAT_PROFILE_W_SETUP: float = 1.0             # setup family shares
CHAT_PROFILE_W_SITE: float = 0.5              # T: the hits' site
CHAT_PROFILE_W_PACE: float = 1.0              # T: hit time quantiles, rounds without a hit
CHAT_PROFILE_W_UTIL_KIND: float = 0.75        # grenades per round by kind
CHAT_PROFILE_W_UTIL_GROUP: float = 0.75       # where the grenades land (A, Mid, B)
CHAT_PROFILE_W_AGGRESSION: float = 0.6        # pushes into the enemy's territory before the hit (one feature: kept
                                              # under 1.0 so it does not dominate every team's "why different")
CHAT_PROFILE_W_MOVEMENT: float = 0.5          # T lurks, CT rotations
CHAT_PROFILE_W_OPENING: float = 0.75          # where and when the opening duels are fought
CHAT_PROFILE_W_ECONOMY: float = 0.5           # buying after a lost pistol, forcing after a loss
# The lookup API and its sandbox (src/app/analyst/api.py, sandbox.py; designs/analyst_design.md 2-3): the model's
# short Python over the team's rounds, AST-checked, run in a spawned child with these limits; what it returns is
# Tables (results like a query's: every number a reference to a cell).
CHAT_LOOKUP_SEC: float = 10.0                 # wall clock for the code itself (its child's start and data load not counted)
CHAT_LOOKUP_START_SEC: float = 15.0           # ... plus this for the child to start and read the data, then it is killed
CHAT_LOOKUP_MEM_MB: int = 1024                # address space the code may add (Linux / macOS; Windows: the wall clock only)
CHAT_LOOKUP_CODE_CHARS: int = 6000            # the longest program
CHAT_LOOKUP_ROWS: int = 50                    # rows a returned table keeps (the rest counted, not listed)
CHAT_LOOKUP_TABLES: int = 4                   # tables one program may return
CHAT_LOOKUP_COLS: int = 16                    # columns a returned table may have
CHAT_LOOKUP_CELL_CHARS: int = 160             # the longest text cell
CHAT_LOOKUP_OUT_BYTES: int = 4_000_000        # the child's answer, at most (a larger one is refused)
CHAT_LOOKUP_PATH_MIN_SEC: float = 0.5         # Round.path: a stay shorter than this is a step across a corner, merged away
CHAT_FOLLOW_SEC: float = 20.0                 # cv.follow: what happened this long after the moment, by default
CHAT_LOOKUP_MARGIN_SEC: float = 2.0           # the parent's kill: this long after the code's CHAT_LOOKUP_SEC (counted from the
                                              # child's "started", after its data load), for a C call the child's timer cannot reach
CHAT_LOOKUP_TIMER_REPEAT_SEC: float = 0.1     # the child's timer fires again this often once the time is up (nothing swallows it)
CHAT_LOOKUP_CONCURRENT: int = 2               # lookups running at once (each a child process with its own memory limit) ...
CHAT_LOOKUP_BUSY_WAIT_SEC: float = 5.0        # ... a further one waits this long for a free slot, then is refused as busy
CHAT_LOOKUP_INT_MAX: int = 2 ** 53            # a cell's whole number beyond this (either sign) is refused: no float holds it exactly
CHAT_LOOKUP_FLOAT_MAX: float = 1e15           # a cell's other number beyond this is refused (no count, share or time is that large)
CHAT_LOOKUP_GRENADE_MATCH_SEC: float = 0.05   # the lookup cache joins a packed grenade to a facts grenade row that went off this close (one record, two rounding paths); in the cache's hash
# columns whose values are names (words.name_column: the column or its last part after "_"): only there does a value
# that counts (words.counts: "A Main 1", a formation "4 Ramp, 1 Cave", a player "won 12 of 13 pistols") name a
# phrase the answer may write, and only there may a lookup's code put such a string the data handed out
CHAT_NAME_COLUMNS: tuple = ("player", "team", "opponent", "region", "area", "group", "map", "weapon", "formation",
                            "family", "setup")
# The chat's analyst tools (src/app/chat/analyst_tools.py): `similar_rounds`, `similar_teams`, `lookup`.
CHAT_SIMILAR_K: int = 8                       # rounds similar_rounds returns when the model names no k
CHAT_SIMILAR_TEAMS_K: int = 5                 # teams similar_teams returns when the model names no k
CHAT_SIMILAR_DOMINANT_MIN: int = 3            # a similar_rounds / similar_teams result warns "dominant opponent" when more
                                              # than half its rows (round keys) come from one opponent, from this many on
                                              # (two rows of one team out of two say nothing)
# a matched round in words (the `alike` column the narrator reads and the page shows): (positions floor, percentile
# ceiling, word), the first tier the row meets on BOTH. positions = exp(-formation / CHAT_SIMILAR_CLOSE_SCALE), where
# the players stood only: an area next door costs about 0.4-0.6 of a full move (formation.py's ground), so one
# player of five one area over is about 0.6, one player of five far away (A site -> B site) or two one area over
# 0.37, two far 0.14; identical areas 1. percentile = the share of all the searched candidate moments (every
# moment of every round, not only each round's best) closer by the whole distance (grenades, men, clock too): the
# match against the team's own spread. Every round's best lies deep in that tail (on FUT Ancient the top dozen sit
# under 0.04 of some 2,500-7,000 moments), so the ceilings are small: 0.003 is about the closest handful of moments
# of the whole search. A match whose grenades, men or clock set it apart drops a tier there even with the same
# positions (sim3 Q2: the same stack 19 s off the clock without the smoke reads "close", with it "very close").
# Hence: very close = the same areas (at most a step) and among the very closest moments, close = at most one player
# one area over, loosely alike = one player elsewhere or two a step off, not alike = more; one player elsewhere is
# never "close".
CHAT_SIMILAR_ALIKE: tuple = ((0.85, 0.003, "very close"), (0.55, 0.01, "close"), (0.3, 0.03, "loosely alike"),
                             (0.0, 1.0, "not alike"))
APP_JOB_STEP_SEC["facts"] = 150.0             # the Ask chat's facts step (src/app/compute/facts.py), seconds for 10 demos
APP_JOB_STEP_SEC["analyst"] = 60.0            # the analyst's rounds made ready after the facts (src/app/pipeline/warm.py --analyst)
# --- indicators v2: the findings' result (src/layer3_reads/findings/result.py; the gate's thresholds are FINDINGS_*
# above): the actions' words (utility ready by this many seconds in; an early push held for the trade until this),
# and the pipeline's findings step (seconds for 10 demos) ---
FINDINGS_UTILITY_READY_SEC: float = 15.0
# The page's order inside the findings and inside the leads (result._order): by the card's Y class, what changes the
# reader's plan most directly first (a named player's early push to trade, where each one stands, the defenders per
# site, ...), the early utility everyone throws last.
FINDINGS_USEFUL_ORDER: tuple = ("push", "spots", "defenders", "site", "pace", "no_hit_for", "plan_change", "entry",
                                "lurk", "opening_duel", "opening_death", "round_play", "spot", "utility")
FINDINGS_TRADE_UNTIL_SEC: float = 20.0
# --- the findings' utility family (src/layer3_reads/findings/utility.py, utility_throws.py): special lineups ---
# A grenade is noticed by the other side when the fog heard its throw or saw its flight, when a living enemy stands
# within HEAR_U of where it goes off (assumed carrying distances: a smoke's pop and a fire's burst about a footstep's,
# a flash's bang further, an HE's as far as a shot), or has a clear line to it while it lasts (checked every STEP).
FINDINGS_UTILITY_HEAR_U: dict = {"smoke": 1100.0, "molotov": 1100.0, "flash": 2000.0, "he": 3000.0}
FINDINGS_UTILITY_SIGHT_STEP_SEC: float = 1.0
# A lineup is asked as a sign from MIN_ROUNDS rounds noticed in time (a rare lineup: under FINDINGS_HABIT_MIN_RATE of
# the rounds). The field's rounds with a lineup are counted WIDE: every grenade of the kind within this many times
# the kind's clustering tolerance (TACTICS_LINEUP_LAND_EPS) of the lineup's centre. A lineup or package is the team's own when the field's
# rate is at most THEIRS_SHARE of the team's.
FINDINGS_UTILITY_MIN_ROUNDS: int = 4
FINDINGS_UTILITY_WIDE: float = 1.5
FINDINGS_UTILITY_THEIRS_SHARE: float = 0.34
APP_JOB_STEP_SEC["findings_T"] = 5.0
APP_JOB_STEP_SEC["findings_CT"] = 5.0
APP_JOB_STEP_SEC["questions"] = 5.0         # the coach's questions of one side (findings/questions.py)
