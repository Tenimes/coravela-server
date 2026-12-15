"""Microstate lane: short behaviours that overlap the macrostates (see base.MicroState)."""
from src.layer1_states.microstates.antiflash_wait import AntiflashWait
from src.layer1_states.microstates.jiggle_peek import JigglePeek
from src.layer1_states.microstates.cross_putting import CrossPutting
from src.layer1_states.microstates.holding_flash import HoldingFlash
from src.layer1_states.microstates.boosting import Boosting, BoostingTeammate

# Same order as config.MICROSTATE_LIST (= PRIORITY order); a test keeps the two in step.
ALL_MICROSTATES = [AntiflashWait, JigglePeek, CrossPutting, HoldingFlash, Boosting, BoostingTeammate]
