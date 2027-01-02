"""Dynamic UI generation for fast_dash.

A sibling to :class:`FastDash` whose input form is generated at runtime,
either by a "router" control whose value reshapes the form (form-driven)
or by an external agent pushing a UI spec via MCP (see
:mod:`fast_dash.mcp`'s ``set_form`` tool).

The public surface is :class:`DynamicDash`, :func:`render_spec`, and
:data:`COMPONENT_REGISTRY`. The thin UI-spec DSL is documented on
:func:`render_spec`.

Pattern-matching ids embed the read-back property in the id dict so
heterogeneous inputs (Slider, Switch, Upload) coexist under one ``ALL``
selector:

    {"role": "dyn-input", "name": "<param>", "prop": "value" | "checked" | "contents"}
"""

from __future__ import annotations

import copy
import difflib
import inspect
import warnings
from typing import Any, Callable, Iterable

import dash
import dash_mantine_components as dmc
from dash import ALL, Input, Output, State, dcc, html, no_update
from dash_iconify import DashIconify

from fast_dash.Components import (
    ColorInput,
    DateInput,
    DateRange,
    DateTimeInput,
    Graph,
    Image,
    Markdown,
    MultiSelect,
    NumberInput,
    PasswordInput,
    Slider,
    Switch,
    Text,
    _table,
    TextArea,
    Upload,
    UploadImage,
)
from fast_dash.utils import (
    Fastify, _call_callback_with_kwargs, _drain_generator, _keep_open_figures,
    _warn_on_react_mismatch,
)


__all__ = [
    "CANVAS_COMPONENT_REGISTRY",
    "COMPONENT_REGISTRY",
    "DynamicDash",
    "render_spec",
]


Select = Fastify(
    component=dmc.Select(placeholder="Select an option"),
    component_property="value",
    tag="Text",
)


# The single-line box a plain ``str`` input renders. ``Text`` and ``TextArea``
# are both multi-line, so without this an agent that found a single-line input
# in describe_app (tag "TextInput") couldn't rebuild it with set_form (#344).
TextInput = Fastify(
    component=dmc.TextInput(placeholder=""),
    component_property="value",
    tag="Text",
)


COMPONENT_REGISTRY: dict[str, Any] = {
    "Text": Text,
    "TextInput": TextInput,
    "TextArea": TextArea,
    "NumberInput": NumberInput,
    "Slider": Slider,
    "Select": Select,
    "MultiSelect": MultiSelect,
    "Switch": Switch,
    "DateInput": DateInput,
    "DateTimeInput": DateTimeInput,
    "DateRange": DateRange,
    "ColorInput": ColorInput,
    "PasswordInput": PasswordInput,
    "Markdown": Markdown,
    "Upload": Upload,
    "UploadImage": UploadImage,
}

# The chat canvas is a *display* surface the assistant builds and mutates
# (charts, tables, images, text) — not an input form. Kept deliberately
# display-only: assistant-built input widgets would be inert (nothing reads them
# back), so the canvas advertises only components that render output.
class _LazyRegistry(dict):
    """A registry whose ``_Lazy`` values are built on first read (#460)."""

    def __getitem__(self, key):
        value = super().__getitem__(key)
        if isinstance(value, _Lazy):
            value = value.build()
            super().__setitem__(key, value)
        return value

    def get(self, key, default=None):
        return self[key] if key in self else default

    def values(self):
        return [self[k] for k in self]

    def items(self):
        return [(k, self[k]) for k in self]


class _Lazy:
    def __init__(self, build):
        self.build = build


CANVAS_COMPONENT_REGISTRY: dict[str, Any] = _LazyRegistry({
    "Graph": Graph,
    "Table": _Lazy(_table),
    "Image": Image,
    "Markdown": Markdown,
})


def _humanize(name: str) -> str:
    return name.replace("_", " ").replace("-", " ").strip().title()


# The props an agent most often needs per type, so list_component_types can
# answer "how do I use it" without the 100-odd styling props of a Mantine
# widget (#411). Every name must be a real prop of the widget (tested).
COMMON_PROPS: dict[str, list[str]] = {
    "Text": ["placeholder", "autosize", "minRows", "maxRows"],
    "TextInput": ["placeholder"],
    "TextArea": ["placeholder", "autosize", "minRows", "maxRows"],
    "NumberInput": ["min", "max", "step", "placeholder", "decimalScale"],
    "Slider": ["min", "max", "step", "marks"],
    "Select": ["data", "placeholder", "searchable", "clearable"],
    "MultiSelect": ["data", "placeholder", "searchable", "clearable", "maxValues"],
    "Switch": ["onLabel", "offLabel"],
    "DateInput": ["minDate", "maxDate", "valueFormat", "placeholder"],
    "DateTimeInput": ["minDate", "maxDate", "valueFormat", "placeholder"],
    "DateRange": ["minDate", "maxDate", "valueFormat", "placeholder"],
    "ColorInput": ["format", "swatches"],
    "PasswordInput": ["placeholder"],
    "Markdown": ["children"],
    "Upload": ["accept", "max_size", "multiple"],
    "UploadImage": ["accept", "max_size", "multiple"],
}

# The props whose values set_input / invoke check a value against: a
# dropdown's options, a number's bounds.
ENFORCED_PROPS = ("data", "min", "max")


def _allowed_props(factory: Any) -> list[str]:
    """Every prop name a spec may set on ``factory``'s widget, sorted.

    ``id`` is left out: Fast Dash assigns it. A widget that takes ``data-*`` /
    ``aria-*`` attributes lists them in that wildcard form.
    """
    return sorted(set(getattr(factory, "_prop_names", ())) - {"id"})


def component_type_info(type_: str, registry: dict | None = None) -> dict:
    """How to use one spec ``type``: its props, for ``list_component_types`` (#411).

    Raises ``ValueError`` (with the legal types) for an unknown type.
    """
    if registry is None:
        registry = COMPONENT_REGISTRY
    if type_ not in registry:
        raise ValueError(f"Unknown component type {type_!r}. Allowed: {sorted(registry)}")
    factory = registry[type_]
    allowed = _allowed_props(factory)
    return {
        "type": type_,
        "value_prop": getattr(factory, "component_property", None),
        "common_props": [p for p in COMMON_PROPS.get(type_, []) if p in allowed],
        "enforced_props": [p for p in ENFORCED_PROPS if p in allowed],
        "allowed_props": allowed,
    }


def _check_props(props: dict, factory: Any, type_: str, name: str) -> None:
    """Reject prop names the widget doesn't have (#405).

    Dash silently drops an attribute that isn't one of the component's props,
    so a typo (``minimum`` for ``min``) built a widget without that setting
    while ``set_form`` said ok and ``describe_app`` echoed the typo back as a
    real prop. ``id`` is reserved: Fast Dash assigns it.
    """
    allowed = _allowed_props(factory)
    wildcards = tuple(getattr(factory, "_valid_wildcard_attributes", ()) or ())
    unknown = [k for k in props
               if not isinstance(k, str)
               or (k not in allowed and not (wildcards and k.startswith(wildcards)))]
    if not unknown:
        return
    hints = []
    for k in unknown:
        close = difflib.get_close_matches(str(k), allowed, n=1)
        if k == "id":
            hints.append("'id' is set by Fast Dash; use the spec's 'name'")
        elif close:
            hints.append(f"{k!r}: did you mean {close[0]!r}?")
    raise ValueError(
        f"Unknown prop(s) {unknown} for type {type_!r} on field {name!r}"
        + (f" ({'; '.join(hints)})" if hints else "")
        + f". Allowed: {allowed}"
    )


def spec_start_value(spec: dict, registry: dict | None = None) -> Any:
    """The value a spec's widget starts with, for the page and an agent alike.

    A spec's own ``value`` wins, then a ``value`` in its ``props``. Two widget
    types carry a value of their own: a ``Slider`` with none given starts at
    its ``min``, as a ``range(...)`` slider does in ``FastDash``, rather than
    at the exported component's 10, which can lie outside the spec's range
    (#529); a ``ColorInput`` starts at its built-in colour. Everything else
    starts empty.
    """
    if registry is None:
        registry = COMPONENT_REGISTRY
    value = spec.get("value")
    if value is not None:
        return value
    props = spec.get("props")
    props = props if isinstance(props, dict) else {}
    if props.get("value") is not None:
        return props["value"]
    type_ = spec.get("type")
    try:
        factory = registry[type_] if type_ in registry else None
    except TypeError:                         # an unhashable type name
        factory = None
    if factory is None:
        return None
    if type_ == "Slider":
        low = props.get("min")
        return low if low is not None else getattr(factory, "min", None)
    return getattr(factory, getattr(factory, "component_property", "value"), None)


def _spec_to_component(spec: dict, registry: dict | None = None) -> Any:
    """Instantiate a FastComponent from a single UI spec dict.

    The returned component carries a dict id of the shape
    ``{"role": "dyn-input", "name": <name>, "prop": <component_property>}``
    so the Run callback can read it back under a homogeneous-property pool.
    ``registry`` defaults to the input registry; the chat canvas passes
    :data:`CANVAS_COMPONENT_REGISTRY` to also allow display components.
    """
    if registry is None:
        registry = COMPONENT_REGISTRY
    if not isinstance(spec, dict):
        raise TypeError(f"Spec entries must be dicts, got {type(spec).__name__}")

    name = spec.get("name")
    type_ = spec.get("type")
    if not name:
        raise ValueError(f"Spec missing required 'name': {spec!r}")
    if type_ not in registry:
        raise ValueError(
            f"Unknown component type {type_!r} for field {name!r}. "
            f"Allowed: {sorted(registry)}"
        )

    factory = registry[type_]
    raw_props = spec.get("props") or {}
    if not isinstance(raw_props, dict):
        raise TypeError(
            f"'props' for field {name!r} must be an object of prop names to "
            f"values, got {type(raw_props).__name__}"
        )
    props = dict(raw_props)
    _check_props(props, factory, type_, name)
    # Pass props through Fastify.__call__ → deep-copies the component and
    # setattrs each kwarg, which Dash picks up as a prop override.
    comp = factory(**props) if props else copy.deepcopy(factory)

    initial = spec_start_value(spec, registry)
    if initial is not None:
        setattr(comp, comp.component_property, initial)

    comp.id = {
        "role": "dyn-input",
        "name": name,
        "prop": comp.component_property,
    }
    comp.label_ = spec.get("label") or _humanize(name)
    return comp


def render_spec(specs: Iterable[dict], container_id: str = "dyn-form",
                registry: dict | None = None, grid: bool = False) -> html.Div:
    """Render a list of UI specs into a Dash container.

    Spec shape::

        {
            "name": "<param>",     # required, id key + callback kwarg
            "type": "Slider",       # required, key in COMPONENT_REGISTRY
            "label": "Optional",    # falls back to title-cased name
            "value": 0.5,           # optional initial value
            "props": {"min": 0, "max": 1, "step": 0.05},  # forwarded to inner Dash component;
                                    # a name it doesn't have raises ValueError
            "span": 6              # grid width out of 12 (grid mode only)
        }

    Pure function; no callback registration. Reused by the parent-control
    resolver callback inside :class:`DynamicDash`, the MCP ``set_form`` tool, and
    the chat canvas (which passes :data:`CANVAS_COMPONENT_REGISTRY`).

    ``grid`` lays the components out in a responsive 12-column grid, each spec
    taking its ``span`` (default 12 = full width, i.e. one per row — the same
    stacked layout as ``grid=False``). Two ``span: 6`` specs sit side by side.
    """
    specs = list(specs or [])
    groups = []
    for spec in specs:
        comp = _spec_to_component(spec, registry=registry)
        stack = dmc.Stack(
            [dmc.Text(comp.label_, size="sm", fw=500), comp], gap=4,
        )
        groups.append(
            dmc.GridCol(stack, span=spec.get("span", 12)) if grid else stack
        )
    body = dmc.Grid(groups, gutter="md") if grid else groups
    return html.Div(body, id=container_id)


def _prepare_output(comp: Any, idx: int) -> Any:
    out = copy.deepcopy(comp)
    out.id = f"dyn-output-{idx}"
    if getattr(out, "component_property", None) is None:
        out.component_property = "children"
    return out


class DynamicDash:
    """A Dash app whose input form is generated at runtime.

    With ``functions=[...]`` the whole screen is: an agent picks one of your
    functions, describes its inputs with type hints and arranges its outputs,
    through the ``set_screen`` MCP tool (or ``app.set_screen(...)`` in Python).
    See :mod:`fast_dash.screens`. The rest of this docstring is about the other
    mode, one fixed ``callback_fn``.

    Two ways to drive the form:

    * **Form-driven**: supply ``parent_control`` + ``spec_resolver``. The
      parent control is statically rendered; its value flows into the
      resolver, whose returned list of specs becomes the form's children.

    * **MCP-driven**: an external agent (Claude Code, Cursor, …) calls
      the ``set_form`` MCP tool with a spec list; the running app
      re-renders. See :mod:`fast_dash.mcp` for the agent surface.

    A "Run" button gathers all dynamic input values into a kwargs dict
    and invokes ``callback_fn``. Outputs are written into
    ``output_components``.
    """

    def __init__(
        self,
        callback_fn: Callable | None = None,
        initial_specs: list[dict] | None = None,
        parent_control: dict | None = None,
        spec_resolver: Callable[[Any], list[dict]] | None = None,
        output_components: list | None = None,
        title: str = "Dynamic Dash",
        placeholder: str | None = None,
        mcp_server: bool = False,
        mcp_port: int = 8001,
        mcp_host: str = "127.0.0.1",
        agent_activity: str | None = "notify",
        mcp_auth=None,
        functions: list[Callable] | None = None,
        **dash_kwargs,
    ):
        if functions is not None:
            fixed = {"callback_fn": callback_fn, "initial_specs": initial_specs,
                     "parent_control": parent_control, "spec_resolver": spec_resolver,
                     "output_components": output_components, "placeholder": placeholder}
            given = [k for k, v in fixed.items() if v is not None]
            if given:
                raise ValueError(
                    f"functions= builds the whole screen from the functions' type hints, "
                    f"so it can't be combined with {', '.join(given)}.")
        elif callback_fn is None:
            raise TypeError("DynamicDash needs callback_fn= or functions=")
        if parent_control is not None and spec_resolver is None:
            raise ValueError(
                "parent_control was given but spec_resolver is None - "
                "supply a callable that maps parent value to a list of specs."
            )

        _keep_open_figures()
        self.callback_fn = callback_fn
        self.initial_specs = list(initial_specs or [])
        # `placeholder` is sugar for the common "empty form with a hint"
        # case: instead of hand-writing a Markdown spec, pass a string.
        # An explicit initial_specs always wins.
        if placeholder is not None and not self.initial_specs:
            self.initial_specs = [
                {"name": "_hint", "type": "Markdown", "value": placeholder, "label": ""}
            ]
        self.parent_control = parent_control
        self.spec_resolver = spec_resolver
        self.output_components = list(output_components or [])
        self.title = title
        self.mcp_server_enabled = bool(mcp_server)
        self.mcp_port = mcp_port
        self.mcp_host = mcp_host
        from fast_dash.mcp import check_agent_activity, check_mcp_auth
        self.agent_activity = check_agent_activity(agent_activity)
        # Bearer-token / custom auth on /mcp; see FastDash(mcp_auth=) (#427).
        _auth = check_mcp_auth(mcp_auth)
        self._mcp_auth = _auth if self.mcp_server_enabled else None
        if not self.mcp_server_enabled and mcp_auth not in (None, False):
            warnings.warn("mcp_auth has no effect without mcp_server=True.",
                          stacklevel=2)
        self._mcp_thread = None
        self._mcp_state = None
        self._screens = None
        if functions is not None:
            from fast_dash.mcp import MCPState
            from fast_dash.screens import Screens
            # Python code can change the screen too, so this mode keeps its
            # state (and its page keeps polling) without mcp_server=True.
            self._mcp_state = MCPState()
            self._mcp_state.notify_activity = self.agent_activity == "notify"
            self._screens = Screens(functions, title, self._mcp_state)
        elif self.mcp_server_enabled:
            from fast_dash.mcp import MCPState
            self._mcp_state = MCPState()
            self._mcp_state.notify_activity = self.agent_activity == "notify"  # #377
            # The form on screen at startup is the contract an agent connects to.
            # Without this, an app-authored form (initial_specs / placeholder) had
            # no MCP contract at all: no ids to check, no bounds to enforce, no
            # PasswordInput to mask — only a form the agent built itself did.
            self._mcp_state.set_current_specs(self.initial_specs)
            # The exposure warning lives in run(), keyed off the host we
            # actually bind to -- see mcp.warn_if_exposed (#149).

        parameters = {} if callback_fn is None else inspect.signature(callback_fn).parameters
        self._has_var_kw = any(
            p.kind == inspect.Parameter.VAR_KEYWORD for p in parameters.values()
        )
        self._callback_param_names = {
            name
            for name, p in parameters.items()
            if p.kind
            not in (inspect.Parameter.VAR_KEYWORD, inspect.Parameter.VAR_POSITIONAL)
        }

        self._outputs_with_ids = [
            _prepare_output(c, i) for i, c in enumerate(self.output_components)
        ]

        # `port` is a run() option, not a Dash() constructor kwarg. Accept it
        # here (mirroring FastDash) and use it as run()'s default, instead of
        # leaking it to dash.Dash() where it raises an opaque TypeError.
        self._port = dash_kwargs.pop("port", None)

        # Record the backend as FastDash does, so run() and the MCP mount take
        # the ASGI paths on FastAPI/Quart (#469). Naming "flask" is the default.
        backend = dash_kwargs.get("backend")
        if isinstance(backend, str) and backend.lower() == "flask":
            backend = None
        self._backend = backend

        _warn_on_react_mismatch()
        self.app = dash.Dash(
            __name__,
            external_stylesheets=dash_kwargs.pop("external_stylesheets", []),
            suppress_callback_exceptions=True,
            **dash_kwargs,
        )
        self.app.title = title
        # The WSGI/ASGI app object to hand gunicorn or uvicorn, as on FastDash.
        self.server = self.app.server
        if self._screens is not None:
            self.app.layout = self._screens.page
            self._screens.register(self.app)
            # Upload boxes name the file they hold, in this mode too (#464).
            self._register_upload_label()
        else:
            self.app.layout = self._build_layout()
            self._register_callbacks()

        # Mount /mcp at construction (not in run()) so `app.server` carries the
        # route when a production server serves it without calling run() --
        # Flask refuses new routes after the first request (issue #244).
        if self.mcp_server_enabled:
            from fast_dash.mcp import enable_mcp

            enable_mcp(self)

    def set_screen(self, function=None, signature=None, layout=None, labels=None,
                   title=None) -> dict:
        """Change what an app with ``functions=`` shows, in every open tab.

        The same call an agent makes over MCP, with the same checks and the same
        reply: ``{"ok": True, ...}``, or ``{"ok": False, "error": ...}`` with
        the screen left as it was. Leave an argument out to keep that part.
        """
        if self._screens is None:
            raise RuntimeError("set_screen() needs DynamicDash(functions=[...])")
        return self._screens.set_screen(function, signature, layout, labels, title)

    def _build_parent_control(self):
        if self.parent_control is None:
            return None
        spec = dict(self.parent_control)
        type_ = spec.get("type")
        if type_ not in COMPONENT_REGISTRY:
            raise ValueError(
                f"parent_control has unknown type {type_!r}. "
                f"Allowed: {sorted(COMPONENT_REGISTRY)}"
            )
        factory = COMPONENT_REGISTRY[type_]
        props = dict(spec.get("props") or {})
        comp = factory(**props) if props else copy.deepcopy(factory)
        initial = spec_start_value(spec)
        if initial is not None:
            setattr(comp, comp.component_property, initial)
        comp.id = "dyn-parent"
        label = spec.get("label") or _humanize(spec.get("name") or "Choose")
        return dmc.Stack(
            [dmc.Text(label, size="sm", fw=600), comp],
            gap=4,
        ), comp

    def _build_layout(self):
        parent_pack = self._build_parent_control()
        if parent_pack is not None:
            parent_block, parent_comp = parent_pack
            self._parent_prop = parent_comp.component_property
        else:
            parent_block = None
            self._parent_prop = None

        navbar_children = []
        if parent_block is not None:
            navbar_children.append(parent_block)
            navbar_children.append(dmc.Divider())

        navbar_children.extend(
            [
                dmc.Text("Inputs", size="sm", c="dimmed"),
                render_spec(self.initial_specs, container_id="dyn-form"),
                dmc.Button(
                    "Run",
                    id="dyn-run",
                    n_clicks=0,
                    fullWidth=True,
                    mt="md",
                    leftSection=DashIconify(icon="mdi:play", width=16),
                ),
            ]
        )

        main_children = []
        if self._outputs_with_ids:
            main_children.append(dmc.Stack(self._outputs_with_ids, gap="md"))
        else:
            main_children.append(
                dmc.Text("(no output components configured)", c="dimmed")
            )

        shell_children = [
            dmc.AppShellHeader(
                dmc.Group(
                    [
                        DashIconify(icon="mdi:auto-fix", width=22),
                        dmc.Text(self.title, fw=600, size="lg"),
                    ],
                    gap="xs",
                    p="md",
                )
            ),
            dmc.AppShellNavbar(
                dmc.ScrollArea(
                    dmc.Stack(navbar_children, gap="sm", p="md"),
                ),
            ),
            dmc.AppShellMain(
                dmc.Stack(main_children, gap="md", p="md"),
            ),
        ]
        if self.mcp_server_enabled:
            # The MCP drain callbacks poll this Interval to read
            # `_mcp_state.pending_specs` and re-render the form. The
            # Stores are per tab: each remembers the revision it applied, so
            # an agent's change reaches every open tab (#506).
            shell_children.extend([
                dcc.Interval(id="_mcp_poll", interval=500, n_intervals=0),
                dcc.Store(id="_mcp_seen_specs_rev", storage_type="memory"),
                dcc.Store(id="_mcp_seen_out_rev", storage_type="memory"),
                dcc.Store(id="_mcp_seen_notes_rev", storage_type="memory"),
            ])

        shell = dmc.AppShell(
            shell_children,
            header={"height": 56},
            navbar={"width": 340, "breakpoint": "sm"},
            padding="md",
        )
        if self.mcp_server_enabled and self.agent_activity == "notify":
            # Where agent-activity notices show (#377).
            return dmc.MantineProvider(
                [dmc.NotificationContainer(id="notification-container"), shell]
            )
        return dmc.MantineProvider(shell)

    def _sync_form_contract(self, specs, parent_value=None):
        """Point the MCP contract at the form the parent cascade just rendered.

        The cascade replaces the form, so it replaces the contract. Without this
        an agent reading ``describe_app`` would still see whatever a previous
        ``set_form`` left behind — and the validators would enforce *those* ids
        while rejecting the ones actually on screen.
        """
        if self._mcp_state is None:
            return
        parent_name = (self.parent_control or {}).get("name")
        self._mcp_state.set_current_specs(specs, keep={parent_name} - {None})
        if parent_name and parent_value is not None:
            self._mcp_state.inputs[parent_name] = parent_value

    def _register_upload_label(self):
        # Label an Upload field with the file it holds (#464). Only Upload
        # fields carry prop "contents" in the form's id pool.
        from fast_dash.utils import _UPLOAD_LABEL_JS

        upload_id = {"role": "dyn-input", "name": dash.MATCH, "prop": "contents"}
        self.app.clientside_callback(
            _UPLOAD_LABEL_JS,
            Output(upload_id, "children"),
            Input(upload_id, "filename"),
            State(upload_id, "contents"),
        )

    def _register_callbacks(self):
        app = self.app
        self._register_upload_label()

        # ----- (i) parent control → form (form-driven) -----------------------
        if self.parent_control is not None and self.spec_resolver is not None:
            resolver = self.spec_resolver
            parent_name = self.parent_control.get("name")

            @app.callback(
                Output("dyn-form", "children"),
                Input("dyn-parent", self._parent_prop),
                prevent_initial_call=False,
            )
            def reshape_from_parent(parent_value):
                if parent_value is None:
                    return no_update
                try:
                    specs = resolver(parent_value)
                except Exception:
                    return no_update
                try:
                    children = render_spec(specs).children
                except Exception as e:
                    # Keep the current form, but say why: a misspelled prop
                    # (#405) or type would otherwise just leave it unchanged.
                    warnings.warn(f"fast_dash: spec_resolver returned a form that "
                                  f"can't be built, so the form wasn't changed: {e}",
                                  stacklevel=1)
                    return no_update
                self._sync_form_contract(specs, parent_value)
                return children

        # ----- (ii) MCP set_form → form (agent-driven, v0.2 drain) -----------
        # An external agent calls the set_form MCP tool, which writes the
        # specs to `_mcp_state.pending_specs`. The Interval-driven drain
        # below pops them within ~500ms and re-renders the form.
        if self.mcp_server_enabled:
            state = self._mcp_state

            @app.callback(
                Output("dyn-form", "children", allow_duplicate=True),
                Output("_mcp_seen_specs_rev", "data"),
                Input("_mcp_poll", "n_intervals"),
                State("_mcp_seen_specs_rev", "data"),
                prevent_initial_call=True,
            )
            def reshape_from_mcp(_n, seen):
                specs, revision = state.read_pending_specs(seen)
                applied = no_update if revision == seen else revision
                if specs is None:
                    return no_update, applied
                try:
                    return render_spec(specs).children, applied
                except Exception:
                    return no_update, applied

            # As the page loads, note where the queues stand, so a change made
            # before its first poll still shows. Not the form: a new page shows
            # the agent's current one.
            @app.callback(
                Output("_mcp_seen_out_rev", "data", allow_duplicate=True),
                Output("_mcp_seen_notes_rev", "data", allow_duplicate=True),
                Input("_mcp_poll", "id"),
                prevent_initial_call="initial_duplicate",
            )
            def page_opened(_id):
                return (state.pending_outputs.read(None)[1],
                        state.read_notices(None)[1])

            if state.notify_activity:
                from fast_dash.mcp import agent_notifications

                @app.callback(
                    Output("notification-container", "sendNotifications",
                           allow_duplicate=True),
                    Output("_mcp_seen_notes_rev", "data"),
                    Input("_mcp_poll", "n_intervals"),
                    State("_mcp_seen_notes_rev", "data"),
                    prevent_initial_call=True,
                )
                def drain_agent_notices(_n, seen):              # #377
                    notes, revision = state.read_notices(seen)
                    return (agent_notifications(notes) if notes else no_update,
                            no_update if revision == seen else revision)

            # Output drain: invoke() pushes results into pending_outputs;
            # this drain fans them into the actual output components.
            if self._outputs_with_ids:
                @app.callback(
                    [
                        Output(c.id, c.component_property, allow_duplicate=True)
                        for c in self._outputs_with_ids
                    ]
                    + [Output("_mcp_seen_out_rev", "data")],
                    Input("_mcp_poll", "n_intervals"),
                    State("_mcp_seen_out_rev", "data"),
                    prevent_initial_call=True,
                )
                def drain_outputs(_n, seen):
                    pending, revision = state.pending_outputs.read(seen)
                    applied = no_update if revision == seen else revision
                    if not pending:
                        return [no_update] * len(self._outputs_with_ids) + [applied]
                    return [
                        pending.get(c.id, no_update)
                        for c in self._outputs_with_ids
                    ] + [applied]

        # ----- (iii) Run → invoke callback_fn --------------------------------
        if self._outputs_with_ids:
            outputs = [
                Output(o.id, o.component_property) for o in self._outputs_with_ids
            ]
            n_out = len(outputs)
            parent_name = (
                self.parent_control.get("name") if self.parent_control else None
            )
            parent_prop = self._parent_prop

            base_states = [
                State({"role": "dyn-input", "name": ALL, "prop": "value"}, "value"),
                State(
                    {"role": "dyn-input", "name": ALL, "prop": "checked"}, "checked"
                ),
                State(
                    {"role": "dyn-input", "name": ALL, "prop": "contents"},
                    "contents",
                ),
                State({"role": "dyn-input", "name": ALL, "prop": "value"}, "id"),
                State({"role": "dyn-input", "name": ALL, "prop": "checked"}, "id"),
                State({"role": "dyn-input", "name": ALL, "prop": "contents"}, "id"),
            ]
            if parent_name:
                base_states.append(State("dyn-parent", parent_prop))

            @app.callback(
                outputs,
                Input("dyn-run", "n_clicks"),
                *base_states,
                prevent_initial_call=True,
            )
            def run_callback(n_clicks, *states):
                if not n_clicks:
                    return [no_update] * n_out

                (
                    vals_value,
                    vals_checked,
                    vals_contents,
                    ids_value,
                    ids_checked,
                    ids_contents,
                    *rest,
                ) = states

                kwargs: dict[str, Any] = {}
                for v, idd in zip(vals_value, ids_value):
                    kwargs[idd["name"]] = v
                for v, idd in zip(vals_checked, ids_checked):
                    kwargs[idd["name"]] = v
                for v, idd in zip(vals_contents, ids_contents):
                    kwargs[idd["name"]] = v
                if parent_name and rest:
                    kwargs[parent_name] = rest[0]

                if self._has_var_kw:
                    filtered = dict(kwargs)
                else:
                    filtered = {
                        k: v
                        for k, v in kwargs.items()
                        if k in self._callback_param_names
                    }

                try:
                    result = _drain_generator(
                        _call_callback_with_kwargs(self.callback_fn, filtered))
                except TypeError as e:
                    missing = self._callback_param_names - set(filtered.keys())
                    msg = (
                        f"Could not run callback: {e}. "
                        f"Missing required fields: {sorted(missing)}"
                    )
                    return [msg] + [no_update] * (n_out - 1)
                except Exception as e:
                    return [f"Error: {e}"] + [no_update] * (n_out - 1)

                if not isinstance(result, (list, tuple)):
                    result = [result]
                result = list(result)
                while len(result) < n_out:
                    result.append(no_update)
                return result[:n_out]

    def mcp_test_client(self, headers=None):
        """A synchronous client for this app's MCP tools, for tests (#325).

        Calls go through the real ``/mcp`` route in-process: no server, port
        or ``asyncio``. ``headers=`` adds or overrides request headers (#427).
        See ``fast_dash.mcp.MCPTestClient``.
        """
        from fast_dash.mcp import MCPTestClient

        return MCPTestClient(self, headers=headers)

    def run(self, debug: bool = False, port: int = None, **kwargs):
        """Convenience wrapper around the Dash dev server.

        With ``mcp_server=True`` the constructor has already mounted Dash's
        native MCP server on this app (shared port, ``/mcp``) — same contract
        as :class:`FastDash`. An explicit ``run(port=...)`` wins over a
        ``DynamicDash(..., port=...)`` constructor value.
        """
        if "run_kwargs" in kwargs:          # #433: say so before Flask does
            raise TypeError(
                "run() takes server options directly, e.g. run(host='0.0.0.0', "
                "port=8080); run_kwargs= is not a DynamicDash argument."
            )
        if port is None:
            port = self._port if self._port is not None else 8050
        if self.mcp_server_enabled:
            from fast_dash.mcp import warn_if_exposed

            # The bind host is only known here, so warn here (#149).
            warn_if_exposed(kwargs)
        if self._backend:
            # Dash's ASGI run() guesses the user's module from the call stack
            # and finds this file instead (#469, as #99 was for FastDash).
            from fast_dash.utils import _serve_asgi

            _serve_asgi(self.server, kwargs, port)
            return
        self.app.run(debug=debug, port=port, **kwargs)
