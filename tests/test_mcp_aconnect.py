"""fast_dash.aconnect(url): non-blocking async twin of connect() (#442)."""

import asyncio
import base64
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import socket
import threading
import time

import pytest

import fast_dash
from fast_dash import aconnect
from fast_dash.mcp import AsyncMCPClient, MCPError


def _make_mcp_server(*, slow_delay=0.0, progress_delay=0.05, html_only=False):
    state = {
        "n": 3,
        "history": [],
        "headers": [],
        "deleted": [],
        "cancelled": [],
    }

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            return

        def _send_json(self, status, payload, extra_headers=None):
            raw = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            for k, v in (extra_headers or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(raw)

        def do_DELETE(self):
            state["deleted"].append(self.headers.get("Mcp-Session-Id"))
            self.send_response(200)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def do_POST(self):
            state["headers"].append(self.headers.get("X-Token"))
            if html_only:
                body = b"<html><body>Fast Dash</body></html>"
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return

            if self.path != "/mcp":
                self._send_json(404, {"error": "not found"})
                return

            length = int(self.headers.get("Content-Length") or 0)
            msg = json.loads(self.rfile.read(length).decode("utf-8"))
            req_id = msg.get("id")
            method = msg.get("method")
            params = msg.get("params") or {}

            if method == "initialize":
                self._send_json(
                    200,
                    {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "result": {
                            "protocolVersion": "2025-06-18",
                            "serverInfo": {"name": "mock-fast-dash", "version": "1.0"},
                        },
                    },
                    extra_headers={"Mcp-Session-Id": "sess-1"},
                )
                return

            if method == "notifications/initialized":
                self.send_response(202)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return

            if method == "notifications/cancelled":
                state["cancelled"].append(params)
                self.send_response(202)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return

            if method == "tools/list":
                self._send_json(
                    200,
                    {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "result": {
                            "tools": [
                                {"name": "describe_app", "inputSchema": {"properties": {}}},
                                {
                                    "name": "set_input",
                                    "inputSchema": {"properties": {"id": {}, "value": {}}},
                                },
                                {
                                    "name": "invoke",
                                    "inputSchema": {"properties": {"inputs": {}, "stream": {}}},
                                },
                                {
                                    "name": "get_invocation",
                                    "inputSchema": {"properties": {"index": {}}},
                                },
                            ]
                        },
                    },
                )
                return

            if method == "resources/list":
                self._send_json(
                    200,
                    {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "result": {
                            "resources": [
                                {"uri": "dash://layout"},
                                {"uri": "dash://components"},
                            ]
                        },
                    },
                )
                return

            if method == "resources/read":
                uri = params.get("uri")
                if uri == "dash://layout":
                    payload = {"type": "Container", "children": []}
                elif uri == "dash://components":
                    payload = [{"id": "n", "type": "Slider"}]
                else:
                    self._send_json(
                        200,
                        {"jsonrpc": "2.0", "id": req_id, "error": {"message": f"unknown {uri}"}},
                    )
                    return
                self._send_json(
                    200,
                    {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "result": {
                            "contents": [
                                {
                                    "uri": uri,
                                    "mimeType": "application/json",
                                    "text": json.dumps(payload),
                                }
                            ]
                        },
                    },
                )
                return

            if method == "tools/call":
                name = params.get("name")
                args = params.get("arguments") or {}
                if slow_delay:
                    time.sleep(slow_delay)
                if name == "describe_app":
                    out = {"inputs": [{"id": "n"}]}
                elif name == "set_input":
                    state["n"] = args["value"]
                    out = {"ok": True, "id": args["id"], "value": args["value"]}
                elif name == "invoke":
                    if args.get("stream"):
                        self.send_response(200)
                        self.send_header("Content-Type", "text/event-stream")
                        self.send_header("Cache-Control", "no-cache")
                        self.end_headers()
                        for step in range(1, 4):
                            time.sleep(progress_delay)
                            ev = {
                                "jsonrpc": "2.0",
                                "method": "notifications/progress",
                                "params": {"message": f"step {step}/3"},
                            }
                            self.wfile.write(f"data: {json.dumps(ev)}\n\n".encode("utf-8"))
                            self.wfile.flush()
                        result_payload = {
                            "jsonrpc": "2.0",
                            "id": req_id,
                            "result": {
                                "content": [
                                    {"type": "text", "text": json.dumps({"outputs": {"out": "done"}})}
                                ]
                            },
                        }
                        self.wfile.write(f"data: {json.dumps(result_payload)}\n\n".encode("utf-8"))
                        self.wfile.flush()
                        return
                    n_val = (args.get("inputs") or {}).get("n", state["n"])
                    idx = len(state["history"])
                    out = {"outputs": {"output_output_1": n_val * 2}, "history_index": idx}
                    state["history"].append(out)
                elif name == "get_invocation":
                    out = state["history"][args["index"]]
                else:
                    out = {"ok": False}

                img_b64 = base64.b64encode(b"pngbytes").decode("ascii")
                self._send_json(
                    200,
                    {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "result": {
                            "content": [
                                {"type": "text", "text": json.dumps(out)},
                                {"type": "image", "data": img_b64, "mimeType": "image/png"},
                            ]
                        },
                    },
                )
                return

            self._send_json(400, {"error": f"unsupported method {method}"})

    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_port}", state


def test_exported_from_the_package():
    assert fast_dash.aconnect is aconnect
    assert fast_dash.AsyncMCPClient is AsyncMCPClient


def test_url_must_be_http():
    with pytest.raises(ValueError, match="http"):
        aconnect("127.0.0.1:8080/mcp")


def test_tools_resources_and_session_lifecycle():
    srv, base_url, state = _make_mcp_server()
    try:
        async def _run():
            async with aconnect(base_url, headers={"X-Token": "tok"}) as app:
                assert isinstance(app, AsyncMCPClient)
                assert app.url == base_url + "/mcp"
                assert app.server_info["name"] == "mock-fast-dash"
                assert app.session_id == "sess-1"
                assert {"describe_app", "invoke", "set_input", "get_invocation"} <= set(app.tools)
                assert app.resources == ["dash://layout", "dash://components"]
                assert "invoke" in dir(app)

                assert [i["id"] for i in (await app.describe_app())["inputs"]] == ["n"]
                assert await app.set_input("n", 5) == {"ok": True, "id": "n", "value": 5}
                res = await app.invoke()
                assert res["outputs"] == {"output_output_1": 10}
                assert res.images == [b"pngbytes"]

                run = await app.invoke(inputs={"n": 12})
                assert run["outputs"] == {"output_output_1": 24}
                assert (await app.get_invocation(index=run["history_index"]))["outputs"] == run["outputs"]

                assert await app.layout() == {"type": "Container", "children": []}
                assert await app.components() == [{"id": "n", "type": "Slider"}]

                with pytest.raises(AttributeError):
                    app.not_a_tool
                with pytest.raises(MCPError, match="no tool named"):
                    await app.call("not_a_tool")
                with pytest.raises(TypeError):
                    await app.set_input("n", 5, "extra")

            assert app.session_id is None
            assert state["deleted"] == ["sess-1"]
            assert state["headers"] and set(state["headers"]) == {"tok"}
            await app.close()

            # Await-style usage works identically.
            app2 = await aconnect(base_url + "/mcp")
            try:
                assert (await app2.invoke(inputs={"n": 4}))["outputs"] == {"output_output_1": 8}
            finally:
                await app2.close()

        asyncio.run(_run())
    finally:
        srv.shutdown()
        srv.server_close()


def test_invoke_does_not_block_event_loop_and_streams_progress_live():
    srv, base_url, _ = _make_mcp_server(progress_delay=0.06)
    try:
        async def _run():
            async with aconnect(base_url) as app:
                ticks = []
                loop_thread = threading.get_ident()
                seen_threads = []
                seen_sync = []

                async def heartbeat():
                    while True:
                        ticks.append(time.monotonic())
                        await asyncio.sleep(0.025)

                hb = asyncio.create_task(heartbeat())
                try:
                    await asyncio.sleep(0.03)
                    before = len(ticks)
                    res = await app.invoke(
                        stream=True,
                        on_progress=lambda m: (seen_sync.append(m), seen_threads.append(threading.get_ident())),
                    )
                finally:
                    hb.cancel()
                    try:
                        await hb
                    except asyncio.CancelledError:
                        pass

                assert res["outputs"] == {"out": "done"}
                assert seen_sync == ["step 1/3", "step 2/3", "step 3/3"]
                assert seen_threads == [loop_thread, loop_thread, loop_thread]
                assert len(ticks) - before >= 3

                seen_async = []

                async def async_cb(msg):
                    await asyncio.sleep(0)
                    seen_async.append(msg)

                await app.invoke(stream=True, on_progress=async_cb)
                assert seen_async == ["step 1/3", "step 2/3", "step 3/3"]

        asyncio.run(_run())
    finally:
        srv.shutdown()
        srv.server_close()


def test_error_and_timeout_cancellation():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        dead_port = s.getsockname()[1]

    async def _unreachable():
        await aconnect(f"http://127.0.0.1:{dead_port}/mcp", timeout=1)

    with pytest.raises(MCPError, match="could not reach .* Is the app running"):
        asyncio.run(_unreachable())

    srv_html, html_url, _ = _make_mcp_server(html_only=True)
    try:
        async def _html():
            await aconnect(html_url, timeout=2)

        with pytest.raises(MCPError, match="mcp_server=True"):
            asyncio.run(_html())
    finally:
        srv_html.shutdown()
        srv_html.server_close()

    srv_slow, slow_url, state = _make_mcp_server(slow_delay=0.35)
    try:
        async def _timeout():
            async with aconnect(slow_url, timeout=0.08) as app:
                with pytest.raises(MCPError, match="did not answer within"):
                    await app.invoke()

        asyncio.run(_timeout())
        assert len(state["cancelled"]) == 1
    finally:
        srv_slow.shutdown()
        srv_slow.server_close()
