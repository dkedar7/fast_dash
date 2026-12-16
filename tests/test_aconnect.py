"""#442: aconnect(), the async twin of connect()."""

import asyncio
import threading
import time

import pytest
from werkzeug.serving import make_server

from fast_dash import AsyncMCPClient, FastDash, aconnect
from fast_dash.mcp import MCP_TOKEN_ENV, MCPError


@pytest.fixture(autouse=True)
def _no_env_token(monkeypatch):
    monkeypatch.delenv(MCP_TOKEN_ENV, raising=False)


def bars(n: int = 3, color: str = "#ff0000") -> int:
    """Double n."""
    return n * 2


RAN = []


def steps(n: int = 3):
    for i in range(n):
        time.sleep(0.2)
        RAN.append(i)
        yield f"step {i + 1}/{n}"


def _free_port():
    import socket
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _serve(app):
    srv = make_server("127.0.0.1", 0, app.app.server, threaded=True)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_port}/mcp"


@pytest.fixture
def bars_url():
    srv, url = _serve(FastDash(callback_fn=bars, mcp_server=True))
    yield url
    srv.shutdown()


@pytest.fixture
def steps_url():
    srv, url = _serve(FastDash(callback_fn=steps, mcp_server=True))
    yield url
    srv.shutdown()


def test_same_surface_as_connect(bars_url):
    async def main():
        async with aconnect(bars_url) as app:
            assert isinstance(app, AsyncMCPClient)
            assert "invoke" in app.tools and "invoke" in dir(app)
            ids = [i["id"] for i in (await app.describe_app())["inputs"]]
            assert ids == ["n", "color"]
            assert (await app.set_input("n", 5))["ok"]          # positional
            run = await app.invoke(inputs={"n": 4})
            assert run["outputs"] == {"output_output_1": 8}
            past = await app.get_invocation(index=run["history_index"])
            assert past["kwargs_summary"]["n"] == 4
            assert app.resources == ["dash://layout", "dash://components"]
            types = {c["id"]: c["type"] for c in await app.components()}
            assert types["n"] == "NumberInput"
            assert isinstance(await app.layout(), dict)
            with pytest.raises(MCPError, match="no resource"):
                await app.read_resource("dash://nope")
            with pytest.raises(AttributeError):
                app.not_a_tool
    asyncio.run(main())


def test_invoke_does_not_block_the_loop(steps_url):
    ticks, frames, async_frames = [], [], []

    async def heartbeat():
        while True:
            ticks.append(time.monotonic())
            await asyncio.sleep(0.05)

    async def on_frame(message):
        await asyncio.sleep(0)
        async_frames.append(message)

    async def main():
        hb = asyncio.create_task(heartbeat())
        async with aconnect(steps_url) as app:
            before = len(ticks)
            run = await app.invoke(inputs={"n": 5}, on_progress=frames.append)
            during = len(ticks) - before
            await app.invoke(inputs={"n": 2}, on_progress=on_frame)
        hb.cancel()
        return run, during

    run, during = asyncio.run(main())
    assert run["ok"]
    assert during >= 8, during          # ~1 s run at a 50 ms heartbeat
    # Every frame, in order, before invoke returned.
    assert frames[-5:] == [f"step {i}/5" for i in range(1, 6)]
    assert async_frames[-2:] == ["step 1/2", "step 2/2"]


def test_await_form_and_aclose_twice(bars_url):
    async def main():
        app = await aconnect(bars_url)
        assert (await app.invoke(inputs={"n": 1}))["outputs"]["output_output_1"] == 2
        await app.aclose()
        await app.aclose()
    asyncio.run(main())


def test_cancel_stops_the_run_and_frees_the_client(steps_url):
    async def main():
        async with aconnect(steps_url) as app:
            RAN.clear()
            with pytest.raises(asyncio.TimeoutError):
                await asyncio.wait_for(
                    app.invoke(inputs={"n": 20}, on_progress=lambda m: None), 0.5)
            # The next call waits for the cancelled one, then works.
            assert (await app.describe_app())["inputs"]
            ran = len(RAN)
            await asyncio.sleep(0.6)
            return ran, len(RAN)
    ran, later = asyncio.run(main())
    assert ran < 20 and later == ran     # the server stopped, not ran on


def test_auth_headers_and_errors():
    app = FastDash(callback_fn=bars, mcp_server=True, mcp_auth="tok")
    srv, url = _serve(app)

    async def main():
        with pytest.raises(MCPError, match="401"):
            await aconnect(url)
        async with aconnect(url, headers={"Authorization": "Bearer tok"}) as c:
            assert (await c.invoke(inputs={"n": 3}))["ok"]
        # Refused or timed out depending on the OS; an MCPError either way.
        with pytest.raises(MCPError, match="could not reach|did not answer"):
            await aconnect(f"http://127.0.0.1:{_free_port()}/mcp", timeout=2)
        with pytest.raises(MCPError, match="not connected"):
            aconnect(url).tools
        with pytest.raises(ValueError):
            await aconnect("ftp://x")
    try:
        asyncio.run(main())
    finally:
        srv.shutdown()
