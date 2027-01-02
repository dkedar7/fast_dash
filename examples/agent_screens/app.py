"""An app whose screen an AI agent builds from type hints, and keeps changing.

The app offers two ordinary typed functions. It opens on the first one. An agent
connected to http://localhost:8053/mcp can show either, narrow or hide inputs,
and arrange the outputs, by sending a function signature as text.

Run this, open http://localhost:8053, then in another terminal run
``python examples/agent_screens/agent.py`` and watch the page change.
"""

from typing import Annotated, Literal

import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go

from fast_dash import DynamicDash

Drink = Literal["Coffee", "Tea", "Cocoa", "Juice", "Water"]
DRINKS = ["Coffee", "Tea", "Cocoa", "Juice", "Water"]


def _sales(days: int) -> pd.DataFrame:
    """Made-up cups sold per day in a small cafe, the same every time."""
    rng = np.random.default_rng(7)
    dates = pd.date_range(end="2026-12-31", periods=90, name="day")
    base = np.array([60, 35, 20, 25, 15])
    weekend = np.where(dates.dayofweek >= 5, 1.4, 1.0)[:, None]
    cups = (base * weekend * rng.normal(1, 0.15, (90, 5))).round().astype(int)
    return pd.DataFrame(cups, index=dates, columns=DRINKS).tail(days)


def sales_trend(
    drink: Drink = "Coffee",
    days: Annotated[int, range(7, 91)] = 30,
    weekly_average: bool = False,
    note: str = "",
) -> tuple[go.Figure, pd.DataFrame, str]:
    """Cups sold per day.

    Args:
        days: How many days back to look.
        note: Shown under the chart.
    """
    cups = _sales(days)[drink]
    shown = cups.rolling(7, min_periods=1).mean().round(1) if weekly_average else cups
    chart = px.line(shown.reset_index(), x="day", y=drink, markers=days <= 31)
    chart.update_layout(margin=dict(l=40, r=20, t=20, b=40), yaxis_title="Cups")
    by_weekday = (
        cups.groupby(cups.index.day_name()).mean().round(1)
        .rename_axis("weekday").reset_index(name="cups a day")
        .sort_values("cups a day", ascending=False)
    )
    summary = f"{cups.sum():,} cups of {drink.lower()} in {days} days. {note}".strip()
    return chart, by_weekday, summary


def compare_drinks(
    first: Drink = "Coffee",
    second: Drink = "Tea",
    days: Annotated[int, range(7, 91)] = 30,
) -> tuple[go.Figure, str]:
    """Two drinks side by side."""
    cups = _sales(days)[list(dict.fromkeys([first, second]))]
    chart = px.bar(cups.sum().rename_axis("drink").reset_index(name="cups"), x="drink", y="cups")
    chart.update_layout(margin=dict(l=40, r=20, t=20, b=40))
    ahead = cups.sum().idxmax()
    verdict = f"{ahead} sold the most in the last {days} days."
    return chart, verdict


app = DynamicDash(
    functions=[sales_trend, compare_drinks],
    title="Cafe sales",
    mcp_server=True,
)
server = app.server


if __name__ == "__main__":
    app.run(port=8053)
