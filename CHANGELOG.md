# Release

## Unreleased

### Added
- **Screens an agent builds from type hints** (#530). Offer typed functions with
  `DynamicDash(functions=[...], mcp_server=True)`, and a connected agent can show
  any of them, narrow, hide or reorder its inputs, and arrange its outputs with
  the new `set_screen` tool. It sends a function signature as text, which is read
  and never run. Open pages change within about 500 ms and keep what a person
  typed, and the agent can read it. `examples/agent_screens` has an app and a
  scripted agent.
- **A Stop button for a run that `yield`s** (#507). While such a callback runs,
  Run turns into Stop. Pressing it ends the function at its next `yield`, so
  its `finally` blocks run, the last partial output stays on the page, and a
  "Stopped" notice says so. Closing or leaving the tab stops the run the same
  way, where it used to carry on to the end on the server. Each browser tab
  stops only its own run. A callback that returns a plain value can't be
  interrupted and gets no Stop button. Single-function apps only for now, on
  Flask and FastAPI. Thanks to Vaibhav Lalwani (@vaibhav4046) for the work
  (#528).

### Fixed
- **A `set_form` slider with no `value` starts at its `min`** (#529), as a
  `range(...)` slider does in `FastDash`. It used to open at 10 whatever its
  range, so an untouched Run passed 10, even below the slider's own minimum,
  while an agent's `invoke` of the same form passed `None`. The page,
  `describe_app` and `invoke` now agree on the start value. A `ColorInput`
  with no value had the same disagreement and is fixed the same way.

## 0.7.54 (2027-01-01)

### Added
- **`async def` callbacks** (#489), including async generators, work like any
  other function: in the browser, with `stream=True`, in chat, steps and
  multi-function apps, `DynamicDash`, and over MCP. They used to show a blank
  output. They share one event loop, so an `httpx.AsyncClient` or LLM client
  created once keeps working between runs. Thanks to Anjali Gupta
  (@anjalisrgi) for the work (#492).
- **Type to filter a long dropdown** (#500). A single-select with more than
  10 options, and every `depends_on` dropdown, is now searchable, as the
  multi-select already was.
- **`fastdash doctor --stream URL`** (#352) checks that a deployed
  `stream=True` app really streams. It connects the way the page does, presses
  Run once, counts the updates that arrive while the function runs, and names
  the fix when none do. Checked against gunicorn's sync, threaded and gevent
  workers and uvicorn.

### Fixed
- **An `update_live` app no longer shows one visitor's result to the next**
  (#510). Anyone who opened the page with a required input still empty saw the
  last result someone else got. They now see the empty starting page, and every
  run returns its own result rather than one kept on the shared app. Thanks to
  Atharv Mantri (@atharvmantri) for the fix (#519).
- **Keyword-only and positional-only parameters work** (#515), in the browser
  and over MCP. `def f(a, *, b=2)` failed on every Run. Thanks to @mlisre for
  the fix (#516).
- **An upload box shows next to a `depends_on` dropdown.** In an app that lists
  an uploaded CSV's columns, the page never drew the upload box, so there was no
  way to choose a file. Seen with Dash 4.3.0 and dash-mantine-components 2.3.0,
  not with the latest releases.
- **`depends_on` works in tabs and steps** (#511). The dependent dropdown
  stayed empty and Run passed `None`. Thanks to Atharv Mantri (#522).
- **A table with `Period`, `Interval`, `Timedelta` or `Path` values, or
  two-level headers, shows** (#512). The page stayed behind its loading
  overlay with no error. Those values now show as text, and two-level headers
  are joined into one label. Thanks to Atharv Mantri (#520).
- **A multi-select of numbers is drawn** (#514). `c: list = [1, 2, 3]`, as in
  the docs, showed a label with nothing under it. Your function gets the
  numbers back, e.g. `[1, 3]`. Thanks to Atharv Mantri (#518).
- **An emptied number field is no longer an empty string** (#513). An
  `Optional` input gets `None`, one with a default gets the default, and a
  required one shows the "is required" message. Thanks to Atharv Mantri (#517).
- **Each run starts on an empty matplotlib figure** (#468). With `plt.plot(...)`
  and `return plt.gcf()`, every run drew on top of the last, for every visitor.
  A returned figure is now closed when the run ends; one your script made before
  the app stays open. Thanks to Vaibhav Lalwani (@vaibhav4046) (#523).
- **A table keeps every column when names repeat** (#468). Only the last copy
  was shown; repeats are now `id`, `id.1`. Thanks to Vaibhav Lalwani (#524).
- **An unsupported hint keeps its default** (#468). `t: datetime.time =
  datetime.time(9, 30)` ran with `None`. The text box now shows the default, and
  your function gets the original value until someone edits it. Thanks to
  Vaibhav Lalwani (#521).
- **An agent's change shows in every open tab** (#506). It reached only the
  first tab to ask, and with no tab open it waited for the next visitor, who
  found the agent's inputs and result in their form. A page opened later now
  starts from the defaults; a `DynamicDash` page shows the agent's current form.
  `agent_activity="notify"` notices reach every tab too. Thanks to Vaibhav
  Lalwani (@vaibhav4046) for the fix (#508).
- **The advice for streaming under gunicorn works again.** The guide and the
  server warning suggested an eventlet worker, which gunicorn 27 no longer has.
  They now give the gevent command.
- **Picking the option a dropdown already shows keeps it** (#499). It blanked
  the field and the next Run passed `None` to an input that isn't
  `Optional`. An `Optional` dropdown has a clear button instead, whatever its
  default. Over MCP, `null` is rejected for a dropdown that can't be empty.
  Thanks to Vaibhav Lalwani (@vaibhav4046) for the fix (#501).
- **A pandas Series shows as a table** (#490), in the browser, in chat and
  over MCP. `df.groupby("city")["sales"].sum()` returned from a
  `-> pd.DataFrame` function gave an empty table with no error. Thanks to
  @Debykyl88 for the fix (#491), and to Vaibhav Lalwani, who sent one too
  (#502).
- **`DateTimeInput` keeps the time.** As a type hint it passed only the date.
  It now passes a `datetime.datetime`, as a `datetime.datetime` hint does.
- **Smaller fixes** (#468). A `DateRange` with only its first date says it needs
  both, instead of failing inside your function. A `Download` output no longer
  shows "Run to see results" under its button, and `describe_app` lists it as a
  `Download` object. Over MCP, a rejected value in a long dropdown gets the
  closest options and a count, not all of them.

Thanks also to @ateeqrehman8-mkt, whose PR (#474) worked out the same required
input check that shipped in 0.7.49.

### Documentation
- **A real demo app**, `examples/csv_report`: upload a CSV, group it, and share the
  chart, table and summary file. Linked from the README.
- **What each input passes to your function**, in one table in the usage guide.
- **Which public hosts an app's page needs** (#455). The deployment guide
  lists them (jsdelivr for the theme CSS, the Iconify API for icons, Google
  Fonts for Inter) and what breaks without each, for firewalled and
  air-gapped deployments.

# Release 0.7.53

## 0.7.53 (2026-12-29)

### Fixed
- **Plain Python values show readably in a text output** (#495). A list
  ran together (`[3, 14, 15]` showed as `31415`), `True` and sets showed
  nothing (a set was a 500), and a dict or list of dicts crashed the render,
  all without an error. A `bool` or `set` now shows as its text, a flat
  list as JSON, and a dict or nested list as indented JSON. Strings,
  numbers and Dash components (or lists of them) are unchanged.

## 0.7.52 (2026-12-28)

### Fixed
- **An untouched `Optional` dropdown or date passes `None`** (#487).
  `Optional[Literal[...]] = None` and `Optional[SomeEnum] = None` started
  on the first option and `Optional[datetime.date] = None` on today, so a
  filter nobody set was applied anyway. They now start empty and can be
  cleared. Over MCP, their choices are in `describe_app` again, and
  `invoke` rejects a value outside them.
- **`int | None` is the same input as `Optional[int]`** (#488). The `|`
  spelling fell through to a text area and handed the callback a string
  (so `5 * 2` gave `'55'` in the browser and `10` over MCP).
- **`Annotated[float, [0.1, 0.2]]` passes the option itself** (#468), not
  its string, in the browser and over MCP, as `Literal` already did.
- **A `functools.partial` or a callable object works as a callback**
  (#468). It failed with `AttributeError: ... has no attribute
  '__name__'`; the app is now named after the wrapped function or class.
- **`*args` and `**kwargs` no longer become "Args" and "Kwargs" text
  boxes** (#468). They are left out of the form; parameters after `*args`
  are passed by keyword.

## 0.7.51 (2026-12-27)

### Fixed
- **An agent sees a large image output** (#483). An image over the MCP
  image limit (about 3 MB, so any ordinary photo) was dropped from `invoke`
  and `get_invocation` without a word. It is now sent downscaled to 1568
  pixels on its longest side (as a JPEG when a PNG is still too big), and
  its JSON `"image"` entry says so. When no image can be attached,
  `"image"` gives the reason. The AI agents guide documents the limit.
- **Image outputs in any PIL mode render** (#468). CMYK (common in
  print-ready JPEGs), `F`, `PA`, `RGBX` and other modes PNG can't store
  failed in the browser with "cannot write mode CMYK as PNG" and gave an
  agent no image. They are converted first: transparent modes to RGBA,
  `F` and `I` stretched to the full grey range as `imshow` does, the rest
  to RGB.
- **An `Annotated[int, range(...)]` slider shows its value and its ends**
  without a hover (#468), as the `= range(...)` slider already did.

## 0.7.50 (2026-12-26)

### Fixed
- **DataFrame outputs show their row labels** (#477). A `groupby`,
  `pivot`, `describe` or `value_counts` result lost its index, so a table
  showed numbers with nothing saying which row was which. A labeled index
  now appears as the leading column(s), in the browser table, the MCP
  records and chat tables. An unnamed integer index (the default, or what
  filtering and sorting leave) stays hidden.
- **A long table no longer spills over the outputs below it** when the
  Bootstrap CSS from jsdelivr fails to load (#478). The mosaic slot's flex
  layout now also comes from fast-dash's own stylesheet, so the card
  scrolls. Side-by-side columns still need that CSS (#455).
- **`depends_on` a `pd.DataFrame` input gives the resolver the parsed
  DataFrame** (#479), on the browser and MCP paths, so "pick a column from
  the uploaded CSV" works. A resolver that raises now logs a warning naming
  it, where it failed silently.
- **`Download` outputs** (#480): `bytes` content is base64-encoded (it
  failed with a 500), a DataFrame is accepted and saved as `data.csv`, and
  any other value shows an error naming the accepted shapes instead of "No
  download available". The README and Usage patterns now show what to
  return.
- A `Download` button downloads on every click, not once per Run (#468).
- Error notifications keep the case of code names: the fallback lowercased
  everything after the first letter ("NoneType" showed as "nonetype").

## 0.7.49 (2026-12-25)

### Fixed
- **An empty required input is named, not passed as `None`** (#463). A
  parameter with no default (and a hint that doesn't allow `None`) left
  empty used to reach the callback as `None`: the browser's Run showed an
  error from inside the user's code ("'NoneType' object has no attribute
  'copy'") or a wrong result ("Hello, None!"), and MCP `invoke` stopped
  refusing it once a browser had opened the page. Run now shows "Statement
  is required." without calling the function, in single, tabbed and steps
  apps, and `invoke` answers `missing required input(s)` either way.
  `Optional[T]` and `T | None` hints still receive `None`.

### Changed
- A callback that ignored an empty required input used to run anyway; it
  now stops at "X is required." Give such a parameter a default (or an
  `Optional` hint) to keep running with it empty (#463).
- The README's 30-second example says to save the code as `app.py` and run
  `python app.py` (#467).

## 0.7.48 (2026-12-24)

### Added
- **`pd.DataFrame` as an input type** (#466). `def report(df: pd.DataFrame)`
  now renders a CSV upload, and the callback gets the parsed DataFrame
  instead of a text box's string. A DataFrame default starts the upload with
  that data. Over MCP the input is an `Upload` with `"accepts": "text/csv"`
  and `"parsed_as": "DataFrame"`, and a value that isn't a CSV data URI that
  parses is rejected before the callback runs. In the browser, an unreadable
  file shows an error naming the input.

### Changed
- The "Unknown or unsupported hint. Assuming text." warning names the
  parameter and its type, and points to `Upload` and `pd.DataFrame` (#466).
- In steps mode, a bad input value (such as an unreadable upload) shows the
  error notification instead of failing the callback.

## 0.7.47 (2026-12-24)

### Fixed
- **`DynamicDash(backend="fastapi").run()` serves** (#469). It exited with
  `Attribute "server" not found in module "fast_dash.dynamic"`, the bug #99
  fixed only for `FastDash`. Both classes now serve the ASGI app object
  directly through one shared helper. A FastAPI `DynamicDash` also now takes
  the ASGI MCP paths (`mcp_test_client()`, `mcp_auth`), which it skipped
  before.
- **`DynamicDash` has `.server`**, so the deployment guide's
  `server = app.server` works for it too (#468).
- **An `Upload` input shows the file it holds** (#464). The box kept saying
  "Click to upload" after a file was chosen. It now reads, for example,
  "sales.csv (21 B), click to replace", in `FastDash` and `DynamicDash` forms.

### Documentation
- **What `Upload` passes to your function** (#465): a
  `data:<mime>;base64,...` string, not a path. The README, "Fast components"
  and "Usage patterns" say so, with a CSV example.
- The "From source" install uses `https://` instead of the retired `git://`
  protocol (#468).

## 0.7.46 (2026-12-22)

### Fixed
- **`import fast_dash` no longer warns about `DataTable`** (#460). The `Table`
  output was built at import, so every import showed Dash's
  `dash_table.DataTable` deprecation warning (visible in Jupyter and pytest),
  even in apps with no table. A future Dash that removes `DataTable` would
  also have broken the import. `Table` is now built the first time an app
  uses it.

## 0.7.45 (2026-12-21)

### Fixed
- **Each test can build its own `mcp_test_client()` app** (#457). Only one
  MCP-enabled app may exist per process, and nothing ever released it: the
  weakref meant to free the slot on garbage collection never fired, because
  Dash's tool registry keeps the app alive. A second test that built an app
  raised `RuntimeError`. Closing an app's last test client (`close()` or
  leaving a `with` block) now removes that app's tools from the registry and
  frees the slot. The `RuntimeError` says how, and the testing docs show the
  `with` form and a pytest fixture.

## Unreleased

### Documentation
- **Which public hosts an app's page needs** (#455). The deployment guide
  lists them (jsdelivr for the theme CSS, the Iconify API for icons, Google
  Fonts for Inter) and what breaks without each, for firewalled and
  air-gapped deployments.

## 0.7.44 (2026-12-19)

### Fixed
- **The build-time tuple warning covers single-output annotations** (#452).
  `def f() -> str: return a, b` builds one output and fails on every run, but
  only an unannotated function got the warning the README promises. It now
  fires for any one-output callback whose last `return` is a literal tuple,
  naming the annotation it found.

## 0.7.43 (2026-12-18)

### Fixed
- **`set_inputs` names the valid ids on a typo** (#449). For an unknown input
  id, `set_input` and `invoke` returned `known_ids` but `set_inputs` didn't,
  so an agent needed an extra `describe_app()` call to recover. It now
  returns `known_ids` too.

## 0.7.42 (2026-12-17)

### Added
- **A cold DynamicDash tells the agent to build the form** (#446). Before any
  form existed, `describe_app()` returned `"inputs": []` with nothing saying
  why. The `placeholder=` hint went to the browser only. Now it adds a
  `next_step` saying to call `set_form` (and where to find the types), plus
  `placeholder` with the hint's text. Both go away once the form has an
  input.

## 0.7.41 (2026-12-16)

### Added
- **`aconnect()`, an async MCP client** (#442). `connect()` blocks its thread
  for each call, so inside an event loop it stalled everything else, and the
  docs sent async users to the raw `mcp` SDK, whose API changes between
  releases. `async with fast_dash.aconnect(url) as app:` gives the same
  methods as coroutines (`await app.invoke(...)`, `await app.layout()`), over
  the same transport, with no `mcp` package needed. `on_progress` frames
  arrive on the loop in order, and the callback may be a coroutine function.
  Cancelling a call asks the server to stop it.

## 0.7.40 (2026-12-15)

### Fixed
- **`set_form`'s spec shape is discoverable over MCP** (#439). Its input
  schema was `{"items": {}}`, so an agent following the docs guessed the spec
  keys and its first call failed. The schema now lists each spec's keys
  (`name` and `type` required; `label`, `value`, `props`, and `default` as an
  alias for `value`) with the legal `type` values, and rejects other keys. The
  tool description gives an example spec, and `list_component_types()` reports
  the keys under `spec_keys`. The AI agents guide now states the shape and
  notes that `span` is for the chat canvas only.

## 0.7.39 (2026-12-14)

### Added
- **`connect()` and `mcp_test_client()` read resources** (#436). Both had a
  method for every tool, but `dash://layout` and `dash://components` needed
  the async `mcp` SDK. Now `app.resources` lists the URIs and
  `app.read_resource(uri)` reads one, returning JSON parsed, other text as
  `str` and binary as `bytes`. `app.layout()` and `app.components()` are
  shortcuts for the two Dash resources. An unknown URI raises `MCPError`
  naming the ones the app serves.

## 0.7.38 (2026-12-13)

### Fixed
- **The "Require a token on `/mcp`" example runs** (#433). It called
  `.run(run_kwargs={"host": "0.0.0.0"})`, but `run_kwargs=` is a constructor
  argument, so the snippet crashed in werkzeug with `run_simple() got an
  unexpected keyword argument 'run_kwargs'`. It now uses
  `.run(host="0.0.0.0")`. `FastDash.run()` and `DynamicDash.run()` now reject
  `run_kwargs=` with a `TypeError` that names both correct forms.

## 0.7.37 (2026-12-12)

### Fixed
- **The MCP readiness check in the docs covers a token-guarded `/mcp`**
  (#430). The `curl ... /mcp | grep "mcp stream open"` one-liner sends no
  credentials, so with `mcp_auth=` or `FASTDASH_MCP_TOKEN` set it got `401`
  and a health check built on it reported a healthy app as down. The tip now
  shows the form with `-H "Authorization: Bearer $FASTDASH_MCP_TOKEN"` and
  links the auth section, which links back. `fastdash doctor --header` help
  now names `mcp_auth` as well as a proxy.

## 0.7.36 (2026-12-11)

### Added
- **`mcp_auth=` requires a bearer token on `/mcp`** (#427). `FastDash`,
  `@fastdash` and `DynamicDash` take `mcp_auth=`: a token string or a list of
  tokens (checked against `Authorization: Bearer <token>`), or a callable
  `check(request) -> bool`. Left unset, it reads `$FASTDASH_MCP_TOKEN`, and
  `False` turns it off. A refused request gets `401` and
  `WWW-Authenticate: Bearer` before any tool runs, on both the Flask and the
  FastAPI backend. The web UI is unaffected. With auth on, the non-loopback
  exposure warnings are not raised. `mcp_test_client()` sends the app's token
  and takes `headers=`.

## 0.7.35 (2026-12-10)

### Fixed
- **A chat app's headless `invoke` uses the setting values `describe_app`
  reports** (#424). A sidebar setting the agent left out reached the callback
  as its raw annotation default. A `str = ["a", "b"]` dropdown passed the
  whole list and a `range(0, 10)` slider passed the `range`, while the
  browser and `describe_app` used `"a"` and `0`. Omitted settings now take
  the same resolved value the sidebar sends.
- **A `ColorInput` rejects a string that isn't a color** (#423).
  `set_input("color", "not-a-color")` returned `ok: true`, and `invoke` then
  failed inside the callback with Plotly's raw `ValueError`. The widget resets
  such a value on blur, so the UI could never send it. Now `set_input`,
  `set_inputs` and `invoke` reject it with a contract error. Hex,
  `rgb()`/`rgba()`, `hsl()`/`hsla()` and CSS color names pass. The contract
  now carries `props.format: "#rrggbb"`, as date inputs carry theirs.

## 0.7.34 (2026-12-08)

### Added
- **An agent can stop a running `invoke`** (#420). A callback that `yield`s
  stops at its next `yield` when the client sends MCP
  `notifications/cancelled` for the call, or disconnects while progress is
  streaming (#371). Generator cleanup runs, the UI shows "The agent cancelled
  the run", and the call answers `{"ok": false, "cancelled": true}`. Before,
  the callback ran to the end with no one left to receive the result.
  `connect(..., timeout=)` now sends that cancel when a call times out and
  raises `MCPError` saying so; before, the server kept running. Callbacks that
  don't `yield` still run to completion. Works on Flask and on
  `backend="fastapi"`.

## 0.7.33 (2026-12-07)

### Fixed
- **A callback that returns the wrong number of values is an error, not
  silent data loss** (#417). Returned values were paired with outputs by
  `zip`, so extra values were dropped and missing ones left outputs empty,
  with `ok: true` over MCP and nothing in the UI. Now a Run shows an error
  notification, and `invoke` returns `ok: false` with an error naming both
  counts. This applies to single-function, tabbed (multi-function) and
  `steps=` apps, plus chat `run_app`. `DynamicDash` still pads and trims, as
  before. An unannotated callback whose last line is `return a, b` gets a
  `UserWarning` when the app is built, pointing to `-> (T1, T2)`. A returned
  list is still one value.
  **This can break code:** an app that relied on extra values being dropped
  now errors on each run. Return exactly one value per output.

## 0.7.32 (2026-12-06)

### Added
- **`list_component_types` says how to use each type, not just its name**
  (#411). It now returns `common_props`, each type's usual props (a Slider's
  `min`/`max`/`step`/`marks`, a Select's `data`), so an agent can build a
  valid `set_form` spec without first hitting the #405 rejection.
  `list_component_types(component_type="Slider")` gives one type in full:
  `allowed_props` (everything `set_form` accepts), `enforced_props` (what
  `set_input`/`invoke` check values against) and `value_prop`. `types` and
  `display_only` are unchanged.
- **`describe_app` names each cascading input's parent** (#409). An input
  declared with `depends_on("country", ...)` now carries
  `"depends_on": "country"`, so an agent can see from the contract that the
  input's options and value follow that parent, and set parents first. It
  is the same edge `set_input` already reported after the fact under
  `"updated"`. Independent inputs don't get the key.

### Fixed
- **A Plotly figure output carries `"type": "Figure"` in full payloads too**
  (#410). Only summaries had it (`get_invocation.outputs_summary`, a
  summarized `describe_app` `current_value`). `invoke`, `get_invocation.outputs`
  and a small `describe_app` `current_value` returned a bare
  `{"data", "layout"}`, so the token came and went with the tool and the
  figure's size, the instability #399 fixed for DataFrame. Code that rebuilds
  a figure with `go.Figure(payload)` must now drop the `type` key first.

## 0.7.31 (2026-12-02)

### Fixed
- **`set_form` rejects a prop name the widget doesn't have** (#405). A typo
  such as `"minimum"` for a Slider's `"min"` was dropped by Dash, so the form
  built with no bound while `set_form` returned `ok: true` and `describe_app`
  echoed the typo back as a real prop. Now the whole form is refused, as an
  unknown `type` already was, with a "did you mean" hint and the widget's
  allowed props. `props` that isn't an object, and `id` (Fast Dash assigns
  it), are refused too. The check lives in the spec builder, so a
  `spec_resolver` or chat-canvas spec with a misspelled prop now raises
  instead of rendering without it.

## 0.7.30 (2026-12-01)

### Added
- **`fastdash doctor --header "Name: value"` and `--bearer-env VAR`** (#402).
  `doctor --mcp` (and `--app`) can now check an `/mcp` that a proxy guards,
  the setup the AI-agents guide recommends. `--header` is repeatable;
  `--bearer-env VAR` sends `Authorization: Bearer` with the token from that
  environment variable, keeping it out of the command line and CI logs.
  `check_mcp(headers=)` is the library form. A 401 or 403 now says whether
  credentials were sent and how to pass them, and fails at once even with
  `--wait`. The report names the headers sent, never their values, and
  `--config` doesn't copy them into the client config.

## 0.7.29 (2026-11-30)

### Fixed
- **A DataFrame output's `type` is `"DataFrame"` in every MCP payload**
  (#399). `invoke` and `get_invocation.outputs` said `"dataframe"`, while
  `get_invocation.outputs_summary` and a summarized `describe_app`
  `current_value` said `"DataFrame"`, so the token flipped with the tool and
  the table's size. It is now `"DataFrame"` everywhere, like `"Figure"` and
  `"Image"` and as the AI-agents guide shows. An agent that matched
  `"dataframe"` should match `"DataFrame"`.

## 0.7.28 (2026-11-28)

### Added
- **`fastdash doctor --app TARGET`** (#395). Starts the app itself on a free
  local port, runs the same check as `--mcp` once it is up, and always stops
  it, so it is one self-contained CI step. TARGET is a script that calls
  `.run()` (`app.py`), a script and its app object (`app.py:app`), or a
  module and its app object (`mypkg.server:app`). The app's own `run()`
  serves on doctor's port with the reloader off. It waits up to 60s
  (`--wait` changes that); if the app exits first, the check fails at once
  with its exit code and last output. `--invoke`, `--json` and `--timeout`
  work as with `--mcp`; `--config`/`--write` need `--mcp`, since the
  temporary port is gone once the check ends.

## 0.7.27 (2026-11-27)

### Added
- **`fastdash doctor --mcp URL --wait [SECONDS]`** (#392). The check becomes
  a startup gate: while the app is unreachable, `/mcp` still serves the web
  page, or nothing answers, it retries with a short backoff and exits 0 as
  soon as the check passes (status 1 with the last problem if the window,
  30s by default, runs out). A failure from a server that did answer, such
  as a bad contract or a failed `--invoke`, still fails at once. `--timeout`
  bounds each attempt, and `--config`/`--write` run once after the passing
  attempt. `check_mcp(wait=)` is the library form.

## 0.7.26 (2026-11-26)

### Added
- **`fastdash doctor --mcp URL --config CLIENT --write`** (#389). After a
  healthy check, it merges the app's server entry into the client's project
  config file (`.mcp.json`, `.cursor/mcp.json` or `.vscode/mcp.json`, or
  `--config-path PATH`) instead of printing it. It creates the file if
  needed and keeps every server already there. Re-running changes nothing. A
  different entry under the same name is only replaced with `--force`, and a
  file with comments is never rewritten (the entry to add by hand is printed
  instead); both exit with status 1. With `--json`, the outcome is under
  `"wrote"` or `"write_error"`.

## 0.7.25 (2026-11-25)

### Fixed
- **`stream=True` frames show in the browser as they arrive** (#386). The
  page showed a skeleton for the whole run and then only the final value, on
  both backends. On Flask, the outputs were never registered for the stream,
  so the browser received each frame and dropped it; on both backends, the
  run's loading skeleton hid the output until the callback returned. Each
  frame now replaces the output as it arrives, and the first one lifts the
  skeleton. Flask frames are also sent in the output's own shape (a
  DataFrame as a table, an image as an image), as on FastAPI.

## 0.7.24 (2026-11-24)

### Added
- **`fastdash doctor --mcp URL --config claude|cursor|vscode|all`** (#383).
  After a healthy check, it prints the paste-ready MCP client config for the
  URL it just connected to, in each client's own shape (`mcpServers` for
  Claude Code and Cursor, `servers` for VS Code), named after the app's title
  (`Plot Bars` -> `plot-bars`). Claude Code also gets the `claude mcp add`
  line. With `--json` the configs are under `"config"`. Nothing is printed
  after a failed check.

## 0.7.23 (2026-11-23)

### Changed
- **An agent is told when a secret was masked out of an output** (#380). A
  `PasswordInput`'s value is masked from outputs by its text, so a short or
  common secret also masks the same text where it means something else (with
  `pin="42"`, every `42` becomes `********`). That stays, since any of them
  could be the PIN, but it is no longer silent: `invoke` and `get_invocation`
  list the masked outputs under `"redacted"`, and `describe_app` marks such an
  output `"redacted": true`. The AI-agents guide's Secrets note explains it.

## 0.7.22 (2026-11-22)

### Added
- **The browser shows when an agent changes the app** (#377). With
  `mcp_server=True`, an agent's change used to reach the live page as a bare
  value change, the same as the human's own edit. Each one now also shows a
  short notice in the corner of the page: "An agent set n = 42", "An agent is
  running the app with factor = 5" (sent when the run starts), "An agent
  rebuilt the form (2 fields)", or "The agent's run failed (ValueError)". A
  `PasswordInput` value is masked, long values are shortened, and a rejected
  call shows nothing. Works on Flask, `backend="fastapi"` and `DynamicDash`.
  Pass `agent_activity=None` to keep the mirror silent.

## 0.7.21 (2026-11-21)

### Fixed
- **A `mosaic` with more cells than outputs now fails at construction**
  (#374). `mosaic="ABC"` with a two-output function was accepted silently,
  and the extra letter rendered as literal text in its own grid cell. The
  #296 check covered only too few cells; it now requires exactly one letter
  per output and names the mismatch either way, as the runtime `set_layout`
  path already did.

## 0.7.20 (2026-11-20)

### Added
- **An agent can watch a long run while `invoke` runs** (#371). A callback
  that `yield`s shows each frame in the browser as it comes, but an agent's
  `invoke` only returned the final value. Now, when the `invoke` call carries
  an MCP `progressToken` (the official SDK sends one when you pass
  `progress_callback=`), each yielded frame arrives as a
  `notifications/progress` while the run goes on, and the result is the final
  value as before. A frame's message is its text; a multi-output frame is a
  JSON object keyed by output id, a table or figure is its summary, a
  `PasswordInput` value is masked, and a frame over 2,000 characters keeps
  its last 2,000. From Python, `connect(url).invoke(..., on_progress=print)`
  gets the frames as they arrive. Works on Flask and `backend="fastapi"`.
  Without a `progressToken`, `invoke` answers exactly as before. See "Watch a
  long run" in the AI-agents guide.

## 0.7.19 (2026-11-19)

### Fixed
- **`set_inputs` is all or nothing, like `invoke`** (#368). One rejected value
  used to leave the call's valid values set while the call reported
  `ok: false`, so the next `invoke()` ran on a half-changed mirror and
  reported success with a wrong result. Now a rejected call changes nothing
  and returns `{"ok": false, "applied": {}, "errors": {...}}`. Values are still
  checked in order, so a `depends_on` child is validated against a parent set
  in the same call.

### Changed
- **`describe_app` stays small after a run with a large output** (#366). An
  output's `current_value` embedded the whole last-run value, so one run of a
  100-row table made every later `describe_app` 55x bigger. A value up to
  2,000 characters of JSON is still shown whole. A larger one is a compact
  summary (a table's shape and columns, a figure's trace count, long text's
  length and preview), marked `current_value_summarized: true`, with the
  `history_index` that `get_invocation` returns it from in full. The AI-agents
  guide now documents output `current_value`.

## 0.7.18 (2026-11-17)

### Fixed
- **The no-auth `/mcp` warning now reaches gunicorn/uvicorn deploys** (#363).
  It lived only in `run()`, which `gunicorn app:server` and
  `uvicorn app:server` never call, and fast_dash never sees their bind host. So
  a deployed `mcp_server=True` app served an unauthenticated `/mcp` with no
  warning at all. Now the route itself warns, once, the first time a request
  reaches it from a non-loopback address, naming that address. Loopback
  clients stay silent, and an app whose `run()` already warned doesn't warn
  twice. The deployment and AI-agents guides say so.

## 0.7.17 (2026-11-16)

### Fixed
- **The Claude Code plugin skill says a `bool` is a Switch** (#360). Since
  0.7.10 a `bool` input renders a Switch, and `describe_app` tags it
  `Switch`, but the skill still said Checkbox in three places. No `Checkbox`
  component or `set_form` type exists, so an agent following it described the
  wrong widget. The README's "how it works" line said the same and is fixed
  too. The skill's theme note now points to `accent=` for the Mantine accent
  color. The plugin version is now 0.7.17, so installed copies update.

## 0.7.16 (2026-11-15)

### Added
- **`fastdash doctor --mcp URL --invoke` runs the app once** (#357). Without
  it, the check stops at `describe_app`, so an app whose callback raises on
  every run was reported healthy. `--invoke` also calls the `invoke` tool with
  the app's current values and fails with exit 1 if the callback raises, an
  input has no value, or the app rejects an input. `--invoke-input NAME=VALUE`
  (repeatable) supplies values and implies `--invoke`. `--json` adds the
  result. It runs the real callback, so it is off by default.

### Fixed
- **`doctor --mcp` failures read as themselves.** A failure found inside the
  MCP session, such as missing Fast Dash tools, was printed as
  `ExceptionGroup: ...`. The report now shows the message alone.

## 0.7.15 (2026-11-14)

### Added
- **`fast_dash.connect(url)` drives a running app from Python** (#354). It
  returns a client with the same methods as `app.mcp_test_client()`, but it
  talks over HTTP to an app in another process, container or machine:
  `with connect("http://127.0.0.1:8080/mcp") as app: app.invoke(inputs={"n": 12})`.
  Calls block until they return and give back the tool's JSON as a dict, with
  image outputs in `.images`. It uses only the standard library, so it needs no
  `asyncio` and no `mcp` package. Errors say what went wrong: the server can't be
  reached, nothing is mounted at the path, the URL returned a web page, or the
  session ended. `headers=` and `timeout=` are optional. The AI-agents guide's
  "Drive it from Python" section now uses it instead of the async SDK example.

## 0.7.14 (2026-11-12)

### Fixed
- **`inputs=` / `outputs=` counts are checked** (#348). An `inputs=` list
  shorter than the callback's parameters left the trailing ones with no input,
  in the UI or over MCP. Now a parameter with no default and no component
  raises `ValueError` when the app is built, where it used to fail with a
  `TypeError` on the first run. A parameter with a default that gets no
  component, or extra components, gives a `UserWarning`. `outputs=` gives a
  warning when the return annotation fixes a different count (`-> str` is 1,
  `Tuple[A, B]` is 2). Callbacks with `*args`/`**kwargs` aren't checked.
- **`fastdash create` without `--port` no longer crashes on a closed stdin**
  (#347). In a Docker `RUN`, a CI step or with `< /dev/null`, the port prompt
  raised `EOFError` and nothing was created. It now uses 8080, as it does for a
  blank answer.

## 0.7.13 (2026-11-10)

### Fixed
- **MCP: a single-line text box is tagged `TextInput`** (#344). `describe_app`
  reported a plain `str` input, which is a single-line box, as `tag="Text"`.
  `Text` is the multi-line built-in, and `set_form(type="Text")` builds a
  multi-line box, so an agent couldn't tell the two apart or rebuild the
  single-line one. It now reports `TextInput`, which `list_component_types()`
  lists and `set_form` builds. An agent that looked for `tag == "Text"` to find a
  plain `str` input should look for `TextInput`.

## 0.7.12 (2026-11-09)

### Added
- **`fastdash doctor --mcp URL`** (#341). Smoke-tests a running app's agent
  surface as a real MCP client: `initialize`, the Fast Dash tools in
  `list_tools`, `list_resources`, and a well-formed `describe_app` contract.
  It exits with status 1 and names the likely cause when a step fails (for
  example, `/mcp` serving the web page because the app wasn't built with
  `mcp_server=True`), so it works as a container `HEALTHCHECK` or a CI step.
  `--json` prints the report with the contract. Needs `pip install mcp`.

## 0.7.11 (2026-11-08)

### Added
- **`fastdash create --backend fastapi`** (#333 follow-up). Scaffolds an app
  that streams in production: `backend="fastapi"` in `app.py`,
  `fast-dash[fastapi]` in `requirements.txt`, and a Dockerfile that serves
  `app:server` with uvicorn. The default scaffold (Flask with gunicorn) is
  unchanged.

### Docs
- **The `Text` built-in is multi-line** (#322). The README called it
  single-line; like `TextArea`, it's a multi-line box. A plain `str` hint gives
  a single-line input.

## 0.7.10 (2026-11-08)

### Changed
- **A `bool` input renders a Switch toggle** (#336). It rendered a checkbox,
  while the README, the MCP `describe_app` tag, the `Switch` built-in and
  `set_form(type="Switch")` all called it a Switch. It binds the same `checked`
  property, so values are unchanged; only the widget's look changes.

## 0.7.9 (2026-11-07)

### Fixed
- **Streaming and chat apps under a plain `gunicorn app:server`** (#333). On
  the Flask backend these push over socket.io, which gunicorn's default worker
  can't serve, so a Run failed with `AttributeError: 'Request' object has no
  attribute 'sid'` and showed nothing. A `stream=True` Run now shows its final
  output and warns once with the fix; a chat turn answers with that fix as a
  notification. To stream in production, use `backend="fastapi"` with
  `uvicorn app:server`; the deployment guide has a new "Streaming and chat
  apps" section.

## 0.7.8 (2026-11-06)

### Changed
- **A slider built from `range()` stops at the last value the range yields**
  (#330). `range(0, 3)` yields 0, 1, 2, but its slider, and the MCP contract
  built from it, went up to 3, so a callback using the value as an index
  crashed on the top value the slider offered. This applies to both
  `x: int = range(...)` and `Annotated[int, range(...)]`. **If you relied on
  the old inclusive top,** widen the range: `range(0, 101)` gives 0 to 100.

## 0.7.7 (2026-11-05)

An in-process test client for the agent surface, a warning before a blank
page, and stricter upload inputs over MCP.

### Added
- **`app.mcp_test_client()`** (#325). A synchronous client for an app's MCP
  tools, for tests: no server, port or `asyncio`. Each call goes through the
  app's real `/mcp` route in-process, on the Flask or FastAPI backend, so a
  test sees what an agent sees. Each tool is a method returning its JSON as a
  dict, and image outputs come back as bytes in `.images`.
- **A warning when the page would render blank** (#320). Fast Dash checks the
  installed `dash-mantine-components` against the React version Dash serves
  when it builds the app, and warns with the fix if they clash (DMC 3 needs
  React 19).
- **`fastdash doctor`** (#320). Prints the installed versions and the served
  React version, and names any known clash. It exits with status 1 if it finds
  one. The deployment guide already documented it (#324); this release ships it.

### Fixed
- **Upload inputs over MCP take only what the browser sends** (#326). An
  `UploadImage` input accepted any string, which reached the callback and
  failed with a raw `AttributeError`. Uploads now need a
  `data:<mime>;base64,...` URI, and `UploadImage` one that decodes to an image.
  Anything else is rejected with an error naming the constraint.
- **A bare `fastdash` prints help** instead of failing with `AttributeError`.

## 0.7.6 (2026-10-31)

A fix for blank pages on fresh installs, agents connecting over FastAPI on
Dash 4.5, and image outputs agents can see.

### Fixed
- **Apps no longer render blank on a fresh install.** `dash-mantine-components`
  3.0.0 needs React 19, which Dash doesn't serve yet, so any new install of
  0.7.5 loaded an empty page. Fast Dash now requires
  `dash-mantine-components<3`. On 0.7.5, run
  `pip install "dash-mantine-components<3"`.
- **Agents can connect on the FastAPI backend under Dash 4.5** (#313).
  `POST /mcp` never answered, so `initialize` hung. Fast Dash's middleware
  read the request body, and Dash 4.5 reads it again; the body is now passed
  on.
- **`backend="flask"` works with `mcp_server=True`.** Naming the default
  backend explicitly crashed at startup.

### Added
- **Image outputs come back to agents as images** (#312). `invoke` and
  `get_invocation` return each PIL image, matplotlib figure or `data:image`
  output as an MCP image content block, after a text block naming its output
  id. `describe_app` still reports the shape only.

### Tests
- CI installs `dash[fastapi]`, so the FastAPI backend tests run instead of
  skipping.

## 0.7.5 (2026-10-28)

Leaner figure results for agents, a buildable date-and-time field, and a
`depends_on` fix.

### Fixed
- **Figures sent to agents name their theme instead of inlining it** (#305).
  `invoke`, `describe_app` and `get_invocation` returned a figure's fully
  resolved `layout.template`, about 98% of a simple chart. A built-in
  template now comes back by name (`"plotly"`, `"plotly_dark"`, ...) and a
  custom one is left out; `data` and the rest of `layout` are unchanged.
- **`DateTimeInput` is a component type** (#309). 0.7.4 reported date-and-time
  inputs as `DateTimeInput`, but `list_component_types()` didn't list it and
  `set_form` rejected it. It is now exported and buildable with `set_form`, and
  date fields in a dynamic form carry the same `props.format` hint as static
  ones.
- **`depends_on` works when the parent's name starts with `input_`** (#307,
  thanks @Vamsi-2581). The browser never updated the child field, though MCP
  did.

### Docs
- The README type table maps `bool` to `Switch`, not "Checkbox", and lists
  `datetime.datetime` (#304).

## 0.7.4 (2026-10-24)

Tighter MCP validation, a working `get_dash_component`, and a mosaic check.

### Fixed
- **`str` inputs reject non-strings over MCP** (#295). A text box, textarea,
  colour picker, password, date picker or upload input accepted a number or
  boolean and passed it to the callback. It is now rejected like any other
  wrong type.
- **Date and date-and-time inputs are told apart** (#288). The date-and-time
  picker reports `DateTimeInput` (it was `DateInput`), both advertise their
  format in `props`, and a time sent to a date-only input is rejected instead
  of silently dropped.
- **Chat settings are type-checked** (#294). `invoke(settings=...)` on a chat
  app holds each value to the contract `describe_app` advertises.
- **`get_dash_component` works on Fast Dash's containers** (#297). It failed
  with error -32603 on the Run button, the app shell and the input/output
  groups, because Dash put raw component objects in its result. They now come
  back as plain JSON.
- **A mosaic must give every output a cell** (#296). A mosaic with fewer cells
  than outputs raises at construction with a suggested mosaic. Before, one
  output silently never rendered.

### Docs
- The deployment guide starts with `fastdash create`, and its manual steps use
  Python 3.13 and `app:server` (#289, #290, #300).
- Notebook modes don't need `jupyter-dash` (#292); the Fastify example imports
  `fast_dash` (#293); the first streaming example is valid Python (#298,
  thanks @Vamsi-2581).

## 0.7.3 (2026-10-12)

Fixes for the agent surface and two input/theming defaults.

### Fixed
- **A `depends_on` child re-runs when an agent changes its parent** (#279).
  Over MCP, `set_input` / `set_inputs` / `invoke` re-resolved the child only at
  load, so `base=7` still ran with the load-time `derived`. Changing a parent
  now re-runs the child's resolver, as the browser does: a scalar, a dict's
  `value`, or a list's first option. A child the agent sets in the same call
  keeps the agent's value. Re-resolved ids are reported as `updated`.
- **Chat artifacts carry their data over MCP** (#280). `invoke` on a chat app
  returned each `artifact` frame as `{"pending": true}`, even on a finished
  turn. Figures and tables now come back as data, like a normal app's output.
- **An unannotated table or figure output is described as one** (#283). After
  a run, `describe_app` reports `Table`/`array`, `Graph`/`object` or
  `Image`/`string` instead of `Text`/`string`.
- **`set_form` counts inputs only** (#282). `count` now matches the inputs
  `describe_app` lists, with Markdown blocks reported as `display_only`.
  `list_component_types` names the display-only types.
- **A `str` with no default is a single-line text box** (#284). A required
  `name: str` (or `Optional[str] = None`) rendered a tall textarea and printed
  a spurious warning. It now gets the same single-line input as a short string
  default.
- **An unknown `theme=` warns and uses JOURNAL** (#281). A typo silently
  rendered YETI, which is neither the requested theme nor the documented
  default. Case and stray spaces are ignored.

### Docs
- **`GET /mcp` is a working readiness check** (#275). It returns MCP's event
  stream (`: mcp stream open`) when MCP is mounted, so
  `curl -fsS .../mcp | grep -q "mcp stream open"` works. The previous tip said
  the opposite.

### CI
- The macOS runners pair chromedriver 152 with Chrome 155, so every browser
  test errored. CI now uses a driver that matches Chrome, and the browser tests
  click Run only once the page is idle (#250).

## 0.7.2 (2026-10-03)

Patch release for one MCP validation gap and a docs correction.

### Fixed
- **A MultiSelect accepted a bare option over MCP** (#270). `set_input` /
  `invoke` took `"apple"` for a `list` (MultiSelect) input, and the callback
  received a `str`, which it then iterated character by character. A bare
  value is now rejected with a clear error, the mirror of #267. Lists still
  work.

### Docs
- **The Python MCP client example needs `pip install mcp`** (#272). The docs
  said the `mcp` SDK comes with Fast Dash. Dash 4.4 no longer installs it, so
  the example failed on a clean install. The page now says to install it, and
  the example uses `asyncio` instead of `anyio`.

## 0.7.1 (2026-10-02)

Patch release: closes a secret leak in 0.7.0 and lets agents read the
results of the apps they run.

### Security
- **`describe_app` returned secret-derived outputs unmasked.** After a run, an
  output computed from a `PasswordInput` came back in the clear in
  `describe_app`'s output `current_value`. 0.7.0 masked `invoke` and
  `get_invocation` (#194) but not this path. All three now mask it.

### Fixed
- **Agents can read what an app returned** (#261). `invoke`, `describe_app`
  and `get_invocation` returned the compact history summary: an 80-character
  preview of any text over 200 characters, and only the shape of tables and
  figures. They now return the value: text whole, a table's first 100 rows
  (ISO dates, `truncated` when longer), and a figure's data with plain arrays.
  Images stay summarized, and anything over 500 KB comes back clipped and
  marked `truncated`. `get_invocation` gains an `outputs` field;
  `outputs_summary` is unchanged.
- **Single-select inputs reject a list over MCP** (#267). A `str` list
  default, `Literal`, `Enum` or `Annotated[str, [...]]` input accepted a JSON
  array, so the callback received a `list`. It's now rejected the way a wrong
  type is (#150). MultiSelects still take lists.

### Docs
- **Connecting an agent** (#265): each client's real config. Claude Code and
  Cursor use `mcpServers`, VS Code uses `servers`. The single `servers`
  snippet was silently ignored by the first two.
- **`describe_app` example** (#264) now shows the library's actual output.
- **New "Drive it from Python" section** (#266): a tested `mcp`-SDK client
  example.
- The one-minute product film is on the README and the docs home page, served
  from dkedar.com. 26 MB of unused legacy images were removed from the repo.

## 0.7.0 (2026-09-26)

Backlog catch-up: the fixes from a full triage of the open issues, including two
community contributions. The theme is **human ↔ agent parity**: an untouched UI
Run and an agent's `invoke()` now hand the callback the same values, and
`describe_app` describes exactly what `invoke` accepts and returns.

### Security
- **A `PasswordInput` default was served in plaintext** (#224). A key pre-filled
  from config sat in `app.layout`, so `/_dash-layout`, Dash's native
  `dash://layout` and `get_dash_component` all exposed it. Every served surface
  now carries only the mask; the real value is swapped back in when the callback
  runs.

### Behaviour changes
- **Collection defaults start on a real value** (#204, #219). `x: str = ["a", "b"]`
  starts on `"a"`, `x: int = range(0, 10)` on `0`, and `x: list = [...]` passes
  `[]`. All three used to pass `None` on an untouched Run. A `depends_on` list
  resolver now selects its first option instead of clearing the value.
- **A `dict` parameter receives a `dict`** (#231) of the selected entries, all
  selected to start, not a list of key strings.
- **`datetime.datetime` inputs render a date *and time* picker** (#242) and keep
  the time on both surfaces (they were date-only, and dropped the time).
- **Output labels come from the returned variable names** (#201). They're parsed,
  not split on commas, so `return f"Hello, {name}!"` no longer invents a second
  output. A string literal still labels itself.
- **`port=` defaults to unset** (#203), so `run_kwargs={"port": N}` is honoured.
  The effective default is still 8080; if both are given and disagree, it warns
  and `port=` wins.
- **`describe_app` contract**: every static input gains `required`; component-
  class hints (`level: Slider = 3`) report the widget's JSON type (#198); a
  `DateRange` is an `array` (#218); list, dict and range defaults report the
  starting value as `default`; `datetime` values use the picker's
  `YYYY-MM-DD HH:mm:ss` spelling. Short lists and dicts come back whole from
  `invoke` / `get_invocation` instead of as `{"type": "list", "len": n}`.
- **`fast-dash[agent]` now includes the langstage bridge** (#211), so it's the
  only extra the auto-built chat assistant needs.

### Fixed
- **`stream=True` with `yield` crashed the Run** (#212, #207). Each yielded value
  now streams live and the last one is the result, on the UI and over MCP
  `invoke`. Without `stream=True` a generator runs to completion.
- **`update()` rejected the id `describe_app` reports** (#233). It accepts the
  bare name or the `output_`-prefixed id, and a bad name lists the valid ones.
- **`app.run(debug=True)` / `run(port=...)` raised `TypeError`** (#205). `run()`
  forwards Dash's run options, like `DynamicDash.run`.
- **`steps=` apps threw a 500 on every page load** (#213), and the sidebar toggle
  crashed on `backend="fastapi"` (#227).
- **An unknown `accent=` blanked the whole page** (#234). It falls back to blue
  with a warning.
- **`mcp_server=True` served no `/mcp` under gunicorn/uvicorn** (#244). `/mcp` is
  now mounted when the app is built, not in `run()`.
- **Unannotated `Figure` / `DataFrame` returns didn't render** (#217). They
  render as a graph / table (PIL and matplotlib as images).
- **MCP parity:** a component-class hint accepted any string (#198); a no-default
  parameter surfaced as a raw `TypeError` (#238); a single-output `list` return
  was cut to its first element (#237); DynamicDash dropped fields left at their
  default (#199) and treated Markdown blocks as inputs (#220).
- **A mistyped chat callback pointed at the wrong fix** (#214, by @Georgefifth
  in #215). It now names the `query` parameter rule.
- **An integer `Literal` had an inconsistent contract** (#235, by
  @wangzhengzhuo05 in #236). Both drive paths hand the callback the hinted type.

### Docs
- The Claude Code plugin skill is up to date (#247): widget table, starting
  values, and new patterns for MCP, `DynamicDash` and chat.
- New "Streaming outputs" and "Deploying an app with `mcp_server=True`" sections.

## 0.6.9 (2026-08-06)

Bug-fix release closing the eight findings the nightly dogfood filed against
0.6.8 — seven on the MCP agent contract, one on its UI-side sibling.

### Security
- **A secret could escape through a run's output** (#194) — `invoke` and
  `get_invocation` returned the callback's output unredacted, so an app that
  derives its output from a `PasswordInput` handed the credential to any agent
  that could reach the (unauthenticated) `/mcp`. The input axis was closed in
  #151; the output axis is closed now, masking the secret wherever it appears
  in a payload. The live browser still receives the real value.

### Fixed
- **The agent path skipped input coercion** (#186) — `invoke`/`set_inputs`
  handed the callback a raw option string / ISO string where a UI Run handed it
  an `Enum` member / `date`, re-opening #181 and #182 on the agent surface.
- **A parameter named `input_*` could not be driven over MCP** (#189) — the
  drive path stripped the prefix, so the Quickstart's own `input_text` was
  called as `text=` and raised `TypeError`.
- **`Annotated[str, [...]]` lost its dropdown options** (#192) — `describe_app`
  reported `options: null`, so validation was skipped and `set_input` accepted a
  value the UI could never emit.
- **A `depends_on` child kept its stale value** (#191) — switching the parent
  over MCP re-resolved the child's options but not its value, leaving
  `describe_app` advertising a `current_value` outside its own `options`.
- **`set_form` accepted duplicate field names** (#190) — two inputs sharing one
  id is a contract the callback can never honour.
- **`set_form` silently ignored unknown spec keys** (#193) — including
  `default`, the key `describe_app` itself emits, so feeding its output back
  produced an empty field. `default` is now an accepted alias for `value`, and
  unknown keys are rejected rather than dropped.
- **A component used as a type hint ignored the signature default** (#188) —
  the exported `Slider` ships `value=10`, so `level: Slider = 3` ran with 10
  while `describe_app` reported 3.

## 0.6.8 (2026-07-27)

One feature and three fixes, two of which made a documented type hint lie to the
callback it typed.

### Added
- **Drag to resize the input sidebar** (#80) — a grab strip on the sidebar's
  trailing edge resizes it up to half the viewport, with the output pane
  tracking it. Also operable from the keyboard (focus the handle, arrow keys
  nudge, shift for a coarser step), and hidden below the breakpoint where the
  navbar becomes a full-width overlay. A width you drag to survives collapsing
  and re-expanding the sidebar.

### Fixed
- **`update_live` apps rendered only for the first visitor per worker process**
  (#183) — the page-load render was gated on a permanent latch stored on the
  `FastDash` instance, so the first visitor got a dashboard and every later
  visitor (or a plain reload) got a silent blank one. Since every 0-input
  callback auto-enables `update_live`, this hit the parameterless dashboard
  case. Each page load now renders, and the re-mount protection that latch
  provided is preserved via a one-shot token.
- **`enum.Enum` inputs passed the raw option string, not the member** (#181) —
  `.value` / `.name` raised `AttributeError`, and `is` / `==` comparisons
  against a member silently never matched, returning a wrong result with no
  error. The callback now receives the Enum member its hint promises.
- **`datetime.date` inputs passed a raw ISO string once set** (#182) — the
  callback got a real `date` only while the input was untouched; picking a date
  (or an agent setting one) turned it into `"2025-12-25"`, so `.isoformat()`,
  `.year` and friends crashed. ISO values are now parsed back to
  `date`/`datetime`; values already of the right type, and unparseable ones,
  are left untouched.

## 0.6.7 (2026-07-25)

Bug-fix release clearing the open board — six findings from the nightly dogfood,
four of them on the MCP agent contract.

### Fixed
- **A second `mcp_server=True` app in one process silently hijacked the first**
  (#171) — Dash's MCP tool registry is process-global, so the second app's tools
  overwrote the first's and *both* `/mcp` endpoints resolved to whichever
  registered last: an agent driving app A silently ran app B's callback. The
  one-app-per-process limit was documented in prose but never enforced; it now
  raises a `RuntimeError` naming the owning app (re-mounting the same app stays
  idempotent).
- **The MCP `initialize` handshake told agents the app was stateless** (#173) —
  every client read Dash's stock *"does NOT update the user's browser"*
  instructions, steering agents away from the stateful drive tools that are the
  feature's whole point. Fast Dash now serves its own instructions.
- **`describe_app()` dropped the `label` key for DynamicDash outputs** (#172) —
  the documented `{id, tag, type, label}` shape held for `FastDash` but not
  `DynamicDash`, so a generic agent reading `output["label"]` raised `KeyError`.
  The key is now always present (`null` when the component has no label).
- **`backend="fastapi"` started completely silently** (#170) — no URL and no
  boot confirmation, so a user following the docs had nothing to open and no way
  to tell a running server from a hung one. The URL is announced and uvicorn's
  startup lines are no longer suppressed.
- **A non-ASCII character in a raised error crashed cp1252 consoles** (#169) —
  the `parent_control` `ValueError` carried `U+2192` (and an em dash), so
  printing that traceback on a default Windows console raised a secondary
  `UnicodeEncodeError` that masked the message. Both replaced, and a test now
  scans every `raise`/`warn` string in the package.

### Documentation
- **"10 minutes to Fast Dash" misdescribed collection defaults** (#176) — a
  `list`/`dict`/`range()` default builds the widget's *option set*, so an
  untouched Run passes `None`, not the default. Documented with the `TypeError`
  it otherwise causes and how to guard against it.

## 0.6.6 (2026-07-23)

Bug-fix release. Most were surfaced by the nightly dogfood routine, plus a
directly-reported rendering bug.

### Fixed
- **No-input callbacks rendered blank** — a callback that takes no inputs
  auto-enables `update_live` and runs on load, but its output stayed hidden
  behind the pre-run "Run to see results" placeholder, which only a Run click
  cleared. `update_live` apps have no Run step, so they now never gate and show
  their output immediately. (Affected every `update_live` app, not just 0-input
  ones.)
- **Agent `invoke()` output never rendered until the first human Run** (#164) —
  the same placeholder gate hid agent-produced output on a freshly-loaded page.
  Both the Interval and WebSocket output drains now clear it, so "agent drives,
  human watches" works without a Run first.
- **MCP drive tools leaked a raw `TypeError`** (#165) — omitting a required
  argument raised at call time, exposing the internal `enable_mcp.<locals>`
  qualname instead of the structured `{"ok": false, ...}` contract. Every tool
  now reports missing/unexpected arguments in that contract shape.
- **`describe_app()` reported a `dict`-default input as `type: "object"`** (#162)
  — but the MultiSelect it renders only accepts/produces an array of keys. The
  declared type is now reconciled with the rendered widget.
- **matplotlib outputs summarized as a colliding `"Figure"`** (#167) —
  `invoke`/`get_invocation` summarized a matplotlib figure via the generic
  fallback, whose `type: "Figure"` collided with the Plotly summary while
  carrying none of its keys. matplotlib now reports the same `"Image"` shape a
  PIL image does.

## 0.6.5 (2026-07-16)

Closes the agent loop: an auto-built chat assistant can now see what its own run
produced, not just trigger it.

### Changed
- **`run_app` reports its result to the assistant** (#135) — the auto-agent's
  `run_app` tool used to return a canned "outputs are updating", leaving the
  model blind to what it produced. It now runs the callback, returns a summary of
  each output slot's new value, and carries those outputs on its frame so the
  browser renders them without a second execution (exactly one run per
  `run_app`). Callback errors are reported back so the model can retry. The
  raw-frame / langstage drive path is unchanged.

## 0.6.4 (2026-07-15)

Two agent-contract discoverability gaps the nightly dogfood found in 0.6.3.

### Fixed
- **`describe_app()` reported `outputs: []` for every `DynamicDash` app** (#160) —
  the #152 output contract read the public `outputs_with_ids`, but `DynamicDash`
  stores its outputs under `_outputs_with_ids`. It now reports the real outputs.
- **`describe_app()` still reported `tag: "Text"` for a dropdown** (#158) — #147
  named the widget for the ColorInput/TextArea branches only; the Select branch
  and int/bool/date/Literal reported hint names absent from
  `list_component_types()`. Every static input's `tag` now names the widget it
  became and is a member of `list_component_types()`.

## 0.6.3 (2026-07-13)

An agent-contract release: the MCP surface now describes what an app really is,
and refuses what its UI could never produce.

### Fixed
- **`Tuple[int, str]` return hints silently dropped outputs** (#156) — the
  idiomatic spellings collapsed to one output; only bare `-> (int, str)` worked.
- **Apps shared one mutable-default `run_kwargs` dict** (#153) — constructing a
  second app rewrote the first's port, so `run()` bound the wrong one.
- **`PasswordInput` values leaked over the no-auth MCP route** (#151) — secrets
  now go in but never come back out (`"secret": true`, masked values).
- **Value validation was type-blind** (#150) — a string slipped past a Slider's
  min/max; numeric and boolean inputs now reject the wrong JSON type.
- **`DynamicDash` forms skipped all validation** (#144) — the form currently on
  screen (`initial_specs`, a `parent_control` cascade, or an agent's `set_form`)
  is now the contract enforced against, parent control included.
- **The MCP no-auth warning watched the defunct `mcp_host`** (#149) — it now
  fires at `run()`, keyed off the host actually bound.
- **All `str` widgets reported tag `"Text"`** (#147) — a colour picker, textarea
  and text box now each report the widget they became.

### Added
- **Output contract in `describe_app`** (#152) — agents can discover what a run
  produces (id, component tag, JSON type, label) without side-effectingly
  calling `invoke()`.

## 0.6.2 (2026-07-12)

### Added
- **Collapsible input accordion for chat sidebars.** A long input list can now
  tuck to a header instead of crowding the conversation. In full-page chat the
  inputs are secondary "Settings (N)" (collapsed by default when there are
  many); in a sidecar they are the primary "Inputs (N)" (open by default).
  Normal (non-chat) form apps are unchanged.

## 0.6.1 (2026-07-07)

### Changed
- **Typed agent events by default.** langstage extractors and chat renderers
  emit typed frames, so chat surfaces render structured agent events out of the
  box.

## 0.6.0 (2026-07-07)

### Added
- **Unified `chat=` API (RFC #145).** `chat=` is now polymorphic — pass `True`,
  a compiled agent graph, a spec string, or an agent callable — with a
  `chat_tools` allowlist and a collapsible sidebar panel.
- **Agent app toolkit + runtime layout/content engine**, with sandboxed
  execution, an auto-agent bridge, and human-in-the-loop (HITL) execution.

### Changed
- **Breaking:** the unified `chat=` argument supersedes the earlier per-mode
  chat flags. Update code that used the pre-0.6 chat parameters to pass the
  agent (or `True`) directly via `chat=`.

## 0.5.5 (2026-07-05)

### Bug fixes
- Correct the sidebar-chat navbar width so the output area and the collapse
  affordance align.

## 0.5.4 (2026-07-05)

### Added
- **`chat_agent_position="sidebar"`** — render the chat panel inside the inputs
  sidebar (the sidecar placement) rather than as a separate surface.

## 0.5.3 (2026-07-05)

### Added
- Mode-aware, customizable empty-transcript placeholder for chat apps.

## 0.5.2 (2026-07-04)

### Bug fixes
- The chat sidecar's `run_app` now renders outputs, not just inputs.

## 0.5.1 (2026-07-04)

### Bug fixes
- Make the `describe_app()` MCP contract consistent and surface date defaults.

## 0.5.0 (2026-07-03)

### Added
- **Chat mode (`chat=True`) and the agent sidecar (`chat=<agent>`).** Turn a
  `query`-first callback into a full-page chat app, or attach a chat assistant
  to a normal form app that can read and drive its inputs.
- **UI refresh.** A Mantine-based design foundation (accent-color API, richer
  theme), polished chrome/inputs/outputs, motion + accessibility + mobile
  support, skeleton loaders and a pre-run empty state, and input help captions
  inferred from the callback docstring. FontAwesome dropped.

## 0.4.1 (2026-07-01)

### Bug fixes
- **`describe_app()` reports Enum input defaults consistently.** A plain
  `enum.Enum` default was reported as `default: null` (even though a default
  exists), and an `IntEnum`'s `default`/`options` were ints while its
  `current_value` was a string — so the contract self-contradicted and an agent
  building `invoke(...)` from the advertised default passed a different type than
  a UI Run. The contract now reports `str(member.value)` for an Enum's `default`
  and `options`, matching the value the UI `Select` emits (which fast_dash builds
  with `str(e.value)`), so `default` / `options` / `current_value` are all
  type-consistent. Same contract-correctness class as #110 / #116 / #120. (#126)

## 0.4.0 (2026-06-30)

A UI/UX modernization pass on the default app surface, plus a real
figure-rendering fix.

### Bug fixes
- **A `plotly.graph_objects.Figure` return *type* now renders.** Output
  inference mapped the string annotation `"go.Figure"` to a Graph but the actual
  `go.Figure` *type* (any module without `from __future__ import annotations`)
  fell through to an `html.H1`, so the figure dict was rendered as a React child
  and crashed (React error #31), leaving the chart blank. Plotly figures — the
  most common Fast Dash output — now render either way.

### Changed
- **Inputs are now rendered entirely with Mantine components.** Numeric inputs
  use `dmc.NumberInput` and booleans use `dmc.Checkbox` (instead of the previous
  `dbc` controls), so every control follows the app's theme and dark mode. This
  fixes a number field staying white in dark mode and a checkbox rendering in an
  off-theme accent color. (The boolean input's `component_property` is now
  `checked` rather than `value`.)
- **A `str` input is a single-line text field by default.** Only a multi-line or
  long (>120 char) default becomes a text area, and a hex-color default
  (e.g. `"#1c7ed6"`) becomes a color picker. Previously every `str` became a
  tall text area, so forms scrolled before reaching the Run button.

### Added
- **Modern output cards.** Each output has a header strip (title + divider), a
  soft shadow with a hover lift, and a "Run to see results" empty state.
- **The Run button is pinned to the bottom of the input sidebar**, so it stays
  visible regardless of how many inputs there are; the inputs scroll
  independently above it.
- **Overflow containment.** A large output (wide table, long text) scrolls
  *inside* its card on both axes instead of growing out of its grid cell or
  pushing a neighbor off-screen; input controls stay within the sidebar width.

## 0.3.5 (2026-06-29)

### Bug fixes
- **Type-hint inference no longer degrades under `from __future__ import
  annotations`.** With PEP 563 enabled, every annotation reaches inference as a
  string (`"dict"`, `"list"`, `"Annotated[int, range(...)]"`), so a `dict` input
  silently rendered as a Text box instead of a multi-select, a `list`-defaulted
  `str` as a Text box instead of a dropdown, and `Annotated[int, range(...)]` /
  `int = range(...)` as a Text box instead of a Slider. fast_dash now resolves
  annotations (via `get_type_hints`, preserving `Annotated` metadata) before
  building components, with a per-parameter fallback so one unresolvable
  annotation (e.g. a forward-ref return type) doesn't degrade the other inputs.
  (#119)
- **`describe_app()` now exposes a static Slider's `min`/`max`/`step`.** A
  `Slider` input (`Annotated[int, range(...)]` or an `int = range(...)` default)
  is hard-bounded in the UI, but for a static `FastDash` app the contract
  reported it as a generic unbounded number (no `props`), so a headless agent
  couldn't discover or stay within the range. The contract now carries a
  `props: {min, max, step}` block for bounded widgets (mirroring what DynamicDash
  forms already expose); a genuinely unbounded number box still reports no
  bounds. (#120)

### Changed
- **`set_input` / `set_inputs` / `invoke` reject out-of-range Slider values.**
  Extending the 0.3.4 options validation: a numeric value outside a Slider's
  `min`/`max` (e.g. `99999` on a `range(0, 100)` slider) is now rejected with a
  clear error, the way a UI slider physically can't emit it — completing the
  human<->agent parity for numeric inputs. Unbounded inputs stay permissive and
  `invoke` remains atomic. (#120)

### Bug fixes
- **`describe_app()` no longer leaks a `depends_on` object repr, and resolves a
  cascading input's options.** For the documented `depends_on(...)` cascading-
  inputs pattern, the dependent input's `default` was reported as a stringified
  internal object (`"<fast_dash.utils.depends_on object at 0x...>"`) and its
  `options` as `null`. The contract now reports `default: null` and resolves the
  dependent dropdown's `options` from the current parent value using the same
  helper the live cascade uses — so an agent reading only the contract can drive
  a cascading input correctly. More generally, a non-JSON default (e.g. a
  `range`) is never surfaced as an object repr. (#116)
- **A `dict` default now surfaces its keys as `options`.** A `dict`-defaulted
  parameter renders a multi-select of the dict's keys, but `describe_app()`
  reported `options: null` (unlike a `list` default). The keys are now
  discoverable through the contract. (#116)

### Changed
- **`set_input` / `set_inputs` / `invoke` validate values against advertised
  `options`.** A value the UI `Select`/`MultiSelect` could never produce (e.g.
  `set_input("flavor", "strawberry")` against a `["vanilla", "choco"]` dropdown)
  is now rejected with an `allowed options` error, mirroring the existing
  unknown-id guard — closing a human<->agent parity gap. Inputs with no
  advertised options stay permissive, and `invoke` remains atomic (a bad value
  rejects without mutating the mirror). (#116)

## 0.3.3 (2026-06-27)

### Bug fixes
- **A single-select dropdown (`str` with a list default) no longer seeds its
  *options* as its value over MCP.** Previously the input mirror seeded the
  whole options list, so `describe_app()` reported a `list` `current_value`
  under `type: "string"`, and `invoke()` with defaults passed a `list` to a
  `str` parameter while the browser held `None`. The mirror now seeds `None`
  for list/dict/range defaults (those are the component's options, not its
  value), so `describe_app`'s `current_value` is type-consistent and `invoke()`
  matches a UI Run. Thanks to @muhamedfazalps for the report. (#110)

## 0.3.2 (2026-06-26)

### Bug fixes
- **`describe_app()` now reports an agent-built DynamicDash form.** After an
  agent calls `set_form`, `describe_app()` previously returned `inputs: []`
  (the form was drivable but undiscoverable through the documented "start here"
  tool). It now derives each field's `id`, `type`, `label`, `default`,
  `options`, and `props` (e.g. a Slider's `min`/`max`/`step`) plus its current
  value from the materialized form — so agent-generated UIs are discoverable
  headlessly and across reconnecting sessions.

## 0.3.1 (2026-06-25)

### Bug fixes
- **`backend="fastapi"` now works when run as a script.** Previously the ASGI
  backend never bound (Dash 4.3 infers the uvicorn import string by frame-walking,
  which fast_dash's extra `run()` frame broke), and Dash's native `/mcp` route
  500'd on the ASGI backend. fast_dash now serves the ASGI app object directly via
  uvicorn and installs a small middleware that sets the request context for `/mcp`.
- **`DynamicDash(..., port=...)`** no longer raises a `TypeError` from `dash.Dash()`;
  the port is used as `run()`'s default (an explicit `run(port=...)` still wins).

### Added
- **`describe_app()` MCP tool** — returns the input contract *and* current state
  for a headless agent: each input's id, type, default, allowed options, and
  `current_value` (including values set via `set_input` / `set_inputs`, which the
  native `dash://components` / `get_dash_component` don't surface without a browser).

### Changed
- The `set_inputs` MCP tool argument is renamed `values` → `inputs` to match
  `invoke(inputs=...)`.
- Docs: the per-parameter agent contract lives in `describe_app()`, not the drive
  tools' raw input schemas.

## 0.3.0 (2026-06-20)

Requires **Dash >= 4.3**.

### Added
- **MCP app surface.** Pass `mcp_server=True` to `@fastdash`, `FastDash`, or
  `DynamicDash` and the app serves a web UI **and** an MCP server on the **same
  port** at `/mcp`, built on [Dash's native MCP](https://dash.plotly.com). AI
  agents (Claude Code, Cursor, Cline, …) can inspect and drive it.
  - Native Dash resources for introspection: `dash://layout`,
    `dash://components`, and the `get_dash_component` tool.
  - fast_dash tools that drive the live app — `set_input`, `set_inputs`,
    `invoke`, `set_form` (DynamicDash), `get_invocation`, `list_component_types`
    — registered via `dash.mcp.mcp_enabled`.
  - Agent mutations reflect in the live browser within ~500 ms (no reload).
- **`DynamicDash`** — a Dash app whose input form is generated at runtime,
  either by a parent control or by an agent calling the `set_form` tool.
  `run()` mounts the MCP server automatically; `placeholder="..."` sets an
  empty-form hint.
- **`invoke(inputs=...)`** — set values and run the callback in a single MCP
  round-trip (atomic validation: a bad key rejects without mutating state).
- **Opt-in ASGI backend with real-time push.** `backend="fastapi"` (install
  `fast-dash[fastapi]`) runs the app on Dash's FastAPI backend with WebSocket
  callbacks; agent mutations and `stream=True` updates push to the browser via
  `set_props` (sub-100 ms) instead of the ~500 ms polling drain. Flask remains
  the default, and `stream=True` on Flask continues to use flask-socketio
  unchanged. (Chat append on the native-WebSocket streaming path is not yet
  ported and currently replaces rather than appends.)
- The input mirror is seeded from component / signature defaults so a headless
  agent sees real values before any browser renders the page.

### Notes
- The MCP route shares the web app's host/port and has **no authentication**;
  keep it loopback in development.
- One MCP-enabled app per process (Dash's `mcp_enabled` registry is global).
- Multi-function and steps modes skip the MCP surface.

## 0.2.14 (2025-09-22)

### Bug Fixes
- **Automatic updates with no arguments**: Fixes behavior of callback execution when it has no arguments.