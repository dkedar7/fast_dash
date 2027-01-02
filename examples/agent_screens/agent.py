"""A scripted agent for app.py: it builds a screen, runs it, then refreshes it.

Any MCP client can make the same calls. In Claude Code, for example::

    claude mcp add --transport http cafe http://localhost:8053/mcp

and ask it to "show me weekend tea sales with a big chart".
"""

import sys
import time

from fast_dash import connect

BUILD = dict(
    function="sales_trend",
    signature="(drink: Literal['Tea', 'Cocoa'], days: Annotated[int, range(7, 31)] = 14, note: str = '')",
    layout="AAB\nCCC",
    title="Warm drinks, last two weeks",
)

REFRESH = dict(
    signature="(note: str = '', drink: Literal['Tea', 'Cocoa', 'Coffee'], weekly_average: bool = True)",
    layout="C\nA",
    labels={"note": "Your note", "weekly_average": "Smooth over a week"},
    title="Warm drinks, smoothed",
)


def main(url="http://localhost:8053/mcp", pause=5):
    with connect(url) as app:
        for function in app.describe_app()["functions"]:
            print("offered:", function["name"], function["signature"])

        print("\nbuild:  ", app.set_screen(**BUILD))
        print("run:    ", app.invoke(inputs={"drink": "Tea"})["outputs"]["output_summary"])

        print(f"\nType a note on the page. The screen changes in {pause} seconds.")
        time.sleep(pause)
        print("refresh:", app.set_screen(**REFRESH))
        print("run:    ", app.invoke()["outputs"]["output_summary"])


if __name__ == "__main__":
    main(*sys.argv[1:])
