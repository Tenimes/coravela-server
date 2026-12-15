"""The facts store's schema (designs/chat_design.md section 2): every table and column with its type, unit and a
plain sentence, the one place the Ask chat's model learns what it can count. `columnize` turns the builder's rows
into the stored column lists and fills each categorical column's `values` (every value seen, sorted); `place_note`
writes each map's regions by area and group into the place columns' docs, `group_note` each map's formation areas by
group into the setup columns' docs; a doc's {CONFIG_NAME} is that config value, read when the schema is built."""
from __future__ import annotations

import re

from src import config
from src.app.compute.facts_results import GROUP_ORDER

# (name, type, unit, categorical, doc); types are the design's: str int float bool time list[str]
_COMMON = (
    ("key", "str", None, False, "The round, as \"<match>:<round>\"; joins every table."),
    ("match", "str", None, True, "The demo the round is from (its file name without .dem)."),
    ("round", "int", None, False, "The round's number in the match, as the scoreboard counts it (1 = the first pistol)."),
    ("map", "str", None, True, "The map, as the app names it (ancient, mirage, ...)."),
)

ROUNDS = (
    *_COMMON,
    ("opponent", "str", None, True, "The other team of the match."),
    ("event", "str", None, True, "The tournament of the match."),
    ("date", "str", None, True, "The match's date, YYYY-MM-DD."),
    ("side", "str", None, True, "The scouted team's side in the round: T or CT."),
    ("half", "int", None, False, "The half: 1 and 2 in regulation, 3 and up in overtime."),
    ("half_round", "int", None, False, "The round's number within its regulation half (1 = the pistol round); "
                                       "null in overtime."),
    ("ot", "bool", None, False, "An overtime round."),
    ("pistol", "bool", None, False, "A pistol round (the first round of each regulation half)."),
    ("match_point", "bool", None, False, "Either team was one round from winning the match before this round."),
    ("post_pistol", "bool", None, False, "The round right after a regulation half's pistol round (half_round 2), "
                                         "both teams' second round of the half; false in overtime."),
    ("post_pistol_won", "bool", None, False, "post_pistol rounds: the scouted team won that half's pistol round "
                                             "(read from streak); null on every other round."),
    ("anti_eco", "bool", None, False, "A post_pistol round after the scouted team won the pistol: its buy is an "
                                      "anti-eco against the loser's eco or force, whatever buy says (usually SMGs and "
                                      "armour on the pistol win's money, classed full)."),
    ("opp_anti_eco", "bool", None, False, "A post_pistol round after the other team won the pistol: their anti-eco, "
                                          "the scouted team on the losing side (its buy eco or force)."),
    ("buy", "str", None, True, "The scouted team's buy: pistol, eco, half (an eco class buy that still spent a large "
                               "share of its cash), force or full, as the Economy tab counts it from the money "
                               "spent: a post_pistol round's full is usually SMGs (the anti-eco). Gun rounds: buy full "
                               "AND post_pistol false."),
    ("opp_buy", "str", None, True, "The other team's buy, the same classes as buy (the same post_pistol caveat: "
                                   "opp_anti_eco)."),
    ("money", "int", "$", False, "The scouted team's cash left after buying, summed over its players at freeze end."),
    ("opp_money", "int", "$", False, "The other team's cash left after buying at freeze end."),
    ("equipment", "int", "$", False, "The value of the scouted team's equipment at freeze end."),
    ("opp_equipment", "int", "$", False, "The value of the other team's equipment at freeze end."),
    ("score_us", "int", None, False, "The scouted team's score before the round."),
    ("score_them", "int", None, False, "The other team's score before the round."),
    ("streak", "int", None, False, "The scouted team's rounds in a row before this one: +3 = won the last three, "
                                   "-2 = lost the last two (over both halves)."),
    ("prev_won", "bool", None, False, "The scouted team won its previous round in the same half; null at a half's "
                                      "first round."),
    ("prev_buy", "str", None, True, "The scouted team's buy in its previous round of the same half; null at a half's "
                                    "first round."),
    ("prev_plant", "str", None, True, "plant of the previous round of the same half (A, B, or null: no plant then, or "
                                      "a half's first round, as prev_won tells)."),
    ("prev_hit_site", "str", None, True, "hit_site of the previous round of the same half; null without one or at a "
                                         "half's first round."),
    ("prev_family", "str", None, True, "family of the scouted team's previous round of the same half; null without "
                                       "one or at a half's first round."),
    ("changed_site", "bool", None, False, "hit_site differs from prev_hit_site (the round before in the same half): "
                                          "on T rounds the scouted team went for the other site than last round, on "
                                          "CT rounds its opponents did (hit_site's rule); null when either round has "
                                          "no hit_site, and at a half's first round."),
    ("score_diff", "int", None, False, "score_us - score_them before the round (negative: the scouted team trailed)."),
    ("won", "bool", None, False, "The scouted team won the round."),
    ("end_reason", "str", None, True, "How the round ended, the game's reason: t_killed (the Ts eliminated), "
                                      "ct_killed (the CTs eliminated), bomb_exploded, bomb_defused, time_ran_out "
                                      "(or target_saved)."),
    ("end_t", "time", "s", False, "When the round ended, seconds since freeze end."),
    ("plant", "str", None, True, "The site the bomb was planted at, A or B; null when it was not planted. The T side "
                                 "of the round planted it: the scouted team on T rounds, its opponents on CT rounds."),
    ("plant_t", "time", "s", False, "When the bomb was planted, seconds since freeze end; null without a plant."),
    ("hit_site", "str", None, True, "The site the round's T side went for (on T rounds the scouted team's hit, on CT "
                                    "rounds the opponents': filter side to pick whose), as the other side could know "
                                    "it: the plant's site, else the first site a CT saw a T on (scouted team on T) or "
                                    "a T stood on (scouted team on CT); null when no T reached a site, or on T rounds "
                                    "when no CT saw a T on the site before a round without a plant ended (so hit_t can "
                                    "be set with hit_site null)."),
    ("kills_us", "int", None, False, "Enemies the scouted team killed in the round."),
    ("kills_them", "int", None, False, "The scouted team's players the other team killed in the round."),
    ("survivors", "int", None, False, "The scouted team's players alive when the round ended."),
    ("opp_survivors", "int", None, False, "The other team's players alive when the round ended."),
    ("first_kill_team", "str", None, True, "Who got the round's first kill (the opening duel): us or them; null when "
                                           "nobody was killed."),
    ("first_kill_player", "str", None, True, "The player who got the round's first kill."),
    ("first_death_player", "str", None, True, "The player killed first in the round (the opening duel's loser)."),
    ("first_death_team", "str", None, True, "The team of the player killed first: us or them."),
    ("first_death_area", "str", None, True, "The area the opening duel's loser stood in, either team, so it mixes our "
                                            "deaths and theirs (= opening_area). Where one team lost its first player: "
                                            "first_death_area_us / _them."),
    ("first_death_area_us", "str", None, True, "The area the scouted team's first player to die stood in (the kill "
                                               "feed's first death of ours, any cause); null when none died."),
    ("first_death_area_them", "str", None, True, "The other team's first death's area, as first_death_area_us."),
    ("opening_area", "str", None, True, "Where the opening duel happened: the area its victim stood in (the events' "
                                        "opening row's other_area), either team; first_kill_team says who won it."),
    ("timeout", "str", None, True, "A tactical timeout called in this round's freeze time: us, them, or both when "
                                   "both teams called one (possible, rare: values lists what occurred); null without "
                                   "one."),
    ("clutch_player", "str", None, True, "The round's clutch (src/layer3_reads/clutches.py): the player left alone "
                                         "against one or more living enemies, either team; when both sides end up "
                                         "alone, the scouted team's. So the other team's clutches show only when ours "
                                         "did not also end alone, and clutch_team them undercounts their wins (do not "
                                         "rate their clutching from it). Null without a clutch."),
    ("clutch_vs", "int", None, False, "The clutch's odds: the enemies alive when he was left alone (1 = a 1v1)."),
    ("clutch_won", "bool", None, False, "The clutching player's team won the round."),
    ("clutch_team", "str", None, True, "The clutching player's team: us or them."),
    ("formation", "str", None, True, "The scouted team's setup type in the round, as the Formations tab names it "
                                     "(where its players stand at the setup moment); null when the round is in no "
                                     "setup type (it fits none well enough), which still has a family."),
    ("family", "str", None, True, "The plan family of the scouted team's setup (the Formations tab): on T A stack, B "
                                  "stack, Split through Mid, Default, Unusual setup; on CT A-heavy, B-heavy, "
                                  "Mid-heavy, Spread. {INDICATOR_FAMILY_STACK_MIN} or more players in one of the "
                                  "groups A, Mid, B (us_setup's groups) at the setup moment make that group's stack "
                                  "(CT: -heavy), else Default (CT: Spread) when each group holds a player, else "
                                  "Unusual setup. It reads the round's type's example round when it has a formation, "
                                  "else its own, and counts a player dead before the setup at his role's spot: so it "
                                  "is set when formation is null, and can disagree with us_A / us_Mid / us_B (plain "
                                  "counts of the round's own LIVING players)."),
    ("setup_t", "time", "s", False, "The round's setup moment, seconds since freeze end (T: just before the hit; CT: "
                                    "when the last CT is in his spot). A round without either takes a fallback "
                                    "moment (about 70 s), so the slowest rounds all sit at that cap: not a real "
                                    "setup time there."),
    ("tempo", "str", None, True, "T rounds of the scouted team: how fast its hit came, fast, normal, slow or no hit "
                                 "(the Pace panel's rule, on layer 2's reading of the round: a hit by a lone T is "
                                 "not a team hit, so a round he planted alone is no hit); null on CT (see "
                                 "opp_tempo)."),
    ("fast", "bool", None, False, "T rounds: the hit came fast (tempo fast); null on CT."),
    ("hit_t", "time", "s", False, "T rounds: when the scouted team's hit on a site started, seconds since freeze end "
                                  "(layer 2's reading; hit_site is what the CTs saw, so a hit can have a null "
                                  "hit_site); null without a team hit or on CT (see opp_hit_t)."),
    ("opp_tempo", "str", None, True, "CT rounds: how fast the opponents' T hit came, by tempo's rule (the Pace panel's "
                                     "other teams); null on T rounds."),
    ("opp_hit_t", "time", "s", False, "CT rounds: when the opponents' T hit on a site started, by hit_t's rule; null "
                                      "without a team hit or on T rounds. Only the scouted team has formation, "
                                      "family and setup_t; the opponents' T side has these two and hit_site."),
    ("us_setup", "str", None, True, "Where the scouted team's LIVING players stood at its setup moment (setup_t), by "
                                    "group in the fixed order A, Mid, B, zeros kept (\"2 A, 1 Mid, 2 B\"); a player "
                                    "still in T spawn adds \", 1 T_spawn\". Each formation area counts in one "
                                    "group (the list below; a CT spawn area can count in a site's group), which can "
                                    "differ from a region's events group. The dead are left out (family counts "
                                    "them)."),
    ("us_A", "int", None, False, "The scouted team's living players in the A group at its setup moment (us_setup's "
                                 "count)."),
    ("us_Mid", "int", None, False, "The scouted team's living players in the Mid group at its setup moment."),
    ("us_B", "int", None, False, "The scouted team's living players in the B group at its setup moment."),
    ("opp_setup", "str", None, True, "Where the other team's living players stood at THEIR OWN setup moment "
                                     "(opp_setup_t), us_setup's format. On the scouted team's T rounds the CTs' "
                                     "starting setup, usually before the scouted team's setup moment: not their answer "
                                     "to it (that is opp_at_our_setup). On CT rounds the opponents' T setup, just "
                                     "before their hit. Null when the formation result lacks the round."),
    ("opp_A", "int", None, False, "The other team's living players in the A group at their own setup moment "
                                  "(opp_setup's count)."),
    ("opp_Mid", "int", None, False, "The other team's living players in the Mid group at their own setup moment."),
    ("opp_B", "int", None, False, "The other team's living players in the B group at their own setup moment."),
    ("opp_setup_t", "time", "s", False, "The other team's own setup moment, seconds since freeze end, by setup_t's "
                                        "rule for their side (T: just before their hit; CT: when their last CT held "
                                        "his spot; the same fallback cap). On the scouted team's T rounds usually "
                                        "earlier than setup_t."),
    ("opp_at_our_setup", "str", None, True, "Where the other team's living players stood at the SCOUTED TEAM'S setup "
                                            "moment (setup_t), us_setup's format, from the movement data. On the "
                                            "scouted team's T rounds the CTs just before its hit, their answer to its "
                                            "setup (\"when they stack B, how many CTs are on B\": filter family, "
                                            "measure opp_at_our_B); on CT rounds the Ts when its last CT reached his "
                                            "spot. Null without setup_t."),
    ("opp_at_our_A", "int", None, False, "The other team's living players in the A group at the scouted team's setup "
                                         "moment (opp_at_our_setup's count)."),
    ("opp_at_our_Mid", "int", None, False, "The other team's living players in the Mid group at the scouted team's "
                                           "setup moment."),
    ("opp_at_our_B", "int", None, False, "The other team's living players in the B group at the scouted team's setup "
                                         "moment."),
    ("plan_change", "str", None, True, "The scouted team changed its plan in the round (the Plan changes page). T: "
                                       "the round ended at the other site than the first it committed to; failed "
                                       "attempt (hit or lost a T at the first site before the switch), possible fake "
                                       "(worked one site, hit the other within seconds), late change (neither). CT: "
                                       "CTs who held one site left together for the other before the plant, before "
                                       "the T hit (a read) or after it (a response). Null without a change."),
    ("plan_change_t", "time", "s", False, "When the scouted team's plan change began (T: the first sustained move "
                                          "toward the new site; CT: the first departure), seconds since freeze end; "
                                          "null without one."),
    ("opp_plan_change", "str", None, True, "The other team's plan change in the round, plan_change's rule and "
                                           "classes for their side (on CT rounds the opponents' T classes, on T "
                                           "rounds their CT ones); null without one."),
    ("opp_plan_change_t", "time", "s", False, "When the other team's plan change began; null without one."),
)

PLAYERS = (
    *_COMMON,
    ("player", "str", None, True, "The player's name."),
    ("steamid", "str", None, False, "The player's Steam id."),
    ("team", "str", None, True, "us (the scouted team) or them (the other team)."),
    ("standin", "bool", None, False, "A player of the scouted team outside its regular five (a stand-in)."),
    ("side", "str", None, True, "The player's side in the round: T or CT."),
    ("primary", "str", None, True, "His main gun once the buy was done (3 s after freeze end): AK, M4A1S, AWP, MP9, "
                                   "...; null with no primary."),
    ("secondary", "str", None, True, "His pistol once the buy was done: Glock, USP, P250, Deagle, ..."),
    ("armor", "bool", None, False, "He had body armour once the buy was done."),
    ("helmet", "bool", None, False, "He had a helmet with his armour."),
    ("defuser", "bool", None, False, "He had a defuse kit (CT)."),
    ("grenades_bought", "list[str]", None, True, "The grenades he carried once the buy was done (per kind the most "
                                                 "he held before the round's first death: his buy plus any a "
                                                 "teammate dropped him, never a floor pickup): smoke, flash, he, "
                                                 "molotov (or incendiary), decoy, one entry each (two flashes listed "
                                                 "twice), within CS2's carry limits."),
    ("grenades_thrown", "list[str]", None, True, "The kinds of every grenade he threw in the round, by time (one "
                                                 "entry per grenade, a fizzled one included); can hold more than "
                                                 "grenades_bought: one thrown and bought again, or picked up."),
    ("spent", "int", "$", False, "The money he spent on gear this round."),
    ("money_left", "int", "$", False, "His cash left once the buy was done."),
    ("kills", "int", None, False, "Enemies he killed in the round."),
    ("headshots", "int", None, False, "Of his kills, those by a headshot."),
    ("died", "bool", None, False, "He died in the round."),
    ("death_t", "time", "s", False, "When he died, seconds since freeze end; null when he survived."),
    ("first_kill", "bool", None, False, "He got the round's first kill (the opening duel)."),
    ("first_death", "bool", None, False, "He was the round's first player killed."),
    ("opener", "bool", None, False, "He took part in the round's opening duel, as its killer or its victim "
                                    "(first_kill or first_death): who takes the first fight. Not the entry "
                                    "(role entry / entry_from), the first T onto the site."),
    ("spot", "str", None, True, "Scouted team only: the area he held longest that round before his first duel or the "
                                "hit (the player cards' spot; the areas of events.area); null for the other team or "
                                "when he held nowhere."),
    ("role", "str", None, True, "Scouted team on T only, from the player cards: entry (the first T onto the site hit; "
                                "usually not the opener) or lurk (away from the team's hit); null otherwise. Not the "
                                "events' lurk rows (layer 1: a player alone at some moment)."),
    ("entry_from", "str", None, True, "The T side's entry player of the round only (ours on T rounds, theirs on CT; "
                                      "null for everyone else and without an attempt; on the scouted team the player "
                                      "with role entry): the entrance he came onto the site through (Ancient: A Main "
                                      "or Donut into A, Ramp or Cave into B), else the region he stood in just before "
                                      "(a CT-side wrap: CT Lane; a duel in the door: the door region). Routes: filter "
                                      "entry_site B, count by entry_from. The entry is the first T onto the site, "
                                      "usually NOT the one who takes the opening duel (about a quarter of entries do): "
                                      "for who takes the first fight, use opener."),
    ("entry_site", "str", None, True, "The site the entry player entered (A or B: the round's primary attempt, which "
                                      "can differ from rounds.hit_site, the site as the other side saw it); null for "
                                      "everyone but the entry player."),
    ("saved", "bool", None, False, "He was alive when the round ended in a round his team lost (a save, or "
                                   "simply surviving the loss)."),
    ("damage", "int", None, False, "Health damage he dealt to enemies in the round, each hit capped at the health "
                                   "the victim had left, as the scoreboard's ADR (an AWP hit of 150 on a 40 hp player "
                                   "counts 40; no armour or team damage): its mean over his rounds is his ADR. The "
                                   "health left is estimated, so it can read about half a point of ADR high."),
    ("enemies_flashed", "int", None, False, "Enemies his flashes blinded in the round (the game's blind data, the "
                                            "briefest blinds dropped as glances): one per enemy per flash, so one "
                                            "flash blinding two enemies counts 2. Not flash assists (not in the "
                                            "facts)."),
)

EVENTS = (
    *_COMMON,
    ("t", "time", "s", False, "When it happened, seconds since freeze end (a grenade: when it went off; a move or a "
                              "sighting: when it started). A grenade can go off after the round ended (t > "
                              "round.end_t): kept."),
    ("t_end", "time", "s", False, "When a move or a sighting ended; null for a kill, grenade, plant or defuse."),
    ("clock", "str", None, False, "The round clock at t as players read it: time left (\"1:23\"), after the plant the "
                                  "time since it (\"0:12 after plant\")."),
    ("after_plant", "bool", None, False, "It happened after the bomb was planted."),
    ("time_left", "float", "s", False, "Seconds left on the timer that was running at t (src/clock.py "
                                       "seconds_left): before the plant the round timer's time left (what clock "
                                       "shows); after the plant the bomb timer's time left until it explodes, which "
                                       "clock does NOT show (clock then shows the time since the plant). Never "
                                       "below 0."),
    ("t_from_hit", "float", "s", False, "t - the round's T hit (round.hit_t on T rounds, round.opp_hit_t on CT "
                                        "rounds): negative before the hit; null when the round had no team hit."),
    ("before_hit", "bool", None, False, "It happened before the round's T hit (t_from_hit < 0); null without a hit."),
    ("kind", "str", None, True, "What happened: kill (an enemy killed: the killer's row and team, the victim in "
                                "other_player / other_area; where do our players die = kind kill, team them, by "
                                "other_area), other_death (a death NOT by an enemy: a teammate, the bomb, a fall or "
                                "himself; the victim's row), grenade (one went off), plant, defuse, push (layer 2: "
                                "a player walking below rush speed into ground area control last gave the other "
                                "side, its default ground included, so most CT rounds have one; not aggression by "
                                "itself), rotate (from one site's side to the other), rush (a fast run at a site), "
                                "lurk (layer 1: a player alone away from his team at some moment, either side; not "
                                "players.role lurk), contact (a fight: damage, a kill, or seeing or being seen by a "
                                "living enemy), sighting (a player saw a living enemy; sparse: count fights by kill "
                                "or contact). rotate, rush, lurk and contact are layer 1's labels, one row per run "
                                "of the label (a fight in a rotation splits it in two rows)."),
    ("team", "str", None, True, "The team of the player of the row: us (the scouted team) or them; the killer's on a "
                                "kill (so team them on a kill = one of us died), the victim's on an other_death."),
    ("side", "str", None, True, "That team's side in the round: T or CT."),
    ("player", "str", None, True, "Who did it: the killer, the player who died (an other_death), the thrower, the "
                                  "planter, "
                                  "the mover, the one who saw; null for a defuse (the demo does not name the defuser) "
                                  "or an unknown thrower."),
    ("region", "str", None, True, "Where (the region editor's regions; each one's area and group: the area "
                                  "column's doc): a kill or sighting where the player stood; an other_death where "
                                  "he stood just before; a "
                                  "grenade where it went off; a push, rotation or rush where it ended; a lurk or "
                                  "contact where it started; a plant or defuse where the bomb was."),
    ("area", "str", None, True, "The region's area (the formation areas: A site, A Main, Donut, Middle, Cave, ...); "
                                "an area's regions need not share its name (a region called Top Middle can belong "
                                "to the area Connector), so filter on region for one spot and on area or group for "
                                "a part of the map."),
    ("group", "str", None, True, "The region's part of the map: A, B, Mid or T_spawn (the region editor's groups)."),
    ("from_area", "str", None, True, "A move (push, rotate, rush, lurk, contact): the area it started in; a grenade: "
                                     "the area it was thrown from; null otherwise."),
    ("other_player", "str", None, True, "A kill: the victim; an other_death: the killer (null when nobody); a "
                                        "sighting: the "
                                        "enemy seen; null otherwise."),
    ("other_region", "str", None, True, "The other player's region (the victim just before he died, the enemy seen)."),
    ("other_area", "str", None, True, "The other player's area."),
    ("other_group", "str", None, True, "The other player's part of the map: A, B, Mid or T_spawn."),
    ("detail", "str", None, True, "kill / other_death: the weapon, guns by short name (AK, M4A1S, AWP, USP, Glock, "
                                  "...), grenades as the grenade rows name them (he, molotov: fire of a molotov or "
                                  "an incendiary), knife (any knife), Zeus, bomb (the exploding bomb); grenade: its "
                                  "kind (smoke, flash, he, molotov, decoy); plant / defuse: the site (A or B); null "
                                  "otherwise."),
    ("headshot", "bool", None, False, "A kill by a headshot; null for anything but a kill."),
    ("first", "bool", None, False, "The first event of its kind FOR THAT TEAM in the round: the team's first kill "
                                   "(not the opening duel when the other team killed first: use opening), first "
                                   "sighting, first push, ...; for grenades the first of that grenade kind (its first "
                                   "smoke, its first flash)."),
    ("nth", "int", None, False, "The row's place among its team's rows of the same kind in the round, by t: 1 = the "
                                "team's first kill (= first), 2 its second kill, ...; grenades counted per grenade "
                                "kind (detail smoke and nth <= 3 = its first three smokes). Counted from freeze end "
                                "(it does not restart at the plant); null when the row's team is unknown."),
    ("opening", "bool", None, False, "Kill rows: the round's first kill by either team (the opening duel; team = who "
                                     "won it); false on every other row."),
    ("traded", "bool", None, False, "Kill rows: the victim's death was traded, a teammate of his killed this killer "
                                    "within {TACTICS_TRADE_SEC} s after it (the Roles tab's rule; not the victim "
                                    "himself, no grenade or fire kills). Our traded deaths = kind kill, team them, "
                                    "traded true. Null on other rows."),
    ("trade_of", "str", None, True, "Kill rows: on a trade kill (the kill on a killer that traded a death), the "
                                    "player whose death it avenged (other_player of the traded kill); when that "
                                    "killer had made several traded kills before he fell, the latest of them; null "
                                    "otherwise. "
                                    "Our trade kills = kind kill, team us, trade_of not null."),
    ("alive_us", "int", None, False, "The scouted team's players alive just before it happened."),
    ("alive_them", "int", None, False, "The other team's players alive just before it happened."),
    ("man_adv", "int", None, False, "alive_us - alive_them: positive when the scouted team had more players alive."),
)

TABLES = {
    "rounds": ("One row per round of every match of the scouted team (both sides).", ROUNDS),
    "players": ("One row per player per round, both teams (each round's ten players).", PLAYERS),
    "events": ("One row per thing that happened in a round, both teams: kills, other deaths, grenades, plant, defuse, "
               "pushes, rotations, rushes, lurks, fights and sightings.", EVENTS),
}
KEYS = {"rounds": ["key"], "players": ["key", "steamid"], "events": ["key", "t", "kind"]}


def columns_of(table: str) -> list[str]:
    return [c[0] for c in TABLES[table][1]]


def _clean(v):
    """A missing number is null, never NaN (the query engine reads null as missing; JSON has no NaN)."""
    if isinstance(v, float) and v != v:
        return None
    if hasattr(v, "item") and not isinstance(v, (list, str)):      # a numpy scalar
        return _clean(v.item())
    return v


def _values(col: list, kind: str) -> list | None:
    if kind == "list[str]":
        return sorted({v for xs in col if xs for v in xs})
    return sorted({v for v in col if v is not None})


def place_note(places: dict[str, dict[str, tuple[str | None, str | None]]]) -> dict[str, str]:
    """{"area": every map's regions by group and area} from {map: {region: (area, group)}}: one compact line per map
    (`group: area = region, region; ...`), appended to the area column's doc."""
    maps = []
    for mk, regs in sorted(places.items()):
        by: dict[str, dict[str, list[str]]] = {}
        for reg, (area, group) in regs.items():
            by.setdefault(group or "-", {}).setdefault(area or "-", []).append(reg)
        parts = [f"{g}: " + "; ".join(f"{a} = {', '.join(sorted(rs))}" for a, rs in sorted(areas.items()))
                 for g, areas in sorted(by.items())]
        maps.append(f"{mk}: " + " | ".join(parts))
    return {"area": "Regions by group and area, per map. " + " || ".join(maps)} if maps else {}


SETUP_COLS = ("us", "opp", "opp_at_our")      # the prefixes of the setup columns: <prefix>_setup, <prefix>_A, ...


def group_note(groups: dict[str, dict[str, str]]) -> dict[str, str]:
    """From {map: {area: group}} (the groups the setup columns count by): every map's formation areas by group for
    each setup string (us_setup, ...), and each count column (us_A, ...) its own group's areas, per map."""
    by_map: dict[str, dict[str, list[str]]] = {}
    for mk, by in sorted(groups.items()):
        for area, g in by.items():
            by_map.setdefault(mk, {}).setdefault(g, []).append(area)
    if not by_map:
        return {}
    full = "Areas by group, per map. " + " || ".join(
        f"{mk}: " + "; ".join(f"{g} = {', '.join(sorted(a))}" for g, a in sorted(areas.items()))
        for mk, areas in by_map.items())
    out = {f"{p}_setup": full for p in SETUP_COLS}
    for g in GROUP_ORDER:
        areas = "; ".join(f"{mk}: {', '.join(sorted(a.get(g, [])))}" for mk, a in by_map.items())
        out |= {f"{p}_{g}": f"The {g} group's areas, per map: {areas}." for p in SETUP_COLS}
    return out


def _config_text(text: str) -> str:
    """A doc with each {CONFIG_NAME} replaced by that config value (read now, so the docs follow config)."""
    return re.sub(r"\{([A-Z][A-Z0-9_]*)\}", lambda m: f"{getattr(config, m.group(1)):g}", text)


def columnize(table: str, rows: list[dict], notes: dict[str, str] | None = None) -> tuple[dict, dict]:
    """(stored table {"columns", "n"}, its schema entry). Every row must carry exactly the table's columns; `notes`
    (column -> text, place_note) are appended to those columns' docs where the table has them."""
    doc, cols = TABLES[table]
    names = [c[0] for c in cols]
    for r in rows:
        if set(r) != set(names):
            raise ValueError(f"{table} row {r.get('key')}: columns {sorted(set(r) ^ set(names))} differ from the schema")
    data = {n: [_clean(r[n]) for r in rows] for n in names}
    schema = {"doc": doc, "key": KEYS[table], "columns": {
        n: {"type": kind, "doc": _config_text(f"{text} {notes[n]}" if notes and n in notes else text),
            "values": _values(data[n], kind) if cat else None, "unit": unit}
        for n, kind, unit, cat, text in cols}}
    return {"columns": data, "n": len(rows)}, schema

