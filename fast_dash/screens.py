"""Screens an agent builds and refreshes from type hints.

``DynamicDash(functions=[...])`` offers a set of typed Python functions. What is
on the page at any moment is one *screen*: one of those functions, the inputs
its type hints describe, and a layout for its outputs. An agent changes the
screen with the ``set_screen`` MCP tool (or Python code does, with
``app.set_screen(...)``) by sending a **function signature as text**::

    set_screen(
        function="forecast",
        signature="(city: Literal['Oslo', 'Lima'], days: Annotated[int, range(1, 15)] = 7)",
        layout="AB",
    )

Two rules keep this safe on someone else's machine:

* **The signature is read, never run.** ``ast.parse`` turns it into a syntax
  tree and :func:`parse_signature` walks that tree, accepting only the few hint
  names and literals listed here. There is no ``eval``, no import and no name
  lookup, and only a function the app's author offered can be called.
* **An agent can narrow a hint, never widen it.** The author's own hints stay
  the contract: an agent may leave out an optional input, offer three of ten
  options, or shorten a range, but not add an eleventh option.

Screens are immutable and looked up by revision. Each browser tab remembers the
revision it shows, so a refresh can carry over what a person typed, and a Run
from a tab that is one step behind still runs the screen that tab shows.
"""

from __future__ import annotations

import ast
import collections
import copy
import datetime
import inspect
import math
import string
import threading
import types
import typing
from typing import Annotated, Any, Callable, Literal, Optional

import dash
import dash_mantine_components as dmc
from dash import ALL, Input, Output, State, dcc, html, no_update
from dash_iconify import DashIconify

from fast_dash import mcp as _mcp
from fast_dash import utils as _utils
from fast_dash.Components import (
    AppLayout,
    ColorInput,
    PasswordInput,
    TextArea,
    _get_component_from_input,
    _infer_input_components,
    _infer_output_components,
)

__all__ = ["Screens", "parse_signature"]

SLOT_LETTERS = string.ascii_uppercase

# What an agent may send. Generous for a real app, small enough that no request
# can tie up the server.
MAX_SIGNATURE_CHARS = 10_000
MAX_LAYOUT_CHARS = 400
MAX_LABEL_CHARS = 120
MAX_INPUTS = 100
MAX_RANGE_STEPS = 1_000_000
MAX_NUMBER = 2**53                       # beyond this a browser rounds integers
KEPT_SCREENS = 50                        # how far behind a tab may be


class SignatureError(ValueError):
    """An agent's signature, layout or label that can't be used, and why."""


# --------------------------------------------------------------------------- #
# Reading a signature (no evaluation)
# --------------------------------------------------------------------------- #

UNCHANGED = Ellipsis                     # ``= ...``: keep the author's default
_MISSING = inspect.Parameter.empty

_HINT_NAMES: dict[str, Any] = {
    "str": str,
    "int": int,
    "float": float,
    "bool": bool,
    "date": datetime.date,
    "datetime.date": datetime.date,
    "datetime": datetime.datetime,
    "datetime.datetime": datetime.datetime,
    "TextArea": TextArea,
    "ColorInput": ColorInput,
    "PasswordInput": PasswordInput,
    "None": type(None),
}
_HINT_HELP = (
    "str, int, float, bool, date, datetime, Literal['a', 'b'], "
    "Annotated[int, range(1, 31)], Annotated[str, ['a', 'b']], Optional[...] "
    "(or ... | None), TextArea, ColorInput, PasswordInput"
)


class ParsedParam(typing.NamedTuple):
    name: str
    hint: Any                            # a real type hint, or _MISSING
    hint_text: str | None                # the hint as written, normalized
    default: Any                         # a literal, UNCHANGED, or _MISSING


class ParsedSignature(typing.NamedTuple):
    function: str | None                 # the name after ``def``, if written
    params: list[ParsedParam]
    returns: str | None                  # the return hint as written
    extra: bool                          # ``**fields`` was written


def _dotted(node) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return f"{_dotted(node.value)}.{node.attr}"
    return ""


def _hint_name(node) -> str:
    name = _dotted(node)
    for prefix in ("typing.", "t.", "fast_dash."):
        if name.startswith(prefix):
            return name[len(prefix):]
    return name


def _literal(node, where):
    """The value of a string, number, boolean or None literal."""
    sign = 1
    if (isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub)
            and isinstance(node.operand, ast.Constant)
            and type(node.operand.value) in (int, float)):
        node, sign = node.operand, -1
    if isinstance(node, ast.Constant) and type(node.value) in (str, int, float, bool, type(None)):
        value = node.value
        if type(value) in (int, float):
            value = sign * value
            if not math.isfinite(value) or abs(value) > MAX_NUMBER:
                raise SignatureError(f"{where}: {ast.unparse(node)[:40]} is out of range")
        return value
    raise SignatureError(
        f"{where}: {ast.unparse(node)[:80]!r} isn't a plain value. Use a string, "
        "a number, True, False or None; expressions and calls are not run.")


def _range(node, where) -> range:
    args = [_literal(a, where) for a in node.args]
    if node.keywords or not 1 <= len(args) <= 3 or any(type(a) is not int for a in args):
        raise SignatureError(f"{where}: range() takes one to three whole numbers")
    try:
        out = range(*args)
    except ValueError as e:
        raise SignatureError(f"{where}: {e}") from None
    if not out:
        raise SignatureError(f"{where}: {ast.unparse(node)} is empty")
    if (abs(out.stop - out.start) // abs(out.step)) > MAX_RANGE_STEPS:
        raise SignatureError(f"{where}: {ast.unparse(node)} has too many steps; "
                             "give range() a larger step")
    return out


def _options(nodes, where) -> list:
    values = [_literal(n, where) for n in nodes]
    if not values or any(v is None or type(v) is bool for v in values):
        raise SignatureError(f"{where}: options must be strings or numbers")
    texts = [str(v) for v in values]
    if len(set(texts)) != len(texts):
        raise SignatureError(f"{where}: an option is listed twice")
    return values


def _read_hint(node, where):
    """A syntax tree for a hint -> the real hint, or SignatureError."""
    if isinstance(node, ast.Constant) and node.value is None:
        return type(None)
    if isinstance(node, (ast.Name, ast.Attribute)):
        name = _hint_name(node)
        if name in _HINT_NAMES:
            return _HINT_NAMES[name]
    elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
        sides = [_read_hint(node.left, where), _read_hint(node.right, where)]
        other = [s for s in sides if s is not type(None)]
        if len(other) == 1:
            return Optional[_as_hint(other[0])]
        raise SignatureError(f"{where}: an input has one type; only '| None' can be added")
    elif isinstance(node, ast.Subscript):
        name = _hint_name(node.value)
        inner = node.slice
        parts = inner.elts if isinstance(inner, ast.Tuple) else [inner]
        if name == "Optional" and len(parts) == 1:
            return Optional[_as_hint(_read_hint(parts[0], where))]
        if name == "Literal":
            return Literal[tuple(_options(parts, where))]
        if name == "Annotated" and len(parts) == 2:
            base, extra = _read_hint(parts[0], where), parts[1]
            if (isinstance(extra, ast.Call) and _dotted(extra.func) == "range"
                    and base in (int, float)):
                return Annotated[base, _range(extra, where)]
            if isinstance(extra, (ast.List, ast.Tuple)) and base in (str, int, float):
                return Annotated[base, _options(extra.elts, where)]
    raise SignatureError(
        f"{where}: {ast.unparse(node)[:80]!r} isn't a hint this tool reads. "
        f"Use {_HINT_HELP}, or the input's name alone to keep the app's own hint.")


def _as_hint(hint):
    if hasattr(hint, "component_property") or hint is type(None):
        raise SignatureError("Optional goes with a type or a Literal, not a component")
    return hint


def parse_signature(text: str) -> ParsedSignature:
    """Read ``"(city: str = 'Oslo', days: int)"`` without running any of it.

    Also takes a whole ``def name(...) -> ...`` line.
    """
    if not isinstance(text, str) or not text.strip():
        raise SignatureError("signature must be text such as \"(city: str, days: int = 7)\"")
    if len(text) > MAX_SIGNATURE_CHARS:
        raise SignatureError(f"signature is longer than {MAX_SIGNATURE_CHARS} characters")
    source = text.strip().rstrip(":").rstrip()
    if source.startswith("("):
        source = "def _" + source
    tree = reason = None
    # The second try reads every input as keyword-only, which is how they are
    # passed: an input without a default may then follow one with a default.
    for candidate in (source, source.replace("(", "(*, ", 1)):
        try:
            tree = ast.parse(candidate + ": pass")
            break
        except (SyntaxError, ValueError, RecursionError, MemoryError) as e:
            reason = reason or getattr(e, "msg", None) or "it is nested too deeply"
    if tree is None:
        raise SignatureError(
            f"signature isn't valid Python ({reason}). Send only the signature, "
            "for example \"(city: str, days: int = 7)\", with no function body.")
    fn = tree.body[0] if len(tree.body) == 1 else None
    if (not isinstance(fn, ast.FunctionDef) or fn.decorator_list
            or getattr(fn, "type_params", None)
            or len(fn.body) != 1 or not isinstance(fn.body[0], ast.Pass)):
        raise SignatureError("send one function signature and nothing else; "
                             "code in it is not run")
    args = fn.args
    if args.vararg:
        raise SignatureError("name each input; *args can't be shown")
    positional = args.posonlyargs + args.args
    defaults = [None] * (len(positional) - len(args.defaults)) + list(args.defaults)
    params = []
    try:
        for arg, default in zip(positional + args.kwonlyargs, defaults + list(args.kw_defaults)):
            where = f"input {arg.arg!r}"
            hint, hint_text = _MISSING, None
            if arg.annotation is not None:
                hint_text = ast.unparse(arg.annotation)
                try:
                    hint = _read_hint(arg.annotation, where)
                except SignatureError as e:
                    # It may still be the app's own hint, copied back as listed.
                    hint = e
            if default is None:
                value = _MISSING
            elif isinstance(default, ast.Constant) and default.value is Ellipsis:
                value = UNCHANGED
            else:
                value = _literal(default, where)
            params.append(ParsedParam(arg.arg, hint, hint_text, value))
        returns = ast.unparse(fn.returns) if fn.returns is not None else None
    except RecursionError:
        raise SignatureError("signature is nested too deeply") from None
    return ParsedSignature(None if fn.name == "_" else fn.name, params, returns,
                           args.kwarg is not None)


# --------------------------------------------------------------------------- #
# One offered function, as its author wrote it
# --------------------------------------------------------------------------- #

class _AppView:
    """The attributes the MCP contract helpers read from a FastDash app.

    Shaping a screen like an ordinary one-function app is what lets
    ``describe_app``, the value checks, the type coercion and ``invoke`` treat
    a screen exactly as they treat any other Fast Dash app.
    """

    parent_control = None
    is_multi = is_steps = is_chat = False

    def __init__(self, callback_fn, inputs, outputs, title):
        self.callback_fn = callback_fn
        self.inputs_with_ids = inputs
        self.outputs_with_ids = outputs
        self.title = title
        self.app = None
        self._mcp_state = None

    def contract(self) -> dict[str, dict]:
        """``{input id: entry}``, as ``describe_app`` reports it."""
        return {e["id"]: e for e in _mcp._describe_static_inputs(self, {})}

    def value_error(self, name, value):
        """Why ``value`` can't be set on input ``name``, or None."""
        return _mcp._option_error(self, name, value, {}, None)

    def start_values(self) -> dict[str, Any]:
        """What each input holds before anyone touches it, as JSON values."""
        return {
            c.id: _utils._jsonify_for_mcp(getattr(c, c.component_property, None))
            for c in self.inputs_with_ids
        }


def _callable_for(fn, name, params, hidden=None, returns=_MISSING):
    """``fn`` taking exactly ``params`` by name, plus fixed ``hidden`` values."""
    known = {p.name for p in params}
    hidden = dict(hidden or {})

    def call(**kwargs):
        unknown = sorted(set(kwargs) - known)
        if unknown:
            raise TypeError(f"unknown input(s): {unknown}")
        return _utils._call_callback_with_kwargs(fn, {**hidden, **kwargs})

    call.__name__ = call.__qualname__ = name
    call.__doc__ = fn.__doc__
    call.__signature__ = inspect.Signature(params, return_annotation=returns)
    call.__annotations__ = {p.name: p.annotation for p in params if p.annotation is not _MISSING}
    if returns is not _MISSING:
        call.__annotations__["return"] = returns
    return call


def _members(param) -> list | None:
    """The options written in a parameter's hint, in their own types."""
    try:
        return _unwrap(param.annotation)[1]
    except Exception:                    # noqa: BLE001 - any hint an author wrote
        return None


def _hint_text(entry, param, nullable) -> str:
    """An input's hint in the words :func:`parse_signature` reads."""
    tag, props = entry["tag"], entry.get("props") or {}
    options = entry.get("options")
    if options and entry["type"] != "array":
        text = "Literal[%s]" % ", ".join(
            repr(o) for o in (_members(param) or options))
    elif tag in ("NumberInput", "Slider"):
        base = "int" if entry["type"] == "integer" else "float"
        low, high, step = props.get("min"), props.get("max"), props.get("step") or 1
        if all(type(v) is int for v in (low, high, step)):
            # The last value the slider reaches, written as range() writes it.
            extra = f", {step}" if step != 1 else ""
            text = f"Annotated[{base}, range({low}, {high + 1}{extra})]"
        else:
            text = base
    else:
        text = {"TextInput": "str", "Text": "str", "Switch": "bool", "DateInput": "date",
                "DateTimeInput": "datetime"}.get(tag, tag)
    return f"{text} | None" if nullable else text


_SIMPLE_KINDS = {
    "TextInput": "str", "TextArea": "str", "Text": "str", "ColorInput": "str",
    "PasswordInput": "str", "Switch": "bool", "DateInput": "date",
    "DateTimeInput": "datetime",
}
_KIND_OF_HINT = {str: "str", int: "int", float: "float", bool: "bool",
                 datetime.date: "date", datetime.datetime: "datetime"}


class Offered:
    """A function the app's author offers, and what its hints promise."""

    def __init__(self, fn: Callable):
        original = fn
        try:
            signature = inspect.signature(fn)
        except (TypeError, ValueError):
            raise TypeError(f"functions= takes plain Python functions, got {fn!r}") from None
        # A function that takes **fields lets an agent add inputs of its own.
        self.open = any(p.kind is p.VAR_KEYWORD for p in signature.parameters.values())
        fn = _utils._plain_callable(fn)
        self.fn = original if self.open else fn
        self.name = getattr(fn, "__name__", type(fn).__name__)
        if not self.name.isidentifier():
            raise ValueError(f"functions= needs functions with a name, got {self.name!r}")
        self.doc = (fn.__doc__ or "").strip()
        self.summary = _utils._parse_docstring_as_markdown(fn, get_short=True) or ""
        self.help = _utils._parse_param_docs(fn)

        try:
            hints = typing.get_type_hints(fn, include_extras=True)
        except Exception:                # noqa: BLE001 - one unresolvable hint
            hints = {}
        params = [
            p.replace(annotation=hints.get(p.name, p.annotation), kind=p.KEYWORD_ONLY)
            for p in inspect.signature(fn).parameters.values()
        ]
        self.params = {p.name: p for p in params}
        self.returns = hints.get("return", inspect.signature(fn).return_annotation)

        components = _infer_input_components(fn)
        for p, c in zip(params, components):
            if getattr(c, "_depends_on_parent", None) is not None:
                raise ValueError(
                    f"{self.name}({p.name}=depends_on(...)): a function offered with "
                    "functions= can't use depends_on yet. Use FastDash for it.")
        self.components = {
            c.id: c for c in _utils._assign_ids_to_inputs(
                components, _callable_for(fn, self.name, params))
        } if params else {}
        for name, c in self.components.items():
            c.help_ = self.help.get(name)

        names = _utils._infer_variable_names(fn, upper_case=True)
        outputs = _infer_output_components(fn, None, names)
        self.outputs = _utils._assign_ids_to_outputs(outputs, fn)
        if len(self.outputs) > len(SLOT_LETTERS):
            raise ValueError(f"{self.name} returns more than {len(SLOT_LETTERS)} values")
        for o in self.outputs:
            if getattr(o, "tag", None) in ("Download", "Chat"):
                raise ValueError(f"{self.name} returns a {o.tag}, which functions= "
                                 "can't show yet. Use FastDash for it.")

        view = _AppView(_callable_for(fn, self.name, params), list(self.components.values()),
                        self.outputs, self.name)
        self.entries = view.contract()
        self.start = view.start_values()
        self.hint_texts = {
            name: _hint_text(self.entries[name], self.params[name], self.nullable(name))
            for name in self.params
        }

    def nullable(self, name) -> bool:
        return _utils._accepts_none(self.fn, self.params[name])

    def kind(self, name) -> str:
        """What an agent's hint for this input must match; "fixed" can't change."""
        entry, component = self.entries[name], self.components[name]
        if entry["type"] == "array" or getattr(component, "assumed_default", None) is not None:
            return "fixed"
        if entry.get("options"):
            return "choice"
        if entry["tag"] in ("NumberInput", "Slider"):
            return {"integer": "int", "number": "float"}.get(entry["type"], "fixed")
        return _SIMPLE_KINDS.get(entry["tag"], "fixed")

    def left_out(self, shown) -> dict:
        """Values for the inputs a screen doesn't show.

        A plain default needs no help: the function applies it. A default that
        *describes* the input (``= range(1, 10)``, ``= ["a", "b"]``) is not a
        value, so the input's starting value is passed instead, as a Run would.
        """
        names = [n for n, p in self.params.items()
                 if n not in shown and isinstance(p.default, (range, list, dict, tuple, set))]
        comps = [self.components[n] for n in names]
        values = _utils._transform_inputs(
            [getattr(c, c.component_property, None) for c in comps],
            [c.tag for c in comps], comps)
        return dict(zip(names, values))

    def signature_text(self, params=None, entries=None, hint_texts=None) -> str:
        """The signature an agent can read, edit and send back."""
        params = self.params if params is None else params
        entries = self.entries if entries is None else entries
        hint_texts = self.hint_texts if hint_texts is None else hint_texts
        parts = []
        for name, entry in entries.items():
            text = f"{name}: {hint_texts[name]}"
            if not entry["required"]:
                default = entry["default"]
                # A dropdown's value is text; write it as the hint does: 2, not "2".
                members = [m for p in (self.params.get(name), params[name])
                           for m in (_members(p) or () if p is not None else ())]
                default = next((m for m in members if str(m) == str(default)), default)
                plain = type(default) in (str, int, float, bool) and not entry["secret"]
                declared_none = default is None and params[name].default is None
                text += f" = {default!r}" if plain or declared_none else " = ..."
            parts.append(text)
        if self.open:
            parts.append("**fields")
        return f"({', '.join(parts)}) -> {self.returns_text}"

    @property
    def returns_text(self) -> str:
        tags = [_mcp._output_kind(o)[0] for o in self.outputs]
        return tags[0] if len(tags) == 1 else f"tuple[{', '.join(tags)}]"

    def describe(self) -> dict:
        return {"name": self.name, "signature": self.signature_text(), "doc": self.doc}


# --------------------------------------------------------------------------- #
# Narrowing a hint
# --------------------------------------------------------------------------- #

def _unwrap(hint):
    """(base hint, options or None, range or None, nullable)"""
    nullable = False
    if typing.get_origin(hint) in (typing.Union, types.UnionType):
        hint = next(a for a in typing.get_args(hint) if a is not type(None))
        nullable = True
    if typing.get_origin(hint) is Literal:
        return None, list(typing.get_args(hint)), None, nullable
    if hasattr(hint, "__metadata__"):
        extra = hint.__metadata__[0]
        base = typing.get_args(hint)[0]
        if isinstance(extra, range):
            return base, None, extra, nullable
        return base, list(extra) if isinstance(extra, (list, tuple)) else None, None, nullable
    return hint, None, None, nullable


def _check_numbers(values, entry, where):
    """Each number must be one the app's own input accepts."""
    props = entry.get("props") or {}
    low, high, step = props.get("min"), props.get("max"), props.get("step")
    for v in values:
        if (low is not None and v < low) or (high is not None and v > high):
            raise SignatureError(f"{where}: {v} is outside the app's own range, {low} to {high}")
        if type(step) is int and type(low) is int and (v - low) % step:
            raise SignatureError(f"{where}: {v} isn't on the app's own steps of {step} from {low}")


def _narrowed(offered: Offered, parsed: ParsedParam):
    """The (hint, component, is it new) for one input an agent asked for.

    "New" means a widget the app didn't have: narrower, or an extra field.
    Raises SignatureError when the request is anything but the app's own input
    or a narrower one.
    """
    name, hint = parsed.name, parsed.hint
    where = f"input {name!r}"
    param = offered.params.get(name)

    if param is None:                    # a function that takes **fields
        if isinstance(hint, SignatureError):
            raise hint
        if hint is _MISSING:
            guess = type(parsed.default)
            hint = guess if guess in (str, int, float, bool) else str
        base, options, span, nullable = _unwrap(hint)
        component = _get_component_from_input(hint, None, name=name)
        return hint, component, True

    component = copy.deepcopy(offered.components[name])
    own = (param.annotation, component, False)
    if hint is _MISSING or parsed.hint_text == _normalized(offered.hint_texts[name]):
        return own
    if isinstance(hint, SignatureError):
        raise hint

    kind, entry = offered.kind(name), offered.entries[name]
    if kind == "fixed":
        raise SignatureError(
            f"{where}: this input can't be changed. Write its name alone, or "
            f"{offered.hint_texts[name]!r}.")
    base, options, span, nullable = _unwrap(hint)
    if nullable and not offered.nullable(name):
        raise SignatureError(f"{where}: the app needs a value here, so it can't be Optional")
    refuse = SignatureError(
        f"{where}: {parsed.hint_text} doesn't fit the app's own hint, "
        f"{offered.hint_texts[name]}. A hint can be narrowed, not widened.")

    if hasattr(base, "component_property"):              # TextArea, ColorInput, PasswordInput
        if kind != "str" or entry["tag"] in ("ColorInput", "PasswordInput"):
            raise refuse
        return base, copy.deepcopy(base), True

    if options is not None:
        if kind == "choice":
            by_text = {str(o): o for o in entry["options"]}
            extra = [o for o in options if str(o) not in by_text]
            if extra:
                raise SignatureError(
                    f"{where}: {extra} not among the app's own options "
                    f"{_mcp._options_text(entry['options'], extra)}")
            keep = [by_text[str(o)] for o in options]
            shown = {_option_value(d): d for d in component.data}
            component.data = [shown[str(o)] for o in keep]
            if offered.nullable(name) and not nullable:
                component.clearable, component.allowDeselect = False, False
                component.value = component.value or _raw_option(component.data[0])
            # Without a default of its own, an input starts on the first option.
            if component.value is not None and (
                    entry["required"] or str(component.value) not in map(str, keep)):
                component.value = _raw_option(component.data[0])
            # Only the list of options changes: the component still maps an
            # option back to its Enum member or Literal value for the function.
            hint = Annotated[type(keep[0]), keep]
            return (Optional[hint] if nullable else hint), component, True
        wanted = {"str": (str,), "int": (int,), "float": (int, float)}.get(kind, ())
        if (any(type(o) not in wanted for o in options)
                or entry["tag"] == "PasswordInput"
                or (base is not None and base is not {"str": str, "int": int}.get(kind, base))):
            raise refuse
        if kind in ("int", "float"):
            _check_numbers(options, entry, where)
        bad = next((e for e in (_mcp._type_error(entry, o) for o in options) if e), None)
        if bad:
            raise SignatureError(f"{where}: {bad}")
        return hint, _get_component_from_input(hint, None, name=name), True

    wanted = {"choice": ("str",), "float": ("int", "float")}.get(kind, (kind,))
    if _KIND_OF_HINT.get(base) not in wanted:
        raise refuse
    if span is not None:
        _check_numbers([span[0], span[-1]] + ([span[1]] if len(span) > 1 else []), entry, where)
        return hint, _get_component_from_input(hint, None, name=name), True
    if kind == "float" and base is int and entry["tag"] == "NumberInput":
        return hint, _get_component_from_input(hint, None, name=name), True
    # A plain type adds no limit of its own, so the app's widget stays.
    return own


def _raw_option(item):
    return item["value"] if isinstance(item, dict) else item


def _option_value(item) -> str:
    return str(_raw_option(item))


def _normalized(hint_text) -> str | None:
    try:
        return ast.unparse(ast.parse(hint_text, mode="eval"))
    except SyntaxError:
        return None


# --------------------------------------------------------------------------- #
# Layout
# --------------------------------------------------------------------------- #

_WIDE = {"Graph", "Table", "Image"}


def default_layout(outputs) -> str:
    """Charts, tables and images get a row each; short values share one."""
    rows, small = [], []
    for letter, output in zip(SLOT_LETTERS, outputs):
        if _mcp._output_kind(output)[0] in _WIDE:
            if small:
                rows.append(small)
                small = []
            rows.append([letter])
        else:
            small.append(letter)
            if len(small) == 4:
                rows.append(small)
                small = []
    if small:
        rows.append(small)
    width = math.lcm(*(len(r) for r in rows)) if rows else 1
    return "\n".join("".join(c * (width // len(r)) for c in r) for r in rows)


def read_layout(text, n_outputs) -> str:
    """Check a mosaic such as ``"AAB\\nCCC"`` and return it one row per line."""
    letters = SLOT_LETTERS[:n_outputs]
    if not isinstance(text, str) or not text.strip():
        raise SignatureError('layout must be rows of output letters, such as "AB\\nCC"')
    if len(text) > MAX_LAYOUT_CHARS:
        raise SignatureError(f"layout is longer than {MAX_LAYOUT_CHARS} characters")
    rows = [r.strip() for r in text.replace("\\n", "\n").replace(";", "\n").split("\n")]
    rows = [r for r in rows if r]
    unknown = sorted(set("".join(rows)) - set(letters))
    if unknown:
        raise SignatureError(f"layout uses {unknown}, but this function's outputs are "
                             f"{', '.join(letters)}")
    try:
        AppLayout._check_if_rectangular(AppLayout._make_array([list(r) for r in rows]))
    except ValueError as e:
        raise SignatureError(f"layout: {' '.join(str(e).split())}") from None
    return "\n".join(rows)


def _grid_style(layout) -> dict:
    rows = layout.split("\n")
    return {
        "display": "grid",
        "gap": "16px",
        "gridTemplateAreas": " ".join('"%s"' % " ".join(r) for r in rows),
        "gridTemplateColumns": f"repeat({len(rows[0])}, minmax(0, 1fr))",
    }


# On a narrow screen the form and the outputs stack, whatever the layout.
_PHONE_CSS = """
<style>
@media (max-width: 48em) {
  .fd-screen-form { flex-basis: 100% !important; }
  .fd-screen-grid { display: flex !important; flex-direction: column; }
}
</style>
"""


def _slot_style(letter, layout) -> dict:
    if letter not in layout:
        return {"display": "none"}
    return {"gridArea": letter, "minWidth": 0}


# --------------------------------------------------------------------------- #
# A screen
# --------------------------------------------------------------------------- #

class Screen(_AppView):
    """What the page shows: one function, its inputs, a layout. Immutable."""

    def __init__(self, offered, params, components, hint_texts, layout, labels, title):
        shown = {p.name for p in params}
        fn = _callable_for(offered.fn, offered.name, params, offered.left_out(shown),
                           offered.returns)
        super().__init__(fn, components, offered.outputs, title)
        self.offered = offered
        self.layout = layout
        self.labels = labels
        self.params = params
        self.entries = self.contract()
        self.hint_texts = {
            p.name: hint_texts.get(p.name)
            or _hint_text(self.entries[p.name], p, self.nullable(p.name)) for p in params
        }
        self.start = self.start_values()
        self.stated: set[str] = set()     # inputs whose default an agent wrote
        self.revision = 0

    def nullable(self, name) -> bool:
        return _utils._accepts_none(
            self.callback_fn, inspect.signature(self.callback_fn).parameters[name])

    @property
    def signature(self) -> str:
        return self.offered.signature_text(
            {p.name: p for p in self.params}, self.entries, self.hint_texts)

    def label(self, component) -> str:
        own = self.labels.get(component.id)
        if own:
            return own
        label = getattr(component, "label_", None) or component.id.removeprefix("output_")
        return label.replace("_", " ").strip().title()

    def carried_over(self, old: Screen | None, values: dict) -> dict:
        """The ``values`` shown on ``old`` that this screen can keep.

        One the new hint no longer allows is dropped. So is one nobody changed,
        when the new screen has something to say about it: another function, or
        a default written in the new signature.
        """
        if old is None:
            return {}
        out = {}
        for c in self.inputs_with_ids:
            if c.id not in values or c.id not in old.start:
                continue
            value = values[c.id]
            untouched = value == old.start[c.id]
            if value in (None, "") or (untouched and (
                    old.offered is not self.offered or c.id in self.stated)):
                continue
            if self.entries[c.id]["secret"] != old.entries[c.id]["secret"]:
                continue                 # a password never moves to a plain box
            if self.value_error(c.id, value) is None:
                out[c.id] = value
        return out

    def describe(self) -> dict:
        return {"function": self.offered.name, "signature": self.signature,
                "layout": self.layout}


class Screens:
    """The functions an app offers, the screen it shows, and how it changes."""

    def __init__(self, functions, title, state):
        functions = list(functions)
        if not functions:
            raise ValueError("functions= needs at least one function")
        self.offered: dict[str, Offered] = {}
        for fn in functions:
            offered = Offered(fn)
            if offered.name in self.offered:
                raise ValueError(f"functions= has two functions named {offered.name!r}")
            self.offered[offered.name] = offered
        self.app_title = title
        self.state = state
        self.dash_app = None
        self._lock = threading.Lock()
        self._render_lock = threading.Lock()
        self._past: collections.OrderedDict[int, Screen] = collections.OrderedDict()
        self.current: Screen = None
        first = next(iter(self.offered.values()))
        self._show(self._build(first, None, None, {}, None))

    # ----- changing the screen ------------------------------------------- #

    def set_screen(self, function=None, signature=None, layout=None, labels=None,
                   title=None) -> dict:
        """Show another screen. All or nothing: a bad request changes nothing."""
        with self._lock:
            try:
                screen = self._requested(function, signature, layout, labels, title)
            except SignatureError as e:
                return {"ok": False, "error": str(e), "screen": self.current.describe()}
            old, kept = self._show(screen)
        self.state.add_notice("An agent changed the screen" if old.offered is screen.offered
                              else f"An agent opened {screen.title}")
        out = {
            "ok": True,
            **screen.describe(),
            "inputs": [c.id for c in screen.inputs_with_ids],
            "outputs": {letter: o.id for letter, o in
                        zip(SLOT_LETTERS, screen.outputs_with_ids)},
        }
        kept = sorted(k for k, v in kept.items() if v != screen.start[k])
        if kept:
            # Chosen earlier, by a person or an agent, and still valid here.
            out["kept_values"] = kept
        return out

    def _requested(self, function, signature, layout, labels, title) -> Screen:
        current = self.current
        parsed = None
        if signature is not None:
            parsed = parse_signature(signature)
            named = parsed.function
            if named is not None and named in self.offered and function in (None, named):
                function = named
            elif named is not None and named != function:
                raise SignatureError(
                    f"signature is for {named!r}, but this app offers {sorted(self.offered)}"
                    + (f" and function is {function!r}" if function else ""))
        if function is not None and function not in self.offered:
            raise SignatureError(f"unknown function {function!r}; this app offers "
                                 f"{sorted(self.offered)}")
        offered = self.offered[function] if function else current.offered
        same = offered is current.offered
        if parsed is not None and parsed.returns not in (None, offered.returns_text):
            raise SignatureError(
                "the outputs are the function's own, so leave out '->' or write "
                f"'-> {offered.returns_text}'")
        if labels is not None and not isinstance(labels, dict):
            raise SignatureError("labels must be an object of input or output ids to labels")
        merged = {**(current.labels if same else {}), **(labels or {})}
        if layout is None and same:
            layout = current.layout
        if title is None and same:
            title = current.title
        if parsed is None and same:
            # Same inputs: reuse them rather than reading the signature again.
            return self._finish(offered, current.params, current.inputs_with_ids,
                                current.hint_texts, layout, merged, title, labels)
        return self._build(offered, parsed, layout, merged, title, labels)

    def _build(self, offered, parsed, layout, labels, title, new_labels=None) -> Screen:
        if parsed is None:
            params = list(offered.params.values())
            components = [copy.deepcopy(c) for c in offered.components.values()]
            return self._finish(offered, params, components, dict(offered.hint_texts),
                                layout, labels, title, new_labels)
        names = [p.name for p in parsed.params]
        if len(set(names)) != len(names):
            raise SignatureError("an input is named twice")
        if len(names) > MAX_INPUTS:
            raise SignatureError(f"a screen shows at most {MAX_INPUTS} inputs")
        if not offered.open:
            if parsed.extra:
                raise SignatureError(f"{offered.name} takes no **fields; name its inputs")
            unknown = sorted(set(names) - set(offered.params))
            if unknown:
                raise SignatureError(f"{offered.name} has no input {unknown}; it has "
                                     f"{list(offered.params)}")
        missing = [n for n, e in offered.entries.items() if e["required"] and n not in names]
        if missing:
            raise SignatureError(f"{offered.name} needs {missing}, so the signature must "
                                 "include them")
        params, components, hint_texts = [], [], {}
        for p in parsed.params:
            hint, component, new = _narrowed(offered, p)
            own = offered.params.get(p.name)
            default = own.default if own is not None else _MISSING
            hint_texts[p.name] = (p.hint_text if new else offered.hint_texts[p.name])
            if new and default is not _MISSING:
                # A new widget starts where the app's own default is, if it can,
                # and otherwise on its own first value.
                prop = component.component_property
                default = offered.entries[p.name]["default"]
                if default is None and not _allows_none(hint):
                    default = _MISSING
                elif default is None or _holds(component, hint, default):
                    setattr(component, prop, str(default) if default is not None
                            and getattr(component, "data", None) else default)
                else:
                    default = getattr(component, prop, None)
            same_none = p.default is None and default is None
            if p.default not in (_MISSING, UNCHANGED) and not same_none:
                if own is not None and offered.entries[p.name]["secret"]:
                    raise SignatureError(f"input {p.name!r}: a password can't have a default "
                                         "in a signature")
                default = p.default
                for_widget = default
                if getattr(component, "data", None) and default is not None:
                    # A dropdown carries text; the contract keeps the app's spelling.
                    texts = {_option_value(d): _raw_option(d) for d in component.data}
                    for_widget = texts.get(str(default), default)
                    own_options = offered.entries.get(p.name, {}).get("options") or []
                    default = next((o for o in own_options if str(o) == str(default)), default)
                setattr(component, component.component_property, for_widget)
            component.id = p.name
            component.help_ = offered.help.get(p.name)
            components.append(_utils._conceal_secret_default(component))
            params.append(inspect.Parameter(
                p.name, inspect.Parameter.KEYWORD_ONLY, default=default, annotation=hint))
        screen = self._finish(offered, params, components, hint_texts, layout, labels,
                              title, new_labels)
        for p in parsed.params:
            if p.default in (_MISSING, UNCHANGED):
                continue
            screen.stated.add(p.name)
            own = offered.params.get(p.name)
            if p.default is None and own is not None and own.default is None:
                continue                 # the app's own default, listed and sent back
            if p.default is None and not screen.nullable(p.name):
                raise SignatureError(f"input {p.name!r}: None needs an Optional hint. "
                                     "To make it required, give no default.")
            bad = screen.value_error(p.name, p.default)
            if bad:
                raise SignatureError(f"input {p.name!r}: default {bad}")
        return screen

    def _finish(self, offered, params, components, hint_texts, layout, labels, title,
                new_labels) -> Screen:
        layout = (default_layout(offered.outputs) if layout is None
                  else read_layout(layout, len(offered.outputs)))
        ids = {c.id for c in components} | {o.id for o in offered.outputs}
        unknown = sorted(str(k) for k in (new_labels or {}) if k not in ids)
        if unknown:
            raise SignatureError(f"labels for unknown ids {unknown}; this screen has {sorted(ids)}")
        for text in [*(new_labels or {}).values(), *([title] if title is not None else [])]:
            if not isinstance(text, str) or len(text) > MAX_LABEL_CHARS:
                raise SignatureError("a label or title must be text of at most "
                                     f"{MAX_LABEL_CHARS} characters")
        labels = {k: v for k, v in labels.items() if k in ids}
        title = title or offered.name.replace("_", " ").strip().capitalize()
        return Screen(offered, params, components, hint_texts, layout, labels, title)

    def _show(self, screen) -> tuple[Screen, dict]:
        """Make ``screen`` current; returns the one before and the values kept."""
        old = self.current
        screen.revision = old.revision + 1 if old is not None else 1
        screen.app, screen._mcp_state = self.dash_app, self.state
        kept = screen.carried_over(old, dict(self.state.inputs))
        # Whole new dicts, so a tool call reading the old ones isn't disturbed.
        self.state.inputs = {**screen.start, **kept}
        if old is None or old.offered is not screen.offered:
            self.state.outputs = {}
        self.state.secret_ids.update(n for n, e in screen.entries.items() if e["secret"])
        self._past[screen.revision] = screen
        while len(self._past) > KEPT_SCREENS:
            self._past.popitem(last=False)
        self.current = screen
        return old, kept

    def bind(self, dash_app) -> None:
        self.dash_app = dash_app
        for screen in self._past.values():
            screen.app = dash_app

    def describe_functions(self) -> list[dict]:
        return [f.describe() for f in self.offered.values()]

    # ----- drawing it ------------------------------------------------------ #

    def _heading(self, screen):
        children = [dmc.Title(screen.title, order=3, id="dyn-screen-title")]
        if screen.offered.summary:
            children.append(dcc.Markdown(screen.offered.summary))
        return children

    def _form(self, screen, values):
        groups = []
        for c in screen.inputs_with_ids:
            prop = c.component_property
            widget = copy.deepcopy(c)
            if c.id in values:
                setattr(widget, prop, _utils._sequence_for_widget(values[c.id], c))
            widget.id = {"role": "dyn-input", "name": c.id, "prop": prop}
            group = [dmc.Text(screen.label(c), size="sm", fw=500)]
            if getattr(c, "help_", None):
                group.append(dmc.Text(c.help_, size="xs", c="dimmed"))
            groups.append(dmc.Stack([*group, widget], gap=4))
        return groups or [dmc.Text("No inputs", size="sm", c="dimmed")]

    def _slots(self, screen, results=None):
        slots = []
        for letter, o in zip(SLOT_LETTERS, screen.outputs_with_ids):
            if results is not None and o.id in results:
                body = copy.deepcopy(o)
                body.id = {"role": "dyn-output", "name": o.id}
                raw = results[o.id]
                # Every open tab draws the same object, and one matplotlib
                # figure can't be drawn from two threads at once.
                with self._render_lock:
                    drawn = _utils._get_transform_function(
                        raw, o.tag, o.id, 0, False, o.stream, o.component_property)(raw)
                setattr(body, o.component_property, drawn)
            else:
                body = dmc.Text("Run to see results", size="sm", c="dimmed")
            tall = {"minHeight": 360} if _mcp._output_kind(o)[0] == "Graph" else {}
            slots.append(html.Div(
                dmc.Paper(
                    [dmc.Text(screen.label(o), size="sm", fw=600, mb="xs",
                              id={"role": "dyn-slot-label", "slot": letter}),
                     html.Div(body, style={"overflowX": "auto", **tall})],
                    p="md", radius="md", withBorder=True, style={"height": "100%"},
                ),
                id={"role": "dyn-slot", "slot": letter},
                style=_slot_style(letter, screen.layout),
            ))
        return slots

    def page(self):
        """The page for the current screen. A new visitor starts from its defaults."""
        screen = self.current
        state = self.state
        body = [
            dmc.Group(
                [DashIconify(icon="mdi:auto-fix", width=22),
                 dmc.Text(self.app_title, fw=600, size="lg")],
                gap="xs", p="md",
                style={"borderBottom": "1px solid var(--mantine-color-default-border)"},
            ),
            html.Div(
                [
                    html.Div(
                        dmc.Stack(
                            [
                                html.Div(self._heading(screen), id="dyn-heading"),
                                dmc.Stack(self._form(screen, {}), id="dyn-form", gap="md"),
                                dmc.Button(
                                    "Run", id="dyn-run", n_clicks=0, fullWidth=True,
                                    leftSection=DashIconify(icon="mdi:play", width=16)),
                                html.Div(id="dyn-message"),
                            ],
                            gap="md",
                        ),
                        className="fd-screen-form",
                        style={"flex": "0 1 320px", "minWidth": 260},
                    ),
                    html.Div(
                        html.Div(self._slots(screen), id="dyn-outputs",
                                 className="fd-screen-grid", style=_grid_style(screen.layout)),
                        style={"flex": "1 1 480px", "minWidth": 0},
                    ),
                ],
                className="fd-screen",
                style={"display": "flex", "flexWrap": "wrap", "gap": 24, "padding": 16,
                       "alignItems": "flex-start"},
            ),
            dcc.Interval(id="dyn-poll", interval=500, n_intervals=0),
            # Per tab: the screen it shows, the values last put in its form, and
            # the agent changes it has applied.
            dcc.Store(id="dyn-target", storage_type="memory"),
            dcc.Store(id="dyn-shown", storage_type="memory",
                      data={"revision": screen.revision}),
            dcc.Store(id="dyn-last", storage_type="memory", data=screen.start),
            dcc.Store(id="dyn-seen-inputs", storage_type="memory",
                      data=state.pending_inputs.read(None)[1]),
            dcc.Store(id="dyn-seen-outputs", storage_type="memory",
                      data=state.pending_outputs.read(None)[1]),
            dcc.Store(id="dyn-seen-notices", storage_type="memory",
                      data=state.read_notices(None)[1]),
            dmc.NotificationContainer(id="notification-container"),
        ]
        return dmc.MantineProvider(body)

    # ----- keeping it live ------------------------------------------------- #

    def register(self, app) -> None:
        """Wire the page: refresh, mirror, drains and Run."""
        self.bind(app)
        app.index_string = app.index_string.replace("{%css%}", "{%css%}" + _PHONE_CSS, 1)
        state = self.state
        props = sorted({"value", "checked", "contents", "date"} | {
            c.component_property for f in self.offered.values() for c in f.components.values()})

        def ids(prop):
            return {"role": "dyn-input", "name": ALL, "prop": prop}

        form_state = [State(ids(p), p) for p in props] + [State(ids(p), "id") for p in props]

        def form_values(columns):
            n = len(props)
            return {
                i["name"]: v
                for values, names in zip(columns[:n], columns[n:])
                for v, i in zip(values, names)
            }

        def as_json(screen, values):
            """Widget values as the contract reads them (see FastDash's mirror)."""
            comps = {c.id: c for c in screen.inputs_with_ids}
            out = {}
            for k, v in values.items():
                if k not in comps:
                    continue
                v = _utils._jsonify_for_mcp(_utils._coerce_sequence(
                    _utils._emptied_number(v, comps[k]), comps[k]))
                options = screen.entries[k].get("options") or []
                if isinstance(v, str) and v not in options:
                    v = next((o for o in options if str(o) == v), v)
                out[k] = v
            return out

        # A tab that is behind asks for the new screen. Two steps, so the form's
        # values (an upload can be megabytes) travel only when one is needed.
        @app.callback(
            Output("dyn-target", "data"),
            Input("dyn-poll", "n_intervals"),
            State("dyn-shown", "data"),
            State("dyn-target", "data"),
            prevent_initial_call=True,
        )
        def notice_new_screen(_n, shown, target):
            revision = self.current.revision
            if revision in ((shown or {}).get("revision"), target):
                return no_update
            return revision

        @app.callback(
            Output("dyn-heading", "children"),
            Output("dyn-form", "children"),
            Output("dyn-outputs", "children"),
            Output("dyn-outputs", "style"),
            Output({"role": "dyn-slot", "slot": ALL}, "style"),
            Output({"role": "dyn-slot-label", "slot": ALL}, "children"),
            Output("dyn-message", "children", allow_duplicate=True),
            Output("dyn-shown", "data"),
            Output("dyn-last", "data", allow_duplicate=True),
            Output("dyn-seen-inputs", "data", allow_duplicate=True),
            Input("dyn-target", "data"),
            State("dyn-shown", "data"),
            State("dyn-seen-inputs", "data"),
            State({"role": "dyn-slot", "slot": ALL}, "id"),
            *form_state,
            prevent_initial_call=True,
        )
        def refresh(_target, shown, seen, slots, *columns):
            old = self._past.get((shown or {}).get("revision"))
            screen = self.current
            keep = {}
            if old is not None:
                keep = screen.carried_over(old, as_json(old, form_values(columns)))
            # What an agent set since this tab last looked goes on top.
            pending, revision = state.pending_inputs.read(seen)
            keep.update({k: v for k, v in pending.items()
                         if k in screen.entries and screen.value_error(k, v) is None})
            if (old is not None and old.inputs_with_ids is screen.inputs_with_ids
                    and old.labels == screen.labels and not pending):
                form = last = no_update          # only the layout or title changed
            else:
                form, last = self._form(screen, keep), {**screen.start, **keep}
            if old is not None and old.offered is screen.offered:
                # Same outputs: move the slots, leave the results on the page.
                outputs = no_update
                styles = [_slot_style(s["slot"], screen.layout) for s in slots]
                names = dict(zip(SLOT_LETTERS, screen.outputs_with_ids))
                titles = [screen.label(names[s["slot"]]) for s in slots]
            else:
                outputs = self._slots(screen, self._results(screen))
                styles = titles = [no_update] * len(slots)
            return (self._heading(screen), form, outputs, _grid_style(screen.layout), styles,
                    titles, None, {"revision": screen.revision}, last, revision)

        # Browser -> server: what a person types is what an agent reads and runs
        # with. Only a real edit counts, not a form that was just drawn.
        @app.callback(
            Output("dyn-last", "data"),
            *[Input(ids(p), p) for p in props],
            *[State(ids(p), "id") for p in props],
            State("dyn-shown", "data"),
            State("dyn-last", "data"),
            prevent_initial_call=True,
        )
        def mirror(*columns):
            *columns, shown, last = columns
            screen = self.current
            if (shown or {}).get("revision") != screen.revision:
                return no_update                 # about to be refreshed
            values, last = as_json(screen, form_values(columns)), last or {}
            changed = {k: v for k, v in values.items() if v != last.get(k)}
            if not changed:
                return no_update
            state.inputs = {**state.inputs, **changed}
            return {**last, **changed}

        # Server -> browser: an agent's set_input. Waits until the tab shows the
        # current screen, so a value never lands on a form about to go away.
        @app.callback(
            *[Output(ids(p), p) for p in props],
            Output("dyn-last", "data", allow_duplicate=True),
            Output("dyn-seen-inputs", "data"),
            Input("dyn-poll", "n_intervals"),
            State("dyn-shown", "data"),
            State("dyn-seen-inputs", "data"),
            State("dyn-last", "data"),
            *[State(ids(p), "id") for p in props],
            prevent_initial_call=True,
        )
        def drain_inputs(_n, shown, seen, last, *names):
            idle = [[no_update] * len(column) for column in names]
            pending, revision = state.pending_inputs.read(seen)
            screen = self.current
            if (shown or {}).get("revision") != screen.revision or not pending:
                return (*idle, no_update, no_update)
            comps = {c.id: c for c in screen.inputs_with_ids}
            pending = {k: v for k, v in pending.items() if k in comps}
            values = [
                [_utils._sequence_for_widget(pending[i["name"]], comps[i["name"]])
                 if i["name"] in pending else no_update for i in column]
                for column in names
            ]
            return (*values, {**(last or {}), **pending}, revision)

        @app.callback(
            Output("dyn-outputs", "children", allow_duplicate=True),
            Output("dyn-seen-outputs", "data"),
            Input("dyn-poll", "n_intervals"),
            State("dyn-shown", "data"),
            State("dyn-seen-outputs", "data"),
            prevent_initial_call=True,
        )
        def drain_outputs(_n, shown, seen):
            pending, revision = state.pending_outputs.read(seen)
            screen = self.current
            if (shown or {}).get("revision") != screen.revision or revision == seen:
                return no_update, no_update
            if not any(o.id in pending for o in screen.outputs_with_ids):
                return no_update, revision
            return self._slots(screen, {**self._results(screen), **pending}), revision

        if state.notify_activity:
            @app.callback(
                Output("notification-container", "sendNotifications"),
                Output("dyn-seen-notices", "data"),
                Input("dyn-poll", "n_intervals"),
                State("dyn-seen-notices", "data"),
                prevent_initial_call=True,
            )
            def drain_notices(_n, seen):
                notes, revision = state.read_notices(seen)
                return (_mcp.agent_notifications(notes) if notes else no_update,
                        no_update if revision == seen else revision)

        @app.callback(
            Output("dyn-outputs", "children", allow_duplicate=True),
            Output("dyn-message", "children"),
            Input("dyn-run", "n_clicks"),
            State("dyn-shown", "data"),
            *form_state,
            running=[(Output("dyn-run", "loading"), True, False)],
            prevent_initial_call=True,
        )
        def run(n_clicks, shown, *columns):
            if not n_clicks:
                return no_update, no_update
            # The screen this tab shows, which may be one behind the agent's.
            screen = self._past.get((shown or {}).get("revision"))
            if screen is None:
                return no_update, _message("This page is out of date. Reload it to continue.")
            try:
                results = self.run(screen, form_values(columns))
                current = self.current
                if current.offered is not screen.offered:
                    return no_update, _message("The screen changed while this ran. Run it again.")
                return self._slots(current, results), None
            except Exception as e:               # noqa: BLE001 - shown to the person
                text = str(e) if isinstance(e, _utils.MissingInputError) else (
                    _utils._friendly_error_message(str(e)))
                return no_update, _message(text)

    def _results(self, screen) -> dict:
        """The last run an agent made of this screen's function, if any."""
        outputs = dict(self.state.outputs)
        return {o.id: outputs[o.id] for o in screen.outputs_with_ids if o.id in outputs}

    @staticmethod
    def run(screen, values) -> dict:
        """Run ``screen`` on the values of its widgets; ``{output id: result}``."""
        comps = screen.inputs_with_ids
        args = _utils._transform_inputs(
            [values.get(c.id) for c in comps], [c.tag for c in comps], comps)
        names = [c.id for c in comps]
        _utils._check_required_inputs(screen.callback_fn, args, comps, names=names)
        result = _utils._drain_generator(
            _utils._call_callback_with_kwargs(screen.callback_fn, dict(zip(names, args))))
        results = list(result) if isinstance(result, tuple) else [result]
        _utils._check_return_arity(results, len(screen.outputs_with_ids), screen.offered.name)
        return {o.id: r for o, r in zip(screen.outputs_with_ids, results)}


def _message(text):
    return dmc.Alert(text, color="red", variant="light")


def _allows_none(hint) -> bool:
    return typing.get_origin(hint) in (typing.Union, types.UnionType)


def _holds(component, hint, value) -> bool:
    """Whether a freshly narrowed widget can start on the app's own default."""
    _base, options, span, _nullable = _unwrap(hint)
    if options is not None:
        return str(value) in [str(o) for o in options]
    if span is not None:
        return value in span
    return True
