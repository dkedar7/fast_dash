<p align="center">
  <a href="https://docs.fastdash.app/"><img src="https://storage.googleapis.com/fast_dash/0.1.8/logo.png" alt="Fast Dash" width=300></a>
</p>
<p align="center">
    <em>Turn any Python function into a web app with a single decorator ⚡</em>
</p>
<p align="center">
<a href="https://pypi.python.org/pypi/fast_dash">
    <img src="https://img.shields.io/pypi/v/fast_dash?color=%2334D058&labelColor=black" alt="Release Status">
</a>
<a href="https://github.com/dkedar7/fast_dash/actions">
    <img src="https://github.com/dkedar7/fast_dash/actions/workflows/release.yml/badge.svg?labelColor=black" alt="CI Status">
</a>
<a href="https://github.com/dkedar7/fast_dash/blob/main/LICENSE">
    <img src="https://img.shields.io/github/license/dkedar7/fast_dash?color=2334D058&labelColor=black" alt="MIT License">
</a>
<a href="https://docs.fastdash.app/">
    <img src="https://img.shields.io/badge/Docs-MkDocs-<COLOR>.svg?labelColor=black&color=%2334D058" alt="Documentation">
</a>
<a href="https://pepy.tech/project/fast-dash">
    <img src="https://static.pepy.tech/personalized-badge/fast-dash?period=total&units=international_system&left_color=black&right_color=brightgreen&left_text=Downloads" alt="Downloads">
</a>
<a href="https://codecov.io/gh/dkedar7/fast_dash">
    <img src="https://codecov.io/gh/dkedar7/fast_dash/graph/badge.svg?token=9QJvbeQ1g8" alt="Coverage">
</a>
</p>

---

- **Documentation**: [docs.fastdash.app](https://docs.fastdash.app)
- **Source**: [github.com/dkedar7/fast_dash](https://github.com/dkedar7/fast_dash)
- **Install**: `pip install fast-dash`
- **Claude Code users**: `/plugin marketplace add dkedar7/fast_dash` then `/plugin install fast-dash@fast-dash` to load the Fast Dash skill — agents will pick it up automatically when you ask them to "turn this function into a web app".

---

## What is Fast Dash?

Fast Dash inspects your Python function's signature, picks UI components from the type hints and default values, and serves the result as a [Plotly Dash](https://github.com/plotly/dash) app — usually in under five lines of code. No frontend, no callbacks, no boilerplate.

It exists for one job: collapse the gap between a working Python function and a shareable interactive web app.

<!-- film:start -->
![Fast Dash in one minute: a typed Python function becomes a web app, then a chat app, then an app an AI agent drives over MCP](https://dkedar.com/media/fast-dash/fast-dash-in-motion.gif)

<sub>Fast Dash in one minute. Watch it in 1080p on [docs.fastdash.app](https://docs.fastdash.app).</sub>
<!-- film:end -->

**See a real task, start to finish:** [`examples/csv_report`](https://github.com/dkedar7/fast_dash/tree/release/examples/csv_report)
turns any CSV into a chart, a table and a summary file to send on. It's one
function, and an AI agent can use the same app.

[![The CSV report app: upload a file, pick a column to group by, and get a chart, a table and a download](https://raw.githubusercontent.com/dkedar7/fast_dash/release/examples/csv_report/screenshot.png)](https://github.com/dkedar7/fast_dash/tree/release/examples/csv_report)

## 30-second example

```bash
pip install fast-dash
```

```python
from fast_dash import fastdash

@fastdash
def greet(name: str = "world") -> str:
    return f"Hello, {name}!"

# Serving on http://127.0.0.1:8080
```

That's the entire app. Save it as `app.py`, run `python app.py`, open the URL,
type a name, and click Run to see the response.

## Chat apps

Pass `chat=True` and your callback becomes a streaming chat app — a composer, a
scrolling transcript, and per-session history — with no LLM provider baked in:

```python
from fast_dash import fastdash

@fastdash(chat=True)
def assistant(query: str):
    for token in my_llm.stream(query):     # any provider — you choose
        yield token
```

`yield` strings to stream the reply as markdown; add a `history` parameter for
multi-turn memory, and any other parameter becomes a sidebar setting (tucked
into a collapsible accordion when there are many). `chat=` also accepts a
LangGraph graph, a `(query, ctx)` callable, or a chat-model instance.

Or keep a **normal** app and add an assistant beside it — pass your agent as
`chat=`: the agent reads your app's live inputs (`ctx.inputs`) and can drive it
(`set_input` / `run_app`) — anything a user can do, the agent can do.

```python
from fast_dash import FastDash

def dashboard(revenue: int = 100, region: str = "West") -> str:
    return f"{region}: ${revenue}"

def assistant(query, ctx):        # ctx.inputs holds the app's live values
    yield {"type": "set_input", "name": "revenue", "value": 250}
    yield {"type": "run_app"}
    yield "Bumped revenue to 250 and re-ran."

FastDash(callback_fn=dashboard, chat=assistant, chat_title="Helper").run()
```

### Give the agent tools

Pass a chat model (or `chat=True` with `chat_model=`) and Fast Dash auto-builds
a LangChain assistant wired to your app. Its tools — read the app, set inputs,
run it, set individual outputs, rearrange the layout, run Python — come from
`agent_toolkit(app)`, trimmed to the `chat_tools` allowlist you choose:

```python
from fast_dash import FastDash

def dashboard(revenue: int = 100, region: str = "West") -> str:
    return f"{region}: ${revenue}"

# The default toolkit lets the agent drive inputs, set outputs, re-mosaic the
# layout, and run Python (with approval). Narrow it with chat_tools=.
FastDash(
    callback_fn=dashboard,
    chat=True,
    chat_model="openai:gpt-4o-mini",            # or a model instance / FASTDASH_MODEL
    chat_tools=("read_app", "set_input", "run_app"),   # read-only + drive, no code exec
).run()
```

Install the extra with `pip install "fast-dash[agent]"`. See the
[chat guide](https://docs.fastdash.app/User%20guide/chat/).

## How it works

The `@fastdash` decorator does three things at import time:

1. **Inspects the function signature** — each parameter becomes an input component, the return becomes an output component.
2. **Picks components from type hints and defaults** — `int` → number input, `bool` → switch, `pd.DataFrame` → table, etc. (full table below).
3. **Builds a Dash app and starts the server** — the function body is wired as the callback that runs when the user clicks Run.

You can override any of this by passing components explicitly via `inputs=` and `outputs=`, or by skipping the decorator and using the `FastDash(...)` class directly. An `inputs=` list gives one component per parameter, in order: a parameter with no default and no component is an error, and a short or long list gets a warning.

## Type hint → component reference

Inputs (parameter type → UI component):

| Type hint | Component |
| --- | --- |
| `str` | Single-line text input |
| `str` with a multi-line / long default | Text area |
| `str` with a hex-color default (e.g. `"#1c7ed6"`) | Color picker |
| `str` with `default=[...]` | Single-select dropdown |
| `int`, `float` | Number input |
| `int`/`float` with `range(...)` default | Slider |
| `bool` | Switch (toggle) |
| `list` | Multi-select dropdown |
| `dict` (with default) | Multi-select dropdown (keys) |
| `datetime.date` | Date picker |
| `datetime.datetime` | Date-and-time picker |
| `PIL.Image.Image` | Image upload |
| `pd.DataFrame` | CSV upload; your function gets a DataFrame |
| `Literal["a", "b"]` | Single-select dropdown |
| `enum.Enum` subclass | Single-select dropdown |
| `Annotated[int, range(0, 100)]` | Slider |
| `Annotated[str, ["a", "b"]]` | Single-select dropdown |
| `Optional[T]` | As `T`, but can be left empty (your function gets `None`) |
| Any Dash component instance | Used directly |
| Any Fast Dash component (`Text`, `Slider`, ...) | Used directly |

A dropdown with more than 10 options can be typed in to filter it.

Outputs (return type → UI component):

| Return type | Component |
| --- | --- |
| `str`, `int`, `float`, etc. | Text (rendered as `<h1>`). A `bool` or `set` shows as its text, a flat `list` as JSON (`[3, 14, 15]`), a `dict` or nested list as indented JSON |
| `pd.DataFrame` | Table |
| `PIL.Image.Image`, `matplotlib.figure.Figure` | Image |
| `plotly.graph_objects.Figure` (or string-form `"go.Figure"`, `"Figure"`) | Plotly chart |
| Tuple of types | Multiple outputs (one component each) |
| Any Fast Dash component (`Graph`, `Image`, ...) | Used directly |

A callback must return exactly one value per output. `return a, b` needs a
two-output annotation such as `-> (str, int)`; without one Fast Dash builds a
single output, warns when the app is built, and reports an error on each run
instead of dropping the second value.

```python
from fast_dash import fastdash, Graph

@fastdash
def chart(rows: int = 100) -> Graph:
    import plotly.express as px
    return px.scatter(px.data.iris().head(rows), x="sepal_width", y="sepal_length")
```

Unknown hints fall back to text. Source-introspection failures (REPL, `exec`) fall back to generic `OUTPUT_1`, `OUTPUT_2` labels — the app still works.

### Built-in components

The package exports ready-to-use Fast Dash components you can pass directly as `inputs=` or `outputs=`:

| Component | Use as | Notes |
| --- | --- | --- |
| `Text`, `TextArea` | input or output | Multi-line text box (`Text` starts 4 rows tall; `TextArea` 3, growing to 12). For a single-line input, annotate the parameter as `str` and let Fast Dash pick |
| `PasswordInput` | input or output | Masked text |
| `NumberInput`, `Slider` | input | Numeric with optional bounds |
| `Switch` | input | Toggle (True / False) |
| `MultiSelect` | input | Multi-select dropdown |
| `DateInput`, `DateRange` | input | Single date / date range picker (`DateRange` passes two ISO date strings) |
| `DateTimeInput` | input | Date-and-time picker |
| `ColorInput` | input | Color picker, returns hex |
| `Upload`, `UploadImage` | input | File / image upload (`Upload` passes a `data:<mime>;base64,...` string) |
| `Graph`, `Image`, `Table`, `Markdown` | output | Plotly chart, image, DataFrame table, rendered Markdown |
| `Chat` | output | Streaming chat history (with `stream=True`) |
| `Download` | output | A download button. Return `dict(content=text_or_bytes, filename="report.csv")`, `dcc.send_data_frame(df.to_csv, "report.csv")`, `dcc.send_bytes(data, "report.xlsx")`, or a DataFrame |

## Common patterns

**Multiple inputs and outputs**

```python
from fast_dash import fastdash

@fastdash
def describe(text: str, count: int = 3) -> str:
    """Repeat text `count` times."""
    return " · ".join([text] * count)
```

**Mosaic layout** for arranging multiple outputs:

```python
from fast_dash import fastdash, Graph
import plotly.express as px
import pandas as pd

@fastdash(mosaic="AB\nAC")
def dashboard(rows: int = 100) -> (Graph, Graph, Graph):
    df = px.data.iris().head(rows)
    return (
        px.scatter(df, x="sepal_width", y="sepal_length", color="species"),
        px.histogram(df, x="petal_width"),
        px.box(df, y="petal_length", color="species"),
    )
```

The mosaic string is ASCII art (inspired by Matplotlib's `subplot_mosaic`). Each letter corresponds to one output, in order.

**Wrapping arbitrary Dash components** with `Fastify`:

```python
from fast_dash import fastdash, Fastify
from dash import dcc

custom_slider = Fastify(dcc.Slider(min=0, max=100, value=50), "value")

@fastdash
def my_app(x: custom_slider) -> str:
    return f"You picked {x}"
```

**Cascading inputs** with `depends_on` — wire one input's options to another input's value:

```python
from fast_dash import fastdash, depends_on

countries = {
    "USA": ["California", "Texas", "New York"],
    "India": ["Maharashtra", "Karnataka", "Delhi"],
}

@fastdash
def pick_state(
    country: str = list(countries),
    state: str = depends_on("country", lambda c: countries[c]),
) -> str:
    return f"{state}, {country}"
```

The resolver receives the parent input's current value (a `pd.DataFrame` parent arrives parsed, so `lambda df: list(df.columns)` works). Return:
- a **list** to set the dependent dropdown's options (and select the first one),
- a **dict** like `{"data": [...], "value": ...}` to set both, or
- a **scalar** to set just the value.

**Skip the decorator** when you want more control over the lifecycle:

```python
from fast_dash import FastDash

def my_fn(x: int) -> int: return x * 2

app = FastDash(callback_fn=my_fn, title="Doubler", port=8050)
app.run()
```

**Multiple functions in a single tabbed app** — pass a list of callbacks:

```python
from fast_dash import FastDash

def greet(name: str) -> str:
    return f"Hello, {name}!"

def add(a: int, b: int) -> int:
    return a + b

app = FastDash([greet, add], tab_titles=["Greeter", "Adder"])
app.run()
```

Each function gets its own tab with independent inputs, outputs, and callbacks. `tab_titles` is optional — without it, tabs are named after the functions.

**Multi-step pipelines** with `steps=` — chain functions into a wizard, threading outputs forward via `from_step`:

```python
from fast_dash import FastDash, from_step
import pandas as pd

def load_data(rows: int = 100) -> pd.DataFrame:
    """Load a sample dataset."""
    return pd.DataFrame({"x": range(rows), "y": [i * 2 for i in range(rows)]})

def double(data=from_step(load_data)) -> pd.DataFrame:
    """Double every value."""
    return data * 2

def summarise(data=from_step(double), prefix: str = "Result:") -> str:
    """One-line summary."""
    return f"{prefix} {len(data)} rows, sum={data.values.sum()}"

FastDash(steps=[load_data, double, summarise], title="Pipeline Demo").run()
```

Each step is shown one at a time with a stepper progress indicator. Click **Run** to execute the active step, then **Next** to advance. Use `from_step(prev_fn)` as a parameter default to wire an upstream output into a downstream input. Steps without `from_step` parameters can mix in regular UI inputs (like `prefix` above).

## Drive your app from an AI agent (MCP)

Pass `mcp_server=True` and your app serves a web UI **and** an [MCP](https://modelcontextprotocol.io) server — built on [Dash's native MCP](https://dash.plotly.com) (Dash ≥ 4.3) and mounted on the **same port** — so any MCP-capable agent (Claude Code, Cursor, Cline, …) can inspect and drive it.

```python
from fast_dash import fastdash
import plotly.graph_objects as go

@fastdash(mcp_server=True)            # web UI AND MCP on :8080/mcp
def plot_bars(n: int = 6, color: str = "#1c7ed6") -> go.Figure:
    bars = go.Figure(go.Bar(y=list(range(1, n + 1)), marker_color=color))
    return bars
```

Point an agent at `http://localhost:8080/mcp`. In Claude Code that's
`claude mcp add --transport http my-app http://localhost:8080/mcp`; for an
`.mcp.json` (Claude Code, Cursor):

```json
{"mcpServers": {"my-app": {"type": "http", "url": "http://localhost:8080/mcp"}}}
```

VS Code uses `"servers"` in place of `"mcpServers"`. The [AI agents guide](https://docs.fastdash.app/User%20guide/ai_agents/) has each client's config and a Python client example.

The agent calls **`describe_app()`** to discover the input contract (each input's id, type, default, options, and current value), then **drives** the app with `set_input` / `set_inputs` / `invoke` / `set_form` / `get_invocation` / `list_component_types`. Dash's native `dash://layout` / `dash://components` / `get_dash_component` expose the static component tree. Agent mutations apply to every open tab within ~500 ms (no reload).

```python
# From the agent's side, in one call:
invoke(inputs={"n": 12, "color": "#2f9e44"})   # set inputs and run, one round-trip
```

**Agent-generated UI** with `DynamicDash` — the form materializes when an agent calls the `set_form` tool:

```python
from fast_dash import DynamicDash, Graph, Markdown

app = DynamicDash(
    callback_fn=score,
    placeholder="Ask the agent to call set_form() to build the form.",
    output_components=[Graph, Markdown],
    mcp_server=True,
)
app.run(port=8052)                    # MCP is served at :8052/mcp
```

**Screens from type hints.** Offer a few typed functions instead, and an agent builds the whole page: it picks a function, narrows its inputs and arranges its outputs by sending a signature as text. The text is read, never run.

```python
app = DynamicDash(functions=[sales_trend, compare_drinks], mcp_server=True)

# From the agent's side:
set_screen(
    function="sales_trend",
    signature="(drink: Literal['Tea', 'Cocoa'], days: Annotated[int, range(7, 31)] = 14)",
    layout="AAB\nCCC",
)
```

Call it again and the open page changes, keeping what a person typed. See [`examples/agent_screens`](examples/agent_screens) and the [guide](https://docs.fastdash.app/User%20guide/ai_agents/#screens-an-agent-builds-from-type-hints).

**Real-time push (opt-in).** On the default Flask backend, agent mutations reach the browser via a ~500 ms polling drain. Install `fast-dash[fastapi]` and pass `backend="fastapi"` to switch to Dash's ASGI backend, where updates stream over a WebSocket via `set_props` (sub-100 ms, no polling):

```python
@fastdash(mcp_server=True, backend="fastapi")   # real-time WebSocket push
def plot_bars(n: int = 6) -> go.Figure:
    ...
```

Notes: the MCP route shares the web app's host/port and has no authentication — keep it loopback in development. Multi-function and steps modes skip the MCP surface.

## Decorator options

Most apps need none of these — defaults are sensible. Pass any of them as kwargs to `@fastdash(...)` or `FastDash(...)`.

| Option | Default | Effect |
| --- | --- | --- |
| `title` | function name | App title shown in the header |
| `inputs`, `outputs` | inferred | Override component selection |
| `mosaic` | `None` | ASCII layout for multiple outputs |
| `theme` | `"JOURNAL"` | Any [Bootswatch](https://bootswatch.com/) theme name |
| `port` | `8080` | Port to serve on (also settable as `run_kwargs={"port": ...}` or `app.run(port=...)`) |
| `mode` | `None` | Set to `"jupyterlab"`, `"inline"`, or `"external"` for notebook use |
| `update_live` | `False` | Re-run on every input change instead of waiting for the Run button |
| `about` | `True` | Show the docstring as an "About" modal; pass a string to override |
| `minimal` | `False` | Hide chrome (header, footer, nav) for embedding |
| `branding` | `False` | Show the Fast Dash rocket footer |
| `stream` | `False` | Stream partial results: `yield` them, or call `update(name, value)` |
| `mcp_server` | `False` | Also serve an MCP server (Dash-native, on the web app's port at `/mcp`) so AI agents can drive the app (see [above](#drive-your-app-from-an-ai-agent-mcp)) |
| `backend` | `None` | `"fastapi"` (needs `fast-dash[fastapi]`) for the ASGI backend + real-time WebSocket push; default is Flask |

The full list lives in the [docs](https://docs.fastdash.app).

## Limits and gotchas

- **Output labels are inferred from the `return` line of your source.** If the source can't be retrieved (REPL, `exec`, frozen environments), Fast Dash falls back to generic `OUTPUT_1`, `OUTPUT_2` labels rather than crashing. Pass `output_labels=[...]` explicitly to control them.
- **Reusing component instances across inputs and outputs** can mutate shared attributes. Construct fresh components per slot (or use `inputs=Text` rather than `inputs=text_instance`).
- **The `theme` arg expects a Bootswatch name**, not a CSS URL. It sets light/dark mode (dark for `CYBORG`, `DARKLY`, `QUARTZ`, `SLATE`, `SOLAR`, `SUPERHERO`, `VAPOR`); Bootswatch CSS still loads and styles `dbc`-rendered bits (e.g. data tables). To set the **accent colour** of the Mantine chrome (buttons, links, focus rings, chat bubbles), pass `accent="indigo"` — a Mantine colour name (`dark`, `gray`, `red`, `pink`, `grape`, `violet`, `indigo`, `blue`, `cyan`, `teal`, `green`, `lime`, `yellow`, `orange`) — rather than expecting `theme` to carry it. Anything else (a hex code, a typo) falls back to blue with a warning.

## Development

```bash
git clone https://github.com/dkedar7/fast_dash.git
cd fast_dash
uv pip install -e ".[test]"   # or: pip install -e ".[test]"
uv pip install "dash[testing]"
uv run --no-sync pytest tests/
```

Selenium tests need a `chromedriver` matching your installed Chrome version (`brew install --cask chromedriver` on macOS).

The `tests/` directory is the canonical example collection — `tests/examples.py` and `tests/test_typing_hints.py` cover most patterns the library supports.

## Project structure

```
fast_dash/
  fast_dash.py     # FastDash class + @fastdash decorator + callback wiring
  Components.py    # Layout (AppLayout) + type-hint inference + built-in components
  utils.py         # Source introspection, theme mapping, docstring parsing
  assets/          # Static CSS served by Dash
tests/             # pytest suite (also serves as runnable examples)
docs/              # MkDocs site source
```

## License

MIT. Built on top of [Plotly Dash](https://github.com/plotly/dash).
