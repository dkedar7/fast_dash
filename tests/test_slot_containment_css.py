"""#478: output slots contain their cards without Bootstrap's CDN CSS.

The slot's flex column came only from Bootstrap classes loaded from jsdelivr;
with that blocked, a long table spilled over the outputs below it. The rule
now lives in fast-dash's own stylesheet, keyed on the slot id prefix.
"""
import re
from pathlib import Path

import pandas as pd

import fast_dash
from fast_dash import FastDash

CSS = Path(fast_dash.__file__).parent / "assets" / "fast_dash.css"


def test_stylesheet_gives_slots_a_flex_column():
    rule = re.search(r'\[id\^="fd-slot-"\]\s*\{([^}]*)\}', CSS.read_text(encoding="utf-8"))
    assert rule, "slot containment rule missing from fast_dash.css"
    body = rule.group(1)
    for decl in ("display: flex", "flex-direction: column", "min-height: 0"):
        assert decl in body


def test_mosaic_slots_use_the_prefix_the_rule_targets():
    def tall() -> (pd.DataFrame, str):
        return pd.DataFrame({"n": range(80)}), "note"

    layout = str(FastDash(tall, mosaic="A\nB").app.layout)
    assert "fd-slot-A" in layout and "fd-slot-B" in layout
