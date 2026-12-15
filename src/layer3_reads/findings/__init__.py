"""Findings (designs/indicators_v2_design.md): sentences a coach can plan against. Kinds A (situations), B (reads and
the map's laws), C (habits) and D (the coach's hypotheses), each its own small family of questions.

  `frame.py`   the round frame: per side, the team's rounds and the field's rounds in one schema (`from_facts`).
  `stats.py`   the statistics core: the 2 x 2 row, the luck check within matches, the matches in the direction, the
               left-out count, the shrunk rate, BH within a family, the field cell and the card's origin.
  `model.py`   the card record of the page (section 6).
  `situations.py`  kind A: the context grid, the declared stories with the order shuffle, the "checked" lines.
  `habits.py`      kind C: the fixed list of habits per player and team (no test; the spot repeat a lead).
  `hypotheses.py`  kind D: the coach's hypotheses, each alone (`hypotheses.json` and the indicator search's file).
  `signs.py`   kind B's vocabulary: what the reader perceives by each checkpoint (the indicators' occurrences), and
               its absence, for the team and the field; the rounds still open at a checkpoint.
  `laws.py`    the map's laws: learned on the pool (the scouted team left out), confirmed on the team, the
               departures, the roots; `maplaws_<map>_<side>.json`.
  `reads.py`   kind B's cards: the laws' roots and the team's own picks with the held-out selection.
  `result.py`  every kind through section 1's gate, ranked and capped, worded (indicators/words.py's Y templates);
               findings_<side>.json and the CLI `python -m src.layer3_reads.findings`."""
