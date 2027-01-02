"""
Utility functions
"""
import asyncio
import base64
import concurrent.futures
import contextvars
import copy
import datetime
import functools
import inspect
import json
import numbers
import threading
import weakref
from io import BytesIO
from pathlib import PurePath

import dash
from dash import html, dcc, Patch
import dash_bootstrap_components as dbc
import dash_mantine_components as dmc
from dash_iconify import DashIconify

import docstring_parser
import matplotlib as mpl
import matplotlib.pyplot as plt
import PIL
import plotly.graph_objects as go
import numpy as np
import pandas as pd
import warnings
import re


class from_step:
    """Declare that a step parameter receives its value from a previous step's output.

    Used in ``FastDash(steps=[...])`` pipelines to wire the output of one step
    function into a parameter of the next.

    Parameters
    ----------
    source_fn : callable
        The step function whose return value feeds this parameter.
    transform : callable, optional
        A function applied to the source output before passing it.
        Commonly used to derive UI props (e.g. column names from a DataFrame).

    Example::

        def load_data(path: str = "data.csv") -> pd.DataFrame:
            return pd.read_csv(path)

        def select_columns(
            data=from_step(load_data),
            columns: list = MultiSelect,
        ) -> pd.DataFrame:
            return data[columns]
    """

    def __init__(self, source_fn, transform=None):
        self.source_fn = source_fn
        self.transform = transform


class depends_on:
    """Declare that an input depends on another input's value.

    The *resolver* callable receives the current value of the parent input
    and returns property updates for the dependent component:

    - **list** → sets the ``data`` property (dropdown options).
    - **dict** → sets the specified component properties (e.g. ``min``, ``max``).
    - **scalar** → sets the component's main ``value``.

    Example::

        def my_app(
            country: str = ["USA", "India"],
            state: str = depends_on("country", lambda val: countries[val]),
        ) -> str:
            return f"{state}, {country}"
    """

    def __init__(self, parent: str, resolver):
        self.parent = parent
        self.resolver = resolver


def Fastify(component, component_property, ack=None, placeholder=None, label_=None, tag=None, stream=False, *args, **kwargs):
    """
    Modify a Dash component into a FastComponent.

    Args:
        component (Dash component): Dash component that needs to be modified
        component_property (str): Component property that's assigned the input or output values
        ack (Dash component, optional): Dash component that's displayed as an acknowledgement of the original component
        placeholder (str, optional): Placeholder value of the component.
        label_ (str, optional): Component title.
        tag (str, optional): Optional tag applied to the component.

    Returns:
        Fast component: Dash component modified to make it compatible with Fast Dash.
    """
    
    class FastComponent(type(component)):
        def __init__(self, component, component_property, ack=ack, placeholder=placeholder, label_=label_, tag=tag, stream=stream, *args, **kwargs):
            
            self.component = component
            self.component_property = component_property
            self.ack = ack
            self.label_ = label_
            self.placeholder = placeholder
            self.tag = tag
            self.stream = stream
            
            # Copy normal attributes
            for attr_name, attr_value in vars(component).items():
                setattr(self, attr_name, attr_value)

            # Copy the __doc__ attribute
            self.__doc__ = component.__doc__
            
            for key, value in kwargs.items():
                setattr(self, key, value)
                
        def __call__(self, **kwargs):            
            self_copy = copy.deepcopy(self)
            for key, value in kwargs.items():
                setattr(self_copy, key, value)
                
            return self_copy
        
    return FastComponent(component, component_property, ack=ack, placeholder=placeholder, label_=label_, tag=tag, stream=stream)


def Chatify(query_response_dict, component_id, counter, partial_update=False, stream=False):
    "Convert a dictionary into a Chat component"

    if not isinstance(query_response_dict, dict):
        raise TypeError("Chat component requires a dictionary output ('query': ..., 'response': ..., 'artifacts': ...).")
    
    artifacts = query_response_dict.get("artifacts", [])

    if artifacts and not isinstance(artifacts, list):
        raise TypeError("Artifacts should be a list of artifacts.")

    artifact_components = []
    for artifact in artifacts:
        if isinstance(artifact, go.Figure):
            component = dcc.Graph(figure=artifact, style=dict(height="100%", width="100%"))

        elif isinstance(artifact, pd.DataFrame):
            component = dash.dash_table.DataTable(
                            data=_df_records(artifact),
                            page_size=100,
                            page_action="native",
                            sort_action="native",
                            style_header={
                                "backgroundColor": "white",
                                "fontWeight": "bold",
                                "color": "black",
                                "textAlign": "center",
                                "border": "1px solid #f0f0f0",
                                "fontFamily": '"News Cycle","Arial Narrow Bold",sans-serif',
                            },
                            style_cell={
                                "backgroundColor": "white",
                                "color": "black",
                                "textAlign": "center",
                                "border": "1px solid #f0f0f0",
                                "fontFamily": '"News Cycle","Arial Narrow Bold",sans-serif',
                            },
                            style_table={
                                "border": "1px solid #f0f0f0",
                                "overflowY": "auto",
                                "fontFamily": '"News Cycle","Arial Narrow Bold",sans-serif',
                            },
                        )
            
        elif isinstance(artifact, PIL.Image.Image):
            component = html.Img(
                src=_pil_to_b64(artifact),
                style={
                    "object-fit": "contain",
                    "max-height": "90%",
                    "max-width": "100%",
                    "height": "auto",
                }
            )

        elif isinstance(artifact, mpl.figure.Figure):
            image = _mpl_to_b64(artifact)
            _release_figures(artifact)
            component = html.Img(
                src=image,
                style={
                    "object-fit": "contain",
                    "max-height": "90%",
                    "max-width": "100%",
                    "height": "auto",
                }
            )

        else:
            component = dmc.Text(
                artifact,
                style={
                    "padding": "1% 1%",
                    "max-width": "80%",
                    "backgroundColor": "#E8EBFA",
                },
                ta="left",
                className="border rounded shadow-sm m-3 col-auto",
            )

        artifact_components.append(component)

    ## Chat component
    input_component = dbc.Row(
        dmc.Text(
            [query_response_dict["query"]],
            id=f"{component_id}_{counter}_query",
            ta="right",
            style={
                "padding": "1% 1%",
                "max-width": "80%",
                "backgroundColor": "#E8EBFA",
            },
            className="border rounded shadow-sm m-3 col-auto",
        ),
        align="center",
        justify="end",
    )

    output_component = dbc.Row(
        [
            dmc.Text(
                [
                    dbc.Col(
                        DashIconify(
                            icon="ic:baseline-question-answer",
                            color="#910517",
                            width=30,
                        ),
                        class_name="pb-2",
                    ),
                    dcc.Markdown(query_response_dict["response"], id=f"{component_id}_{counter}_response"),
                ] + artifact_components,
                style={
                    "padding": "1% 1%",
                    "max-width": "98%",
                    "backgroundColor": "#F9F9F9",
                    "gap": "10px",  # Add gap between consecutive elements
                },
                ta="left",
                className="border rounded shadow-sm m-3",
            )
        ],
        align="start",
        justify="start",
    )


    chat_output_div = html.Div([input_component, output_component])

    # Variable 'partial_update' is an indication of which method requires the component
    # If component is used in the batch output of callback_fn, then partial_update is False
    # Whereas, if component is used in 'update', then partial_update is True

    if not partial_update and not stream:
        chat_output = Patch()
        chat_output.prepend(chat_output_div)
        return chat_output

    if partial_update:
        return chat_output_div
    
    if not partial_update and stream:
        chat_output = Patch()
        chat_output[0]['props']['children'] = [input_component, output_component]
        return chat_output   


# Add themes mapper
def theme_mapper(theme_name):
    """
    Map theme name string to a dbc theme object
    """

    theme_mapper_dict = {
        "BOOTSTRAP": dbc.themes.BOOTSTRAP,
        "CERULEAN": dbc.themes.CERULEAN,
        "COSMO": dbc.themes.COSMO,
        "CYBORG": dbc.themes.CYBORG,
        "DARKLY": dbc.themes.DARKLY,
        "FLATLY": dbc.themes.FLATLY,
        "JOURNAL": dbc.themes.JOURNAL,
        "LITERA": dbc.themes.LITERA,
        "LUMEN": dbc.themes.LUMEN,
        "LUX": dbc.themes.LUX,
        "MATERIA": dbc.themes.MATERIA,
        "MINTY": dbc.themes.MINTY,
        "MORPH": dbc.themes.MORPH,
        "PULSE": dbc.themes.PULSE,
        "QUARTZ": dbc.themes.QUARTZ,
        "SANDSTONE": dbc.themes.SANDSTONE,
        "SIMPLEX": dbc.themes.SIMPLEX,
        "SKETCHY": dbc.themes.SKETCHY,
        "SLATE": dbc.themes.SLATE,
        "SOLAR": dbc.themes.SOLAR,
        "SPACELAB": dbc.themes.SPACELAB,
        "SUPERHERO": dbc.themes.SUPERHERO,
        "UNITED": dbc.themes.UNITED,
        "VAPOR": dbc.themes.VAPOR,
        "YETI": dbc.themes.YETI,
        "ZEPHYR": dbc.themes.ZEPHYR,
    }

    return theme_mapper_dict.get(_bootswatch_name(theme_name), dbc.themes.JOURNAL)


DEFAULT_THEME = "JOURNAL"


def _bootswatch_name(theme_name, warn=False):
    """A known Bootswatch theme name (upper-case) for ``theme=``.

    Case and stray spaces are ignored. An unknown name (a typo such as
    ``"DARKY"``) used to fall back to YETI silently, which is neither what the
    user asked for nor the documented default; it now falls back to JOURNAL,
    with a warning naming the valid themes when ``warn`` is set (#281).
    """
    known = sorted(n for n in dir(dbc.themes) if n.isupper() and not n.startswith("_") and n != "GRID")
    if not theme_name:
        return DEFAULT_THEME
    name = str(theme_name).strip().upper()
    if name in known:
        return name
    if warn:
        warnings.warn(
            f"theme={theme_name!r} is not a Bootswatch theme; using {DEFAULT_THEME!r}. "
            f"Choose one of: {', '.join(known)}.",
            stacklevel=3,
        )
    return DEFAULT_THEME


# Data type conversion utilities
def _pil_to_b64(img):
    """
    Utility to convert PIL image to a base64 string.

    Args:
        img (PIL.Image): Input image

    Returns:
        str: Base64 string of the input image
    """
    buffered = BytesIO()
    try:
        img.save(buffered, format="PNG")
    except OSError:
        # PNG can't store CMYK, F, PA, RGBX and friends (#468): convert.
        buffered = BytesIO()
        _png_storable(img).save(buffered, format="PNG")
    img_str = base64.b64encode(buffered.getvalue()).decode("utf-8")
    img_str = f"data:image/png;base64,{img_str}"

    return img_str


def _png_storable(img):
    """A copy of ``img`` in a mode PNG can store.

    Numeric single-band images (``F``, ``I``) are stretched from their minimum
    to their maximum onto 0-255 grey, as matplotlib's ``imshow`` does; images
    with transparency become RGBA, everything else (CMYK, YCbCr, ...) RGB.
    """
    if img.mode in ("F", "I") or img.mode.startswith("I;"):
        if img.mode != "F":
            img = img.convert("F")
        lo, hi = img.getextrema()
        scale = 255.0 / (hi - lo) if hi > lo else 0.0
        return img.point(lambda v: v * scale - lo * scale).convert("L")
    if img.mode == "La":
        return img.convert("LA")
    if "A" in img.mode or "a" in img.mode:
        return img.convert("RGBA")
    return img.convert("RGB")


def _b64_to_pil(img_str):
    """
    Utility to convert a base64 image  string to PIL image.

    Args:
        img_str (str): Input image base64 string

    Returns:
        PIL.Image: Pillow image formatted image
    """

    img_str = img_str.split(";base64,")[1]
    return PIL.Image.open(BytesIO(base64.b64decode(img_str)))


def _mpl_to_b64(fig):
    """
    Utility to convert Matplotlib figure to a base64 string.

    Args:
        fig (matplotlib.figure.Figure): Input matplotlib plot

    Returns:
        str: Base64 string of the input image
    """
    buffered = BytesIO()
    fig.savefig(buffered, format="PNG")
    img_str = base64.b64encode(buffered.getvalue()).decode("utf-8")
    img_str = f"data:image/png;base64,{img_str}"

    return img_str


_author_figures = weakref.WeakSet()


def _keep_open_figures():
    """Note the pyplot figures that exist before the app, which it never closes.

    A script may create one figure up front and clear and redraw it on every
    run; closing that one would leave the app showing the first run's plot.
    """
    try:
        from matplotlib._pylab_helpers import Gcf
        for manager in Gcf.get_all_fig_managers():
            _author_figures.add(manager.canvas.figure)
    except Exception:  # noqa: BLE001 - never stop an app from starting
        pass


def _release_figures(values):
    """Close the matplotlib figures a finished run returned (#468).

    pyplot keeps the figure a callback drew on as its current one, so the next
    run's ``plt.plot(...)`` drew on top of it, for every visitor. This is done
    once the run is over, not when a figure is drawn: a generator may keep
    plotting on the figure it has just yielded. A closed figure can still be
    drawn again, and one pyplot doesn't own is left alone.
    """
    for value in values if isinstance(values, (list, tuple)) else [values]:
        if (isinstance(value, mpl.figure.Figure) and value not in _author_figures
                and plt.fignum_exists(getattr(value, "number", None))):
            plt.close(value)


# Input component utils
def _get_input_names_from_callback_fn(callback_fn):
    """
    Returns the names of function arguments as a list of strings
    """
    signature = inspect.signature(callback_fn)
    parameters = signature.parameters
    parameter_list = list(parameters)

    return parameter_list


def _call_callback_with_values(callback_fn, values):
    """Call ``callback_fn`` with one value per input, in the form's order (#515).

    Keyword-only parameters go by name. Everything else goes by position, as it
    always has, so ``*args`` takes any number of inputs and a decorator whose
    wrapper only accepts ``*args`` keeps working.
    """
    values = list(values)
    try:
        params = list(inspect.signature(callback_fn).parameters.values())
    except (TypeError, ValueError):
        return callback_fn(*values)

    named = [p.name for p in params if p.kind == inspect.Parameter.KEYWORD_ONLY]
    if not named:
        return callback_fn(*values)
    if any(p.kind == inspect.Parameter.VAR_POSITIONAL for p in params):
        split = len(values) - len(named)          # *args takes what's in between
    else:
        split = sum(p.kind in (inspect.Parameter.POSITIONAL_ONLY,
                               inspect.Parameter.POSITIONAL_OR_KEYWORD) for p in params)
    return callback_fn(*values[:split], **dict(zip(named, values[split:])))


def _call_callback_with_kwargs(callback_fn, kwargs):
    """Invoke ``callback_fn`` from keyword arguments, passing positional-only ones by position."""
    try:
        parameters = list(inspect.signature(callback_fn).parameters.values())
    except (TypeError, ValueError):
        return callback_fn(**kwargs)

    if not any(param.kind == inspect.Parameter.POSITIONAL_ONLY for param in parameters):
        return callback_fn(**kwargs)

    args = []
    remaining = dict(kwargs)
    for param in parameters:
        if param.kind == inspect.Parameter.POSITIONAL_ONLY:
            if param.name in remaining:
                args.append(remaining.pop(param.name))
            elif param.default is not inspect.Parameter.empty:
                args.append(param.default)
            else:
                break
        elif (
            param.kind == inspect.Parameter.POSITIONAL_OR_KEYWORD
            and param.name in remaining
        ):
            args.append(remaining.pop(param.name))
        else:
            break
    return callback_fn(*args, **remaining)


# --- MCP serialization helpers --------------------------------------------
# Used by fast_dash.mcp for resource reads and history writes. Live here
# (not in mcp.py) so they're available without the optional `mcp` dep.


def _jsonify_for_mcp(value):
    """Convert a Dash component value into a JSON-serializable form.

    Lossy for binary payloads — file-Upload contents (data URLs) are
    summarized as ``{type, mime, size}`` rather than passed through.
    Plotly figures are returned as their plotly_json dict. DataFrames
    are returned as ``records`` orient. Anything we don't recognize
    falls back to ``str(value)``.
    """
    import hashlib

    if value is None or isinstance(value, (bool, int, float)):
        return value
    # File-upload data URL: "data:<mime>;base64,<...>" — summarize before
    # the generic-str pass-through so we don't leak megabytes of base64.
    if isinstance(value, str):
        if value.startswith("data:") and ";base64," in value:
            header, b64 = value.split(",", 1)
            mime = header.split(":", 1)[1].split(";", 1)[0]
            return {"type": "data_url", "mime": mime, "size_b64": len(b64)}
        return value
    if isinstance(value, (list, tuple)):
        return [_jsonify_for_mcp(v) for v in value]
    if isinstance(value, dict):
        return {str(k): _jsonify_for_mcp(v) for k, v in value.items()}

    # Plotly Figure
    try:
        import plotly.graph_objects as go
        if isinstance(value, go.Figure):
            return value.to_plotly_json()
    except Exception:
        pass

    # Pandas tables
    try:
        import pandas as pd
        if isinstance(value, (pd.DataFrame, pd.Series)):
            value = _with_index(value)                           # #477
            return {
                # Same token as the summary (_summarize_for_history) and as
                # "Figure"/"Image": one spelling per kind everywhere (#399).
                "type": "DataFrame",
                "shape": list(value.shape),
                "columns": list(map(str, value.columns)),
                "records": value.head(100).to_dict(orient="records"),
            }
    except Exception:
        pass

    # PIL Image
    try:
        import PIL.Image
        if isinstance(value, PIL.Image.Image):
            return {
                "type": "image",
                "mode": value.mode,
                "size": list(value.size),
            }
    except Exception:
        pass

    # bytes / bytearray
    if isinstance(value, (bytes, bytearray)):
        digest = hashlib.sha1(bytes(value)).hexdigest()[:8]
        return {"type": "bytes", "size": len(value), "sha1": digest}

    return str(value)


# Largest output (in characters of JSON) handed back to an agent whole. Past
# it, an output comes back clipped and marked ``truncated`` rather than
# flooding the agent's context.
MCP_OUTPUT_CAP = 500_000


def _plain_json(value):
    """Recursively convert numpy, pandas, datetime and plotly typed-array values
    into plain JSON types an agent can read (and any JSON encoder can write)."""
    import base64
    import datetime
    import decimal
    import math

    try:
        import numpy as np
    except Exception:            # noqa: BLE001 - numpy is optional here
        np = None

    if value is None or isinstance(value, (bool, str, int)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, dict):
        # plotly >= 6 stores numpy arrays as {"dtype", "bdata"(, "shape")}:
        # JSON-safe, but base64 an agent can't read. Decode back to lists.
        if np is not None and "bdata" in value and "dtype" in value:
            try:
                arr = np.frombuffer(base64.b64decode(value["bdata"]), dtype=np.dtype(value["dtype"]))
                shape = value.get("shape")
                if shape:
                    if isinstance(shape, str):
                        shape = [int(s) for s in shape.split(",")]
                    arr = arr.reshape(shape)
                return _plain_json(arr.tolist())
            except Exception:    # noqa: BLE001 - fall through to a plain dict
                pass
        return {str(k): _plain_json(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_plain_json(v) for v in value]
    if np is not None:
        if isinstance(value, np.ndarray):
            return _plain_json(value.tolist())
        if isinstance(value, np.generic):
            return _plain_json(value.item())
    if isinstance(value, (datetime.datetime, datetime.date, datetime.time)):
        return value.isoformat()
    if isinstance(value, decimal.Decimal):
        return float(value)
    return str(value)


def _output_for_mcp(value, cap=MCP_OUTPUT_CAP):
    """An output's value as an agent reads it from ``invoke`` / ``describe_app``
    / ``get_invocation`` (issue #261).

    These used the compact history summary, so a string over 200 characters
    came back as an 80-character preview, and a table or figure as its shape
    alone: an agent could not read the result of the app it had just run.
    Return the value itself instead (text whole, a table's first 100 rows,
    a figure's data and layout) and summarize only what an agent can't use
    (images, binary data) or what would swamp its context (past ``cap``).
    """
    import json

    # Pixels (a PIL image, a matplotlib figure) are no use to an agent as data;
    # report the image the way the history does.
    try:
        import PIL.Image
        if isinstance(value, (PIL.Image.Image, mpl.figure.Figure)):
            return _summarize_for_history(value)
    except Exception:            # noqa: BLE001
        pass

    out = None
    try:
        import plotly.graph_objects as go
        if isinstance(value, go.Figure):
            out = _figure_for_mcp(value)
    except Exception:            # noqa: BLE001
        pass
    if out is None:
        try:
            import pandas as pd
            if isinstance(value, (pd.DataFrame, pd.Series)):
                value = _with_index(value)                       # #477
                head = value.head(100)
                out = {
                    "type": "DataFrame",      # matches the summary's token (#399)
                    "shape": list(value.shape),
                    "columns": [str(c) for c in value.columns],
                    "records": json.loads(head.to_json(orient="records", date_format="iso", default_handler=str)),
                    "truncated": len(value) > len(head),
                }
        except Exception:        # noqa: BLE001
            pass
    if out is None:
        out = _plain_json(_jsonify_for_mcp(value))

    try:
        size = len(json.dumps(out))
    except (TypeError, ValueError):
        return _summarize_for_history(value)
    if size <= cap:
        return out
    if isinstance(value, str):
        return {"type": "str", "len": len(value), "text": value[:cap], "truncated": True}
    summary = _summarize_for_history(value)
    if not isinstance(summary, dict):
        summary = {"type": type(value).__name__}
    return {**summary, "json_size": size, "truncated": True}


def _figure_for_mcp(fig):
    """A Plotly figure as an agent reads it: data and layout, minus the theme.

    ``to_dict()`` embeds the fully resolved ``layout.template`` -- every
    colorscale, font and axis default -- which on a simple chart is ~98% of
    the payload and tells an agent nothing (#305). Name the template when it
    is a registered one (``"plotly"``, ``"plotly_white"``, ...) and drop it
    otherwise. The browser still renders the themed figure.

    The payload leads with ``"type": "Figure"``, the token the summary uses,
    so an agent recognizes a figure the same way whatever its size and
    whichever tool returned it (#410, as #399 did for DataFrame). Drop that
    key before rebuilding a ``go.Figure`` from the payload.
    """
    out = _plain_json(fig.to_dict())
    layout = out.get("layout")
    if isinstance(layout, dict) and "template" in layout:
        name = None
        try:
            import plotly.io as pio
            tpl = fig.layout.template
            default = pio.templates.default
            names = ([default] if isinstance(default, str) else []) + list(pio.templates)
            for n in names:
                if tpl == pio.templates[n]:
                    name = n
                    break
        except Exception:        # noqa: BLE001
            pass
        if name:
            layout["template"] = name
        else:
            del layout["template"]
    return {"type": "Figure", **out}


# Largest image (base64 characters) handed to an agent as an image block;
# past it the image is downscaled to fit (#483).
MCP_IMAGE_CAP = 4_000_000

# Longest side of a downscaled image: what vision models resize to anyway.
MCP_IMAGE_MAX_SIDE = 1568

_MCP_LIMIT_TEXT = "the MCP image size limit (about 3 MB)"


def _image_for_mcp(value):
    """``(base64, mime)`` for an image output an agent can look at, else None.

    Covers what an ``Image`` output renders: a PIL image, a matplotlib figure,
    or a ``data:image/...;base64,`` string (#312).
    """
    found = _image_for_mcp_detail(value)
    if found is None or found[0] is None:
        return None
    return found[0], found[1]


def _image_for_mcp_detail(value):
    """``(base64, mime, note)`` for an image output, or None if it isn't one.

    ``base64`` is None when nothing can be attached; ``note`` then says why.
    An image over ``MCP_IMAGE_CAP`` is sent downscaled, and ``note`` says so
    (#483). Otherwise ``note`` is None.
    """
    url = None
    try:
        if isinstance(value, PIL.Image.Image):
            url = _pil_to_b64(value)
        elif isinstance(value, mpl.figure.Figure):
            url = _mpl_to_b64(value)
        elif isinstance(value, str) and value.startswith("data:image/") and ";base64," in value:
            url = value
        else:
            return None
    except Exception as exc:     # noqa: BLE001 - say why, don't fail the run
        return None, None, f"not attached: the image could not be rendered ({type(exc).__name__}: {exc})"
    header, b64 = url.split(",", 1)
    mime = header.split(":", 1)[1].split(";", 1)[0]
    if len(b64) <= MCP_IMAGE_CAP:
        return b64, mime, None
    return _downscale_for_mcp(value if isinstance(value, PIL.Image.Image) else b64)


def _downscale_for_mcp(source):
    """Fit an oversized image under ``MCP_IMAGE_CAP``: ``(b64, mime, note)``."""
    try:
        img = source if isinstance(source, PIL.Image.Image) else PIL.Image.open(BytesIO(base64.b64decode(source)))
        img.load()
        size = "%dx%d" % img.size
        small = img.copy()
        small.thumbnail((MCP_IMAGE_MAX_SIDE, MCP_IMAGE_MAX_SIDE))
        b64 = _pil_to_b64(small).split(",", 1)[1]
        mime, kind = "image/png", ""
        if len(b64) > MCP_IMAGE_CAP:
            # A photo-like image is still too big as PNG: JPEG it.
            flat = _png_storable(small) if small.mode not in ("RGB", "L", "RGBA", "LA", "P", "1") else small
            if flat.mode in ("RGBA", "LA", "P"):
                flat = flat.convert("RGBA")
                bg = PIL.Image.new("RGB", flat.size, "white")
                bg.paste(flat, mask=flat.getchannel("A"))
                flat = bg
            elif flat.mode != "RGB":
                flat = flat.convert("RGB")
            buf = BytesIO()
            flat.save(buf, format="JPEG", quality=85)
            b64 = base64.b64encode(buf.getvalue()).decode("ascii")
            mime, kind = "image/jpeg", " as JPEG"
        if len(b64) > MCP_IMAGE_CAP:
            raise ValueError("still too large after downscaling")
    except Exception:            # noqa: BLE001 - e.g. an SVG data URL
        return None, None, f"not attached: over {_MCP_LIMIT_TEXT}"
    note = ("attached as an image content block, downscaled from %s to %dx%d%s "
            "to fit %s" % (size, small.size[0], small.size[1], kind, _MCP_LIMIT_TEXT))
    return b64, mime, note


# The React major each dash-mantine-components major needs at least. DMC 3
# aborts the render on React 18: the page comes up blank and the server logs
# nothing (#318, #320).
_DMC_MIN_REACT = {3: 19}


def _served_react_version():
    """The React version Dash will serve, e.g. ``"18.3.1"``, or None."""
    try:
        from dash import _dash_renderer
        deps = repr(_dash_renderer._js_dist_dependencies)
    except Exception:            # noqa: BLE001 - a private API; may move
        return None
    m = re.search(r"react@(\d+\.\d+\.\d+)", deps)
    return m.group(1) if m else None


def react_mismatch():
    """Why the installed DMC can't render on the React Dash serves, or None.

    A version check, no browser: it catches the blank-page class of #318
    before the server starts.
    """
    try:
        dmc_version = dmc.__version__
        dmc_major = int(dmc_version.split(".")[0])
    except Exception:            # noqa: BLE001
        return None
    need = max((r for d, r in _DMC_MIN_REACT.items() if dmc_major >= d), default=None)
    served = _served_react_version()
    if need is None or served is None or int(served.split(".")[0]) >= need:
        return None
    try:
        from dash import _dash_renderer
        offered = sorted(
            v for v in _dash_renderer._available_react_versions
            if int(v.split(".")[0]) >= need
        )
    except Exception:            # noqa: BLE001
        offered = []
    if offered:
        opt_in = (
            f"or serve React {offered[-1]} by calling "
            f"dash._dash_renderer._set_react_version({offered[-1]!r}) before "
            "building the app"
        )
    else:
        opt_in = f"or upgrade to a Dash that can serve React {need}"
    return (
        f"dash-mantine-components {dmc_version} needs React {need}, but Dash "
        f"{dash.__version__} serves React {served}, so the web UI will render "
        f"a blank page. Install 'dash-mantine-components<{min(_DMC_MIN_REACT)}' "
        f"(what fast-dash supports), {opt_in}."
    )


NO_SOCKET_MESSAGE = (
    "The browser has no socket.io connection, so {what} cannot stream. This "
    "happens under a plain 'gunicorn app:server' deploy: gunicorn's default "
    "sync worker cannot serve socket.io. Build the app with backend='fastapi' "
    "and serve it with 'uvicorn app:server' (pip install 'fast-dash[fastapi]'), "
    "or run gunicorn with a single gevent worker (-k gevent). See "
    "'Streaming and chat apps' in the deployment guide."
)

_warned_no_socket = False


def _warn_no_socket():
    """Warn once per process that streaming fell back to the final output (#333)."""
    global _warned_no_socket
    if _warned_no_socket:
        return
    _warned_no_socket = True
    warnings.warn(
        NO_SOCKET_MESSAGE.format(what="streamed updates")
        + " Showing each Run's final output only.",
        RuntimeWarning,
        stacklevel=2,
    )


def _warn_on_react_mismatch():
    """Warn once per build when the web UI would render blank (#320)."""
    problem = react_mismatch()
    if problem:
        warnings.warn(problem, stacklevel=3)


def _summarize_for_history(value):
    """Compact summary of a value, suitable for the `state.history` deque.

    Drops large payloads (DataFrames, data URLs, bytes) down to their
    shape/size/hash. Scalars and short collections pass through.
    """
    import hashlib

    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        if value.startswith("data:") and ";base64," in value:
            header, b64 = value.split(",", 1)
            mime = header.split(":", 1)[1].split(";", 1)[0]
            digest = hashlib.sha1(b64.encode("ascii")).hexdigest()[:8]
            return {"type": "data_url", "mime": mime, "size_b64": len(b64), "sha1": digest}
        if len(value) > 200:
            return {"type": "str", "len": len(value), "preview": value[:80] + "..."}
        return value
    if isinstance(value, (bytes, bytearray)):
        return {
            "type": "bytes",
            "size": len(value),
            "sha1": hashlib.sha1(bytes(value)).hexdigest()[:8],
        }
    # A short collection is the output itself (a list return is one value an
    # agent needs to read, #237); only a large one collapses to its length.
    if isinstance(value, (list, tuple)):
        if len(value) <= 50:
            return [_summarize_for_history(v) for v in value]
        return {"type": "list", "len": len(value)}
    if isinstance(value, dict):
        if len(value) <= 50:
            return {str(k): _summarize_for_history(v) for k, v in value.items()}
        return {"type": "dict", "len": len(value)}

    try:
        import plotly.graph_objects as go
        if isinstance(value, go.Figure):
            return {
                "type": "Figure",
                "n_traces": len(value.data) if value.data else 0,
                "layout_title": (
                    value.layout.title.text
                    if value.layout and value.layout.title
                    else None
                ),
            }
    except Exception:
        pass

    try:
        import pandas as pd
        if isinstance(value, (pd.DataFrame, pd.Series)):
            value = _with_index(value)                           # #477
            return {
                "type": "DataFrame",
                "shape": list(value.shape),
                "columns": list(map(str, value.columns[:10])),
            }
    except Exception:
        pass

    try:
        import PIL.Image
        if isinstance(value, PIL.Image.Image):
            return {"type": "Image", "mode": value.mode, "size": list(value.size)}
    except Exception:
        pass

    try:
        # A matplotlib figure is rendered as an <Img>, exactly like a PIL image
        # (_transform_mapper sends it through _mpl_to_b64), so summarize it in
        # that same "Image" shape. Without a branch it fell through to the
        # generic {"type": <__name__>, "repr": ...} -- and matplotlib's class is
        # *also* named "Figure", so the summary collided with the Plotly one
        # while carrying none of its n_traces/layout_title keys, breaking agent
        # code that branches on type == "Figure". (issue #167)
        if isinstance(value, mpl.figure.Figure):
            width, height = value.get_size_inches() * value.dpi
            summary = {
                "type": "Image",
                "size": [int(width), int(height)],
                "n_axes": len(value.axes),
            }
            title = value.get_suptitle() if hasattr(value, "get_suptitle") else ""
            if not title and value.axes:
                title = value.axes[0].get_title()
            if title:
                summary["title"] = title
            return summary
    except Exception:
        pass

    return {"type": type(value).__name__, "repr": repr(value)[:120]}


# Fast Dash app utilities
# What a PasswordInput carries instead of a construction-time secret (and what
# the MCP contract reports for it). Seeing it come back from the browser or an
# agent means "the default, unchanged".
SECRET_MASK = "********"


def _is_secret_component(comp):
    return type(getattr(comp, "component", comp)).__name__ == "PasswordInput"


def _conceal_secret_default(comp):
    """Keep a PasswordInput's default out of the served layout (issue #224).

    Whatever sits in ``app.layout`` is public: Dash's native MCP surface
    (``dash://layout`` / ``get_dash_component``) serializes it for any agent,
    and ``/_dash-layout`` sends it to every browser. A default secret (an API key
    pre-filled from config) therefore leaked in plaintext however carefully the
    Fast Dash tools masked it. The real value is kept on the component, which
    Dash never serializes, and the widget shows only the mask;
    ``_reveal_secret`` swaps it back at the callback boundary.
    """
    if not _is_secret_component(comp):
        return comp
    prop = getattr(comp, "component_property", "value")
    value = getattr(comp, prop, None)
    if isinstance(value, str) and value and value != SECRET_MASK:
        comp._secret_default = value
        setattr(comp, prop, SECRET_MASK)
    return comp


def _reveal_secret(value, comp):
    """Map the mask back to the concealed default before the callback runs.

    Only the untouched mask is swapped: a value the user typed, or an empty
    field they cleared on purpose, reaches the callback as-is.
    """
    secret = getattr(comp, "_secret_default", None)
    if secret is not None and value == SECRET_MASK:
        return secret
    return value


def _assign_ids_to_inputs(inputs, callback_fn, prefix=""):
    """
    Modify the 'id' property of inputs.
    """
    if not isinstance(inputs, list):
        inputs = [inputs]

    inputs_with_ids = []

    for input_, parameter_name in zip(
        inputs, _get_input_names_from_callback_fn(callback_fn)
    ):
        input_.id = f"{prefix}{parameter_name}"
        inputs_with_ids.append(_conceal_secret_default(copy.deepcopy(input_)))

    return inputs_with_ids


def _make_input_groups(inputs_with_ids, update_live, prefix="", show_submit=True, can_stop=False):
    input_groups = []

    for idx, input_ in enumerate(inputs_with_ids):
        label = (
            f"{input_.id}"
            if (not hasattr(input_, "label_") or input_.label_ is None)
            else input_.label_
        )
        # Strip the prefix from the label display
        display_label = label
        if prefix and display_label.startswith(prefix):
            display_label = display_label[len(prefix):]
        display_label = display_label.replace("_", " ").title()

        ack_component = (
            Fastify(component=html.Div(), component_property="children")
            if (not hasattr(input_, "ack") or input_.ack is None)
            else input_.ack
        )
        ack_component.id = f"{input_.id}_ack"

        input_.ack = ack_component

        group_children = [
            dmc.Text(display_label, size="sm", fw=500, className="fd-input-label"),
        ]
        # Help caption from the callback's docstring (the schema knows more than
        # the label shows).
        help_text = getattr(input_, "help_", None)
        if help_text:
            group_children.append(
                dmc.Text(help_text, size="xs", c="dimmed",
                         className="fd-input-help")
            )
        group_children += [input_, ack_component]

        input_groups.append(
            dmc.Stack(
                group_children,
                gap=4,
                className="fd-input-group",
            )
        )

    if show_submit:
        # A `yield`ing callback can be stopped mid-run (#507): Stop sits next to
        # Run and only one of them is visible at a time, swapped by the run's
        # `running` bracket. A callback that does not yield cannot be
        # interrupted, so it gets no Stop button at all.
        buttons = [
            dmc.Button(
                "Run",
                id=f"{prefix}submit_inputs",
                n_clicks=0,
                fullWidth=True,
                leftSection=DashIconify(icon="tabler:player-play-filled", width=16),
            ),
        ]
        if can_stop:
            buttons += [
                dmc.Button(
                    "Stop",
                    id=f"{prefix}stop_inputs",
                    n_clicks=0,
                    fullWidth=True,
                    color="red",
                    style={"display": "none"},
                    leftSection=DashIconify(
                        icon="tabler:player-stop-filled", width=16
                    ),
                ),
                html.Div(id=f"{prefix}stop_ack", style={"display": "none"}),
            ]

        button_row = html.Div(
            buttons,
            style={"paddingTop": "8px"}
            if update_live is False
            else {"display": "none"},
        )

        input_groups.append(button_row)

    return input_groups


# Output utils
def _assign_ids_to_outputs(outputs, callback_fn, prefix=""):
    """
    Modify the 'id' property of outputs.
    """
    if not isinstance(outputs, list):
        outputs = [outputs]

    inferred = _infer_variable_names(callback_fn, upper_case=False)
    if not inferred or len(inferred) != len(outputs):
        inferred = [f"output_{i + 1}" for i in range(len(outputs))]

    outputs_with_ids = []

    for output_, output_name in zip(outputs, inferred):
        output_.id = f"{prefix}output_{output_name}"
        outputs_with_ids.append(copy.deepcopy(output_))

    return outputs_with_ids


def _make_output_groups(outputs, update_live, prefix=""):
    output_groups = []
    # A single-output app doesn't need a card title (the chart/table title
    # already says what it is); only label cards when there are several.
    single_output = len(outputs) == 1

    for idx, output_ in enumerate(outputs):
        label = f"Output {idx + 1}" if output_.label_ is None else output_.label_
        # Strip the prefix from the label display
        if prefix and label.startswith(prefix):
            label = label[len(prefix):]
        label = label.replace("_", " ").title()
        card_children = []
        if not single_output:
            card_children.append(
                # Header strip with the output's title.
                html.Div(
                    dmc.Text(label, size="sm", fw=600),
                    className="fd-output-header",
                )
            )
        card_children.append(
                    # Body: the output, with an empty-state hint layered behind.
                    html.Div(
                        [
                            html.Div(
                                dmc.Stack(
                                    [
                                        DashIconify(
                                            icon="ph:chart-line-duotone",
                                            width=32,
                                            className="fd-output-placeholder-icon",
                                        ),
                                        dmc.Text("Run to see results", size="sm"),
                                    ],
                                    align="center",
                                    gap=6,
                                ),
                                className="fd-output-placeholder",
                            ),
                            # Skeleton shimmer shown while a run is in flight
                            # (toggled by the .fd-loading class on the output col).
                            html.Div(
                                [
                                    html.Div(className="fd-skeleton-bar",
                                             style={"width": "60%"}),
                                    html.Div(className="fd-skeleton-bar",
                                             style={"width": "85%"}),
                                    html.Div(className="fd-skeleton-block"),
                                ],
                                className="fd-output-skeleton",
                            ),
                            html.Div(output_, className="fd-output-content"),
                        ],
                        className="fd-output-body",
                    )
        )
        output_groups.append(
            dmc.Paper(
                card_children,
                p=0,
                radius="md",
                withBorder=True,
                className="fd-output-card",
                style={
                    "width": "100%",
                    "display": "flex",
                    "flexDirection": "column",
                    "flex": "1",
                    "overflow": "hidden",
                },
            )
        )

    button_row = html.Div(
        [
            dmc.Button(
                "Clear",
                variant="outline",
                id=f"{prefix}reset_inputs",
                n_clicks=0,
                size="compact-sm",
            )
        ],
        style={"paddingTop": "8px"}
        if update_live is False
        else {"display": "none"},
    )

    output_groups.append(button_row)

    return output_groups


_DOWNLOAD_SHAPES = (
    "A Download output takes dict(content=text_or_bytes, filename='report.csv'), "
    "dcc.send_data_frame(df.to_csv, 'report.csv'), dcc.send_bytes(data, 'report.xlsx'), "
    "dcc.send_file(path), or a pandas DataFrame (saved as data.csv)."
)


def _download_payload(value):
    """Normalize a ``Download`` output to the dict ``dcc.Download`` expects (#480).

    A DataFrame becomes a CSV (index labels included, as in tables), and
    ``bytes`` content is base64-encoded -- left raw, it failed JSON
    serialization with a 500. Anything else raises naming the accepted shapes,
    where it used to show "No download available" with nothing in the log.
    """
    if isinstance(value, pd.DataFrame):
        return {"content": _with_index(value).to_csv(index=False), "filename": "data.csv"}
    if not isinstance(value, dict) or "content" not in value:
        raise TypeError(f"{_DOWNLOAD_SHAPES} Got {type(value).__name__}.")
    content = value["content"]
    if isinstance(content, (bytes, bytearray)):
        value = {**value, "content": base64.b64encode(bytes(content)).decode("ascii"),
                 "base64": True}
    elif isinstance(content, pd.DataFrame):
        value = {**value, "content": _with_index(content).to_csv(index=False)}
    elif not isinstance(content, str):
        raise TypeError(f"{_DOWNLOAD_SHAPES} Got content of type {type(content).__name__}.")
    return value


def _make_download_children(download_dict, component_id):
    """Convert a download dict into a button + hidden dcc.Download pair.

    The button click triggers a clientside callback that copies
    dcc.Store data into dcc.Download, so the browser download only
    fires when the user explicitly clicks.
    """
    if download_dict is None:
        return html.Div("No download available", className="fd-download", style={"color": "#868e96", "fontSize": "13px"})
    download_dict = _download_payload(download_dict)

    filename = download_dict.get("filename", "download.txt")
    store_id = f"{component_id}_download_store"
    download_id = f"{component_id}_download_trigger"
    btn_id = f"{component_id}_download_btn"

    return html.Div([
        dcc.Store(id=store_id, data=download_dict),
        dcc.Download(id=download_id),
        dmc.Button(
            f"Download {filename}",
            id=btn_id,
            leftSection=DashIconify(icon="ic:baseline-download", width=18),
            variant="light",
            size="sm",
            fullWidth=True,
        ),
    ], className="fd-download")


def _text_columns(df):
    """``df`` with text column names; two-level headers become one (#512)."""
    if all(isinstance(c, str) for c in df.columns):
        return df
    out = df.copy()
    out.columns = [
        " ".join(str(p) for p in c if str(p)) if isinstance(c, tuple) else str(c)
        for c in df.columns
    ]
    return out


def _is_json_safe(value):
    """True when Dash can send ``value`` to the page."""
    if value is None or isinstance(value, (str, bool, int, float)):
        return True
    if value is pd.NaT or isinstance(value, datetime.timedelta):
        return False           # without orjson a duration is sent as "P0DT0H1M30S"
    from plotly.io.json import to_json_plotly
    try:
        to_json_plotly([value])
        return True
    except Exception:  # noqa: BLE001 - whatever it raises, it can't be sent
        return False


def _display_safe(df):
    """``df`` with every cell Dash can't send as JSON shown as text (#512).

    ``Period``, ``Interval``, ``Timedelta`` or ``Path`` values made Dash answer
    with a 500 after the run was over, so the page kept its loading overlay and
    showed no error. Missing values stay empty.
    """
    def cell(value):
        if _is_json_safe(value):
            return value
        try:
            if pd.isna(value) is True:
                return None
        except (TypeError, ValueError):
            pass
        return str(value)

    out = df
    for col in df.columns:
        ser = df[col]
        kind = ser.dtype
        if isinstance(kind, pd.CategoricalDtype):          # e.g. pd.cut bins
            kind = kind.categories.dtype
        if (pd.api.types.is_bool_dtype(kind) or pd.api.types.is_datetime64_any_dtype(kind)
                or isinstance(kind, pd.StringDtype)
                or (pd.api.types.is_numeric_dtype(kind)
                    and not pd.api.types.is_complex_dtype(kind))):
            continue
        values = list(ser)
        shown = [cell(v) for v in values]
        if all(a is b for a, b in zip(values, shown)):
            continue
        if out is df:
            out = df.copy()
        out[col] = pd.Series(shown, index=df.index, dtype=object)
    return out


def _unique_columns(df):
    """``df`` with repeated column names made unique (#468).

    ``to_dict(orient="records")`` keeps only the last copy of a repeated name,
    so ``pd.concat([a, b], axis=1)`` on two frames that both have ``id``/``v``
    showed two columns and silently dropped the other two -- the only notice
    was a pandas warning in the server log. Renaming the repeats keeps every
    column, and a table's ``columns`` list then matches its records.
    """
    if df.columns.is_unique:
        return df
    seen = {}
    names = []
    for column in df.columns:
        name = str(column)
        if name not in seen:
            seen[name] = 0
            names.append(column)
            continue
        k = seen[name] + 1
        candidate = f"{name}.{k}"
        while candidate in seen:
            k += 1
            candidate = f"{name}.{k}"
        seen[name] = k
        seen[candidate] = 0
        names.append(candidate)
    out = df.copy()
    out.columns = names
    return out


def _with_index(df):
    """``df`` with a meaningful index moved into leading column(s) (#477).

    ``to_dict(orient="records")`` drops the index, and ``groupby``, ``pivot``,
    ``describe`` and ``value_counts`` put the row labels there -- so a table
    showed numbers with nothing saying which row was which. An unnamed integer
    index (the default, or what filtering and sorting leave) stays hidden.
    """
    if isinstance(df, pd.Series):
        # A single-column groupby returns a Series (#490). Match the string
        # column IDs used by the table even when the Series name is numeric.
        df = df.to_frame(name="value" if df.name is None else str(df.name))
    try:
        df = _unique_columns(_text_columns(df))
        idx = df.index
        if idx.nlevels == 1 and idx.name is None and (
            isinstance(idx, pd.RangeIndex) or pd.api.types.is_integer_dtype(idx.dtype)
        ):
            return _display_safe(df)
        taken = {str(c) for c in df.columns}
        names = []
        for i, n in enumerate(idx.names):
            base = str(n) if n is not None else ("index" if idx.nlevels == 1 else f"level_{i}")
            cand, k = base, 1
            while cand in taken:              # a label that clashes with a column
                cand = f"{base}_index" if k == 1 else f"{base}_index{k}"
                k += 1
            taken.add(cand)
            names.append(cand)
        out = df.copy()
        out.index = out.index.set_names(names)
        return _display_safe(out.reset_index())
    except Exception:  # noqa: BLE001 - never lose the table over its labels
        return df


def _df_records(df):
    """Table rows for display, index included when it carries labels (#477)."""
    return _with_index(df).to_dict(orient="records")


def _as_child_component(value):
    """A renderable component for a rich value headed into a ``children`` slot.

    A callback with no return annotation gets a text output (``H1.children``). A
    Plotly figure put there rendered nothing, a DataFrame became an invalid list
    of dicts, and an image became a data-URL string -- silently, with no error
    (#217). Render each as the component it would have had with an annotation.
    Returns None for anything that is already fine as ``children``.
    """
    try:
        import plotly.graph_objects as go
        if isinstance(value, go.Figure):
            return dcc.Graph(figure=value, style=dict(height="100%", width="100%"))
    except ImportError:
        pass
    if isinstance(value, (pd.DataFrame, pd.Series)):
        value = _with_index(value)                               # #477
        return dash.dash_table.DataTable(
            data=value.to_dict(orient="records"),
            columns=[{"name": str(c), "id": str(c)} for c in value.columns],
            page_size=100,
            style_table={"overflowX": "auto"},
        )
    if isinstance(value, PIL.Image.Image):
        return html.Img(src=_pil_to_b64(value), style={"maxWidth": "100%"})
    if isinstance(value, plt.Figure):
        return html.Img(src=_mpl_to_b64(value), style={"maxWidth": "100%"})
    return None


def _is_plain_child(value):
    """True for what React renders sensibly as ``children`` as it is."""
    if value is None or isinstance(value, (str, Patch)):
        return True
    if isinstance(value, (bool, np.bool_)):
        return False                 # React draws nothing for a boolean
    if isinstance(value, (numbers.Number, np.number)):
        return True
    if isinstance(value, dash.development.base_component.Component):
        return True
    if isinstance(value, (list, tuple)):
        # A list of components (with text between them) is a layout; a list
        # of plain values is data that React would run together.
        return any(isinstance(v, dash.development.base_component.Component) for v in value) and all(
            isinstance(v, (str, numbers.Number, dash.development.base_component.Component)) or v is None
            for v in value)
    return False


def _as_text_child(value):
    """Readable ``children`` for a plain Python value React can't show (#495).

    A list rendered run together (``[3, 14, 15]`` as ``31415``), a boolean or
    a set showed nothing, and a dict crashed the render, all without an
    error. Booleans and sets become their text, a flat list its JSON, and a
    dict or nested list indented JSON in a ``<pre>`` block.
    """
    if _is_plain_child(value):
        return value
    if isinstance(value, (bool, np.bool_, set, frozenset)):
        return str(bool(value) if isinstance(value, np.bool_) else value)
    if isinstance(value, (list, tuple, dict)):
        flat = isinstance(value, (list, tuple)) and all(
            v is None or isinstance(v, (str, numbers.Number, np.generic)) for v in value)
        try:
            text = json.dumps(value, indent=None if flat else 2, default=_json_default)
        except (TypeError, ValueError):
            text = repr(value)
        if flat:
            return text
        return html.Pre(text, className="fd-json-output",
                        style={"whiteSpace": "pre-wrap", "textAlign": "left", "margin": 0,
                               "fontSize": "0.9rem", "fontWeight": 400, "lineHeight": 1.45})
    return str(value)


def _json_default(obj):
    """``json.dumps`` fallback: numpy scalars as numbers, the rest as text."""
    if isinstance(obj, np.generic):
        return obj.item()
    if isinstance(obj, (set, frozenset)):
        return sorted(obj, key=str)
    return str(obj)


def _get_transform_function(output, tag, component_id, counter, partial_update=False, stream=False, component_property=None):
    "Utility for _transform_outputs. Defines the transform function to be applied to a Fast component's property."

    if tag == "Chat":
        chatify_partial = functools.partial(Chatify, component_id=component_id, counter=counter, partial_update=partial_update, stream=stream)
        return chatify_partial

    if tag == "Download":
        return functools.partial(_make_download_children, component_id=component_id)

    if component_property == "children":
        child = _as_child_component(output)
        if child is not None:
            return lambda _value: child
        if not _is_plain_child(output):
            return _as_text_child                                 # #495

    subclass = type(output)
    _transform_mapper = {plt.Figure: _mpl_to_b64,
                         PIL.Image.Image: _pil_to_b64,
                         pd.DataFrame: _df_records,
                         pd.Series: _df_records}

    for class_ in _transform_mapper:
        if issubclass(subclass, class_):
            return _transform_mapper[class_]

    no_transform_fxn = lambda x: x

    return no_transform_fxn


def _transform_outputs(output_states, tags, outputs_with_ids, counter):
    "Transform a finished run's outputs to fit in the desired components"

    transformed = [
        _get_transform_function(o, tag, ot.id, counter, False, ot.stream,
                                getattr(ot, "component_property", None))(o)
        for (o, tag, ot) in zip(output_states, tags, outputs_with_ids)
    ]
    _release_figures(list(output_states))
    return transformed


def _check_return_arity(values, n_outputs, name="callback"):
    """Fail loudly when a callback returns the wrong number of values (#417).

    ``values`` is the result already split the way the app splits it (a tuple
    fans out to one value per output). A mismatch used to be truncated by
    ``zip``: surplus values vanished and missing ones left declared outputs
    unpopulated, with no error in the UI or over MCP.
    """
    n = len(values)
    if n == n_outputs:
        return
    if n_outputs == 1:
        raise ValueError(
            f"`{name}` returned a tuple of {n} values, but the app has 1 output. "
            f"To show each value in its own output, annotate the return type, "
            f"e.g. `-> (str, int)`. To show the tuple as one value, return a list."
        )
    raise ValueError(
        f"`{name}` returned {n} value(s), but the app has {n_outputs} outputs. "
        f"Return exactly {n_outputs} values as a tuple, or change the return "
        f"annotation (or outputs=) to match."
    )


def _warn_unannotated_tuple_return(fn, n_outputs):
    """Warn at construction when a one-output callback returns a tuple (#417).

    A tuple fans out one value per output, so with one output ``return a, b``
    fails on every run. That holds with no return annotation and with a
    single-output one such as ``-> str`` alike (#452). Only fires when the
    function's last ``return`` is a literal tuple, so ``return result`` never
    warns.
    """
    if n_outputs != 1:
        return
    names = _infer_variable_names(fn)
    if not names or len(names) < 2:
        return
    name = getattr(fn, "__name__", "callback")
    annotation = inspect.signature(fn).return_annotation
    if annotation is inspect.Signature.empty:
        why = "has no return annotation"
    else:
        shown = getattr(annotation, "__name__", None) or str(annotation)
        why = f"is annotated `-> {shown}`, a single output"
    warnings.warn(
        f"`{name}` returns {len(names)} values but {why}, so Fast Dash built "
        f"1 output and every run will fail. Annotate the return type, e.g. "
        f"`-> (str, int)`, or pass outputs= with {len(names)} components.",
        UserWarning,
        stacklevel=4,
    )


def _coerce_enum(value, component):
    """Map a Select's option string back to the Enum member (issue #181).

    A widget can only carry the stringified option, but typing a parameter as an
    ``enum.Enum`` is exactly how you ask to receive the *member* -- so handing
    the callback ``"red"`` made ``.value``/``.name`` raise and, worse, made
    ``color is Color.RED`` quietly never match. The class is stashed on the
    component when the dropdown is built.
    """
    enum_class = getattr(component, "enum_class", None)
    if enum_class is None or isinstance(value, enum_class):
        return value
    for member in enum_class:
        if value == member or str(member.value) == str(value):
            return member
    return value                      # unknown option: hand it back untouched


def _coerce_literal(value, component):
    """Map a Select's option string back to the Literal member (issue #235).

    A widget can only carry the stringified option, but typing a parameter as
    ``Literal[...]`` is exactly how you ask to receive the *member* -- so
    handing the callback ``"2"`` made an ``int`` hint receive a ``str`` and
    made the MCP and UI drive paths disagree. The members are stashed on the
    component when the dropdown is built.
    """
    options = getattr(component, "literal_options", None)
    if not options:
        return value
    for member in options:
        if value is member or (type(value) is type(member) and value == member):
            return member
    for member in options:
        if str(member) == str(value):
            return member
    return value                      # unknown option: hand it back untouched


def _emptied_number(value, component):
    """What an emptied number field means: Mantine reports it as ``""`` (#513).

    None for an ``Optional`` input, else the parameter's default, else None,
    which the required-input check then names.
    """
    if value != "" or not isinstance(value, str):
        return value
    if getattr(component, "_type", None) != "NumberInput":
        return value
    if getattr(component, "nullable_", False):
        return None
    default = getattr(component, "value", None)
    return None if default == "" else default


def _restore_assumed_default(value, component):
    """The declared default itself while its text box is untouched (#468).

    A hint with no widget (``datetime.time``, ``Decimal``, ``tuple``) shows its
    default as text. Left alone, the callback gets the object it declared.
    """
    default = getattr(component, "assumed_default", None)
    if default is not None and isinstance(value, str) and value == str(default):
        return default
    return value


def _sequence_for_widget(value, component):
    """A multi-select's values as the text its options carry (#514)."""
    if getattr(component, "sequence_options", None) and isinstance(value, (list, tuple)):
        return [v if isinstance(v, str) else str(v) for v in value]
    return value


def _coerce_sequence(value, component):
    """Map a multi-select's option strings back to the list's own values (#514).

    A multi-select can only carry strings, so a ``list = [1, 2, 3]`` default is
    shown as text; the values are stashed on the component when it is built.
    """
    options = getattr(component, "sequence_options", None)
    if not options or not isinstance(value, (list, tuple)):
        return value
    by_text = {str(o): o for o in options}
    return [by_text.get(v, v) if isinstance(v, str) else v for v in value]


def _coerce_date(value, tag):
    """Parse a picker's ISO string into date/datetime (issue #182).

    The untouched default arrives as a real ``datetime.date`` while a *set*
    value arrives as ``"2025-12-25"``, so an app worked until someone touched
    the picker and then crashed on ``.isoformat()``/``.year``. Normalize both
    paths to the type the hint promises.
    """
    if not isinstance(value, str):
        return value                  # already a date/datetime -- leave it
    text = value.strip()
    if not text:
        return value
    try:
        if tag == "Timestamp":
            return datetime.datetime.fromisoformat(text)
        # A date picker may still hand back a full ISO timestamp; keep the date.
        try:
            return datetime.date.fromisoformat(text)
        except ValueError:
            return datetime.datetime.fromisoformat(text).date()
    except (ValueError, TypeError):
        return value                  # unparseable: don't mangle the input


def _coerce_dict(value, component):
    """Selected keys -> the matching sub-dict of the ``dict`` default (#231).

    A ``dict`` hint renders a multi-select of the default's keys, but the widget
    can only carry the key strings -- so the callback, typed ``dict``, received a
    list. Map the selection back onto the default's (original, possibly non-str)
    keys and values.
    """
    mapping = getattr(component, "dict_default", None)
    if mapping is None or not isinstance(value, (list, tuple)):
        return value
    by_str = {str(k): k for k in mapping}
    return {by_str[v]: mapping[by_str[v]] for v in value if v in by_str}


def _transform_inputs(inputs, tags, components=None):
    """Transform inputs to fit in the desired components.

    ``components`` (the ``inputs_with_ids`` aligned to ``inputs``) is optional so
    older call sites keep working, but without it Enum inputs can't be mapped
    back to their member -- the Enum class lives on the component.
    """
    comps = list(components) if components else []
    transformed_inputs = []
    for i, (inp, tag) in enumerate(zip(inputs, tags)):
        comp = comps[i] if i < len(comps) else None
        inp = _reveal_secret(inp, comp)
        inp = _emptied_number(inp, comp)
        inp = _restore_assumed_default(inp, comp)
        if inp is None:
            transformed_inputs.append(inp)

        elif tag == "Image":
            transformed_inputs.append(_b64_to_pil(inp))

        elif tag == "DataFrame":                                    # #466
            transformed_inputs.append(_csv_uri_to_df(inp, getattr(comp, "id", None)))

        elif tag == "Enum":
            transformed_inputs.append(_coerce_enum(inp, comp))

        elif tag in ("Literal", "Annotated"):
            transformed_inputs.append(_coerce_literal(inp, comp))

        elif tag == "Dictionary":
            transformed_inputs.append(_coerce_dict(inp, comp))

        elif tag == "Sequence":
            transformed_inputs.append(_coerce_sequence(inp, comp))

        elif tag in ("Date", "Timestamp"):
            transformed_inputs.append(_coerce_date(inp, tag))

        else:
            transformed_inputs.append(inp)

    return transformed_inputs


class MissingInputError(ValueError):
    """A required input -- no default, and a hint that doesn't allow None --
    was left empty. Raised before the callback runs, so the user sees which
    input to fill instead of an error from inside their own code (#463)."""


_VAR_KINDS = (inspect.Parameter.VAR_POSITIONAL, inspect.Parameter.VAR_KEYWORD)


def _plain_callable(fn, keep_varargs=False):
    """``fn`` as a plain function a form can be built from (#468).

    A ``functools.partial`` or an object with ``__call__`` has no ``__name__``
    (FastDash failed with an AttributeError), and ``*args`` / ``**kwargs``
    became "Args" / "Kwargs" text boxes. Those get a wrapper with a name,
    resolved hints and only the parameters a form can fill. Anything else,
    including agents and graphs (which have ``invoke``), comes back as is.

    With ``keep_varargs`` (explicit ``inputs=`` may feed ``*args`` /
    ``**kwargs``), variadic parameters stay and are passed straight through.
    """
    if inspect.isfunction(fn) or inspect.ismethod(fn):
        if keep_varargs:
            return fn
        try:
            sig = inspect.signature(fn)
        except (TypeError, ValueError):
            return fn
        if not any(p.kind in _VAR_KINDS for p in sig.parameters.values()):
            return fn
        hint_src, name, doc = fn, fn.__name__, fn.__doc__
    elif isinstance(fn, functools.partial):
        inner = fn.func
        while isinstance(inner, functools.partial):
            inner = inner.func
        name = getattr(inner, "__name__", type(inner).__name__)
        hint_src, doc = inner, inner.__doc__
        if not (inspect.isfunction(inner) or inspect.ismethod(inner)):
            hint_src = type(inner).__call__
    elif (callable(fn) and not isinstance(fn, type) and not hasattr(fn, "__name__")
          and not hasattr(fn, "invoke")):
        name, doc, hint_src = type(fn).__name__, type(fn).__doc__, type(fn).__call__
    else:
        return fn
    try:
        sig = inspect.signature(fn)
    except (TypeError, ValueError):
        return fn
    try:
        import typing
        hints = typing.get_type_hints(hint_src, include_extras=True)
    except Exception:            # noqa: BLE001 - unresolvable hints: keep raw ones
        hints = {}
    params = [p.replace(annotation=hints.get(p.name, p.annotation))
              for p in sig.parameters.values()
              if keep_varargs or p.kind not in _VAR_KINDS]
    ret = hints.get("return", sig.return_annotation)
    new_sig = sig.replace(parameters=params, return_annotation=ret)
    positional = (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)

    def wrapper(*args, **kwargs):
        if keep_varargs:
            return fn(*args, **kwargs)
        bound = new_sig.bind(*args, **kwargs)
        bound.apply_defaults()
        pos = [bound.arguments[p.name] for p in params if p.kind in positional]
        kw = {p.name: bound.arguments[p.name] for p in params if p.kind not in positional}
        return fn(*pos, **kw)

    wrapper.__name__ = wrapper.__qualname__ = name
    wrapper.__doc__ = doc
    wrapper.__module__ = getattr(hint_src, "__module__", None) or wrapper.__module__
    wrapper.__signature__ = new_sig
    annotations = {p.name: p.annotation for p in params
                   if p.annotation is not inspect.Parameter.empty and not isinstance(p.annotation, str)}
    if ret is not inspect.Signature.empty and not isinstance(ret, str):
        annotations["return"] = ret
    wrapper.__annotations__ = annotations
    wrapper._fastdash_wrapped = fn
    return wrapper


def _accepts_none(fn, param):
    """True when ``param``'s hint allows None: ``Optional[T]``, ``T | None``."""
    import typing
    import types as _types

    ann = param.annotation
    try:
        ann = typing.get_type_hints(fn, include_extras=True).get(param.name, ann)
    except Exception:  # noqa: BLE001 - unresolvable hints: fall back to raw
        pass
    if ann is inspect.Parameter.empty:
        return False
    if isinstance(ann, str):              # an unresolved forward reference
        return bool(re.search(r"\bOptional\[|(^|\|)\s*None\s*(\||$)|\bNone\b\s*\]", ann))
    if ann is None or ann is type(None):
        return True
    if hasattr(ann, "__metadata__"):      # Annotated[T, ...]
        ann = typing.get_args(ann)[0]
    origin = typing.get_origin(ann)
    if origin is typing.Union or (hasattr(_types, "UnionType") and origin is _types.UnionType):
        return type(None) in typing.get_args(ann)
    return False


def _is_required_param(fn, param):
    """No default, not *args/**kwargs, and the hint doesn't accept None."""
    return (
        param.default is inspect.Parameter.empty
        and param.kind not in (param.VAR_POSITIONAL, param.VAR_KEYWORD)
        and not _accepts_none(fn, param)
    )


def _input_display_label(name, comp=None, prefix=""):
    """The label the form shows for an input (see ``_make_input_groups``)."""
    label = getattr(comp, "label_", None) or getattr(comp, "id", None) or name
    if prefix and label.startswith(prefix):
        label = label[len(prefix):]
    return label.replace("_", " ").title()


def _missing_input_message(labels):
    if len(labels) == 1:
        return f"{labels[0]} is required."
    return f"{', '.join(labels[:-1])} and {labels[-1]} are required."


def _check_required_inputs(fn, values, comps=None, prefix="", names=None):
    """Raise ``MissingInputError`` when a required input's value is None.

    ``values`` lines up with ``names`` (default: ``fn``'s parameters in order),
    and ``comps`` with both, for the form labels (#463).
    """
    try:
        params = inspect.signature(fn).parameters
    except (TypeError, ValueError):
        return
    if names is None:
        names = [n for n, p in params.items()
                 if p.kind not in (p.VAR_POSITIONAL, p.VAR_KEYWORD)]
    comps = list(comps or [])
    labels = []
    for i, (name, value) in enumerate(zip(names, values)):
        p = params.get(name)
        if value is None and p is not None and _is_required_param(fn, p):
            labels.append(_input_display_label(
                name, comps[i] if i < len(comps) else None, prefix))
        elif (isinstance(value, (list, tuple)) and None in value and p is not None
              and getattr(comps[i] if i < len(comps) else None, "type", None) == "range"
              and not _accepts_none(fn, p)):
            # A DateRange with only its first date picked is [start, None] (#468).
            label = _input_display_label(name, comps[i], prefix)
            raise MissingInputError(f"{label} needs both a start and an end date.")
    if labels:
        raise MissingInputError(_missing_input_message(labels))


def _stopped_notification():
    """The notice a Run shows when the Stop button ended it (#507)."""
    return [dict(
        title="Stopped",
        id="show-notify",
        action="show",
        color="yellow",
        message="Run stopped. The output above is what it had produced.",
        icon=DashIconify(icon="tabler:player-stop-filled"),
        autoClose=6000,
    )]


def _error_notification(exc):
    """The red notification for an exception raised during a Run."""
    if isinstance(exc, MissingInputError):
        return _get_error_notification_component(
            str(exc), title="Missing input", friendly=False)
    return _get_error_notification_component(str(exc))


def _friendly_error_message(error_text):
    """Translate common Python errors into beginner-friendly messages."""
    lower = error_text.lower()

    # Type mismatch: function returned wrong number of values
    if "not enough values to unpack" in lower or "too many values to unpack" in lower:
        return "Your function returned a different number of values than expected. Check that the number of return values matches the number of output components."

    # Missing return
    if "'nonetype' object is not" in lower and ("subscriptable" in lower or "iterable" in lower):
        return "Your function returned None. Make sure it has a return statement that produces the expected output."

    # Wrong number of arguments
    if "argument" in lower and ("takes" in lower or "missing" in lower or "unexpected keyword" in lower):
        return f"Function argument mismatch. {error_text}"

    # Type errors (general)
    if "typeerror" in lower and "unsupported operand" in lower:
        return f"Type mismatch in a calculation. Check that your inputs have the correct type. Details: {error_text}"

    # Key errors
    if "keyerror" in lower:
        return f"A dictionary key was not found. Details: {error_text}"

    # Value errors
    if "valueerror" in lower and "could not convert" in lower:
        return f"A value couldn't be converted to the expected type. Check your input formats. Details: {error_text}"

    # Division by zero
    if "division by zero" in lower or "zerodivisionerror" in lower:
        return "Division by zero occurred. Check that your divisor inputs are not zero."

    # Index errors
    if "index out of range" in lower or "indexerror" in lower:
        return f"A list index was out of range. Details: {error_text}"

    # JSON / serialization errors
    if "is not json serializable" in lower:
        return f"A return value can't be displayed. Make sure your function returns standard Python types (strings, numbers, lists, dicts). Details: {error_text}"

    # Timeout
    if "timeout" in lower or "timed out" in lower:
        return "The operation timed out. Try with smaller inputs or check your network connection."

    # Chat component format
    if "chat component requires" in lower:
        return error_text  # Already a friendly message

    # Common attribute errors
    if "has no attribute" in lower:
        return f"A component or object is missing an expected attribute. Details: {error_text}"

    # File not found
    if "no such file or directory" in lower or "filenotfounderror" in lower:
        return f"A file could not be found. Details: {error_text}"

    # Permission errors
    if "permission denied" in lower or "permissionerror" in lower:
        return f"Permission denied when accessing a resource. Details: {error_text}"

    # Import errors
    if "no module named" in lower:
        module = error_text.split("'")[1] if "'" in error_text else "unknown"
        return f"Missing dependency: '{module}'. Install it with: pip install {module}"

    # Connection errors
    if "connectionerror" in lower or "connection refused" in lower or "urlopen error" in lower:
        return f"A network connection failed. Check your internet connection or the service URL. Details: {error_text}"

    # Memory errors
    if "memoryerror" in lower:
        return "The operation ran out of memory. Try with smaller inputs or data."

    # Fallback: capitalize the first letter only. str.capitalize() lowercased
    # the rest, mangling code in the message ("DataFrame" -> "dataframe").
    return error_text[:1].upper() + error_text[1:] if error_text else "An unexpected error occurred."


def _get_error_notification_component(error_text, title="Something went wrong",
                                      friendly=True):
    return [dict(
        title=title,
        id="show-notify",
        action="show",
        color="red",
        message=_friendly_error_message(error_text) if friendly else error_text,
        icon=DashIconify(icon="bxs:error"),
        autoClose=8000,
    )]


def _clean_text(string, upper_case=False):
    # Use regular expression to replace non-alphanumeric characters with underscores
    pattern_non_alpha_numeric = r"\W"  # \W matches any non-alphanumeric character
    replacement_non_alpha_numeric = "_"
    string = re.sub(pattern_non_alpha_numeric, replacement_non_alpha_numeric, string)

    # Use regular expression to remove consecutive underscores and boundary underscores
    pattern_consecutive_underscores = r"(^_+)|(_{2,})|(_+$)"
    replacement_consecutive_underscores = ""
    string = re.sub(
        pattern_consecutive_underscores, replacement_consecutive_underscores, string
    )

    if upper_case:
        return string.upper()
    
    return string


def _infer_variable_names(func, upper_case=False):
    try:
        s = inspect.getsource(func)
    except OSError:
        try:
            import dill.source
            s = dill.source.getsource(func)
        except OSError:
            return None

    return _names_from_return(s, upper_case=upper_case)


async def _drain_async_result(result, push=None, stop=None):
    """Await a coroutine/awaitable and drain any async generator to completion.

    ``stop`` is asked before each next value; see ``_drain_generator``.
    """
    if inspect.isawaitable(result):
        result = await result
    if inspect.isasyncgen(result):
        last = None
        try:
            async for last in result:
                if push is not None:
                    push(last)
                if stop is not None and stop():
                    break
        finally:
            await result.aclose()
        return last
    return result


_ASYNC_LOOP_LOCK = threading.Lock()
_ASYNC_LOOP = None
_ASYNC_LOOP_THREAD = None
_ASYNC_TASKS = set()


def _get_async_loop():
    """Return a long-lived daemon event loop shared by async callbacks.

    Running every async callback on one loop keeps clients that bind to the
    loop on first use (such as ``httpx.AsyncClient`` or LLM SDK clients) alive
    across repeated Runs instead of failing with ``Event loop is closed``.
    """
    global _ASYNC_LOOP, _ASYNC_LOOP_THREAD
    with _ASYNC_LOOP_LOCK:
        # Ask the thread, not the loop: in a forked server worker the copied
        # loop still says it is running, but its thread did not survive.
        if _ASYNC_LOOP_THREAD is not None and _ASYNC_LOOP_THREAD.is_alive():
            return _ASYNC_LOOP
        loop = asyncio.new_event_loop()

        def _loop_main():
            asyncio.set_event_loop(loop)
            loop.run_forever()

        thread = threading.Thread(
            target=_loop_main, name="fast-dash-async-loop", daemon=True
        )
        thread.start()
        _ASYNC_LOOP = loop
        _ASYNC_LOOP_THREAD = thread
        return loop


def _run_async_coro(coro_fn, *args, **kwargs):
    """Run an async helper on the shared background loop, preserving contextvars."""
    ctx = contextvars.copy_context()

    if threading.current_thread() is _ASYNC_LOOP_THREAD:
        # An async callback called sync code that runs another one. Waiting here
        # for the loop we are blocking would never end, so use a loop of its own.
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
            return pool.submit(
                ctx.run, lambda: asyncio.run(coro_fn(*args, **kwargs))
            ).result()

    loop = _get_async_loop()
    done = concurrent.futures.Future()

    async def _run():
        # Every outcome goes to the caller. SystemExit and KeyboardInterrupt
        # would otherwise stop the shared loop and leave the caller waiting.
        try:
            result = await coro_fn(*args, **kwargs)
        except BaseException as exc:  # noqa: BLE001 - re-raised in the caller
            done.set_exception(exc)
        else:
            done.set_result(result)

    def _schedule():
        task = ctx.run(loop.create_task, _run())
        _ASYNC_TASKS.add(task)  # the loop itself only keeps a weak reference
        task.add_done_callback(_ASYNC_TASKS.discard)

    loop.call_soon_threadsafe(_schedule)
    return done.result()


def _drain_generator(result, push=None, stop=None):
    """Run an ``async def`` or ``yield``-ing callback to completion.

    A coroutine or generator callback returns an un-run object, which used to
    go straight to Dash (a 500: "not JSON serializable", #212 / #489) or back
    over MCP as a repr (#207 / #489). Await coroutines and drain sync/async
    generators instead: every yielded value is handed to ``push`` (the live
    stream on a ``stream=True`` UI Run) and the last one is the Run's result,
    so the UI and an agent end on the same output.

    ``stop`` is asked before each next value. When it says yes the generator is
    closed at that ``yield``, so its ``finally`` blocks run, and the value it
    just produced stays the Run's result (#507).
    """
    if inspect.isawaitable(result) or inspect.isasyncgen(result):
        result = _run_async_coro(_drain_async_result, result, push, stop)
    if not inspect.isgenerator(result):
        return result
    last = None
    for last in result:
        if push is not None:
            push(last)
        if stop is not None and stop():
            result.close()
            break
    return last


def _find_stream_output(outputs, component_id, prefix=""):
    """The output ``update(component_id, ...)`` targets.

    Accepts the bare return-variable name (``"text"``) and the ``output_``-
    prefixed id that ``describe_app`` and the page expose (``"output_text"``),
    so either spelling an app author or an agent sees works (#233).
    """
    wanted = {f"{prefix}output_{component_id}", f"{prefix}{component_id}", component_id}
    for c in outputs:
        if c.id in wanted:
            return c
    names = ", ".join(repr(str(c.id)[len(prefix) + len("output_"):]) for c in outputs)
    raise ValueError(
        f"update(): no output named {component_id!r}. "
        f"Pass the returned variable's name (one of: {names}); "
        f"the 'output_'-prefixed id works too."
    )

def _names_from_return(source, upper_case=False):
    """One name per returned value, read from the function's last ``return``.

    The old parser split the *text* after the last ``return`` on commas, so a
    comma inside a string (the README's own ``f"Hello, {name}!"``) made up a
    second output and discarded every label, and an f-string or expression
    became token soup (``F_RESULTA_B``) that leaked into output ids (#201).
    Parse it instead: a returned variable or attribute keeps its name, a plain
    string literal is its own label (``"Return some text"``), and anything else
    (f-string, call, arithmetic, number) gets the generic
    ``output_<n>`` name that the unparseable-source fallback already uses.
    """
    import ast
    import textwrap

    try:
        tree = ast.parse(textwrap.dedent(source))
    except SyntaxError:
        return None
    func = next(
        (n for n in ast.walk(tree)
         if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))),
        None,
    )
    if func is None:
        return None

    # Returns in the function's own body -- not those of nested functions.
    returns, stack = [], list(func.body)
    while stack:
        node = stack.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)):
            continue
        if isinstance(node, ast.Return) and node.value is not None:
            returns.append(node)
        stack.extend(ast.iter_child_nodes(node))
    if not returns:
        return None
    value = max(returns, key=lambda n: (n.lineno, n.col_offset)).value

    elements = value.elts if isinstance(value, ast.Tuple) else [value]
    names = []
    for i, el in enumerate(elements, start=1):
        if isinstance(el, ast.Name):
            raw = el.id
        elif isinstance(el, ast.Attribute):
            raw = el.attr
        elif isinstance(el, ast.Constant) and isinstance(el.value, str) and el.value.strip():
            raw = el.value
        else:
            raw = f"output_{i}"
        names.append(_clean_text(raw, upper_case=upper_case) or _clean_text(f"output_{i}", upper_case=upper_case))
    return names


def _get_default_property(component_type):
    """
    Define a list of all important Dash components and their main
    properties to use as default.
    """

    try:
        default_component_attributes = {
            # Dash Core Components
            dcc.DatePickerSingle: "date",
            dcc.Dropdown: "value",
            dcc.Graph: "figure",
            dcc.Input: "value",
            dcc.Link: "href",
            dcc.Markdown: "children",
            dcc.RangeSlider: "value",
            dcc.RadioItems: "value",
            dcc.Slider: "value",
            dcc.Textarea: "value",
            dcc.Upload: "contents",
            # Dash Bootstrap Components
            dbc.Alert: "children",
            dbc.Badge: "children",
            dbc.Checkbox: "value",
            dbc.Col: "children",
            dbc.Collapse: "is_open",
            dbc.Container: "children",
            dbc.DropdownMenu: "children",
            dbc.Form: "children",
            dbc.Input: "value",
            dbc.ListGroup: "children",
            dbc.ListGroupItem: "children",
            dbc.Modal: "is_open",
            dbc.Row: "children",
            dbc.Table: "children",
            # Dash HTML Components
            html.H1: "children",
            html.H2: "children",
            html.H3: "children",
            html.H4: "children",
            html.H5: "children",
            html.H6: "children",
            html.I: "children",
            html.Iframe: "srcdoc",
            html.Img: "src",
            html.Table: "children",
            html.Tbody: "children",
            html.Td: "children",
            html.Textarea: "value",
            html.Tfoot: "children",
            html.Th: "children",
            html.Thead: "children",
            html.Title: "children",
            html.Video: "src",
            # Dash mantine components
            dmc.Checkbox: "checked",
            dmc.Chip: "checked",
            dmc.ChipGroup: "value",
            dmc.ColorPicker: "value",
            dmc.DatePicker: "value",
            dmc.JsonInput: "value",
            dmc.MultiSelect: "value",
            dmc.NumberInput: "value",
            dmc.PasswordInput: "value",
            dmc.RadioGroup: "value",
            dmc.SegmentedControl: "value",
            dmc.Select: "value",
            dmc.Slider: "value",
            dmc.Switch: "checked",
            dmc.TextInput: "value",
            dmc.Textarea: "value",
            dmc.TimeInput: "value",
            dmc.DateInput: "value",
            dmc.DatePickerInput: "value",
            dmc.PasswordInput: "value",
            dmc.Blockquote: "children",
            dmc.Code: "children",
            dmc.List: "children",
            dmc.Text: "children",
            dmc.Title: "children",
        }

        default_property = default_component_attributes.get(component_type, "value")

    except Exception as e:
        warnings.warn(str(e))
        default_property = "value"

    return default_property


def _parse_param_docs(func):
    """``{param_name: description}`` from a callback's docstring (any style).

    Uses ``docstring_parser`` (already a dependency), so Google / NumPy / Sphinx
    ``Args:`` / ``Parameters`` / ``:param:`` blocks all work. Descriptions are
    collapsed to a single line for a compact help caption under each input.
    """
    try:
        parsed = docstring_parser.parse(func.__doc__ or "")
    except Exception:                                     # noqa: BLE001
        return {}
    out = {}
    for p in parsed.params:
        if p.arg_name and p.description:
            out[p.arg_name] = " ".join(p.description.split())
    return out


def _parse_docstring_as_markdown(func, title=None, get_short=False):
    """
    Generate markdown documentation from the docstring of a function.

    Args:
        func (function): The function to document.
        title (str, optional): Title of the text. If None, it is evaluated. Defaults to None.
        get_short (bool, optional): If True, returns only the short description. Defaults to False.

    Returns:
        str: Markdown documentation string.
    """
    parsed = docstring_parser.parse(func.__doc__)

    if get_short == True:
        return parsed.short_description

    heading = title or func.__name__.replace("_", " ").title()
    md_list = [f"#### {heading}", ""]

    if parsed.short_description:
        md_list.extend([parsed.short_description, ""])

    if parsed.long_description:
        md_list.extend([parsed.long_description, ""])

    if parsed.params:
        md_list.extend(
            [
                "##### Parameters",
                "| Name | Type | Mandatory | Default | Description |",
                "| ---- | ---- | --------- | ------- | ----------- |",
            ]
        )

        for param in parsed.params:
            param_line = (
                f"| {param.arg_name} "
                f"| {param.type_name or 'Not specified'} "
                f"| {'No' if param.is_optional else 'Yes'} "
                f"| {param.default or 'None'} "
                f"| {param.description or 'No description provided'} |"
            )
            md_list.append(param_line)

        md_list.append("")

    if parsed.returns:
        md_list.extend(
            ["##### Returns", "| Type | Description |", "| ---- | ----------- |"]
        )

        return_line = (
            f"| {parsed.returns.type_name or 'Not specified'} "
            f"| {parsed.returns.description or 'No description provided'} |"
        )
        md_list.append(return_line)

    return "\n".join(md_list)


def _serve_asgi(server, run_kwargs, port):
    """Serve an ASGI (FastAPI/Quart) app object directly via uvicorn.

    Dash 4.3's ASGI ``run()`` infers a uvicorn import string by walking the
    call stack (``inspect.stack()[2]``), assuming the user called
    ``app.run()`` directly. fast_dash adds an extra ``run()`` frame, so that
    heuristic resolves to a fast_dash module instead of the user's script and
    uvicorn fails to import the app (#99 for FastDash, #469 for DynamicDash).
    Serving the app object directly -- what Dash's own threaded branch does --
    sidesteps the heuristic and blocks like a normal dev server.
    """
    import uvicorn

    from .mcp import effective_bind_host

    # Same host resolution Dash's own run() uses (run_kwargs, else $HOST,
    # else loopback), so the address we bind is the address we warned about.
    host = effective_bind_host(run_kwargs)

    # Announce the URL, as the Flask backend does ("Dash is running on ...").
    # Serving the app object bypasses Dash's run(), which prints that line, so
    # without this the server booted in silence (#170). uvicorn's own
    # startup/shutdown lines come back at "info" for the same reason.
    print(f"Dash is running on http://{host}:{port}/\n", flush=True)
    uvicorn.Server(
        uvicorn.Config(server, host=host, port=port, log_level="info")
    ).run()


# Shows which file an Upload holds (#464): "sales.csv (1.2 KB), click to
# replace". Runs in the browser, off the upload's own filename/contents props.
_UPLOAD_LABEL_JS = """
function(filename, contents) {
    if (!filename) { return window.dash_clientside.no_update; }
    var name = Array.isArray(filename) ? filename.join(", ") : filename;
    var size = "";
    if (typeof contents === "string" && contents.indexOf(",") >= 0) {
        var b64 = contents.slice(contents.indexOf(",") + 1);
        var pad = b64.endsWith("==") ? 2 : (b64.endsWith("=") ? 1 : 0);
        var n = Math.floor(b64.length * 3 / 4) - pad;
        size = " (" + (n < 1024 ? n + " B"
            : n < 1048576 ? (n / 1024).toFixed(1) + " KB"
            : (n / 1048576).toFixed(1) + " MB") + ")";
    }
    return name + size + ", click to replace";
}
"""


def _register_upload_labels(app, inputs_with_ids):
    """Label each ``dcc.Upload`` input with the file it holds (#464).

    Without this the box kept saying "Click to upload" after a file was
    chosen, so nobody could tell whether the upload worked.
    """
    for input_ in inputs_with_ids:
        if isinstance(input_, dcc.Upload) and isinstance(getattr(input_, "id", None), str):
            app.clientside_callback(
                _UPLOAD_LABEL_JS,
                dash.Output(input_.id, "children"),
                dash.Input(input_.id, "filename"),
                dash.State(input_.id, "contents"),
            )


def _df_to_csv_uri(df):
    """A DataFrame as the CSV data URI an upload widget holds (#466)."""
    data = df.to_csv(index=False).encode("utf-8")
    return "data:text/csv;base64," + base64.b64encode(data).decode("ascii")


def _csv_uri_to_df(value, name=None):
    """Parse an uploaded CSV (a ``data:...;base64,...`` URI) into a DataFrame.

    Raises ``ValueError`` naming the input when it isn't a CSV upload, so the
    user sees why before their function runs (#466).
    """
    where = f"Input {name!r}: " if name else ""
    head, sep, payload = value.partition(",") if isinstance(value, str) else ("", "", "")
    if not (sep and head.startswith("data:") and head.endswith(";base64")):
        raise ValueError(f"{where}expected an uploaded CSV file "
                         "(a data:<mime>;base64,... URI).")
    try:
        return pd.read_csv(BytesIO(base64.b64decode(payload)))
    except Exception as e:  # noqa: BLE001 - any parse failure is the user's file
        raise ValueError(f"{where}could not read the file as CSV ({e}).") from None

