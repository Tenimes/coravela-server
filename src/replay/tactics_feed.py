"""The replay's Tactics feed: each round's layer-2/3 reading. It is built in layer 3 (`layer3_reads/demo_feed.py`),
since the label score (`python -m src.layer3_reads --score`) reads it too and must not import the replay."""
from src.layer3_reads.demo_feed import demo_feed

__all__ = ["demo_feed"]
