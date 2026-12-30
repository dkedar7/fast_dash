---
title: Turn a Python function into a web app
description: Put a web page in front of a Python function without writing HTML, JavaScript or callbacks. A working example, file uploads and charts, and how to share it.
---

# Turn a Python function into a web app

You have a Python function that works, and someone who doesn't use Python needs
to run it. Add `@fastdash` above the function, and Fast Dash builds a web page
for it: a field for each argument, a Run button, and the result.

You need Python 3.11 or newer.

```bash
pip install fast-dash
```

## A complete example

Save this as `app.py`:

```python
from fast_dash import fastdash

@fastdash
def monthly_payment(loan: int = 250_000, rate: float = 6.5, years: int = 30) -> str:
    """Work out the monthly payment on a fixed-rate loan."""
    r = rate / 100 / 12
    n = years * 12
    payment = loan * r / (1 - (1 + r) ** -n)
    return f"${payment:,.2f} a month"
```

Run `python app.py` and open `http://127.0.0.1:8080`. The page has three number
fields that start at the default values. Click **Run**, and it shows
`$1,580.17 a month`.

The function itself didn't change. Fast Dash read the page from its signature:

| In your function | On the page |
| --- | --- |
| The function's name | The title |
| The docstring | The description |
| Each argument | A labeled input |
| Each type hint | The kind of input |
| Each default | The starting value |
| The return type | How the result is shown |

## Pick the input with a type hint

| You write | The page shows |
| --- | --- |
| `name: str` | A text box |
| `count: int` or `rate: float` | A number field |
| `size: int = range(0, 100)` | A slider |
| `region: str = ["East", "West"]` | A dropdown |
| `include_tax: bool = True` | A switch |
| `day: datetime.date` | A date picker |
| `photo: PIL.Image.Image` | An image upload |
| `sales: pd.DataFrame` | A CSV upload |

[Usage patterns](User guide/patterns.md) has the full list, and any
[Dash component](User guide/components.md) works as a type hint too.

## Upload a CSV and return a chart

An argument typed as a DataFrame becomes a file upload, and your function
receives the data already loaded. To return two results, list both types:

```python
import pandas as pd
import plotly.express as px
from fast_dash import FastDash, Graph

def sales_by_month(sales: pd.DataFrame, chart: str = ["bar", "line"]) -> (Graph, pd.DataFrame):
    """Upload a CSV with a month column and an amount column."""
    totals = sales.groupby("month", as_index=False)["amount"].sum()
    draw = px.bar if chart == "bar" else px.line
    figure = draw(totals, x="month", y="amount")
    return figure, totals

app = FastDash(callback_fn=sales_by_month, title="Sales by month")
server = app.server

if __name__ == "__main__":
    app.run()
```

This one uses the `FastDash` class instead of the decorator. It takes the same
options, and it gives you `server`, which you need to put the app online.

## Let other people use it

**On your network.** Change the last line to `app.run(host="0.0.0.0")`. People
on the same network can then open `http://<your computer's address>:8080` while
the app is running.

**Online.** `fastdash create my-app` writes a starter project with a
`Dockerfile`. Put your function in its `app.py` and deploy the folder to any
service that runs containers. [Deployment](User guide/deployment.md) goes
through Google Cloud Run step by step.

Fast Dash doesn't add a login. If the app shouldn't be open to everyone who has
the address, put it behind your company's sign-in or your host's access controls.

## When another tool fits better

- **[Streamlit](https://docs.streamlit.io/get-started/fundamentals/summary):**
  when you'd rather lay out the page yourself, in a script that runs from top to
  bottom.
- **[Gradio](https://gradio.app/guides/the-interface-class):** also wraps a
  function. You pass it the input and output components.
- **[Dash](https://dash.plotly.com):** when you want control over every part of
  the page and its callbacks. Fast Dash builds Dash apps, so you can start here
  and use Dash components where you need them.

## Next

- [Quickstart](quickstart.md): text, chat and image apps
- [Chat apps](User guide/chat.md): turn a function that streams text into a chatbot
- [AI agents](User guide/ai_agents.md): let an AI agent use the same app
