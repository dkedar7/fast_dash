"""Model Context Protocol (MCP) server for Fast Dash apps.

As of v0.4, fast_dash mounts **Dash's native MCP server** (Dash >= 4.3) on the
same Flask app instead of running a separate FastMCP server on a second port.

What an agent sees
-------------------

* **Native Dash resources** (read-only, delegated to Dash): ``dash://layout``,
  ``dash://components``, and the ``get_dash_component`` tool — Dash's
  introspection of the live component tree.
* **fast_dash tools** (registered via ``dash.mcp.mcp_enabled``) that *drive the
  live app* — the stateful counterpart to Dash's stateless "ask the app"
  callback tools:
    - ``set_input(component_id, value)`` / ``set_inputs({...})``
    - ``invoke(inputs=None)`` — run the callback with the current input mirror
    - ``set_form(specs)`` — DynamicDash only
    - ``set_screen(function, signature, layout)`` — ``DynamicDash(functions=...)``
    - ``get_invocation(index)`` — full kwargs+result from history
    - ``list_component_types()``

Usage::

    from fast_dash import fastdash

    @fastdash(mcp_server=True)
    def search_db(query: str, limit: int = 10) -> list[str]:
        '''Search the user database.'''
        ...

The web app and the MCP server now share one port. Agents connect at
``http://<host>:<port>/mcp`` (e.g. ``http://localhost:8080/mcp``) over
streamable-HTTP::

    {"servers": {"my-app": {"url": "http://localhost:8080/mcp"}}}

Why native
----------

Dash 4.3 ships the resource/transport/result-formatting layer fast_dash used
to hand-build on FastMCP. Delegating it drops a separate port, the ``mcp``/
``uvicorn`` server plumbing, and our bespoke result serialization (Dash formats
Plotly figures, DataFrames, etc.). fast_dash keeps only what Dash's *stateless*
MCP doesn't do: tools that mutate the running app and reflect into the live
browser (via the v0.2 ``dcc.Interval`` drain; WebSocket ``set_props`` push is a
later stage).

Limitations
-----------

* **Single app per process.** Tool registration uses Dash's global
  ``mcp_enabled`` registry keyed by tool name, so two MCP-enabled fast_dash
  apps in one process would collide.
* **No auth on the MCP route by default.** It shares the web app's host/port;
  bind to loopback in development. ``run()`` warns when it binds a non-loopback
  host, and the route itself warns, once, the first time a request reaches it
  from a non-loopback address, which also covers ``gunicorn``/``uvicorn
  app:server`` deploys that never call ``run()`` (#363). ``mcp_auth=`` (or the
  ``FASTDASH_MCP_TOKEN`` env var) makes the route require a bearer token, which
  also silences both warnings (#427).
* Multi-function and steps modes skip the MCP surface.
"""

from __future__ import annotations

import base64
import binascii
import collections
import contextvars
import datetime
import difflib
import functools
import hmac
import inspect
import ipaddress
import json
import os
import threading
import time
import uuid
import warnings
import weakref
from typing import Any

# Holder kept for backwards compatibility with older imports/tests.
_active_mcp_thread = None

# Weakref to the app that owns this process's MCP tool registry. Dash keys that
# registry by tool name process-globally, so only one fast_dash app can own it;
# a second mount raises rather than silently repointing both endpoints (#171).
# The registry's tool closures keep the owner alive, so garbage collection never
# frees the slot: an app gives it up only through ``_release_mcp`` (run when its
# last ``mcp_test_client()`` closes, #457). The weakref just avoids pinning the
# app once the slot is released.
_mcp_owner = None

# Addresses that keep the (unauthenticated) /mcp route on this machine.
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1", "[::1]"})

# The env var ``mcp_auth=None`` reads its bearer token from (#427). Keeping the
# token in the environment keeps it out of source and logs.
MCP_TOKEN_ENV = "FASTDASH_MCP_TOKEN"


def check_mcp_auth(value):
    """Validate the ``mcp_auth=`` argument and return its normal form (#427).

    * ``None`` -- the token in ``$FASTDASH_MCP_TOKEN`` if that is set, else no
      auth (today's behavior).
    * ``False`` -- no auth, even if ``$FASTDASH_MCP_TOKEN`` is set.
    * a string, or a list of strings -- the bearer token(s) to accept.
    * a callable ``check(request) -> bool`` -- a custom check. It gets the
      backend's request object (Flask's ``request``, or a Starlette ``Request``
      on ``backend="fastapi"``); an exception counts as a refusal.

    Returns ``None`` (no auth), a tuple of tokens, or the callable.
    """
    if value is False:
        return None
    if value is None:
        token = os.getenv(MCP_TOKEN_ENV, "").strip()
        return (token,) if token else None
    if callable(value):
        return value
    if isinstance(value, str):
        tokens = (value,)
    elif isinstance(value, (list, tuple, set, frozenset)):
        tokens = tuple(value)
    else:
        raise ValueError(
            "mcp_auth must be a bearer token string, a list of tokens, a "
            "callable check(request) -> bool, None (read $%s) or False (no "
            "auth), got %r." % (MCP_TOKEN_ENV, type(value).__name__)
        )
    if not tokens or any(not isinstance(t, str) or not t.strip() for t in tokens):
        raise ValueError(
            "mcp_auth tokens must be non-empty strings; an empty token would "
            "let a request with an empty 'Authorization: Bearer' header in."
        )
    return tuple(t.strip() for t in tokens)


def _bearer_ok(header, tokens) -> bool:
    """True when ``header`` is ``Bearer <one of tokens>``. Constant-time."""
    scheme, _, cred = (header or "").strip().partition(" ")
    cred = cred.strip()
    if scheme.lower() != "bearer" or not cred:
        return False
    given = cred.encode("utf-8")
    ok = False
    for token in tokens:
        # Compare against every token so timing doesn't reveal which matched.
        ok |= hmac.compare_digest(given, token.encode("utf-8"))
    return ok


def _auth_allows(auth, request, header) -> bool:
    """Whether a request to /mcp passes ``auth`` (from check_mcp_auth)."""
    if auth is None:
        return True
    if callable(auth):
        try:
            return bool(auth(request))
        except Exception as exc:  # noqa: BLE001 - fail closed
            warnings.warn(
                "mcp_auth check raised %s: %s; the request was refused."
                % (type(exc).__name__, exc),
                stacklevel=2,
            )
            return False
    return _bearer_ok(header, auth)


def _unauthorized_body(auth) -> bytes:
    """The JSON-RPC error a refused /mcp request gets, with its 401."""
    message = (
        "Unauthorized: this /mcp endpoint needs an 'Authorization: Bearer "
        "<token>' header with the app's mcp_auth token."
        if not callable(auth) else
        "Unauthorized: this /mcp endpoint's mcp_auth check refused the request."
    )
    return json.dumps({
        "jsonrpc": "2.0",
        "id": None,
        "error": {"code": -32001, "message": message},
    }).encode("utf-8")


_WWW_AUTHENTICATE = 'Bearer realm="mcp"'


def _install_flask_mcp_auth(fd, mcp_path) -> None:
    """Refuse an unauthenticated /mcp request with 401 before Dash sees it (#427).

    Registered before every other /mcp hook, so no tool -- and no progress
    stream -- runs for a request that fails the check. No-op without auth.
    """
    auth = getattr(fd, "_mcp_auth", None)
    if auth is None:
        return
    server = getattr(fd.app, "server", None)
    if server is None or not hasattr(server, "before_request"):
        raise RuntimeError(
            "mcp_auth is set but this server has no request hook to enforce it "
            "on; refusing to serve /mcp unauthenticated."
        )
    url = (fd.app.config.routes_pathname_prefix + mcp_path.strip("/")).rstrip("/")
    body = _unauthorized_body(auth)

    def require_auth():
        from flask import Response, request

        if request.method == "OPTIONS" or request.path.rstrip("/") != url:
            return None
        if _auth_allows(auth, request, request.headers.get("Authorization")):
            return None
        return Response(body, status=401, mimetype="application/json",
                        headers={"WWW-Authenticate": _WWW_AUTHENTICATE})

    # Flask runs before_request hooks in order and stops at the first response,
    # so this must be the first /mcp hook. Put it at the front to be sure.
    funcs = server.before_request_funcs.setdefault(None, [])
    funcs.insert(0, require_auth)


def effective_bind_host(run_kwargs: dict | None) -> str:
    """The address the server will actually bind to.

    Mirrors Dash's own default (``HOST`` env var, else loopback), so callers
    see the same host the dev server will use.
    """
    host = (run_kwargs or {}).get("host")
    return host or os.getenv("HOST") or "127.0.0.1"


def warn_if_exposed(run_kwargs: dict | None, *, stacklevel: int = 3) -> None:
    """Warn when MCP is enabled on a socket reachable from off-box.

    The MCP route is mounted on the Dash app itself, so what decides who can
    reach it is the *server's* bind address -- ``run_kwargs["host"]`` (or the
    ``HOST`` env var). The legacy ``mcp_host`` kwarg has not bound anything
    since MCP moved onto the shared port, so warning on it gave a false
    all-clear to ``mcp_server=True, run_kwargs={"host": "0.0.0.0"}`` -- the one
    configuration that actually exposes an unauthenticated tool endpoint (#149).
    """
    host = effective_bind_host(run_kwargs)
    if host in LOOPBACK_HOSTS:
        return
    owner = _mcp_owner() if _mcp_owner is not None else None
    if owner is not None and getattr(owner, "_mcp_auth", None) is not None:
        return                    # the route checks credentials (#427)
    if owner is not None:
        owner._mcp_exposure_warned = True    # one warning per app, not two (#363)
    warnings.warn(
        f"mcp_server=True with host={host!r} serves the /mcp endpoint on a "
        "non-loopback address. That endpoint has no authentication: anyone who "
        "can reach this port can read your app's state and invoke your callback. "
        "Bind to 127.0.0.1 unless you have put an authenticating proxy in front.",
        stacklevel=stacklevel,
    )


def _is_loopback(addr) -> bool:
    """True for a loopback client address; also for one that isn't an IP.

    A test client reports a name like ``"testclient"``; treating what can't be
    parsed as local keeps the warning for real off-box clients.
    """
    try:
        ip = ipaddress.ip_address(str(addr).strip("[]"))
    except ValueError:
        return True
    mapped = getattr(ip, "ipv4_mapped", None)
    return (mapped or ip).is_loopback


def _warn_on_remote_client() -> None:
    """Warn once when the unauthenticated /mcp is reached from off-box (#363).

    ``run()`` checks the bind host, but ``gunicorn app:server`` and ``uvicorn
    app:server`` never call ``run()``, and fast_dash never sees their
    ``--bind``/``--host``. The client address of a request to /mcp is what
    every serving path has, so the route checks that itself. Never raises.
    """
    try:
        fd = _mcp_owner() if _mcp_owner is not None else None
        if fd is None or getattr(fd, "_mcp_exposure_warned", False):
            return
        if getattr(fd, "_mcp_auth", None) is not None:
            return                # the route checks credentials (#427)
        addr = fd.app.backend.request_adapter().remote_addr
        if not addr or _is_loopback(addr):
            return
        fd._mcp_exposure_warned = True
    except Exception:  # noqa: BLE001 - a warning must never break a request
        return
    warnings.warn(
        f"mcp_server=True: the /mcp endpoint just took a request from {addr}, "
        "a non-loopback address. That endpoint has no authentication: anyone "
        "who can reach this server can read your app's state and invoke your "
        "callback. If that isn't intended, bind the server to 127.0.0.1 "
        "(gunicorn --bind / uvicorn --host) or put an authenticating proxy in "
        "front. This warning is shown once.",
        stacklevel=2,
    )


def _patch_remote_client_warning() -> None:
    """Run _warn_on_remote_client before Dash handles each /mcp message.

    Best-effort and idempotent, like _patch_tool_images.
    """
    try:
        from dash.mcp import _server
    except Exception:  # noqa: BLE001
        return
    stock = getattr(_server, "_process_mcp_message", None)
    if stock is None or getattr(stock, "_fastdash_exposure_patched", False):
        return

    @functools.wraps(stock)
    def process(data, *args, **kwargs):
        _warn_on_remote_client()
        return stock(data, *args, **kwargs)

    process._fastdash_exposure_patched = True
    _server._process_mcp_message = process


# Set while an ``invoke`` runs on behalf of a caller that asked for progress
# (#371): a function taking one frame's text. ``invoke`` reads it in the worker
# thread the progress stream runs the tool on.
_PROGRESS = contextvars.ContextVar("fastdash_mcp_progress", default=None)

# A progress message is a frame's text, cut to its last this-many characters: a
# growing stream's newest part is at the end.
PROGRESS_MESSAGE_MAX_CHARS = 2000


def _progress_message(fd, frame, secrets):
    """One yielded frame as the text of a progress notification."""
    from fast_dash.utils import _summarize_for_history

    split = isinstance(frame, tuple) or (_is_dynamic(fd) and isinstance(frame, list))
    if split:
        ids = [d["id"] for d in _enumerate_outputs(fd)]
        text = json.dumps({i: _summarize_for_history(v) for i, v in zip(ids, frame)},
                          default=str)
    elif isinstance(frame, str):
        text = frame
    else:
        text = json.dumps(_summarize_for_history(frame), default=str)
    text = _scrub_secrets(text, secrets)
    if not isinstance(text, str):
        text = json.dumps(text, default=str)
    n = PROGRESS_MESSAGE_MAX_CHARS
    return text if len(text) <= n else "..." + text[-(n - 3):]


def _progress_token(data):
    """The progressToken of an ``invoke`` call that asked for progress, else None."""
    if not isinstance(data, dict) or data.get("method") != "tools/call":
        return None
    params = data.get("params") or {}
    if not isinstance(params, dict) or params.get("name") != "invoke":
        return None
    token = (params.get("_meta") or {}).get("progressToken")
    if isinstance(token, bool) or not isinstance(token, (str, int)):
        return None
    return token


_STREAM_DONE = object()


# --- Cancelling an in-flight invoke (#420) -------------------------------- #
# Set while an ``invoke`` runs: a threading.Event the run checks at each yield.
# It is set by the client's ``notifications/cancelled`` or by the progress
# stream noticing the client went away.
_CANCEL = contextvars.ContextVar("fastdash_mcp_cancel", default=None)
# JSON-RPC request id -> the Events of the runs started under it. Dash keeps
# one MCP session for every client, so the id is all a cancel can name.
_INFLIGHT: dict = {}
_INFLIGHT_LOCK = __import__("threading").Lock()
_CANCELLED = object()


def _invoke_request_id(data):
    """The JSON-RPC id of a ``tools/call`` for ``invoke``, else None."""
    if not isinstance(data, dict) or data.get("method") != "tools/call":
        return None
    params = data.get("params") or {}
    if not isinstance(params, dict) or params.get("name") != "invoke":
        return None
    rid = data.get("id")
    if isinstance(rid, bool) or not isinstance(rid, (str, int)):
        return None
    return rid


def _register_run(rid):
    import threading

    event = threading.Event()
    with _INFLIGHT_LOCK:
        _INFLIGHT.setdefault(rid, []).append(event)
    return event


def _unregister_run(rid, event):
    with _INFLIGHT_LOCK:
        events = _INFLIGHT.get(rid) or []
        if event in events:
            events.remove(event)
        if not events:
            _INFLIGHT.pop(rid, None)


def _handle_cancel_notification(data):
    """Flag the run a ``notifications/cancelled`` names. True if it was one.

    Two runs in flight under the same id (two agents counting from 1) can't
    be told apart, so neither is stopped: cancelling the wrong agent's run
    would be worse than finishing both.
    """
    if not isinstance(data, dict) or data.get("method") != "notifications/cancelled":
        return False
    rid = (data.get("params") or {}).get("requestId")
    if isinstance(rid, bool) or not isinstance(rid, (str, int)):
        return True
    with _INFLIGHT_LOCK:
        events = list(_INFLIGHT.get(rid) or [])
    if len(events) == 1:
        events[0].set()
    return True


def _drain_cancellable(gen, push, cancel):
    """``_drain_generator`` that stops at a yield once ``cancel`` is set."""
    if inspect.isasyncgen(gen):
        from fast_dash.utils import _run_async_coro

        async def _drain_async_cancellable():
            last = None
            try:
                if cancel.is_set():
                    return _CANCELLED
                async for last in gen:
                    if push is not None:
                        push(last)
                    if cancel.is_set():
                        return _CANCELLED
                return last
            finally:
                await gen.aclose()

        return _run_async_coro(_drain_async_cancellable)

    last = None
    if cancel.is_set():
        gen.close()
        return _CANCELLED
    for last in gen:
        if push is not None:
            push(last)
        if cancel.is_set():
            gen.close()           # runs the callback's finally / with blocks
            return _CANCELLED
    return last


def _start_progress_run(data, token):
    """Run the ``invoke`` call in a worker thread; return the event queue.

    The queue gets one ``notifications/progress`` message per yielded frame,
    then ``(_STREAM_DONE, response)``. The thread runs in a copy of this
    context, so Dash's app lookup (and the ASGI request) carry over.
    """
    import itertools
    import queue
    import threading

    from dash.mcp import _server

    events = queue.Queue()
    count = itertools.count(1)
    rid = _invoke_request_id(data)
    cancel = _register_run(rid) if rid is not None else None
    events.cancel = cancel

    def hook(message):
        events.put({"jsonrpc": "2.0", "method": "notifications/progress",
                    "params": {"progressToken": token, "progress": next(count),
                               "message": message}})

    def work():
        _PROGRESS.set(hook)
        _CANCEL.set(cancel)
        try:
            response = _server._process_mcp_message(data)
        except Exception as e:  # noqa: BLE001 - always answer the call
            response = {"jsonrpc": "2.0", "id": data.get("id"),
                        "error": {"code": -32603, "message": f"{type(e).__name__}: {e}"}}
        finally:
            if cancel is not None:
                _unregister_run(rid, cancel)
        events.put((_STREAM_DONE, response))

    ctx = contextvars.copy_context()
    threading.Thread(target=ctx.run, args=(work,), daemon=True,
                     name="fastdash-mcp-progress").start()
    return events


def _sse(message):
    return f"event: message\ndata: {json.dumps(message)}\n\n"


def _wants_progress(accept, data):
    """The progressToken when this POST should be answered as a stream."""
    if "text/event-stream" not in (accept or ""):
        return None
    return _progress_token(data)


def _install_flask_progress_stream(fd, mcp_path):
    """Answer an ``invoke`` that carries a progressToken as an SSE stream (#371).

    Dash answers every POST /mcp with one JSON body, so a tool can't send
    anything until it returns. For that one case this answers instead: one
    progress notification per frame the callback yields, then the result.
    Every other request goes to Dash unchanged.
    """
    server = getattr(fd.app, "server", None)
    if server is None or not hasattr(server, "before_request"):
        return
    url = (fd.app.config.routes_pathname_prefix + mcp_path.strip("/")).rstrip("/")

    def progress_stream():
        from flask import Response, g, request

        if request.method != "POST" or request.path.rstrip("/") != url:
            return None
        data = request.get_json(silent=True)
        if _handle_cancel_notification(data):
            return None                   # Dash still answers it (202)
        token = _wants_progress(request.headers.get("Accept"), data)
        if token is None:
            rid = _invoke_request_id(data)
            if rid is not None:
                # A plain invoke runs in this request: let a cancel reach it.
                event = _register_run(rid)
                _CANCEL.set(event)
                g.fastdash_cancel = (rid, event)
            return None
        _warn_on_remote_client()
        events = _start_progress_run(data, token)

        def body():
            done = False
            try:
                while True:
                    item = events.get()
                    if isinstance(item, tuple) and item[0] is _STREAM_DONE:
                        done = True
                        yield _sse(item[1])
                        return
                    yield _sse(item)
            finally:
                # The client went away mid-run: stop at the next yield (#420).
                if not done and events.cancel is not None:
                    events.cancel.set()

        resp = Response(body(), mimetype="text/event-stream")
        resp.headers["Cache-Control"] = "no-cache, no-transform"
        session = request.headers.get("Mcp-Session-Id")
        if session:
            resp.headers["Mcp-Session-Id"] = session
        return resp

    def release_run(_exc=None):
        from flask import g

        entry = g.pop("fastdash_cancel", None)
        if entry is not None:
            _unregister_run(*entry)
            _CANCEL.set(None)         # a reused thread must not inherit it

    server.before_request(progress_stream)
    server.teardown_request(release_run)


AGENT_ACTIVITY_MODES = (None, "notify")
NOTICE_VALUE_MAX_CHARS = 40
# A rejected dropdown value lists every option up to this many (#468).
OPTIONS_IN_ERROR_MAX = 20
NOTICE_MAX_INPUTS = 4
# A notice is news only while it is fresh: with no browser open nothing drains
# the queue, so it keeps only the newest few and a page loaded later doesn't
# get a burst of stale notices.
NOTICE_MAX_AGE_S = 10.0
NOTICE_MAX_QUEUED = 10


def check_agent_activity(value):
    """Validate the ``agent_activity=`` argument; return it unchanged."""
    if value not in AGENT_ACTIVITY_MODES:
        raise ValueError(
            "agent_activity must be 'notify' (show a notice in the browser when "
            "an agent sets an input or runs the app) or None (no notice), got "
            "%r." % (value,)
        )
    return value


def agent_notifications(messages):
    """Mantine ``sendNotifications`` payload for queued agent-activity notices."""
    return [
        {
            "action": "show",
            "id": f"fd-agent-activity-{uuid.uuid4().hex}",
            "title": "Agent",
            "message": m,
            "color": "violet",
            "autoClose": 4000,
        }
        for m in messages
    ]


def _notice_value(value):
    """A short, display-safe rendering of one value for a notice."""
    try:
        text = json.dumps(value, ensure_ascii=False, default=str)
    except Exception:  # noqa: BLE001 - a notice never breaks a tool call
        text = str(value)
    if len(text) > NOTICE_VALUE_MAX_CHARS:
        text = text[: NOTICE_VALUE_MAX_CHARS - 3] + "..."
    return text


def _notice_assignments(pairs):
    """``n = 42, factor = 3`` for (id, value) pairs, capped at a few."""
    pairs = list(pairs)
    parts = [f"{k} = {_notice_value(v)}" for k, v in pairs[:NOTICE_MAX_INPUTS]]
    if len(pairs) > NOTICE_MAX_INPUTS:
        parts.append(f"{len(pairs) - NOTICE_MAX_INPUTS} more")
    return ", ".join(parts)


class PendingQueue(dict):
    """A queue of agent changes that several browser tabs each get to read.

    A drain no longer takes a change away from the other tabs (#506): every
    open tab applies an agent's change, so the queue keeps the latest value
    for each id and counts its writes instead of emptying itself.

    ``revision`` counts writes over the whole queue; ``versions`` says which
    revision wrote each id. A tab passes the revision it last applied to
    ``read`` and gets only the ids written after that -- so a field the human
    edited by hand is not overwritten again by a change they already saw.

    Agents write from other threads than the tabs read from, so a value and its
    revision always change, and are always read, together under the lock.
    """

    def __init__(self) -> None:
        super().__init__()
        self.revision: int = 0
        self.versions: dict[str, int] = {}
        self._lock = threading.Lock()

    def __setitem__(self, key, value) -> None:
        with self._lock:
            super().__setitem__(key, value)
            self.revision += 1
            self.versions[key] = self.revision

    def take(self) -> dict[str, Any]:
        """Empty the queue and return what was in it."""
        with self._lock:
            out = dict(self)
            self.clear()
            self.versions.clear()
        return out

    def read(self, seen: int | None) -> tuple[dict[str, Any], int]:
        """What was written after revision ``seen``, and the revision now.

        ``None`` is a page that just loaded: it gets no earlier changes.
        """
        with self._lock:
            if seen is None:
                return {}, self.revision
            return {
                key: value
                for key, value in self.items()
                if self.versions.get(key, 0) > seen
            }, self.revision


class MCPState:
    """Server-side mirror of a fast_dash app's input/output state.

    Shared between the Dash request thread (mirror + drain callbacks) and the
    MCP tool handlers (reads/writes). CPython's GIL makes single-key writes
    safe; ``deque(maxlen=N)`` is thread-safe for ``append``.

    MCP tools also write to ``pending_inputs`` / ``pending_specs`` /
    ``pending_outputs``; a Dash ``dcc.Interval`` drain reads these and applies
    them to the live UI (v0.2 server -> browser push). Reading does not consume
    a change: every open tab gets it (#506).
    """

    def __init__(self, history_size: int = 20):
        self.inputs: dict[str, Any] = {}
        self.outputs: dict[str, Any] = {}
        self.history: collections.deque = collections.deque(maxlen=history_size)
        self.full_history: collections.OrderedDict = collections.OrderedDict()
        self._history_size = history_size
        self.pending_inputs: PendingQueue = PendingQueue()
        self._pending_form: PendingQueue = PendingQueue()
        self.pending_outputs: PendingQueue = PendingQueue()
        # The form currently on screen (DynamicDash). Unlike pending_specs
        # (popped by the browser drain), this persists so describe_app can report
        # the form's contract — even after a browser renders it or a different
        # agent reconnects. Always write it through set_current_specs.
        self.current_specs: list[dict] | None = None
        # Every field ever declared a PasswordInput on this app. Accumulates and
        # never shrinks: a credential that was in the mirror must stay masked
        # even after the form that declared it is replaced.
        self.secret_ids: set = set()
        # agent_activity="notify": each agent change queues a short notice the
        # browser drain shows as a toast, so a human watching can tell an
        # agent's edit from their own (#377). Off unless the app turns it on.
        self.notify_activity: bool = False
        self._notices: collections.deque = collections.deque(maxlen=NOTICE_MAX_QUEUED)
        self._notice_revision: int = 0
        self._notice_lock = threading.Lock()

    @property
    def pending_notices(self) -> list[str]:
        return [m for _, _, m in list(self._notices)]

    def add_notice(self, message: str) -> None:
        if self.notify_activity:
            with self._notice_lock:
                self._notice_revision += 1
                self._notices.append(
                    (self._notice_revision, time.monotonic(), message))

    def read_notices(self, seen: int | None) -> tuple[list[str], int]:
        """Fresh notices added after revision ``seen``, and the revision now.

        Like the queues above, reading leaves them for the other tabs (#506),
        and a page that just loaded (``None``) gets no earlier ones.
        """
        cutoff = time.monotonic() - NOTICE_MAX_AGE_S
        with self._notice_lock:
            if seen is None:
                return [], self._notice_revision
            return [m for rev, ts, m in self._notices
                    if rev > seen and ts >= cutoff], self._notice_revision

    def pop_pending_notices(self) -> list[str]:
        """The queued notices still fresh enough to show, oldest first."""
        out, _ = self.read_notices(0)
        self._notices.clear()
        return out

    def set_current_specs(self, specs, keep=()) -> None:
        """Point the contract at the form that is now on screen.

        *Every* path that builds or replaces a DynamicDash form must call this —
        ``initial_specs``, a ``parent_control`` cascade, and an agent's
        ``set_form`` alike. The contract, the validators and the secret list are
        all derived from it, so a form the agent didn't build itself would
        otherwise have no contract at all: no ids to check, no options to
        enforce, no secrets to mask.

        Values belonging to fields the new form doesn't have are dropped, or
        describe_app would go on reporting them (in the clear, if one of them was
        a password) and ``invoke`` would go on passing them to the callback.
        """
        self.current_specs = [s for s in (specs or []) if isinstance(s, dict)]
        live = {s.get("name") for s in self.current_specs}
        live.update(keep)
        self.secret_ids.update(
            s["name"] for s in self.current_specs
            if s.get("type") == "PasswordInput" and s.get("name")
        )
        for key in [k for k in self.inputs if k not in live]:
            del self.inputs[key]
            self.pending_inputs.pop(key, None)

    def append_history(self, entry_summary: dict, entry_full: dict) -> int:
        self.history.append(entry_summary)
        idx = (
            next(reversed(self.full_history), -1) + 1
            if self.full_history
            else 0
        )
        self.full_history[idx] = entry_full
        while len(self.full_history) > self._history_size:
            self.full_history.popitem(last=False)
        return idx

    @property
    def pending_specs(self) -> list[dict] | None:
        return self._pending_form.get("specs")

    @pending_specs.setter
    def pending_specs(self, specs: list[dict] | None) -> None:
        if specs is None:
            self._pending_form.take()
        else:
            self._pending_form["specs"] = specs

    def read_pending_specs(self, seen: int | None) -> tuple[list[dict] | None, int]:
        """The form a tab at revision ``seen`` has yet to show, and the revision.

        A page that just loaded gets the agent's form while it is still the
        current one: ``describe_app`` reports that form, and someone opening the
        page after ``set_form`` would otherwise only see the placeholder.
        """
        changes, revision = self._pending_form.read(0 if seen is None else seen)
        specs = changes.get("specs")
        if seen is None and specs != self.current_specs:
            specs = None
        return specs, revision

    def pop_pending_inputs(self) -> dict[str, Any]:
        return self.pending_inputs.take()

    def pop_pending_specs(self) -> list[dict] | None:
        return self._pending_form.take().get("specs")

    def pop_pending_outputs(self) -> dict[str, Any]:
        return self.pending_outputs.take()


# --------------------------------------------------------------------------- #
# Introspection helpers (shared by the tools)
# --------------------------------------------------------------------------- #

def _is_fastdash_instance(obj) -> bool:
    """Duck-type FastDash without importing it (avoids circular import)."""
    return hasattr(obj, "callback_fn") and hasattr(obj, "app") and (
        hasattr(obj, "inputs_with_ids") or hasattr(obj, "_outputs_with_ids")
    )


def _is_dynamic(fd) -> bool:
    try:
        from fast_dash.dynamic import DynamicDash
        return isinstance(fd, DynamicDash)
    except Exception:
        return False


def _component_types() -> list[str]:
    try:
        from fast_dash.dynamic import COMPONENT_REGISTRY
        return sorted(COMPONENT_REGISTRY.keys())
    except Exception:
        return []


def _stringify_id(cid) -> str:
    if isinstance(cid, str):
        return cid
    import json
    return json.dumps(cid, sort_keys=True)


def _enumerate_inputs(fd) -> list[dict]:
    descriptors = []
    if hasattr(fd, "inputs_with_ids") and fd.inputs_with_ids:
        for c in fd.inputs_with_ids:
            descriptors.append(
                {
                    "id": _stringify_id(c.id),
                    "tag": getattr(c, "tag", None),
                    "label": getattr(c, "label_", None),
                    "property": c.component_property,
                }
            )
    return descriptors


def _enumerate_outputs(fd) -> list[dict]:
    descriptors = []
    candidates = (
        getattr(fd, "outputs_with_ids", None)
        or getattr(fd, "_outputs_with_ids", None)
        or []
    )
    for c in candidates:
        descriptors.append(
            {
                "id": _stringify_id(c.id),
                "tag": getattr(c, "tag", None),
                "property": c.component_property,
            }
        )
    return descriptors


def _param_name_from_id(component_id: str, callback_fn=None) -> str:
    """Component id -> the callback keyword it feeds.

    FastDash prefixes some generated ids with ``input_``, so the prefix is
    stripped by default. But a *parameter can itself be named* ``input_...`` --
    the Quickstart's own ``input_text`` is -- and blindly stripping then called
    the callback with ``text=`` and raised TypeError, breaking that param on the
    MCP path while the UI path worked (#189). When the callback is available,
    an exact parameter match therefore wins over stripping.
    """
    if callback_fn is not None:
        try:
            if component_id in inspect.signature(callback_fn).parameters:
                return component_id
        except (TypeError, ValueError):
            pass
    if component_id.startswith("input_"):
        return component_id[len("input_"):]
    return component_id


def _coerce_for_callback(fd, kwargs):
    """Give the callback the types its hints promise, as the UI path does.

    ``_transform_inputs`` coerces a Select's option string back to the Enum
    member (#181), a picker's ISO string back to date/datetime (#182) and an
    upload's data URL to a PIL image -- but only on the UI callback path. The
    MCP drive path called the callback with the raw mirror values, so the same
    input driven by an agent and by a human produced *different argument types*
    and a realistic callback worked in the UI and broke over MCP (#186).
    """
    from fast_dash.utils import (
        _b64_to_pil, _coerce_date, _coerce_dict, _coerce_enum, _coerce_literal,
        _restore_assumed_default, _reveal_secret,
    )

    for comp in list(getattr(fd, "inputs_with_ids", None) or []):
        cid = _stringify_id(comp.id)
        param = _param_name_from_id(cid, getattr(fd, "callback_fn", None))
        key = cid if cid in kwargs else param if param in kwargs else None
        if key is None:
            continue
        # A concealed PasswordInput default travels as the mask; hand the
        # callback the real value, exactly as a UI Run does (#224).
        value = kwargs[key] = _restore_assumed_default(
            _reveal_secret(kwargs[key], comp), comp)
        if value is None:
            continue
        tag = getattr(comp, "tag", None)
        if tag == "Enum":
            kwargs[key] = _coerce_enum(value, comp)
        elif tag in ("Literal", "Annotated"):
            kwargs[key] = _coerce_literal(value, comp)
        elif tag == "Dictionary":
            kwargs[key] = _coerce_dict(value, comp)         # #231
        elif tag in ("Date", "Timestamp"):
            kwargs[key] = _coerce_date(value, tag)
        elif tag == "Image":
            try:
                kwargs[key] = _b64_to_pil(value)
            except Exception:             # noqa: BLE001 - leave odd values alone
                pass
        elif tag == "DataFrame":          # validated as CSV already (#466)
            from fast_dash.utils import _csv_uri_to_df

            kwargs[key] = _csv_uri_to_df(value, key)
    return kwargs


def _seed_input_mirror(fd) -> None:
    """Pre-populate the input mirror from component / signature defaults.

    The browser mirror callback only fires once a client renders the page; a
    headless agent would otherwise see ``null`` inputs and ``invoke()`` would
    silently fall back to defaults. DynamicDash has no static inputs, so this
    is a no-op there.
    """
    state: MCPState = fd._mcp_state
    components = getattr(fd, "inputs_with_ids", None) or []

    for c in components:
        cid = _stringify_id(c.id)
        if cid in state.inputs:
            continue
        prop = getattr(c, "component_property", "value")
        val = getattr(c, prop, None)
        if val is not None:
            state.inputs[cid] = val

    try:
        ids = {_stringify_id(c.id) for c in components}
        sig = inspect.signature(fd.callback_fn)
        for name, p in sig.parameters.items():
            if p.default is inspect.Parameter.empty:
                continue
            if name in ids and name not in state.inputs:
                # A scalar default IS the value. A list/dict/range default is the
                # component's *options* (dropdown / multi-select / slider
                # bounds), not its value — the browser renders None there, so
                # seed None (not the options) so describe_app's current_value is
                # type-consistent and invoke() matches a UI Run (issue #110).
                state.inputs[name] = (
                    p.default
                    if isinstance(p.default, (str, bool, int, float))
                    else None
                )
    except (TypeError, ValueError):
        pass

    _seed_dependents(fd, state, components)


def _seed_dependents(fd, state, components):
    """Give each ``depends_on`` child the value the browser gives it on load.

    A dependent dropdown is built empty; in the browser its cascade runs once
    at load (``prevent_initial_call=False``) against the parent's initial value.
    The mirror never ran it, so ``describe_app`` reported ``None`` and
    ``invoke()`` passed ``None`` while a UI Run passed the resolved value --
    for a list resolver (the README cascade, #204) and a scalar one (#246).
    """
    try:
        import dash as _dash

        from fast_dash.fast_dash import FastDash
    except Exception:
        return
    for c in components:
        resolver = getattr(c, "_depends_on_resolver", None)
        parent = getattr(c, "_depends_on_parent", None)
        if resolver is None or parent is None:
            continue
        cid = _stringify_id(c.id)
        if state.inputs.get(cid) is not None:
            continue
        try:
            _data, value = FastDash._apply_dependency_resolver(
                resolver, state.inputs.get(parent), _parent_component(fd, parent)
            )
        except Exception:
            continue
        if value is not _dash.no_update and value is not None:
            state.inputs[cid] = value


def _missing_value(fd, kwargs, param):
    """True when a required ``param`` has no usable value in ``kwargs`` (#463)."""
    if param not in kwargs:
        return True
    if kwargs[param] is not None:
        return False
    from fast_dash.utils import _accepts_none
    try:
        p = inspect.signature(fd.callback_fn).parameters.get(param)
    except (TypeError, ValueError):
        return False
    return p is not None and not _accepts_none(fd.callback_fn, p)


def _json_type_name(annotation, default="string") -> str:
    """Best-effort JSON-schema type name for a Python annotation.

    Unwraps ``Optional[T]`` / ``Union[T, None]`` (and PEP 604 ``T | None``) to
    the single non-``None`` member first, so an optional parameter reports the
    type it actually accepts instead of collapsing to ``"string"`` (issue #132).
    """
    try:
        import types as _types
        import typing

        # Unwrap Annotated[T, ...] to T. The metadata is not part of the value's
        # JSON type, and an Annotated carrying a *list* of options is itself
        # unhashable -- so leaving it wrapped made the dict lookup below raise
        # once the contract started reading Annotated metadata (issue #192).
        if hasattr(annotation, "__metadata__"):
            annotation = typing.get_args(annotation)[0]
        origin = typing.get_origin(annotation)
        is_union = origin is typing.Union or (
            hasattr(_types, "UnionType") and origin is _types.UnionType
        )
        if is_union:
            members = [a for a in typing.get_args(annotation) if a is not type(None)]
            if len(members) == 1:
                annotation = members[0]
    except Exception:
        pass
    try:
        return {
            int: "integer", float: "number", str: "string",
            bool: "boolean", list: "array", dict: "object",
        }.get(annotation, default)
    except TypeError:                 # unhashable annotation: not a scalar type
        return default


# JSON type each DynamicDash spec component emits. Lets describe_app report a
# uniform JSON ``type`` for both static and dynamic apps — a static app derived
# it from the callback annotation, a DynamicDash form has no annotations, so it
# derives it from the spec's component name here. The component name itself
# always stays in the ``tag`` field. (issue #131)
_SPEC_JSON_TYPE = {
    "Text": "string", "TextInput": "string", "TextArea": "string", "Select": "string",
    "DateInput": "string", "DateTimeInput": "string",
    "ColorInput": "string", "PasswordInput": "string",
    "Markdown": "string", "Upload": "string", "UploadImage": "string",
    "NumberInput": "number", "Slider": "number",
    "Switch": "boolean",
    "MultiSelect": "array", "DateRange": "array",
}


def _spec_json_type(spec_type) -> str:
    """JSON type for a DynamicDash spec component name, defaulting to string."""
    return _SPEC_JSON_TYPE.get(spec_type, "string")


def _annotation_options(annotation):
    """Allowed values for a Literal / Enum / Annotated[T, [...]] hint, else None."""
    try:
        import enum
        import types
        import typing
        if typing.get_origin(annotation) is typing.Literal:
            # Match the UI Select, which is built with str(o) options — so an
            # int Literal's options are ["1", "2"], not [1, 2], keeping type /
            # options / default / current_value in one type (issues #126, #235).
            return [str(m) for m in typing.get_args(annotation)]
        if isinstance(annotation, type) and issubclass(annotation, enum.Enum):
            # Match the UI Select, which is built with str(e.value) options — so
            # an IntEnum's options are ["1", "2"], not [1, 2] (issue #126).
            return [str(e.value) for e in annotation]
        # Annotated[str, ["a", "b"]] renders a Select in the UI, but the contract
        # never extracted its options: describe_app reported `options: null`, so
        # the validators had nothing to enforce and set_input accepted a value
        # the dropdown could never emit (issue #192).
        if typing.get_origin(annotation) is not None and hasattr(annotation, "__metadata__"):
            for meta in annotation.__metadata__:
                if isinstance(meta, (list, tuple)) and meta:
                    return list(meta)
            # Annotated[T, ...] with non-option metadata (e.g. a range for a
            # Slider): fall back to the wrapped type's own options.
            return _annotation_options(typing.get_args(annotation)[0])
        # Optional[Literal[...]] / Enum | None: the choices of the wrapped
        # type, or invoke accepted any string (#487).
        if typing.get_origin(annotation) in (typing.Union, types.UnionType):
            inner = [a for a in typing.get_args(annotation) if a is not type(None)]
            if len(inner) == 1:
                return _annotation_options(inner[0])
    except Exception:
        pass
    return None


def _parent_component(fd, name):
    """The input component a ``depends_on`` parent name refers to, or None."""
    for comp in list(getattr(fd, "inputs_with_ids", None) or []):
        cid = _stringify_id(getattr(comp, "id", ""))
        if name in (cid, f"input_{cid}") or cid == f"input_{name}":
            return comp
    return None


def _resolve_depends_on_options(fd, dep, snapshot):
    """Options for a ``depends_on`` dependent dropdown given the current parent.

    Mirrors the browser cascade exactly: runs the resolver against the parent
    input's current value via ``FastDash._apply_dependency_resolver`` and
    returns the resulting ``data`` (the dropdown options) as a list, or ``None``
    when the parent is unset or the resolver yields no options. Reusing the same
    helper the live callback uses keeps the agent contract and the UI in sync.
    """
    try:
        from fast_dash.fast_dash import FastDash
    except Exception:
        return None
    parent_val = snapshot.get(dep.parent)
    try:
        data, _value = FastDash._apply_dependency_resolver(
            dep.resolver, parent_val, _parent_component(fd, dep.parent))
    except Exception:
        return None
    return list(data) if isinstance(data, list) else None


def _rerun_dependents(fd, state, changed) -> list:
    """Re-run each ``depends_on`` resolver whose parent this call changed (#279).

    In the browser, changing a parent fires the child's cascade callback, which
    sets the child to whatever the resolver returns: a scalar
    (``depends_on("base", lambda b: b * 2)``), the ``value`` of a dict, or a
    list's first option. The MCP mirror only re-seeded at load, so an agent that
    changed ``base`` ran the callback with the load-time ``derived``. A child the
    agent set explicitly in the same call keeps the agent's value. Returns the
    ids re-resolved.
    """
    try:
        import dash as _dash

        from fast_dash.fast_dash import FastDash
    except Exception:            # noqa: BLE001
        return []
    changed = {str(k) for k in (changed or ())}
    if not changed:
        return []
    updated = []
    for comp in list(getattr(fd, "inputs_with_ids", None) or []):
        parent = getattr(comp, "_depends_on_parent", None)
        resolver = getattr(comp, "_depends_on_resolver", None)
        if parent is None or resolver is None or parent not in changed:
            continue
        cid = _stringify_id(comp.id)
        param = _param_name_from_id(cid, getattr(fd, "callback_fn", None))
        if cid in changed or param in changed:
            continue
        try:
            _data, value = FastDash._apply_dependency_resolver(
                resolver, state.inputs.get(parent), _parent_component(fd, parent))
        except Exception:        # noqa: BLE001 - a failing resolver leaves the child as is
            continue
        if value is _dash.no_update:
            continue
        for key in (cid, param):
            state.inputs.pop(key, None)
        if value is not None:
            state.inputs[cid] = value
        state.pending_inputs[cid] = value
        updated.append(cid)
    return updated


def _clear_stale_dependents(fd, state) -> list:
    """Drop a ``depends_on`` child's value once the parent invalidates it (#191).

    The browser cascade clears the dependent dropdown when its parent changes.
    The MCP path re-resolved the child's *options* but kept its old *value*, so
    ``describe_app`` ended up advertising a ``current_value`` that isn't in its
    own ``options`` -- and the two drive paths disagreed about it, ``set_input``
    rejecting the value that ``invoke`` would happily run. Returns the ids
    cleared, so callers can report them.
    """
    from fast_dash.utils import depends_on

    try:
        sig_params = inspect.signature(fd.callback_fn).parameters
    except (TypeError, ValueError):
        return []

    cleared = []
    for comp in list(getattr(fd, "inputs_with_ids", None) or []):
        cid = _stringify_id(comp.id)
        param = _param_name_from_id(cid, getattr(fd, "callback_fn", None))
        p = sig_params.get(param) or sig_params.get(cid)
        dep = getattr(p, "default", None) if p is not None else None
        if not isinstance(dep, depends_on):
            continue
        snapshot = dict(state.inputs)
        current = snapshot.get(cid, snapshot.get(param))
        if current is None:
            continue
        options = _resolve_depends_on_options(fd, dep, snapshot)
        if options is not None and current not in options:
            # Reset to the first new option, exactly as the browser cascade does
            # (#204); drop the value only when there is nothing to pick.
            reset = options[0] if options else None
            for key in (cid, param):
                state.inputs.pop(key, None)
            if reset is not None:
                state.inputs[cid] = reset
            # Push it to the live browser too, so the widget doesn't keep
            # showing a value the contract no longer accepts.
            state.pending_inputs[cid] = reset
            cleared.append(cid)
    return cleared


def _component_bounds(comp):
    """Numeric ``{min, max, step}`` carried by a Slider/number component, else {}.

    A Slider built from ``Annotated[int, range(...)]`` / an ``int = range(...)``
    default stores hard ``min`` / ``max`` / ``step`` props; a plain number box
    sets none. Surfacing them lets a headless agent discover (and stay within) a
    slider's range, the same way DynamicDash forms already expose their props
    (issue #120).
    """
    if comp is None:
        return {}
    props = {}
    for k in ("min", "max", "step"):
        v = getattr(comp, k, None)
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            props[k] = v
    return props


# What an agent sees instead of a secret's value. Not a valid value for any
# widget, so a round-trip of describe_app -> set_input can't silently re-send it.
REDACTED = "********"

# The keys a DynamicDash spec may carry (what _spec_to_component consumes).
# `default` is accepted too, as an alias for `value`, so describe_app's own
# output round-trips back through set_form (issue #193).
_SPEC_KEYS = frozenset({"name", "type", "label", "value", "props"})


def _spec_item_schema() -> dict:
    """JSON Schema for one ``set_form`` spec, as the tool advertises it (#439).

    Without it the tool's input schema was ``{"items": {}}``, so an agent had
    nothing in-protocol telling it the wrapper keys and guessed them (``id``,
    ``component_type``) on its first call. Built per ``tools/list`` so the
    ``type`` enum tracks :data:`fast_dash.dynamic.COMPONENT_REGISTRY`.
    """
    type_schema = {"type": "string",
                   "description": ("Component type; list_component_types() "
                                   "describes each one and its props.")}
    types = _component_types()
    if types:
        type_schema["enum"] = types
    return {
        "type": "object",
        "properties": {
            "name": {"type": "string",
                     "description": ("Unique field id: the callback keyword "
                                     "argument the value is passed as.")},
            "type": type_schema,
            "label": {"type": "string",
                      "description": "Label shown on the field (default: from name)."},
            "value": {"description": "Initial value."},
            "default": {"description": "Alias for value (describe_app's key)."},
            "props": {"type": "object",
                      "description": ("Props of that type, e.g. a Slider's "
                                      "min/max/step or a Select's data; "
                                      "list_component_types(component_type=...)"
                                      " gives allowed_props.")},
        },
        "required": ["name", "type"],
        "additionalProperties": False,
    }


class _SpecList(list):
    """``set_form``'s ``specs`` annotation: a plain list at runtime, but with
    the spec-item schema in the tool's MCP ``inputSchema`` (#439).

    Dash builds the schema with pydantic's ``TypeAdapter``. A TypedDict would
    come out as a ``$ref`` into a ``$defs`` nested under the property, which
    doesn't resolve against the root of ``inputSchema``, and ``Annotated``
    metadata is dropped by ``typing.get_type_hints``. A class with its own
    pydantic hooks keeps the schema inline and survives both.
    """

    @classmethod
    def __get_pydantic_core_schema__(cls, source, handler):
        from pydantic_core import core_schema
        return core_schema.list_schema()

    @classmethod
    def __get_pydantic_json_schema__(cls, schema, handler):
        return {"type": "array", "items": _spec_item_schema()}


# What list_component_types reports about the spec wrapper itself (#439).
_SPEC_KEYS_INFO = {
    "required": ["name", "type"],
    "optional": ["label", "value", "props"],
    "aliases": {"default": "value"},
    "example": {"name": "level", "type": "Slider",
                "props": {"min": 0, "max": 10}},
}


def _is_password_component(comp) -> bool:
    return type(getattr(comp, "component", comp)).__name__ == "PasswordInput"


def _secret_ids(fd, state=None) -> set:
    """Ids whose value must never be echoed back over MCP.

    A PasswordInput is the one widget whose value the browser deliberately
    masks. Echoing it in ``describe_app`` / ``get_invocation`` would turn the
    unauthenticated /mcp route into a plaintext read-out of a credential the UI
    hides (#151), so the value goes in but never comes back out.

    Static apps declare their inputs up front. A DynamicDash's fields come and
    go, so its secrets are read from ``state.secret_ids``, which accumulates
    every field ever declared a PasswordInput — including one whose form has
    since been replaced, whose value would otherwise fall out of the contract's
    mask and into describe_app's plain-mirror tail.
    """
    ids = set()
    for c in (getattr(fd, "inputs_with_ids", None) or []):
        if _is_password_component(c) or getattr(c, "tag", None) == "PasswordInput":
            ids.add(_stringify_id(c.id))
    parent = getattr(fd, "parent_control", None)
    if isinstance(parent, dict) and parent.get("type") == "PasswordInput" and parent.get("name"):
        ids.add(parent["name"])
    if state is not None:
        ids.update(getattr(state, "secret_ids", None) or set())
    return ids


def _secret_values(fd, state=None) -> list:
    """Current values of the app's secret inputs, as non-empty strings."""
    if state is None:
        state = getattr(fd, "_mcp_state", None)
    mirror = dict(getattr(state, "inputs", None) or {})
    values = []
    for cid in _secret_ids(fd, state):
        value = mirror.get(cid)
        if isinstance(value, str) and value.strip() and value != REDACTED:
            values.append(value)
    # A concealed default is never in the mirror (it holds only the mask), yet
    # the callback still receives it -- so it must be scrubbed from outputs too,
    # or a callback that echoes it would leak it through invoke (#194, #224).
    for c in (getattr(fd, "inputs_with_ids", None) or []):
        concealed = getattr(c, "_secret_default", None)
        if isinstance(concealed, str) and concealed.strip():
            values.append(concealed)
    return values


def _scrub_secrets(payload, secrets, hits=None):
    """Mask any secret that shows up *inside* an output payload (#194).

    The input axis of this leak was closed in #151 (describe_app's
    current_value, the set_input echo, get_invocation's kwargs). But the
    callback's OUTPUT went back unredacted, so the canonical decrypt/echo app --
    one that derives its output from a PasswordInput -- handed the credential
    straight to any agent that could reach the unauthenticated /mcp. Within one
    get_invocation response the input showed as ``********`` while the output
    returned the very same string in the clear.

    Redaction is by *content*, not by field: the secret is masked wherever it
    appears in a summary, including nested inside a str/list/dict, because a
    field-level mask leaks through siblings and stringified containers.

    A short or common secret (a PIN, a word) also masks the same text where it
    means something else: with ``pin="42"`` every ``42`` in the output becomes
    ``********``. That is on purpose -- any of them could be the PIN -- so the
    callers report which outputs were masked (``hits`` collects a True per
    replacement) instead of handing back silently changed data (#380).
    """
    if not secrets:
        return payload
    if isinstance(payload, str):
        scrubbed = payload
        for secret in secrets:
            if secret in scrubbed:
                scrubbed = scrubbed.replace(secret, REDACTED)
                if hits is not None:
                    hits.append(True)
        return scrubbed
    if isinstance(payload, dict):
        return {k: _scrub_secrets(v, secrets, hits) for k, v in payload.items()}
    if isinstance(payload, (list, tuple)):
        return type(payload)(_scrub_secrets(v, secrets, hits) for v in payload)
    return payload


def _scrub_outputs(outputs, secrets):
    """Scrub each output; also return the ids where something was masked."""
    scrubbed, redacted = {}, []
    for cid, value in outputs.items():
        hits = []
        scrubbed[cid] = _scrub_secrets(value, secrets, hits)
        if hits:
            redacted.append(cid)
    return scrubbed, redacted


def _redact(entry, value):
    """The value ``entry`` may reveal: itself, or a mask for a secret input."""
    if not entry.get("secret"):
        return value
    return REDACTED if value not in (None, "") else value


def _redact_props(entry, props):
    """Props minus anything that carries the widget's value.

    ``default`` and ``current_value`` are masked for a secret input, but a spec
    is free to carry its value in ``props`` (``_describe_dynamic_inputs`` reads
    ``props["value"]`` as a fallback default) — and props were echoed verbatim,
    so the credential rode out in a sibling field of the very entry stamped
    ``"secret": true``.
    """
    if not entry.get("secret") or not isinstance(props, dict):
        return props
    return {k: v for k, v in props.items() if k not in ("value", "defaultValue")}


def _normalize_options(options):
    """Flatten dropdown options to the plain values a widget can emit.

    A DynamicDash ``Select``/``MultiSelect`` may declare its ``data`` as
    ``[{"label": ..., "value": ...}, ...]``; only the ``value`` half is ever
    emitted, so that is what membership must be checked against.
    """
    if not isinstance(options, (list, tuple)):
        return None
    out = []
    for o in options:
        out.append(o["value"] if isinstance(o, dict) and "value" in o else o)
    return out


def _type_error(entry, value):
    """Reject a value whose JSON type the widget could never emit, else None.

    The bounds check below only fires for numbers, so before #150 a *string*
    sailed past a Slider's ``min``/``max`` untouched (``"9999"`` is not an
    ``int``, so nothing compared it to the maximum) and reached the callback as
    a string — a value no drag of the slider could produce. Types with more than
    one legal wire shape (dates, uploads, and anything with ``options``, which
    is membership-checked instead) stay permissive.
    """
    jtype = entry.get("type")
    if jtype in ("integer", "number"):
        # bool is an int subclass in Python; a Switch value is not a number.
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            article = "an" if jtype == "integer" else "a"
            return f"expected {article} {jtype}, got {type(value).__name__} ({value!r})"
        if jtype == "integer" and isinstance(value, float) and not value.is_integer():
            return f"expected an integer, got {value!r}"
    elif jtype == "boolean" and not isinstance(value, bool):
        return f"expected a boolean, got {type(value).__name__} ({value!r})"
    elif jtype == "string" and entry.get("tag") in _STRING_WIDGETS:
        # A text box, picker or upload can only emit a string (#295).
        if not isinstance(value, str):
            return f"expected a string, got {type(value).__name__} ({value!r})"
        tag = entry.get("tag")
        if tag == "DateInput" and value and not _is_iso_date(value):
            return f"expected a date as YYYY-MM-DD (no time), got {value!r}"     # #288
        if tag == "DateTimeInput" and value and not _is_iso_datetime(value):
            return f"expected a date and time as YYYY-MM-DD HH:mm:ss, got {value!r}"
        if tag == "ColorInput" and value and not _is_color(value):
            return (f"expected a color such as '#1c7ed6' (hex, rgb(), hsl() or "
                    f"a CSS color name), got {value!r}")                         # #423
        if tag in ("Upload", "UploadImage") and value:
            return _upload_error(tag, value,
                                 csv=entry.get("parsed_as") == "DataFrame")      # #326, #466
    elif jtype == "array":
        if not isinstance(value, (list, tuple)):
            return f"expected an array, got {type(value).__name__} ({value!r})"
        if entry.get("tag") == "DateRange" and not _is_date_pair(value):
            return f"expected [start, end] as two ISO dates, got {value!r}"   # #218
    return None


# Widgets whose value is always a string; anything else is a value the UI
# could never produce. A custom component with an unrecognized tag is left
# permissive, since its value shape isn't known.
_STRING_WIDGETS = {"Text", "TextInput", "TextArea", "ColorInput", "PasswordInput",
                   "DateInput", "DateTimeInput", "Upload", "UploadImage"}

# The value shape a widget emits, reported as ``props.format`` so an agent can
# build a valid value (#288). A ColorInput emits hex by default (#423).
_DATE_FORMATS = {"DateInput": "YYYY-MM-DD", "DateTimeInput": "YYYY-MM-DD HH:mm:ss",
                 "ColorInput": "#rrggbb"}

_HEX_COLOR = __import__("re").compile(
    r"#(?:[0-9a-fA-F]{3,4}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})")
_FUNC_COLOR = __import__("re").compile(
    r"(?:rgba?|hsla?)\(\s*[-+0-9.%deg\s,/]+\)", __import__("re").IGNORECASE)


def _is_color(value):
    """True for a color string the widget or Plotly accepts (#423).

    The ColorInput resets anything else on blur, so a non-color is a value the
    UI can never send. Hex, rgb()/rgba()/hsl()/hsla() and the CSS color names
    pass; a ColorInput set to another format still emits one of these.
    """
    text = value.strip()
    if _HEX_COLOR.fullmatch(text) or _FUNC_COLOR.fullmatch(text):
        return True
    try:
        from _plotly_utils.basevalidators import ColorValidator
        return text.lower() in ColorValidator.named_colors
    except Exception:                 # noqa: BLE001 - no name list: hex/func only
        return False


def _upload_error(tag, value, csv=False):
    """Why a string isn't what an upload widget emits, else None (#326).

    dcc.Upload hands the callback a ``data:<mime>;base64,<payload>`` URI, and an
    image upload's callback gets the payload opened as a PIL image. Anything
    else (bare base64, "hello world") used to reach the callback and fail there
    with a raw AttributeError instead of a contract error.
    """
    head, sep, payload = value.partition(",")
    if not (sep and head.startswith("data:") and head.endswith(";base64")):
        shown = value if len(value) <= 40 else value[:40] + "..."
        return f"expected a data URI (data:<mime>;base64,...), got {shown!r}"
    try:
        data = base64.b64decode(payload, validate=True)
    except (binascii.Error, ValueError):
        return "expected base64 after ';base64,', got characters that don't decode"
    if tag == "UploadImage":
        import io

        import PIL.Image

        try:
            with PIL.Image.open(io.BytesIO(data)) as img:
                img.verify()
        except Exception:        # noqa: BLE001 - any failure means "not an image"
            return "expected an image (data:image/...;base64,...), got data that isn't one"
    if csv:
        import io

        import pandas as pd

        try:
            pd.read_csv(io.BytesIO(data))
        except Exception as e:   # noqa: BLE001 - any parse failure means "not a CSV"
            return f"expected a CSV file (data:text/csv;base64,...), but it doesn't parse as CSV: {e}"
    return None


def _is_iso_date(value):
    """True for a bare ISO date (what a date-only picker emits)."""
    try:
        datetime.date.fromisoformat(value.strip())
        return len(value.strip()) == 10
    except (ValueError, AttributeError):
        return False


def _is_iso_datetime(value):
    try:
        datetime.datetime.fromisoformat(value.strip())
        return True
    except (ValueError, AttributeError):
        return False


def _is_date_pair(value):
    """True for a DateRange value: exactly two ISO dates (#218)."""
    if len(value) != 2:
        return False
    for v in value:
        try:
            datetime.date.fromisoformat(str(v)[:10])
        except ValueError:
            return False
    return True


def _describe_dynamic_inputs(fd, snapshot, specs, state=None):
    """Per-input contract for a DynamicDash form, whoever built it.

    Same shape as the static contract, derived from the live specs instead of a
    callback signature — so the options and bounds the form declares are the ones
    ``set_input`` / ``invoke`` then enforce against it (#144), whether those
    specs came from ``initial_specs``, a ``parent_control`` cascade, or an
    agent's ``set_form``. The parent control is part of the contract too: the UI
    passes it to the callback like any other field, so an agent must be able to
    discover and drive it.
    """
    from fast_dash.utils import _jsonify_for_mcp

    secrets = _secret_ids(fd, state)
    parent = getattr(fd, "parent_control", None)
    all_specs = list(specs)
    if isinstance(parent, dict) and parent.get("name"):
        all_specs = [parent] + all_specs

    contract = []
    for spec in all_specs:
        name = spec.get("name")
        if not name or spec.get("type") in _DISPLAY_ONLY:
            continue            # a Markdown block feeds nothing to the callback (#220)
        props = spec.get("props") or {}
        # The same start value the page shows, so an untouched form runs with
        # the same arguments from the browser and from an agent (#529).
        default = _spec_start_value(spec)
        cur = snapshot.get(name, default)
        entry = {
            "id": name,
            # tag = the DynamicDash component name (e.g. "Slider"); type = its
            # JSON type, so ``type`` means the same thing here as on a static
            # app's contract (issue #131).
            "tag": spec.get("type"),
            "type": _spec_json_type(spec.get("type")),
            "label": spec.get("label"),
            "options": _jsonify_for_mcp(_normalize_options(props.get("data"))),
            "secret": name in secrets,
        }
        entry["props"] = _jsonify_for_mcp(_redact_props(entry, props))
        if entry["tag"] in _DATE_FORMATS:
            # Same value-shape hint a static date input carries (#288, #309).
            entry["props"] = {**(entry["props"] or {}), "format": _DATE_FORMATS[entry["tag"]]}
        entry["default"] = _jsonify_for_mcp(_redact(entry, default))
        entry["current_value"] = _jsonify_for_mcp(_redact(entry, cur))
        contract.append(entry)
    return contract


_DISPLAY_ONLY = {"Markdown"}


def _spec_start_value(spec):
    """A DynamicDash spec's start value; see ``dynamic.spec_start_value``."""
    from .dynamic import spec_start_value

    return spec_start_value(spec)

_NO_FORM = ("this DynamicDash app has no form yet: call set_form() to build one, "
            "then set its inputs")


_NO_FORM_NEXT_STEP = (
    "This DynamicDash app has no form yet. Call set_form(specs) to build one "
    "(list_component_types() gives the types, their props and spec_keys), "
    "then describe_app() again to see its inputs.")


def _form_display_text(state):
    """The text of the form's display-only blocks (the ``placeholder=`` hint)."""
    specs = getattr(state, "current_specs", None) or []
    parts = [s.get("value") for s in specs
             if s.get("type") in _DISPLAY_ONLY and isinstance(s.get("value"), str)
             and s.get("value").strip()]
    return "\n\n".join(parts)


def _dynamic_kwargs(fd, snapshot, state):
    """Callback kwargs for a DynamicDash invoke: every field on the form.

    A field the agent left alone runs with the default ``describe_app``
    reports, as it does in the browser -- not dropped (#199). Display-only
    blocks are never passed (#220), and a callback without ``**kwargs`` only
    gets the parameters it declares, exactly like the UI run.
    """
    specs = list(getattr(state, "current_specs", None) or [])
    parent = getattr(fd, "parent_control", None)
    if isinstance(parent, dict) and parent.get("name"):
        specs = [parent] + specs
    kwargs = {}
    for spec in specs:
        name = spec.get("name")
        if not name or spec.get("type") in _DISPLAY_ONLY:
            continue
        kwargs[name] = snapshot.get(name, _spec_start_value(spec))
    if not getattr(fd, "_has_var_kw", True):
        names = getattr(fd, "_callback_param_names", None)
        if names is not None:
            kwargs = {k: v for k, v in kwargs.items() if k in names}
    return kwargs


def _input_contract(fd, snapshot, state=None):
    """The app's input contract, static or dynamic — one source of truth.

    ``describe_app`` reports it and the validators enforce it, so an agent can
    never set a value the app doesn't advertise, whichever kind of app it is.
    """
    if _enumerate_inputs(fd):
        return _describe_static_inputs(fd, snapshot)
    state = state if state is not None else getattr(fd, "_mcp_state", None)
    specs = getattr(state, "current_specs", None) if state is not None else None
    if specs or (specs is not None and getattr(fd, "parent_control", None)):
        return _describe_dynamic_inputs(fd, snapshot, specs or [], state)
    return []


def _describe_static_inputs(fd, snapshot):
    """Per-input contract for a static FastDash app.

    Single source of truth for ``describe_app`` and the value validators, so a
    headless agent's contract matches what ``set_input`` / ``invoke`` enforce
    (human<->agent parity). Each entry is ``{id, tag, type, default, options,
    current_value}`` plus a ``props`` block when the widget carries numeric
    bounds. Resolves ``depends_on`` / list / dict / ``Literal`` / ``Enum``
    defaults into clean JSON and **never** leaks an object ``repr`` into a
    contract field (issue #116).
    """
    import enum

    from fast_dash.utils import _jsonify_for_mcp, depends_on

    descriptors = _enumerate_inputs(fd)
    components = {
        _stringify_id(c.id): c
        for c in (getattr(fd, "inputs_with_ids", None) or [])
    }
    try:
        sig_params = dict(inspect.signature(fd.callback_fn).parameters)
    except (TypeError, ValueError):
        sig_params = {}
    # Resolve string annotations (``from __future__ import annotations``) to real
    # types; fall back to the raw annotation.
    try:
        import typing
        # include_extras keeps Annotated[...] metadata; without it the options
        # of an Annotated[str, [...]] dropdown are stripped before the contract
        # can read them (issue #192).
        hints = typing.get_type_hints(fd.callback_fn, include_extras=True)
    except Exception:
        hints = {}

    secrets = _secret_ids(fd)
    contract = []
    for d in descriptors:
        cid = d["id"]
        param = _param_name_from_id(cid, getattr(fd, "callback_fn", None))
        p = sig_params.get(param) or sig_params.get(cid)
        jtype, default, options = "string", None, None
        typed = False
        if p is not None:
            ann = hints.get(param, hints.get(cid, p.annotation))
            jtype = _json_type_name(ann)
            typed = _json_type_name(ann, default=None) is not None
            options = _annotation_options(ann)
            if p.default is not inspect.Parameter.empty:
                dflt = p.default
                if isinstance(dflt, depends_on):
                    # Dependent dropdown: starts empty (the browser renders an
                    # unselected Select); its options come from the current
                    # parent value, resolved exactly as the live cascade does.
                    if options is None:
                        options = _resolve_depends_on_options(fd, dflt, snapshot)
                elif isinstance(dflt, enum.Enum):
                    # An Enum member's contract value is str(member.value) — the
                    # exact value the UI Select emits (Components builds it with
                    # value=str(e.value)). Handle it before the scalar branch
                    # below, since str-mixin / IntEnum members ARE str/int (which
                    # would otherwise surface the raw int for an IntEnum, out of
                    # sync with options and current_value). (issue #126)
                    default = str(dflt.value)
                elif isinstance(dflt, list):
                    if options is None:
                        options = list(dflt)          # list default = dropdown options
                elif isinstance(dflt, dict):
                    if options is None:
                        options = [str(k) for k in dflt]  # dict default = MultiSelect keys, as rendered (#231)
                elif isinstance(dflt, (datetime.date, datetime.datetime)):
                    # A DateInput/date-range default is a date/datetime object, not
                    # a scalar — surface its ISO string (the exact value the browser
                    # DatePicker emits) instead of dropping it to null. isoformat()
                    # keeps the time component for a datetime. (issue #134)
                    default = dflt.isoformat()
                    if isinstance(dflt, datetime.datetime):
                        # The DateTimePicker's own spelling, so default and
                        # current_value agree (#242).
                        comp = components.get(cid)
                        default = getattr(comp, "value", None) or default
                elif isinstance(dflt, (str, bool, int, float)):
                    default = dflt                    # a scalar default IS the value
                    try:
                        if (typing.get_origin(ann) is typing.Literal
                                and str(dflt) in [str(m) for m in typing.get_args(ann)]):
                            # The UI Select carries str(member) options, so a
                            # Literal member default must surface in the same
                            # string spelling to keep type / options / default /
                            # current_value in one type (issues #126, #235).
                            default = str(dflt)
                    except Exception:
                        pass
                if isinstance(dflt, (list, dict, range)):
                    # Options-as-default: the default is what the widget starts
                    # on (first option / all keys / range start), not the
                    # options themselves -- same value current_value seeds (#204).
                    comp = components.get(cid)
                    if comp is not None:
                        default = getattr(comp, getattr(comp, "component_property", ""), None)
                # else (arbitrary objects): leave default None so the
                # contract never carries a non-JSON repr (issue #116).
        cur = snapshot.get(cid, snapshot.get(param))
        # The widget actually rendered, named as list_component_types() --
        # not the hint name static inference stamps on `tag` (#147/#158).
        tag = _input_widget_tag(components.get(cid), d["tag"])
        # A MultiSelect's value is an *array* of selected option keys, whatever
        # the annotation implied. A ``dict`` default renders a MultiSelect over
        # its keys, so the annotation-derived "object" would advertise a value
        # the UI can never produce and the validators reject. Reconcile the
        # declared type with the widget actually rendered -- the same answer
        # _SPEC_JSON_TYPE already gives on the DynamicDash path. (issue #162)
        if tag == "MultiSelect":
            jtype = "array"
        elif not typed and not options:
            # A component-class hint (`level: Slider = 3`) or no hint at all says
            # nothing about the value's JSON type -- the widget does (#198, #218).
            jtype = _spec_json_type(tag)
        if d["tag"] == "DataFrame":
            jtype = "string"                # a CSV upload's data URI (#466)
        entry = {
            "id": cid,
            "tag": tag,
            "type": jtype,
            "options": _jsonify_for_mcp(options),
            "secret": cid in secrets,          # PasswordInput: value never echoed (#151)
            # No signature default: the agent must supply it (#238).
            "required": p is not None and p.default is inspect.Parameter.empty
            and p.kind not in (p.VAR_POSITIONAL, p.VAR_KEYWORD),
        }
        if d["tag"] == "DataFrame":
            # The callback gets a DataFrame parsed from the uploaded CSV (#466).
            entry["accepts"] = "text/csv"
            entry["parsed_as"] = "DataFrame"
        entry["default"] = _jsonify_for_mcp(_redact(entry, default))
        entry["current_value"] = _jsonify_for_mcp(_redact(entry, cur))
        bounds = _component_bounds(components.get(cid))
        if bounds:
            entry["props"] = bounds                   # Slider min/max/step (issue #120)
        if tag in _DATE_FORMATS:
            # The value shape a date widget emits, so an agent can build one
            # even for a required input with no default (#288).
            entry["props"] = {**(entry.get("props") or {}), "format": _DATE_FORMATS[tag]}
        # The cascade edge (#409): the parent whose value drives this input's
        # options or value. The same attribute _rerun_dependents follows for
        # set_input's "updated", so the contract and the reply agree.
        parent = getattr(components.get(cid), "_depends_on_parent", None)
        if parent is None and p is not None and isinstance(p.default, depends_on):
            parent = p.default.parent
        if parent is not None:
            entry["depends_on"] = str(parent)
        contract.append(entry)
    return contract


# (tag, JSON type) per rendered output component. An output's Python annotation
# is often a rich object (``go.Figure``, ``pd.DataFrame``, ``PIL.Image``) with no
# JSON scalar equivalent, so the component it was rendered into is the honest
# description of what an agent gets back from ``invoke``.
_OUTPUT_KIND = {
    "Graph": ("Graph", "object"),
    "DataTable": ("Table", "array"),
    "Markdown": ("Markdown", "string"),
    "Textarea": ("Text", "string"),
    "TextInput": ("Text", "string"),
    "H1": ("Text", "string"),
    "Div": ("Text", "string"),
    "Img": ("Image", "string"),
    "Download": ("Download", "object"),    # {"content", "filename"}
}


def _value_kind(value):
    """(tag, JSON type) for a rich output value, matching _OUTPUT_KIND; else None."""
    try:
        import plotly.graph_objects as go
        if isinstance(value, go.Figure):
            return _OUTPUT_KIND["Graph"]
    except Exception:            # noqa: BLE001
        pass
    try:
        import pandas as pd
        if isinstance(value, (pd.DataFrame, pd.Series)):
            return _OUTPUT_KIND["DataTable"]
    except Exception:            # noqa: BLE001
        pass
    try:
        import matplotlib.figure
        import PIL.Image
        if isinstance(value, (PIL.Image.Image, matplotlib.figure.Figure)):
            return _OUTPUT_KIND["Img"]
    except Exception:            # noqa: BLE001
        pass
    return None


def _output_kind(comp):
    """(tag, JSON type) for one output component.

    ``FastComponent.tag`` is unusable here: an inferred ``-> str`` output carries
    the raw annotation *object* (``<class 'str'>``) and an explicit ``Table``
    carries ``None``. Nothing serialized it before #152, so nobody noticed. The
    rendered component is always present and always honest.
    """
    if getattr(comp, "tag", None) == "Download":     # an html.Div until a run fills it
        return _OUTPUT_KIND["Download"]
    name = type(getattr(comp, "component", comp)).__name__
    return _OUTPUT_KIND.get(name, (name, "object"))


# Live widget class -> the canonical widget name from list_component_types()
# (the DynamicDash COMPONENT_REGISTRY keys). What static inference *actually*
# builds, empirically -- e.g. a hex-default str becomes a dmc.ColorInput, a
# list-default str becomes a dmc.Select, a bool becomes a dmc.Switch (#336).
# A dmc.Checkbox (a hand-built component) is still reported as a "Switch",
# the nearest spec-level widget.
_INPUT_WIDGET_TAG = {
    # Single-line, so not "Text": that names the multi-line built-in, which is
    # what set_form(type="Text") builds (#344).
    "TextInput": "TextInput",
    "Textarea": "TextArea",
    "ColorInput": "ColorInput",
    "PasswordInput": "PasswordInput",
    "NumberInput": "NumberInput",
    "Slider": "Slider",
    "RangeSlider": "Slider",
    "Select": "Select",
    "MultiSelect": "MultiSelect",
    "Checkbox": "Switch",
    "Switch": "Switch",
    "DatePickerSingle": "DateInput",
    "DateTimePicker": "DateTimeInput",   # not DateInput: it carries a time (#288)
    "DateInput": "DateInput",
    "DatePickerRange": "DateRange",
    "DatePickerInput": "DateRange",
    "Markdown": "Markdown",
}


def _input_widget_tag(component, raw_tag):
    """The widget a static input actually became, named as list_component_types().

    ``describe_app`` reports whatever ``tag`` the component was built with, but
    static inference stamps the *hint* name there, not the widget's: a
    list-default ``str`` renders a Select yet carries tag ``"Text"`` (identical
    to a plain text box), and int/bool/date/Literal carry internal names
    (``"Numeric"``/``"Boolean"``/``"Date"``/``"Literal"``) that aren't in
    ``list_component_types()`` at all (#147 fixed only the ColorInput/TextArea
    branches; #158 is the rest). The raw tag can't be trusted -- that Select
    literally says ``"Text"`` -- so read the live widget class, which is honest.
    Fall back to the raw tag for a user-supplied component we don't recognize.
    """
    # The image-upload widget is a bare dcc.Upload; only its construction tag
    # distinguishes it from a file upload.
    if raw_tag == "Image":
        return "UploadImage"
    name = type(getattr(component, "component", component)).__name__
    if name == "Upload":
        return "UploadImage" if raw_tag == "Image" else "Upload"
    return _INPUT_WIDGET_TAG.get(name, raw_tag)


# describe_app is the call an agent repeats all through a drive loop, so an
# output's current_value stays whole only up to this many characters of JSON.
# Past that it is the compact history summary, and get_invocation has the
# value in full (#366).
DESCRIBE_VALUE_MAX_CHARS = 2000


def _describe_outputs(fd, state=None):
    """Per-output contract: what ``invoke`` will produce, without running it.

    ``describe_app`` used to report inputs only, so the sole way for a headless
    agent to learn what an app returns was to *call* it — discovery by side
    effect (#152). Each entry is ``{id, tag, type, label}``, plus the value of
    the last run once something has run: whole when it's small, else a summary
    with ``current_value_summarized`` and the ``history_index`` that
    ``get_invocation`` returns it from in full (#366).
    """
    from fast_dash.Components import expand_return_annotation
    from fast_dash.utils import _output_for_mcp, _summarize_for_history

    # DynamicDash stores its prepared outputs under the private name, same as
    # _enumerate_outputs already reaches for — without this fallback the output
    # contract was empty for every DynamicDash app, pushing an agent right back
    # into discovering outputs by running the app (#160).
    components = list(
        getattr(fd, "outputs_with_ids", None)
        or getattr(fd, "_outputs_with_ids", None)
        or []
    )
    anns = []
    # Only consult the annotation when the outputs were built *from* it. An
    # explicit `outputs=[Graph]` wins over a `-> str` hint, and the contract has
    # to describe the figure that is really rendered.
    if getattr(fd, "_outputs_inferred", True):
        try:
            import typing
            ret = typing.get_type_hints(fd.callback_fn).get("return")
        except Exception:
            ret = inspect.signature(fd.callback_fn).return_annotation
        if ret is not None and ret is not inspect.Signature.empty:
            anns = expand_return_annotation(ret)

    outputs = []
    for i, comp in enumerate(components):
        tag, jtype = _output_kind(comp)
        # A scalar annotation is more specific than the component (an int and a
        # string both render as text) — prefer it when it maps to a JSON type.
        if i < len(anns) and anns[i] in (str, int, float, bool, list, dict):
            jtype = _json_type_name(anns[i])
        cid = _stringify_id(comp.id)
        # label_ is the label the UI actually renders: _infer_output_components
        # normalizes a wrong-length output_labels list to OUTPUT_1/OUTPUT_2 and
        # stamps it on the component, while fd.output_labels keeps the original.
        # The key is ALWAYS present (null when the component carries no label, as
        # DynamicDash's runtime-built outputs don't): the documented contract is
        # {id, tag, type, label}, and dropping the key made a generic agent that
        # reads output["label"] raise KeyError on DynamicDash while working on
        # FastDash. (issue #172)
        entry = {
            "id": cid,
            "tag": tag,
            "type": jtype,
            "label": getattr(comp, "label_", None) or None,
        }
        if state is not None and cid in state.outputs and entry["tag"] == "Text":
            # An unannotated return renders a Figure / DataFrame / image inside
            # the generic text shell (#217); once a run shows what it returns,
            # describe it the way the annotated path would (#283).
            kind = _value_kind(state.outputs[cid])
            if kind:
                entry["tag"], entry["type"] = kind
        if state is not None and cid in state.outputs:
            # The value itself, not the history preview (#261) -- and masked:
            # an output derived from a PasswordInput must not read back in the
            # clear here any more than it does from invoke (#194).
            secrets = _secret_values(fd, state)
            hits = []
            full = _scrub_secrets(_output_for_mcp(state.outputs[cid]), secrets, hits)
            if len(json.dumps(full, default=str)) <= DESCRIBE_VALUE_MAX_CHARS:
                entry["current_value"] = full
            else:
                # A 100-row table made every describe_app 55x bigger (#366).
                entry["current_value"] = _scrub_secrets(
                    _summarize_for_history(state.outputs[cid]), secrets)
                entry["current_value_summarized"] = True
                if state.full_history:
                    entry["history_index"] = next(reversed(state.full_history))
            if hits:
                # Some ******** in it is a masked secret, not the app's text (#380).
                entry["redacted"] = True
        outputs.append(entry)
    return outputs


def _cannot_be_empty(fd, component_id):
    """True for a dropdown the browser can't blank once it has a value (#499).

    A ``depends_on`` child is left out: it holds None until an option is chosen.
    """
    for comp in getattr(fd, "inputs_with_ids", None) or []:
        if _stringify_id(getattr(comp, "id", "")) == component_id:
            return (getattr(comp, "allowDeselect", None) is False
                    and getattr(comp, "value", None) is not None
                    and getattr(comp, "_depends_on_resolver", None) is None)
    return False


def _options_text(options, value=None):
    """The allowed options for an error message, cut to the closest few (#468).

    Listing all 4,137 made one typo cost an agent as much as ``describe_app``.
    """
    options = list(options)
    if len(options) <= OPTIONS_IN_ERROR_MAX:
        return str(options)
    wanted = value if isinstance(value, (list, tuple)) else [value]
    by_text = {str(o).lower(): o for o in options}
    close = []
    for v in wanted[:3]:
        text = str(v).lower()
        hits = [t for t in by_text if text and text in t][:5]
        hits += difflib.get_close_matches(text, by_text, n=5, cutoff=0.5)
        close += [by_text[t] for t in dict.fromkeys(hits)][:5]
    close = list(dict.fromkeys(close))
    shown = f"closest: {close}" if close else f"for example: {options[:5]}"
    return f"({shown}; describe_app lists all {len(options)})"


def _option_error(fd, component_id, value, snapshot, state=None):
    """Reject a value the UI could never produce, else None.

    Validates against the very contract ``describe_app`` reports (parity), so an
    agent can never set a value the UI widget couldn't: a value outside a
    dropdown's ``options`` (issue #116), of the wrong JSON ``type`` (issue
    #150), or outside a Slider's ``min``/``max`` bounds (issue #120). The
    contract comes from :func:`_input_contract`, so a DynamicDash form an agent
    built with ``set_form`` is validated against *its own* declared options and
    bounds rather than skipped (issue #144). Permissive by design: an input with
    no advertised options, type or bounds accepts any value, and ``None`` clears
    a selection unless the dropdown can't be emptied (#499). For a MultiSelect (list value) every element must be a
    legal key.
    """
    for entry in _input_contract(fd, snapshot, state):
        if entry["id"] != component_id:
            continue
        if value is None:
            if _cannot_be_empty(fd, component_id):
                return (f"value None is not allowed: {component_id!r} always has one of "
                        "its options (only an Optional[...] input can be empty)")
            return None
        options = entry.get("options")
        if options:
            if entry.get("type") == "array" and not isinstance(value, (list, tuple)):
                # A MultiSelect emits a list, never a bare option -- a str here
                # would be iterated character by character (#270, the mirror
                # of #267).
                return f"expected an array of options from {_options_text(options, value)}, got {type(value).__name__} ({value!r})"
            if isinstance(value, (list, tuple)) and entry.get("type") != "array":
                # A single-select emits one option, never a list -- not even a
                # one-element one. Only a MultiSelect (type "array") takes a
                # list; this is #150's type check for the dropdowns (#267).
                return f"expected a single value from {_options_text(options, value)}, got an array {list(value)!r}"
            if isinstance(value, (list, tuple)):
                bad = [v for v in value if v not in options]
                if bad:
                    return f"value(s) {bad} not in allowed options {_options_text(options, bad)}"
                return None
            if value not in options:
                # The widget carries strings but the hint promises the member —
                # both spellings are legal for a Literal (issue #235). The
                # contract entry names the rendered widget ("Select"), so read
                # the construction tag off the component itself.
                try:
                    _comps = {
                        _stringify_id(c.id): c
                        for c in (getattr(fd, "inputs_with_ids", None) or [])
                    }
                    _ctag = getattr(_comps.get(component_id), "tag", None)
                except Exception:
                    _ctag = None
                if _ctag == "Literal" and str(value) in options:
                    return None
                return f"value {value!r} not in allowed options {_options_text(options, value)}"
            return None
        bad_type = _type_error(entry, value)
        if bad_type:
            return bad_type
        # Numeric Slider bounds (no options): reject out-of-range, like the UI.
        props = entry.get("props") or {}
        lo, hi = props.get("min"), props.get("max")
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            if lo is not None and value < lo:
                return f"value {value} is below the minimum {lo}"
            if hi is not None and value > hi:
                return f"value {value} is above the maximum {hi}"
        return None
    return None


# --------------------------------------------------------------------------- #
# Native MCP mount + fast_dash tool registration
# --------------------------------------------------------------------------- #

def _structured_errors(fn):
    """Keep a drive tool's error contract structured, even on a malformed call.

    A missing required argument raises ``TypeError`` *when Python calls the
    function* -- before its body runs -- so the tool's own ``try/except`` can
    never catch it, and the raw exception (which spells out the internal
    ``enable_mcp.<locals>.<tool>`` qualname) reaches the agent instead of the
    ``{"ok": false, "error": ...}`` shape every other error path on these tools
    returns. Bind the arguments here instead and report a missing or unexpected
    one in the contract's own shape.

    ``functools.wraps`` keeps the wrapped signature, so Dash still derives the
    same MCP input schema -- the arguments stay *required* in the schema; they
    just fail in the contract's shape rather than as a traceback. (issue #165)
    """
    sig = inspect.signature(fn)
    required = [
        p.name for p in sig.parameters.values()
        if p.default is inspect.Parameter.empty
        and p.kind not in (p.VAR_POSITIONAL, p.VAR_KEYWORD)
    ]

    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        try:
            sig.bind(*args, **kwargs)
        except TypeError as e:
            return {
                "ok": False,
                "error": f"{fn.__name__}() {e}",
                "required_arguments": required,
            }
        try:
            return fn(*args, **kwargs)
        except Exception as e:  # noqa: BLE001 - never leak a traceback over /mcp
            return {"ok": False, "error": f"{type(e).__name__}: {e}"}

    return wrapper


def _ensure_dash_mcp():
    """Import Dash's native MCP API, with a clear error if too old."""
    try:
        from dash.mcp import (  # type: ignore[import-not-found]
            configure_mcp_server,
            enable_mcp_server,
            mcp_enabled,
        )
    except ImportError as e:
        raise ImportError(
            "fast_dash's MCP server now requires Dash's native MCP support "
            "(Dash >= 4.3). Upgrade with:\n    pip install 'dash>=4.3'"
        ) from e
    return enable_mcp_server, configure_mcp_server, mcp_enabled


# --------------------------------------------------------------------------- #
# Chat-mode MCP contract (RFC #133 Phase 3)
# --------------------------------------------------------------------------- #

# A dedicated, stable headless session id so an agent's turns share thread /
# history state across invoke() calls without colliding with a browser session.
_MCP_CHAT_SID = "__mcp_chat__"


def _describe_chat_settings(fd) -> list[dict]:
    """Sidebar-setting contract for a chat app (empty when there are none).

    Reuses the static-input describer, then adds the callback parameter ``name``
    an agent passes to ``invoke(settings=...)`` (the ``id`` is the component id,
    e.g. ``input_temperature``; the ``name`` is ``temperature``).
    """
    if not getattr(fd, "inputs_with_ids", None):
        return []
    settings = _describe_static_inputs(fd, dict(fd._mcp_state.inputs))
    for entry in settings:
        entry["name"] = _param_name_from_id(
            entry["id"], getattr(fd, "callback_fn", None))
    return settings


def _register_chat_mcp_tools(fd, mcp_enabled) -> None:
    """Register the chat-app MCP tools: ``describe_app`` + headless ``invoke``."""
    from fast_dash.chat import _ARTIFACT_FRAME_TYPES, run_turn, wire_safe
    from fast_dash.utils import _output_for_mcp
    from fast_dash.utils import _jsonify_for_mcp

    @mcp_enabled(name="describe_app", expose_docstring=True)
    @_structured_errors
    def describe_app() -> dict:
        """Describe this chat app's contract for a headless agent.

        Reports the composer (the required ``query`` string an agent sends) and
        any sidebar ``settings``. Drive the app with ``invoke(query=...)``.
        """
        return {
            "title": getattr(fd, "title", None) or "",
            "doc": (getattr(fd.callback_fn, "__doc__", "") or "").strip(),
            "mode": "chat",
            "composer": {"query": {"type": "string", "required": True}},
            "settings": _describe_chat_settings(fd),
        }

    @mcp_enabled(name="invoke", expose_docstring=True)
    @_structured_errors
    def invoke(query: str, settings: dict = None) -> dict:
        """Run one chat turn headlessly and return its frames (JSON-safe).

        ``query`` is the composer text. ``settings`` optionally sets sidebar
        values (keyed by parameter ``name`` from ``describe_app``).
        History and thread state advance across calls.
        """
        if not isinstance(query, str) or not query.strip():
            return {"ok": False, "error": "query must be a non-empty string"}

        settings = settings or {}
        known = set(getattr(fd, "_chat_setting_names", []) or [])
        unknown = sorted(k for k in settings if k not in known)
        if unknown:
            return {
                "ok": False,
                "error": f"unknown setting(s): {unknown}",
                "known_settings": sorted(known),
            }
        # Each value is held to the contract describe_app advertises for it,
        # exactly as a regular input is (#294).
        ids = {e["name"]: e["id"] for e in _describe_chat_settings(fd)}
        snapshot = dict(fd._mcp_state.inputs)
        errors = {}
        for name, value in settings.items():
            bad = _option_error(fd, ids.get(name, name), value, snapshot, fd._mcp_state)
            if bad:
                errors[name] = bad
        if errors:
            return {"ok": False, "error": "invalid setting value(s)", "errors": errors}
        # A setting the agent leaves out takes the value describe_app reports
        # and the sidebar sends, not the raw annotation default: a
        # `str = ["a", "b"]` dropdown starts on "a", not the list (#424).
        filled = dict(settings)
        for name, cid in ids.items():
            if name not in filled:
                if cid in snapshot:
                    filled[name] = snapshot[cid]
                elif name in snapshot:
                    filled[name] = snapshot[name]

        frames = []

        def _emit(f):
            frames.append(f)

        history = fd.chat_history.get(_MCP_CHAT_SID)
        try:
            result = run_turn(
                fd.callback_fn, query.strip(),
                history=history, settings=filled, emit=_emit,
                friendly_error=lambda m: m, thread_id=_MCP_CHAT_SID,
            )
        except Exception as e:                     # defensive: never crash /mcp
            return {"ok": False, "error": f"{type(e).__name__}: {e}"}

        fd.chat_history.append_turn(_MCP_CHAT_SID, query.strip(), result["content"])
        # The browser renders artifacts server-side, so the socket gets a
        # placeholder. A headless agent has no browser: give it the artifact
        # itself, as invoke does for a normal app's output (#280, #261).
        safe_frames = [
            {"type": f["type"], "content": _output_for_mcp(f.get("content"))}
            if f.get("type") in _ARTIFACT_FRAME_TYPES
            else _jsonify_for_mcp(wire_safe(f))
            for f in frames
        ]
        return {"ok": True, "content": result["content"], "frames": safe_frames}


def _dash_tool_registry() -> dict:
    """Dash's process-global ``{tool name: registration}`` dict, or ``{}``."""
    try:
        from dash.mcp._decorator import MCP_DECORATED_FUNCTIONS
    except ImportError:
        return {}
    return MCP_DECORATED_FUNCTIONS


def _release_mcp(fd) -> bool:
    """Give up ``fd``'s claim on this process's MCP tool registry (#457).

    Removes the tools ``fd`` registered (only those, and only if no other app
    has replaced them) and frees the ownership slot, so the next app built
    with ``mcp_server=True`` can mount. ``fd`` is marked released: its own
    ``/mcp`` is done, since a later request there could otherwise pick up the
    next app's tools. Returns whether ``fd`` was the owner.
    """
    global _mcp_owner
    owner = _mcp_owner() if _mcp_owner is not None else None
    if owner is not fd:
        return False
    registry = _dash_tool_registry()
    for name, fn in (getattr(fd, "_mcp_tools", None) or {}).items():
        entry = registry.get(name)
        if entry is not None and entry.get("fn") is fn:
            del registry[name]
    fd._mcp_tools = {}
    fd._mcp_released = True
    _mcp_owner = None
    return True


def enable_mcp(fd, *, mcp_path: str = "mcp") -> None:
    """Mount Dash's native MCP server on ``fd.app`` and register fast_dash tools.

    Idempotent per app. Delegates the read-only base surface (layout,
    components, ``get_dash_component``) to Dash and registers fast_dash's
    stateful "drive the app" tools on top via ``mcp_enabled``.
    """
    enable_mcp_server, configure_mcp_server, dash_mcp_enabled = _ensure_dash_mcp()

    def mcp_enabled(*, name, **kwargs):
        # Record each tool this app puts in Dash's process-global registry, so
        # ``_release_mcp`` can take back exactly these and nothing else (#457).
        register = dash_mcp_enabled(name=name, **kwargs)

        def wrap(fn):
            out = register(fn)
            entry = _dash_tool_registry().get(name)
            if entry is not None:
                fd._mcp_tools[name] = entry.get("fn")
            return out

        return wrap

    from fast_dash.utils import _jsonify_for_mcp, _output_for_mcp, _summarize_for_history

    if not hasattr(fd, "_mcp_state") or fd._mcp_state is None:
        fd._mcp_state = MCPState()
    state: MCPState = fd._mcp_state
    _seed_input_mirror(fd)

    if getattr(fd, "_mcp_mounted", False):
        return

    # Dash's `mcp_enabled` registry is process-global and keyed by tool name, so
    # a second MCP-enabled app overwrites the first app's tools: BOTH /mcp
    # endpoints -- including the first app's already-working one -- then resolve
    # to whichever app registered last, and an agent driving app A silently runs
    # app B's callback. That limitation was documented in prose but not enforced,
    # so the collision was silent and active. Fail loudly instead. (issue #171)
    global _mcp_owner
    owner = _mcp_owner() if _mcp_owner is not None else None
    if owner is not None and owner is not fd:
        raise RuntimeError(
            "mcp_server=True is already enabled on another app in this process "
            f"({getattr(owner, 'title', None) or type(owner).__name__!r}). Dash's "
            "MCP tool registry is process-global, so mounting a second one would "
            "silently repoint BOTH /mcp endpoints at this app and an agent "
            "driving the first app would run this app's callback instead. Run one "
            "MCP-enabled app per process. In tests, close the earlier app's "
            "mcp_test_client() (client.close(), or use it in a with block) to "
            "release it."
        )
    _mcp_owner = weakref.ref(fd)
    fd._mcp_mounted = True
    fd._mcp_tools = {}

    # Delegate the introspection surface to Dash; hide the noisy internal Dash
    # callbacks (process_input, toggle_sidebar, ...). fast_dash's `invoke` tool
    # is the clean way to run the user's callback.
    configure_mcp_server(
        include_layout=True,
        include_callbacks=False,
        include_clientside_callbacks=False,
        include_pages=False,
    )

    # Chat apps speak a different contract: a composer (query) + a headless
    # invoke that drives one turn and returns its frames. Register those instead
    # of the input-mirror tools, then mount and return.
    if getattr(fd, "is_chat", False):
        _register_chat_mcp_tools(fd, mcp_enabled)
        _override_mcp_instructions()
        _patch_get_dash_component()         # #297
        _patch_tool_images()                # #312
        _patch_remote_client_warning()      # #363
        auth = getattr(fd, "_mcp_auth", None)
        if not getattr(fd, "_backend", None):
            _install_flask_mcp_auth(fd, mcp_path)       # #427
        enable_mcp_server(fd.app, mcp_path)
        if getattr(fd, "_backend", None):
            _require_guard(_install_asgi_mcp_request_context(
                fd.app.server, mcp_path, auth=auth), auth)
        return

    # ----- fast_dash value-add tools (stateful: drive the live app) --------- #

    screens = getattr(fd, "_screens", None)

    def _live():
        """The app to read and run: ``fd``, or the screen it shows right now.

        With ``DynamicDash(functions=...)`` an agent can change the screen while
        another call runs, so each tool takes the screen once and stays on it.
        """
        return fd if screens is None else screens.current

    def _contract_index(app, snapshot):
        """{id: entry} for whichever contract this app has (static or set_form).

        Keying the guards off this instead of ``_enumerate_inputs`` is what lets
        a DynamicDash form -- which has no static inputs at all -- be validated
        against the specs the agent itself declared (#144).
        """
        return {e["id"]: e for e in _input_contract(app, snapshot, state)}

    def _echo(entries, cid, value):
        """The value to report back: masked for a PasswordInput (#151)."""
        return _jsonify_for_mcp(_redact(entries.get(cid) or {}, value))

    @mcp_enabled(name="set_input", expose_docstring=True)
    @_structured_errors
    def set_input(component_id: str, value: Any) -> dict:
        """Update one input's value, server-side and live in the browser.

        Browser update lands within ~500ms (Dash ``Interval`` drain).
        """
        app = _live()
        snapshot = dict(state.inputs)
        entries = _contract_index(app, snapshot)
        if not entries and _is_dynamic(app):
            return {"ok": False, "error": _NO_FORM}
        if entries and component_id not in entries:
            return {
                "ok": False,
                "error": f"Unknown input id {component_id!r}",
                "known_ids": sorted(entries),
            }
        bad = _option_error(app, component_id, value, snapshot, state)
        if bad:
            return {"ok": False, "error": bad, "id": component_id}
        state.inputs[component_id] = value
        state.pending_inputs[component_id] = value
        echoed = _echo(entries, component_id, value)
        state.add_notice("An agent set " + _notice_assignments([(component_id, echoed)]))
        # Changing a depends_on parent re-runs its child (#279) and drops a
        # child value its new options no longer hold (#191).
        updated = _rerun_dependents(app, state, {component_id})
        cleared = _clear_stale_dependents(app, state)
        out = {"ok": True, "id": component_id, "value": echoed}
        if updated:
            out["updated"] = updated
        if cleared:
            out["cleared"] = cleared
        return out

    @mcp_enabled(name="set_inputs", expose_docstring=True)
    @_structured_errors
    def set_inputs(inputs: dict) -> dict:
        """Bulk-update multiple input values (keyed by parameter name).

        The argument is named ``inputs`` to match ``invoke(inputs=...)``.
        Atomic, like ``invoke``: if any value is rejected, nothing is set,
        ``ok`` is false, ``applied`` is empty and ``errors`` names each bad key.
        An unknown key also returns ``known_ids``, the ids the app accepts.
        """
        app = _live()
        snapshot = dict(state.inputs)
        entries = _contract_index(app, snapshot)
        if not entries and _is_dynamic(app) and inputs:
            return {"ok": False, "error": _NO_FORM, "applied": {}, "errors": {}}
        staged, errors = {}, {}
        # Validate everything against a snapshot first, in order, so a child is
        # checked against a parent set earlier in the same call (#279). Commit
        # only if every key passed: a partial apply behind ok=False left the
        # mirror half-changed and the next invoke() ran on it (#368).
        for k, v in (inputs or {}).items():
            if entries and k not in entries:
                errors[k] = "unknown id"
                continue
            bad = _option_error(app, k, v, snapshot, state)
            if bad:
                errors[k] = bad
                continue
            snapshot[k] = v
            staged[k] = v
        if errors:
            out = {"ok": False, "applied": {}, "errors": errors}
            if entries and any(k not in entries for k in errors):
                # As set_input and invoke do, so a typo self-corrects (#449).
                out["known_ids"] = sorted(entries)
            return out
        applied = {}
        for k, v in staged.items():
            state.inputs[k] = v
            state.pending_inputs[k] = v
            applied[k] = _echo(entries, k, v)
        if applied:
            state.add_notice("An agent set " + _notice_assignments(applied.items()))
        updated = _rerun_dependents(app, state, set(applied))   # #279
        cleared = _clear_stale_dependents(app, state)          # #191
        out = {"ok": not errors, "applied": applied, "errors": errors}
        if updated:
            out["updated"] = updated
        if cleared:
            out["cleared"] = cleared
        return out

    @mcp_enabled(name="invoke", expose_docstring=True)
    @_structured_errors
    def invoke(inputs: dict = None) -> dict:
        """Run the app's callback with the current input mirror.

        Pass ``inputs`` to set values and run in a single call (atomic
        validation: a bad key rejects without mutating the mirror).
        """
        app = _live()
        if getattr(app, "is_multi", False) or getattr(app, "is_steps", False):
            return {
                "ok": False,
                "error": "invoke not supported in multi-function/steps mode",
            }

        if inputs:
            snapshot = dict(state.inputs)
            entries = _contract_index(app, snapshot)
            if not entries and _is_dynamic(app):
                return {"ok": False, "error": _NO_FORM}
            if entries:
                unknown = sorted(k for k in inputs if k not in entries)
                if unknown:
                    return {
                        "ok": False,
                        "error": f"unknown input id(s): {unknown}",
                        "known_ids": sorted(entries),
                    }
            # Validate against advertised options before mutating (atomic: a
            # bad value rejects the whole call without touching the mirror).
            option_errors = {}
            for k, v in inputs.items():
                bad = _option_error(app, k, v, snapshot, state)
                if bad:
                    option_errors[k] = bad
                else:
                    snapshot[k] = v
            if option_errors:
                return {"ok": False, "error": "invalid value(s)", "errors": option_errors}
            for k, v in inputs.items():
                state.inputs[k] = v
                state.pending_inputs[k] = v
            _rerun_dependents(app, state, set(inputs))         # #279
            _clear_stale_dependents(app, state)                # #191

        kwargs = {}
        snapshot = dict(state.inputs)
        descriptors = _enumerate_inputs(app)
        if descriptors:
            for d in descriptors:
                cid = d["id"]
                param = _param_name_from_id(cid, app.callback_fn)
                if cid in snapshot:
                    kwargs[param] = snapshot[cid]
                elif param in snapshot:
                    kwargs[param] = snapshot[param]
        elif _is_dynamic(app):
            kwargs = _dynamic_kwargs(app, snapshot, state)       # #199 / #220
        else:
            kwargs = dict(snapshot)

        # A parameter with no default and no value would otherwise surface as a
        # raw TypeError; name what's missing, as describe_app's `required` does.
        # A browser that opened the page mirrors an empty field as None, so the
        # key is present -- None counts as missing unless the hint allows it,
        # the same check the UI's Run applies (#463).
        missing = [
            e["id"] for e in _input_contract(app, snapshot, state)
            if e.get("required")
            and _missing_value(app, kwargs, _param_name_from_id(e["id"], app.callback_fn))
        ]
        if missing:
            return {"ok": False, "error": f"missing required input(s): {missing}",
                    "missing": missing}                          # #238

        # Same coercion the UI path applies, so an agent-driven run and a human
        # Run hand the callback identical argument types (#186).
        kwargs = _coerce_for_callback(app, kwargs)

        # Secrets go into the callback but never come back out — not in the
        # error echo, and not in the history a later get_invocation reads (#151).
        entries = _contract_index(app, snapshot)

        # Announced before the run, so a human watching a long run knows the
        # agent started it (#377). Values are masked like every echo.
        notice = "An agent is running the app"
        if inputs:
            notice += " with " + _notice_assignments(
                (k, _echo(entries, k, v)) for k, v in inputs.items())
        state.add_notice(notice)

        def _kwargs_summary():
            out = {}
            for k, v in kwargs.items():
                entry = entries.get(k) or entries.get(f"input_{k}") or {}
                out[k] = (
                    REDACTED
                    if entry.get("secret") and v not in (None, "")
                    else _summarize_for_history(v)
                )
            return out

        t0 = time.time()
        try:
            from fast_dash.utils import _call_callback_with_kwargs, _drain_generator
            result = _call_callback_with_kwargs(app.callback_fn, kwargs)
            progress = _PROGRESS.get()
            if progress is not None and (inspect.isgenerator(result) or inspect.isasyncgen(result)):
                # The caller asked for progress: each yielded frame goes out as
                # a notification while the run goes on (#371).
                frame_secrets = _secret_values(app, state)

                def _push(frame):
                    try:
                        progress(_progress_message(app, frame, frame_secrets))
                    except Exception:  # noqa: BLE001 - progress never breaks a run
                        pass

                push = _push
            else:
                push = None
            cancel = _CANCEL.get()
            if cancel is not None and (inspect.isgenerator(result) or inspect.isasyncgen(result)):
                result = _drain_cancellable(result, push, cancel)  # #420
            else:
                result = _drain_generator(result, push=push)  # #207
        except Exception as e:
            # Only the exception type: its text can carry an input value.
            state.add_notice(f"The agent's run failed ({type(e).__name__})")
            return {
                "ok": False,
                "error": f"{type(e).__name__}: {e}",
                "kwargs_summary": _kwargs_summary(),
            }
        dt_ms = round((time.time() - t0) * 1000, 1)
        if result is _CANCELLED:
            # Stopped at a yield: the agent cancelled or went away (#420).
            state.add_notice("The agent cancelled the run")
            return {"ok": False, "cancelled": True, "duration_ms": dt_ms,
                    "error": "cancelled: the client cancelled the call or "
                             "disconnected, so the run stopped at its next yield"}

        # Split exactly as this app's UI does: a static app fans out a tuple only
        # (a list is one value), DynamicDash fans out a list too (#237).
        split = isinstance(result, tuple) or (_is_dynamic(app) and isinstance(result, list))
        result_list = list(result) if split else [result]
        n_out = len(_enumerate_outputs(app))
        if not _is_dynamic(app) and n_out and len(result_list) != n_out:
            from fast_dash.utils import _check_return_arity
            try:
                _check_return_arity(result_list, n_out,
                                    getattr(app.callback_fn, "__name__", "callback"))
            except ValueError as e:
                state.add_notice("The agent's run failed (ValueError)")
                return {"ok": False, "error": f"ValueError: {e}",
                        "kwargs_summary": _kwargs_summary()}
        # A callback that derives its output from a PasswordInput would otherwise
        # hand the credential back in the clear -- the output axis of the #151
        # leak. The live browser still receives the real value; only what goes
        # back over /mcp is scrubbed (#194).
        secrets = _secret_values(app, state)
        out_summary, raw = {}, {}
        # The page may have moved to another function while this one ran.
        on_page = screens is None or screens.current.offered is app.offered
        for d, val in zip(_enumerate_outputs(app), result_list):
            if on_page:
                state.outputs[d["id"]] = val
                state.pending_outputs[d["id"]] = val
            raw[d["id"]] = val
            # History keeps the compact summary; the agent gets the value (#261).
            out_summary[d["id"]] = _scrub_secrets(_summarize_for_history(val), secrets)
        out_full, redacted = _scrub_outputs(
            {k: _output_for_mcp(v) for k, v in raw.items()}, secrets)
        _attach_images(raw, out_full)
        from fast_dash.utils import _release_figures
        _release_figures(result_list)                     # #468

        entry_summary = {
            "ts": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "duration_ms": dt_ms,
            "kwargs": _kwargs_summary(),
            "outputs": out_summary,
        }
        entry_full = {**entry_summary, "_full_kwargs": kwargs, "_full_result": result,
                      "_full_outputs": raw}
        idx = state.append_history(entry_summary, entry_full)
        out = {
            "ok": True,
            "duration_ms": dt_ms,
            "outputs": out_full,
            "history_index": idx,
        }
        if not on_page:
            out["shown"] = False            # another function is on the page now
        if redacted:
            # These outputs had a secret's value masked out of them (#380).
            out["redacted"] = redacted
        return out

    def form_tool(*, name, **kwargs):
        """A tool for spec-built forms; an app with ``functions=`` has set_screen."""
        return mcp_enabled(name=name, **kwargs) if screens is None else (lambda fn: fn)

    if screens is not None:
        @mcp_enabled(name="set_screen", expose_docstring=True)
        @_structured_errors
        def set_screen(function: str = None, signature: str = None, layout: str = None,
                       labels: dict = None, title: str = None) -> dict:
            """Build or refresh what the page shows, from type hints.

            Call describe_app() first: "functions" lists what this app offers,
            each with a "signature" you can edit and send back. Leave an argument
            out to keep that part of the screen as it is.

            - function: which offered function to show.
            - signature: its inputs as a Python signature, as text, e.g.
              "(city: Literal['Oslo', 'Lima'], days: Annotated[int, range(1, 15)] = 7)".
              Each hint becomes an input, in this order. Leave out an optional
              input to hide it; write a name alone to keep the app's own hint. A
              hint can be narrowed (fewer options, a shorter range), not widened.
              The text is read, never run, so send no function body.
            - layout: where the outputs go, as rows of output letters: "AB" is
              side by side, "AAB\nCCC" puts C below on the full width. A letter
              left out hides that output.
            - labels: {input or output id: label to show}.
            - title: the heading.

            Open pages change within about 500ms. A value someone already chose
            stays if the new hint allows it ("kept_values"); set_inputs changes
            it. Nothing changes when "ok" is false. Then call invoke() to run it.
            """
            return screens.set_screen(function, signature, layout, labels, title)

    @form_tool(name="set_form", expose_docstring=True)
    @_structured_errors
    def set_form(specs: _SpecList) -> dict:
        """Replace the form on a DynamicDash app with a new spec list.

        Each spec is ``{"name": ..., "type": ..., "label": ..., "value": ...,
        "props": {...}}``; ``name`` and ``type`` are required, and any other
        key is rejected. For example ``{"name": "level", "type": "Slider",
        "props": {"min": 0, "max": 10}}``. list_component_types() gives the
        legal types and each one's props.

        The DynamicDash drain re-renders the form live within ~500ms. Plain
        FastDash apps reject this tool.
        """
        from fast_dash.dynamic import _spec_to_component

        if not _is_dynamic(fd):
            return {"ok": False, "error": "set_form requires a DynamicDash app"}
        if not isinstance(specs, list):
            return {"ok": False, "error": "specs must be a list of dicts"}

        # `default` is the key describe_app reports an initial value under, so
        # accept it as an alias for the `value` render_spec actually reads --
        # otherwise describe_app's own vocabulary silently fails to round-trip
        # through set_form and the field renders empty (issue #193).
        normalized = []
        for spec in specs:
            if isinstance(spec, dict) and "default" in spec and "value" not in spec:
                spec = {**spec, "value": spec["default"]}
                spec.pop("default", None)
            normalized.append(spec)
        specs = normalized

        # Anything else unrecognized is a typo, not a no-op: silently dropping it
        # returned ok:true for a form that isn't what the agent asked for.
        for spec in specs:
            if not isinstance(spec, dict):
                continue
            unknown = sorted(set(spec) - _SPEC_KEYS)
            if unknown:
                return {
                    "ok": False,
                    "error": f"unknown spec key(s): {unknown}",
                    "allowed_keys": sorted(_SPEC_KEYS | {"default"}),
                    "spec": spec,
                }

        # Two fields sharing a name can't both reach the callback (it takes
        # **kwargs, and a dict can't hold a key twice), so describe_app would
        # advertise a contract the app can never honour (issue #190).
        names = [s.get("name") for s in specs if isinstance(s, dict)]
        duplicates = sorted({n for n in names if n and names.count(n) > 1})
        if duplicates:
            return {
                "ok": False,
                "error": f"duplicate field name(s): {duplicates}",
                "hint": "each spec needs a unique 'name' -- it is the callback kwarg",
            }

        for spec in specs:
            try:
                _spec_to_component(spec)
            except (TypeError, ValueError) as e:
                return {"ok": False, "error": f"invalid spec: {e}", "spec": spec}
        # Keep a persistent copy so describe_app can report the form contract
        # (pending_specs is only what the browser drain delivers), and drop mirror values
        # for fields this form no longer has — the parent control survives, it
        # isn't part of the form.
        parent = getattr(fd, "parent_control", None) or {}
        state.set_current_specs(specs, keep={parent.get("name")} - {None})
        state.pending_specs = specs
        display = sum(1 for sp in specs if isinstance(sp, dict) and sp.get("type") in _DISPLAY_ONLY)
        n_fields = len(specs) - display
        state.add_notice(f"An agent rebuilt the form ({n_fields} field"
                         f"{'' if n_fields == 1 else 's'})")
        # `count` is the number of inputs describe_app will list; display-only
        # blocks are reported separately (#282).
        return {"ok": True, "count": n_fields, "display_only": display}

    @mcp_enabled(name="get_invocation", expose_docstring=True)
    @_structured_errors
    def get_invocation(index: int) -> dict:
        """Look up a past invocation by history index (returned by invoke)."""
        if index not in state.full_history:
            return {
                "ok": False,
                "error": f"index {index} not in history",
                "available": list(state.full_history.keys()),
            }
        entry = state.full_history[index]
        app = _live()
        # History is written already scrubbed; scrub again on the way out so a
        # secret can't survive in an entry written by some other path, and so a
        # value that became secret after the fact is still masked (#194).
        secrets = _secret_values(app, state)
        raw = entry.get("_full_outputs") or {}
        # The run's full outputs, as invoke returned them (#261).
        outputs, redacted = _scrub_outputs(
            {k: _output_for_mcp(v) for k, v in raw.items()}, secrets)
        _attach_images(raw, outputs)
        out = {
            "ok": True,
            "ts": entry["ts"],
            "duration_ms": entry["duration_ms"],
            "kwargs_summary": _scrub_secrets(entry["kwargs"], secrets),
            "outputs_summary": _scrub_secrets(entry["outputs"], secrets),
            "outputs": outputs,
        }
        if redacted:
            out["redacted"] = redacted                          # #380
        return out

    @form_tool(name="list_component_types", expose_docstring=True)
    @_structured_errors
    def list_component_types(component_type: str = None) -> dict:
        """List the legal ``type`` values for a DynamicDash UI spec, and their props.

        ``display_only`` names the types that show content but are not inputs:
        they never appear in describe_app and are never passed to the callback.
        ``common_props`` gives, per type, the props most specs need (a Slider's
        ``min``/``max``/``step``, a Select's ``data`` options), to put under a
        spec's ``"props"``. ``spec_keys`` gives the keys a ``set_form`` spec
        itself takes, with an example spec.

        Pass ``component_type`` (e.g. ``"Slider"``) for that type alone:
        ``allowed_props`` is every prop it accepts (``set_form`` rejects any
        other), ``enforced_props`` the ones ``set_input``/``invoke`` check a
        value against, and ``value_prop`` the prop that holds its value.
        """
        from fast_dash.dynamic import COMMON_PROPS, component_type_info

        if component_type is not None:
            try:
                info = component_type_info(component_type)
            except ValueError as e:
                return {"ok": False, "error": str(e)}
            return {**info, "display_only": component_type in _DISPLAY_ONLY}
        types = _component_types()
        return {"types": types, "display_only": sorted(_DISPLAY_ONLY),
                "common_props": {t: component_type_info(t)["common_props"]
                                 for t in types if t in COMMON_PROPS},
                "spec_keys": _SPEC_KEYS_INFO}

    @mcp_enabled(name="describe_app", expose_docstring=True)
    @_structured_errors
    def describe_app() -> dict:
        """Describe the app's inputs and outputs, plus their CURRENT values.

        This is the reliable way for a headless agent (no browser) to read the
        app's contract *and* its live state before calling ``invoke``: each
        input reports its parameter ``id``, JSON ``type``, ``default``, any
        allowed ``options`` (for dropdowns / ``Literal`` / ``Enum``), and its
        ``current_value`` — including values you set via ``set_input`` /
        ``set_inputs``. Each output reports its ``id``, the component ``tag`` it
        renders into, its JSON ``type`` and ``label``, so you can see what a run
        will produce without having to run it. After a run, each output also
        has the ``current_value`` it produced. A large one (a table, a figure)
        is summarized, marked ``current_value_summarized: true``, and its
        ``history_index`` gets it in full from ``get_invocation``. (The native ``dash://components``
        resource lists ids and Dash *widget* types only, and
        ``get_dash_component`` reflects the browser, not the agent's mirror, so
        neither shows agent-set values headlessly.)

        An app that offers several functions also has ``functions`` (each
        one's name, signature and doc) and ``screen`` (the function, signature
        and layout on the page now); change it with ``set_screen``.

        On a DynamicDash app with no form yet, ``inputs`` is empty and
        ``next_step`` says to call ``set_form``; ``placeholder`` carries any
        hint the app shows people in place of the form.
        """
        app = _live()
        snapshot = dict(state.inputs)
        # The same contract the validators enforce — static signature, or the
        # form an agent built with set_form (#144).
        inputs = _input_contract(app, snapshot, state)
        no_form = not inputs and _is_dynamic(app)
        seen = {e["id"] for e in inputs}
        # Any extra mirror keys not in the contract (defensive; also the only
        # thing to report on a DynamicDash app with no form built yet). These
        # have no contract entry to carry a "secret" flag, so consult the
        # persistent secret list directly — a value that fell out of the contract
        # must not fall out of the mask with it.
        secrets = _secret_ids(app, state)
        for k, v in snapshot.items():
            if k not in seen:
                entry = {"id": k, "secret": k in secrets}
                entry["current_value"] = _jsonify_for_mcp(_redact(entry, v))
                inputs.append(entry)

        out = {
            "title": getattr(app, "title", None) or "",
            "doc": (getattr(app.callback_fn, "__doc__", "") or "").strip(),
            "inputs": inputs,
            # What a run produces — discoverable without side-effectingly
            # calling invoke() to find out (#152).
            "outputs": _describe_outputs(app, state),
        }
        if screens is not None:
            out["screen"] = app.describe()
            out["functions"] = screens.describe_functions()
            for letter, entry in zip("ABCDEFGHIJKLMNOPQRSTUVWXYZ", out["outputs"]):
                entry["slot"] = letter                 # what a layout calls it
        if no_form:
            # A cold DynamicDash: inputs is [] and the browser shows the
            # placeholder, but nothing told an agent to build the form (#446).
            out["next_step"] = _NO_FORM_NEXT_STEP
            text = _form_display_text(state)
            if text:
                out["placeholder"] = text
        return out

    # Mount the MCP routes on the Dash app (same port). Swap Dash's "stateless,
    # does NOT update the browser" handshake instructions for ours first (#173).
    _override_mcp_instructions()
    _patch_get_dash_component()             # #297
    _patch_tool_images()                    # #312
    _patch_remote_client_warning()          # #363
    auth = getattr(fd, "_mcp_auth", None)
    if not getattr(fd, "_backend", None):
        _install_flask_mcp_auth(fd, mcp_path)           # #427
    enable_mcp_server(fd.app, mcp_path)

    # On an ASGI backend, work around an upstream Dash 4.3 bug that breaks the
    # /mcp route (see _install_asgi_mcp_request_context). It also streams
    # invoke's progress there, and checks mcp_auth; on Flask request hooks do
    # (#371, #427).
    if getattr(fd, "_backend", None):
        _require_guard(_install_asgi_mcp_request_context(
            fd.app.server, mcp_path, progress=True, auth=auth), auth)
    else:
        _install_flask_progress_stream(fd, mcp_path)


def _require_guard(installed, auth) -> None:
    """Fail closed: mcp_auth set but the ASGI guard could not be installed."""
    if auth is not None and not installed:
        raise RuntimeError(
            "mcp_auth is set but the /mcp auth middleware could not be "
            "installed on this backend; refusing to serve /mcp unauthenticated."
        )


_FASTDASH_MCP_INSTRUCTIONS = (
    "This is a Fast Dash app: a Python callback rendered as a web UI, with a "
    "live browser session a human may be watching.\n\n"
    "Unlike a plain Dash app, this app's tools are STATEFUL -- they drive the "
    "running app, and what you do IS reflected in the user's browser (within "
    "about 500ms, no reload):\n"
    "  - describe_app() -- start here: every input's id, type, default, allowed "
    "options and current value, plus the outputs a run produces.\n"
    "  - set_input(component_id, value) / set_inputs(inputs) -- set values; the "
    "browser's widgets update to match.\n"
    "  - invoke(inputs=None) -- set values and run the callback in one call; the "
    "output renders in the browser and the result is returned to you. An "
    "image output (a PIL image or matplotlib figure) also comes back as an "
    "image content block after the JSON, so you can see what the user sees.\n"
    "  - set_form(specs) -- DynamicDash only: build the input form at runtime. "
    "Each spec is {name, type, label?, value?, props?}; "
    "list_component_types() gives the types and their props.\n"
    "  - set_screen(function, signature, layout, ...) -- apps that offer several "
    "functions only: choose the function, describe its inputs with Python type "
    "hints and arrange its outputs.\n\n"
    "Values are validated against the contract describe_app() advertises, so you "
    "cannot set something the UI itself could not produce."
)


# Image blocks queued by the tool now running, for _patch_tool_images to
# append to its result. A tool's JSON can't carry pixels a vision model sees;
# an MCP ImageContent block can (#312).
_PENDING_IMAGES = contextvars.ContextVar("fastdash_pending_images", default=None)


def _attach_images(raw: dict, outputs: dict) -> None:
    """Queue each image output as an image block and point its JSON entry at it."""
    from fast_dash.utils import _image_for_mcp_detail

    pending = _PENDING_IMAGES.get()
    if pending is None:
        return                   # not inside a patched tool call: JSON only
    for cid, value in raw.items():
        found = _image_for_mcp_detail(value)
        if found is None:
            continue
        b64, mime, note = found
        if b64 is not None:
            pending.append((cid, b64, mime))
        # Always say what happened: attached, downscaled, or why not (#483).
        entry = outputs.get(cid)
        if isinstance(entry, dict):
            outputs[cid] = {**entry, "image": note or "attached as an image content block"}


def _patch_tool_images() -> None:
    """Append queued image blocks to a Fast Dash tool's result (#312).

    Each image follows a short text block naming its output id. Best-effort and
    idempotent, like _patch_get_dash_component.
    """
    try:
        from dash.mcp.primitives.tools import tool_decorated_mcp_functions as _tool
        try:
            from dash.mcp.types import ImageContent, TextContent
        except ImportError:      # Dash 4.3 uses the mcp package's types
            from mcp.types import ImageContent, TextContent
    except Exception:            # noqa: BLE001
        return
    cls = getattr(_tool, "DecoratedFunctionTools", None)
    if cls is None or getattr(cls, "_fastdash_images_patched", False):
        return
    stock = cls.call_tool

    def call_tool(klass, tool_name, arguments, task=None):
        token = _PENDING_IMAGES.set([])
        try:
            result = stock(tool_name, arguments, task)
            images = _PENDING_IMAGES.get()
        finally:
            _PENDING_IMAGES.reset(token)
        if images and not getattr(result, "isError", False):
            for cid, b64, mime in images:
                result.content.append(TextContent(type="text", text=f"Image output {cid!r}:"))
                result.content.append(ImageContent(type="image", data=b64, mimeType=mime))
        return result

    cls.call_tool = classmethod(call_tool)
    cls._fastdash_images_patched = True


def _patch_get_dash_component() -> None:
    """Make Dash's ``get_dash_component`` return plain JSON (#297).

    Dash puts a component's raw prop values in the tool's structured result.
    For a Fast Dash container (the Run button's icon, the app shell, the
    input/output groups) those include Mantine / Iconify component objects in
    ``children``, which the MCP layer can't serialize -- so the call failed
    with -32603 while the same tree read fine from ``dash://layout``. Convert
    the values the way Dash serializes a layout (``to_plotly_json``) before the
    result leaves. Best-effort and idempotent: a Dash version without this tool
    class, or one that already returns JSON, is left as it is.
    """
    try:
        import json as _json

        import plotly.utils
        from dash.mcp.primitives.tools import tool_get_dash_component as _tool
    except Exception:            # noqa: BLE001
        return
    # The tool module imports TextContent itself (from mcp.types in Dash 4.3,
    # from dash.mcp.types in 4.4), so take it from there.
    TextContent = getattr(_tool, "TextContent", None)
    cls = getattr(_tool, "GetDashComponentTool", None)
    if TextContent is None:
        return
    if cls is None or getattr(cls, "_fastdash_json_patched", False):
        return
    stock = cls.call_tool

    def call_tool(klass, tool_name, arguments, task=None):
        result = stock(tool_name, arguments, task)
        structured = getattr(result, "structuredContent", None)
        if structured:
            try:
                plain = _json.loads(_json.dumps(structured, cls=plotly.utils.PlotlyJSONEncoder))
                result.structuredContent = plain
                result.content = [TextContent(type="text", text=_json.dumps(plain))]
            except Exception:    # noqa: BLE001 - leave Dash's result untouched
                pass
        return result

    cls.call_tool = classmethod(call_tool)
    cls._fastdash_json_patched = True


def _override_mcp_instructions() -> None:
    """Replace Dash's stateless ``initialize`` instructions with Fast Dash's.

    Dash's native MCP server tells every connecting agent, in the very first
    handshake, that "Dash apps are stateless ... calling a tool executes a
    callback and returns its result to you, but does NOT update the user's
    browser". For a Fast Dash app that is false and actively counter-productive:
    the drive tools are precisely the stateful ones, and the ``instructions``
    field exists to steer model behavior -- so an agent that trusts it is told
    up front not to attempt the thing the feature exists for. (issue #173)

    Dash builds its method table inside ``_process_mcp_message``, reading
    ``_handle_initialize`` from module globals per call, so replacing the
    attribute takes effect for every subsequent handshake. Best-effort: a Dash
    version that restructures this leaves the stock instructions in place rather
    than breaking the mount.
    """
    try:
        from dash.mcp import _server as _dash_mcp_server

        if getattr(_dash_mcp_server, "_fastdash_instructions_patched", False):
            return
        _stock_initialize = _dash_mcp_server._handle_initialize

        def _fastdash_initialize():
            result = _stock_initialize()
            result.instructions = _FASTDASH_MCP_INSTRUCTIONS
            return result

        _dash_mcp_server._handle_initialize = _fastdash_initialize
        _dash_mcp_server._fastdash_instructions_patched = True
    except Exception:  # noqa: BLE001 - never fail the mount over instructions
        pass


def _install_asgi_mcp_request_context(server, mcp_path: str, progress: bool = False,
                                      auth=None) -> bool:
    """Make Dash's native ``/mcp`` route work on the FastAPI/Quart backend.

    Dash 4.3's ``DashMiddleware`` only sets the per-request context (and the
    pre-parsed ``request.state.json_body``) for ``/_dash-*`` routes — it passes
    every other path straight through "to avoid consuming the body stream". But
    Dash's own native ``/mcp`` route (added via ``add_url_rule``) is *not* a
    ``/_dash-`` route, so its sync POST handler raises
    ``RuntimeError: No active request in context`` (and then ``json_body``
    missing) on the ASGI backend. Until that's fixed upstream, we add a tiny
    ASGI middleware that sets the request context + parsed body for the ``/mcp``
    path so the handler works. No-op if Starlette / the FastAPI backend isn't
    present (e.g. the default Flask backend).
    """
    try:
        from dash.backends._fastapi import (  # type: ignore[import-not-found]
            reset_current_request,
            set_current_request,
        )
        from starlette.requests import Request  # type: ignore[import-not-found]
    except Exception:
        return False

    suffix = "/" + mcp_path.strip("/")
    denied = _unauthorized_body(auth) if auth is not None else b""

    async def _refuse(send):
        await send({"type": "http.response.start", "status": 401, "headers": [
            (b"content-type", b"application/json"),
            (b"content-length", str(len(denied)).encode()),
            (b"www-authenticate", _WWW_AUTHENTICATE.encode()),
        ]})
        await send({"type": "http.response.body", "body": denied})

    def _replay(body, receive):
        sent = False

        async def replay():
            nonlocal sent
            if not sent:
                sent = True
                return {"type": "http.request", "body": body, "more_body": False}
            return await receive()
        return replay

    class _MCPRequestContext:
        def __init__(self, app):
            self.app = app

        async def __call__(self, scope, receive, send):
            if scope.get("type") == "http" and scope.get(
                "path", ""
            ).rstrip("/").endswith(suffix):
                request = Request(scope, receive=receive)
                # Check credentials before reading the body or running any
                # tool (#427).
                if auth is not None and scope.get("method") != "OPTIONS" and not (
                    _auth_allows(auth, request, request.headers.get("authorization"))
                ):
                    await _refuse(send)
                    return
                body = await request.body()
                try:
                    ct = request.headers.get("content-type", "")
                    request.state.json_body = (
                        json.loads(body) if ct.startswith("application/json") else None
                    )
                except Exception:
                    request.state.json_body = None
                token = set_current_request(request)
                run = None
                try:
                    if progress:
                        _handle_cancel_notification(request.state.json_body)
                    stream_token = (
                        _wants_progress(request.headers.get("accept"),
                                        request.state.json_body)
                        if progress else None
                    )
                    if stream_token is not None:
                        # invoke with a progressToken: stream its frames (#371).
                        await _asgi_progress_stream(
                            request, stream_token, scope, receive, send)
                        return
                    rid = (_invoke_request_id(request.state.json_body)
                           if progress else None)
                    if rid is not None:
                        # A plain invoke: let a cancel reach it (#420).
                        run = (rid, _register_run(rid))
                        _CANCEL.set(run[1])
                    # Replay the body we just read. Dash 4.5 reads it again in
                    # its own middleware (it now treats /mcp as a Dash route);
                    # handing it the drained stream left that read waiting
                    # forever, so every POST /mcp hung (#313).
                    await self.app(scope, _replay(body, receive), send)
                finally:
                    if run is not None:
                        _unregister_run(*run)
                    reset_current_request(token)
            else:
                await self.app(scope, receive, send)

    server.add_middleware(_MCPRequestContext)
    return True


async def _asgi_progress_stream(request, token, scope, receive, send):
    """The ASGI side of _install_flask_progress_stream (#371)."""
    import asyncio

    from starlette.responses import StreamingResponse  # type: ignore[import-not-found]

    _warn_on_remote_client()
    events = _start_progress_run(request.state.json_body, token)

    async def body():
        done = False
        try:
            while True:
                item = await asyncio.to_thread(events.get)
                if isinstance(item, tuple) and item[0] is _STREAM_DONE:
                    done = True
                    yield _sse(item[1])
                    return
                yield _sse(item)
        finally:
            # The client went away mid-run: stop at the next yield (#420).
            if not done and events.cancel is not None:
                events.cancel.set()

    headers = {"Cache-Control": "no-cache, no-transform"}
    session = request.headers.get("mcp-session-id")
    if session:
        headers["Mcp-Session-Id"] = session
    await StreamingResponse(body(), media_type="text/event-stream",
                            headers=headers)(scope, receive, send)


# --------------------------------------------------------------------------- #
# In-process test client (#325)
# --------------------------------------------------------------------------- #

class MCPError(Exception):
    """A JSON-RPC error, or a tool that raised, seen by MCPTestClient."""


class MCPToolResult(dict):
    """A tool's JSON result, plus the content blocks it came in.

    ``images`` holds the decoded bytes of each image block (#312), so an image
    output can be checked without digging through ``content``.
    """

    def __init__(self, result, content):
        super().__init__(result)
        self.content = content
        self.images = [
            base64.b64decode(b["data"]) for b in content if b.get("type") == "image"
        ]


class _ToolClient:
    """The synchronous tool-method surface shared by both MCP clients.

    A subclass supplies ``_post(body, on_line=None) -> (status, content_type,
    data)`` (one JSON-RPC POST to ``/mcp``; for an event-stream answer it calls
    ``on_line`` with each line, live when it can) and calls ``_start()``; this
    does the rest.
    """

    _client_name = "fast_dash.MCPTestClient"

    def _start(self):
        self._next_id = 0
        init = self._rpc("initialize", {
            "protocolVersion": "2025-06-18",
            "capabilities": {},
            "clientInfo": {"name": self._client_name, "version": "1"},
        })
        self.server_info = init.get("serverInfo")
        self._initialized(init)
        self._schemas = {
            t["name"]: list((t.get("inputSchema") or {}).get("properties") or {})
            for t in self._rpc("tools/list").get("tools", [])
        }

    def _initialized(self, init):
        """Hook run after ``initialize`` answers."""

    @property
    def tools(self):
        """The names of the tools the app serves."""
        return list(self._schemas)

    def call(self, name, *args, on_progress=None, **arguments):
        """Call tool ``name`` and return its JSON result.

        ``on_progress`` (``invoke`` only) is called with each frame's text as a
        ``yield``-ing callback produces it (#371).
        """
        params = self._schemas.get(name)
        if params is None:
            raise MCPError(f"no tool named {name!r}; the app serves {self.tools}")
        if len(args) > len(params):
            raise TypeError(f"{name}() takes at most {len(params)} arguments")
        arguments.update(zip(params, args))
        call = {"name": name, "arguments": arguments}
        if on_progress is not None:
            call["_meta"] = {"progressToken": f"fastdash-{self._next_id + 1}"}
        result = self._rpc("tools/call", call, on_progress=on_progress)
        content = result.get("content") or []
        text = " ".join(b.get("text", "") for b in content if b.get("type") == "text")
        if result.get("isError"):
            raise MCPError(text or f"{name} failed")
        structured = result.get("structuredContent")
        if isinstance(structured, dict):
            payload = structured.get("result", structured)
        else:
            try:
                payload = json.loads(text)
            except ValueError:
                payload = {"text": text}
        if not isinstance(payload, dict):
            payload = {"result": payload}
        return MCPToolResult(payload, content)

    @property
    def resources(self):
        """The URIs of the resources the app serves, e.g. ``dash://layout`` (#436).

        Fetched on first use, then kept, like ``tools``.
        """
        cached = self.__dict__.get("_resource_uris")
        if cached is None:
            listed = self._rpc("resources/list").get("resources", [])
            cached = self._resource_uris = [r["uri"] for r in listed if "uri" in r]
        return list(cached)

    def read_resource(self, uri):
        """Read resource ``uri`` and return its content (#436).

        A JSON resource comes back parsed (``dash://layout`` is a dict,
        ``dash://components`` a list), other text as ``str`` and binary as
        ``bytes``. A resource with several parts returns a list of them.
        """
        try:
            result = self._rpc("resources/read", {"uri": uri})
        except MCPError as exc:
            try:
                served = self.resources
            except MCPError:
                raise exc from None
            if uri not in served:
                raise MCPError(
                    f"no resource {uri!r}; the app serves {served}") from None
            raise
        parts = []
        for part in result.get("contents") or []:
            if "text" in part:
                text = part["text"]
                if "json" in (part.get("mimeType") or ""):
                    try:
                        text = json.loads(text)
                    except ValueError:
                        pass
                parts.append(text)
            elif "blob" in part:
                parts.append(base64.b64decode(part["blob"]))
        if not parts:
            raise MCPError(f"resource {uri!r} came back empty")
        return parts[0] if len(parts) == 1 else parts

    def layout(self):
        """The app's component tree: the ``dash://layout`` resource (#436)."""
        return self.read_resource("dash://layout")

    def components(self):
        """Every component with an id and its Dash type: ``dash://components`` (#436)."""
        return self.read_resource("dash://components")

    def __getattr__(self, name):
        if not name.startswith("_") and name in self.__dict__.get("_schemas", {}):
            return functools.partial(self.call, name)
        raise AttributeError(name)

    def __dir__(self):
        return sorted(set(super().__dir__()) | set(self._schemas))

    def close(self):
        """Release the connection. Nothing to do in-process."""

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False

    def _status_error(self, status, data):
        return f"POST /mcp answered {status}: {data[:200]!r}"

    def _rpc(self, method, params=None, on_progress=None):
        self._next_id += 1
        request_id = self._next_id
        body = json.dumps({
            "jsonrpc": "2.0", "id": request_id,
            "method": method, "params": params or {},
        }).encode()
        found = []

        def on_line(line):
            if isinstance(line, bytes):
                line = line.decode("utf-8")
            if not line.startswith("data:"):
                return
            try:
                event = json.loads(line[5:].strip())
            except ValueError:
                return
            if not isinstance(event, dict):
                return
            if event.get("method") == "notifications/progress":
                if on_progress is not None:
                    on_progress((event.get("params") or {}).get("message"))
                return
            # A stream can carry notifications first; the answer has our id.
            if not found or event.get("id") == request_id:
                found[:] = [event]

        status, content_type, data = self._post(body, on_line)
        if status != 200:
            raise MCPError(self._status_error(status, data))
        if "text/event-stream" in content_type:
            message = found[0] if found else {}
        else:
            message = json.loads(data.decode("utf-8"))
        if "error" in message:
            raise MCPError(message["error"].get("message", message["error"]))
        return message.get("result") or {}


class MCPTestClient(_ToolClient):
    """Call an app's MCP tools in-process and synchronously, for tests.

    Every call is a JSON-RPC POST to the app's real ``/mcp`` route, so a test
    gets the validation, masking, history and errors an agent gets over HTTP,
    with no server, port or ``asyncio``. Each tool is a method taking the
    tool's arguments, positionally or by name, and returning its JSON::

        client = app.mcp_test_client()
        client.set_input("n", 5)
        result = client.invoke()          # {"ok": True, "outputs": {...}, ...}

    Get one from ``app.mcp_test_client()`` on an app built with
    ``mcp_server=True``. Dash's MCP tool registry is process-wide, so only one
    MCP-enabled app may exist at a time. Closing the app's last open test
    client (``close()``, or leaving a ``with`` block) releases the app, so the
    next test can build its own (#457). To drive an app running in another
    process, use ``fast_dash.connect(url)``: same methods, real HTTP.
    """

    def __init__(self, fd, headers=None):
        if not getattr(fd, "mcp_server_enabled", False):
            raise RuntimeError(
                "mcp_test_client() needs an app built with mcp_server=True."
            )
        if getattr(fd, "_mcp_released", False):
            raise RuntimeError(
                "This app's MCP surface was released when its last "
                "mcp_test_client() closed. Build a new app for a new client."
            )
        self._closed = False
        self._fd = fd
        fd._mcp_open_clients = getattr(fd, "_mcp_open_clients", 0) + 1
        self._headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        }
        # An app with token mcp_auth: send its first token, so tests run as an
        # authorized agent. ``headers=`` overrides (e.g. to test a refusal).
        auth = getattr(fd, "_mcp_auth", None)
        if isinstance(auth, tuple):
            self._headers["Authorization"] = f"Bearer {auth[0]}"
        self._headers.update(headers or {})
        if not getattr(fd, "_backend", None):
            self._http = fd.app.server.test_client()
        try:
            self._start()
        except BaseException:
            # A client that never connected (e.g. a refused token) only
            # gives back its count; it doesn't release the app.
            self._closed = True
            fd._mcp_open_clients -= 1
            raise

    def close(self):
        """Close this client. Closing the app's last open test client
        releases the app's MCP surface, so another app can be built with
        ``mcp_server=True`` in this process (#457). Safe to call twice."""
        if self._closed:
            return
        self._closed = True
        fd = self._fd
        fd._mcp_open_clients = max(getattr(fd, "_mcp_open_clients", 1) - 1, 0)
        if not fd._mcp_open_clients:
            _release_mcp(fd)

    def _post(self, body, on_line=None):
        status, content_type, data = (
            self._post_asgi(body) if getattr(self._fd, "_backend", None)
            else self._post_wsgi(body)
        )
        # In-process, the whole answer is here at once; replay its lines.
        if on_line is not None and "text/event-stream" in content_type:
            for line in data.decode("utf-8").splitlines():
                on_line(line)
        return status, content_type, data

    def _post_wsgi(self, body):
        r = self._http.post("/mcp", data=body, headers=self._headers)
        return r.status_code, r.headers.get("Content-Type", ""), r.get_data()

    def _post_asgi(self, body):
        import asyncio

        headers = [(k.lower().encode(), v.encode()) for k, v in self._headers.items()]
        headers += [(b"host", b"127.0.0.1"), (b"content-length", str(len(body)).encode())]
        scope = {
            "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1",
            "method": "POST", "scheme": "http", "path": "/mcp", "raw_path": b"/mcp",
            "root_path": "", "query_string": b"", "headers": headers,
            "server": ("127.0.0.1", 80), "client": ("127.0.0.1", 0),
        }
        messages = []

        async def drive():
            done = asyncio.Event()
            sent = False

            async def receive():
                nonlocal sent
                if not sent:
                    sent = True
                    return {"type": "http.request", "body": body, "more_body": False}
                await done.wait()        # nothing more until the response is out
                return {"type": "http.disconnect"}

            async def send(message):
                messages.append(message)
                if message["type"] == "http.response.body" and not message.get("more_body"):
                    done.set()

            await asyncio.wait_for(self._fd.app.server(scope, receive, send), timeout=60)

        asyncio.run(drive())
        start = next(m for m in messages if m["type"] == "http.response.start")
        content_type = dict(start.get("headers") or []).get(b"content-type", b"").decode()
        data = b"".join(m.get("body", b"") for m in messages if m["type"] == "http.response.body")
        return start["status"], content_type, data


class _RequestTimeout(Exception):
    """A POST to /mcp hit the client's timeout."""


class MCPClient(_ToolClient):
    """Drive a running app's MCP tools from Python, synchronously (#354).

    The same methods as ``app.mcp_test_client()``, over real HTTP to an app in
    another process, container or machine. Plain JSON-RPC over streamable HTTP
    with the standard library: no ``asyncio`` and no ``mcp`` package::

        from fast_dash import connect

        with connect("http://127.0.0.1:8080/mcp") as app:
            app.describe_app()["inputs"]
            app.invoke(inputs={"n": 12})["outputs"]

    ``url`` is the app's ``/mcp`` endpoint; a bare root URL gets ``/mcp``
    added. ``headers`` are sent with every request (for example an
    ``Authorization`` header for a proxy in front of the app).
    """

    _client_name = "fast_dash.MCPClient"

    def __init__(self, url, *, timeout=30.0, headers=None):
        import urllib.parse

        parts = urllib.parse.urlsplit(url)
        if parts.scheme not in ("http", "https") or not parts.netloc:
            raise ValueError(f"connect() needs an http(s) URL, got {url!r}")
        if parts.path in ("", "/"):
            parts = parts._replace(path="/mcp")
        self.url = urllib.parse.urlunsplit(parts)
        self.timeout = timeout
        self._headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            **(headers or {}),
        }
        self._session_id = None
        self._start()

    def __repr__(self):
        return f"MCPClient({self.url!r})"

    def _initialized(self, init):
        version = init.get("protocolVersion")
        if version:
            self._headers["MCP-Protocol-Version"] = version
        body = json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}).encode()
        self._post(body)              # 202 Accepted; nothing to read

    def _request(self, method, body=None, on_line=None):
        import urllib.error
        import urllib.request

        headers = dict(self._headers)
        if self._session_id:
            headers["Mcp-Session-Id"] = self._session_id
        req = urllib.request.Request(self.url, data=body, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                status, rheaders = r.status, r.headers
                if on_line is not None and "text/event-stream" in (
                        r.headers.get("Content-Type") or ""):
                    # Read the stream as it arrives, so progress is live (#371).
                    chunks = []
                    for raw in r:
                        chunks.append(raw)
                        on_line(raw.decode("utf-8").rstrip("\r\n"))
                    data = b"".join(chunks)
                else:
                    data = r.read()
        except urllib.error.HTTPError as e:
            status, rheaders, data = e.code, e.headers, e.read()
        except (urllib.error.URLError, OSError) as e:
            reason = getattr(e, "reason", e)
            if isinstance(reason, TimeoutError) and body is not None:
                raise _RequestTimeout() from None
            raise MCPError(f"could not reach {self.url}: {reason}. Is the app running?") from None
        session = rheaders.get("Mcp-Session-Id") if rheaders is not None else None
        if session:
            self._session_id = session
        content_type = (rheaders.get("Content-Type") if rheaders is not None else "") or ""
        return status, content_type, data

    def _rpc(self, method, params=None, on_progress=None):
        try:
            return super()._rpc(method, params, on_progress)
        except _RequestTimeout:
            request_id = self._next_id
        # Tell the server, so a yield-ing invoke stops instead of running on
        # for nobody (#420).
        cancel = json.dumps({
            "jsonrpc": "2.0", "method": "notifications/cancelled",
            "params": {"requestId": request_id,
                       "reason": f"client timeout after {self.timeout}s"},
        }).encode()
        try:
            self._request("POST", cancel)
        except (MCPError, _RequestTimeout):
            pass
        raise MCPError(
            f"{self.url} did not answer within {self.timeout}s; asked the server "
            "to cancel the call. A yield-ing callback stops at its next yield; "
            "pass a larger timeout= for long runs."
        )

    def _post(self, body, on_line=None):
        status, content_type, data = self._request("POST", body, on_line)
        if status == 200 and "text/html" in content_type:
            raise MCPError(
                f"{self.url} returned a web page, not MCP. Was the app built with "
                "mcp_server=True, and is the path /mcp?"
            )
        return status, content_type, data

    def _status_error(self, status, data):
        if status == 404 and self._session_id:
            return (f"{self.url} answered 404: the MCP session ended (did the app "
                    "restart?). Connect again.")
        if status in (404, 405):
            return (f"{self.url} answered {status}: nothing is mounted there. Was the app "
                    "built with mcp_server=True, and is the path /mcp?")
        if status in (401, 403):
            return (f"{self.url} answered {status}: the server refused the request. "
                    "Pass the credentials it needs with headers={...}.")
        return f"{self.url} answered HTTP {status}: {data[:200]!r}"

    def close(self):
        """End the MCP session on the server. Safe to call twice."""
        if self._session_id:
            try:
                self._request("DELETE")
            except MCPError:
                pass
            self._session_id = None


def connect(url, *, timeout=30.0, headers=None):
    """Connect to a running Fast Dash app's MCP endpoint; see ``MCPClient``.

    Returns a synchronous client whose methods are the app's tools::

        with fast_dash.connect("http://127.0.0.1:8080/mcp") as app:
            app.invoke(inputs={"n": 12})
    """
    return MCPClient(url, timeout=timeout, headers=headers)


class AsyncMCPClient:
    """Drive a running app's MCP tools from ``asyncio`` code (#442).

    The async twin of :class:`MCPClient`: the same methods, as coroutines, so
    a script written for ``connect()`` ports by adding ``await``::

        from fast_dash import aconnect

        async with aconnect("http://127.0.0.1:8080/mcp") as app:
            await app.describe_app()
            await app.invoke(inputs={"n": 12}, on_progress=print)

    Each call runs :class:`MCPClient` in a worker thread, so the event loop
    keeps running while the app answers, and the version-independent
    transport is the one ``connect()`` uses (no ``mcp`` package). Calls on one
    client run one at a time; open a second client to run two at once.
    """

    def __init__(self, url, *, timeout=30.0, headers=None):
        self._args = (url, timeout, headers)
        self._sync = None
        self._lock = None
        self._resource_uris = None

    def __repr__(self):
        url = self._sync.url if self._sync else self._args[0]
        return f"AsyncMCPClient({url!r})"

    async def _connect(self):
        if self._sync is None:
            import asyncio
            url, timeout, headers = self._args
            self._lock = asyncio.Lock()
            self._sync = await asyncio.to_thread(
                MCPClient, url, timeout=timeout, headers=headers)
            try:
                self._resource_uris = await asyncio.to_thread(
                    lambda: self._sync.resources)
            except MCPError:
                self._resource_uris = None
        return self

    def __await__(self):
        return self._connect().__await__()

    async def __aenter__(self):
        return await self._connect()

    async def __aexit__(self, *exc):
        await self.aclose()
        return False

    def _client(self):
        if self._sync is None:
            raise MCPError("not connected: use `async with aconnect(url) as app` "
                           "or `app = await aconnect(url)`")
        return self._sync

    @property
    def url(self):
        return self._client().url

    @property
    def server_info(self):
        return self._client().server_info

    @property
    def tools(self):
        """The names of the tools the app serves."""
        return self._client().tools

    @property
    def resources(self):
        """The URIs of the resources the app serves (read at connect)."""
        if self._resource_uris is None:
            raise MCPError("the app did not list its resources")
        return list(self._resource_uris)

    async def _run(self, fn, cancellable=False):
        """Run ``fn()``, a call on the sync client, in a thread, one at a time.

        If the awaiting task is cancelled, the server is asked to cancel the
        tool call (as on a timeout, #420), and the lock is held until the
        thread is done, so the next call can't overlap it.
        """
        import asyncio
        sync = self._client()
        await self._lock.acquire()
        # Under the lock, the next request id is this call's own.
        cancel_id = sync._next_id + 1 if cancellable else None
        task = asyncio.ensure_future(asyncio.to_thread(fn))
        task.add_done_callback(lambda _t: self._lock.release())
        try:
            return await asyncio.shield(task)
        except asyncio.CancelledError:
            task.add_done_callback(lambda t: t.cancelled() or t.exception())
            if cancel_id is not None and not task.done():
                body = json.dumps({
                    "jsonrpc": "2.0", "method": "notifications/cancelled",
                    "params": {"requestId": cancel_id,
                               "reason": "client task cancelled"},
                }).encode()
                try:
                    await asyncio.to_thread(sync._request, "POST", body)
                except Exception:          # best effort
                    pass
            raise

    async def call(self, name, *args, on_progress=None, **arguments):
        """Call tool ``name`` and return its JSON result.

        ``on_progress`` (``invoke`` only) gets each frame's text, in order, on
        the event loop; it may be a plain function or a coroutine function.
        All frames are delivered before the call returns.
        """
        import asyncio
        sync = self._client()
        if on_progress is None:
            return await self._run(
                functools.partial(sync.call, name, *args, **arguments),
                cancellable=True)

        loop = asyncio.get_running_loop()
        frames = asyncio.Queue()
        done = object()

        async def deliver():
            while True:
                message = await frames.get()
                if message is done:
                    return
                out = on_progress(message)
                if asyncio.iscoroutine(out) or isinstance(out, asyncio.Future):
                    await out

        consumer = asyncio.ensure_future(deliver())
        try:
            result = await self._run(functools.partial(
                sync.call, name, *args,
                on_progress=lambda m: loop.call_soon_threadsafe(frames.put_nowait, m),
                **arguments), cancellable=True)
        except BaseException:
            consumer.cancel()
            raise
        # The thread's last frames are queued before its result is: drain them.
        frames.put_nowait(done)
        await consumer
        return result

    async def read_resource(self, uri):
        """Read resource ``uri``; see :meth:`MCPClient.read_resource`."""
        return await self._run(functools.partial(self._client().read_resource, uri))

    async def layout(self):
        """The app's component tree: the ``dash://layout`` resource."""
        return await self.read_resource("dash://layout")

    async def components(self):
        """Every component with an id and its Dash type: ``dash://components``."""
        return await self.read_resource("dash://components")

    def __getattr__(self, name):
        sync = self.__dict__.get("_sync")
        if (not name.startswith("_") and sync is not None
                and name in sync.__dict__.get("_schemas", {})):
            return functools.partial(self.call, name)
        raise AttributeError(name)

    def __dir__(self):
        sync = self.__dict__.get("_sync")
        names = set(sync._schemas) if sync is not None else set()
        return sorted(set(super().__dir__()) | names)

    async def aclose(self):
        """End the MCP session on the server. Safe to call twice."""
        if self._sync is not None:
            import asyncio
            async with self._lock:
                await asyncio.to_thread(self._sync.close)


def aconnect(url, *, timeout=30.0, headers=None):
    """Connect to a running app's MCP endpoint from async code (#442).

    Returns an :class:`AsyncMCPClient`; use it as ``async with aconnect(url)
    as app:`` or ``app = await aconnect(url)`` (then ``await app.aclose()``)::

        async with fast_dash.aconnect("http://127.0.0.1:8080/mcp") as app:
            await app.invoke(inputs={"n": 12})
    """
    return AsyncMCPClient(url, timeout=timeout, headers=headers)
