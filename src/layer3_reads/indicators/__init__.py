"""Indicators (designs/indicators_design.md): "every time X happens, they run Y" and "Y has X", both ways. X is
something the OTHER team can perceive before the round's setup moment (the scoreboard and round history, weapons and
grenades it saw or heard, players it saw, footsteps it heard, the first contact and kill, the layer-2 triggers it
perceives), from the general to the specific (`tree.py`); Y is the round's formation type
(src/layer3_reads/playmatch/formation*.py) at the page's lambda, its family or the plant site (`levels.py`).
`extract.py` reads each demo once (cached), `history.py` adds the previous rounds, `search.py` builds the two-way
table with its chance, `result.py` puts a side together, `words.py` says X in words. The page is the report's
(src/report/indicators.py)."""
