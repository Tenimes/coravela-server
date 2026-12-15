from __future__ import annotations

import pandas as pd
from src.layer1_states.prepared_data import PreparedData

def compute_macrostates(data: pd.DataFrame | object,
                        map_name: str | None = None,
                        c4_data: list[dict] | None = None,
                        kills_data: list[dict] | None = None,
                        shots_data: list[dict] | None = None,
                        events: dict[str, list[dict]] | None = None,
                        params: dict | None = None
                        ) -> tuple[pd.DataFrame, list[dict]]:
    """Assign macrostate column + generate log entries.
    
    Accepts either a DemoBundle directly, or (mv, map_name, events...)
    
    Args:
        data: DemoBundle or movement DataFrame
        params: optional dict of JS slider param names → values.
                
    Returns:
        (mv with 'macrostate' and 'microstate' columns added, list of log dicts; microstate logs carry
        their own `debug.state` name, like macrostate logs)
    """
    prep = PreparedData(
        data=data,
        map_name=map_name,
        c4_data=c4_data,
        kills_data=kills_data,
        shots_data=shots_data,
        events=events,
    )
    return prep.recompute(params=params)


def explainable_states() -> set[str]:
    """Names of the algorithms that implement explain() (the live Debug panel can ask them anything)."""
    from src.layer1_states.base import MacroState
    from src.layer1_states.macrostates import ALL_MACROSTATES
    from src.layer1_states.microstates import ALL_MICROSTATES
    return {c.NAME for c in (*ALL_MACROSTATES, *ALL_MICROSTATES) if c.explain is not MacroState.explain}


def slim_logs(logs: list[dict]) -> list[dict]:
    """Logs for a client that can call /explain: debug keeps only {state, ok, verdict}.

    The criteria rows and the per-second series are what make logs heavy (92% of their bytes) and the
    live panel fetches them for the tick it shows. Offline exports keep the full logs.
    """
    live = explainable_states()
    out = []
    for log in logs:
        d = log.get("debug")
        if d and d.get("state") in live:
            log = {**log, "debug": {"state": d["state"], "ok": d["ok"], "verdict": d["verdict"],
                                    "sections": [], "live": []}}
        out.append(log)
    return out

