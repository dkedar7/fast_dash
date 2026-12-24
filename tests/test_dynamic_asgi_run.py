"""#469: DynamicDash(backend="fastapi").run() serves, and DynamicDash has .server."""

import socket
import subprocess
import sys
import textwrap
import time
import urllib.request

import pytest

from fast_dash import DynamicDash, Markdown

fastapi = pytest.importorskip("fastapi")
uvicorn = pytest.importorskip("uvicorn")


def score(**scores):
    return str(scores)


def _app(**kw):
    return DynamicDash(callback_fn=score, output_components=[Markdown], **kw)


def test_server_attribute_on_both_backends():
    flask_app = _app()
    assert flask_app.server is flask_app.app.server
    assert type(flask_app.server).__name__ == "Flask"
    assert flask_app._backend is None
    asgi_app = _app(backend="fastapi")
    assert type(asgi_app.server).__name__ == "FastAPI"
    assert asgi_app._backend == "fastapi"
    assert _app(backend="flask")._backend is None


def test_run_serves_the_app_object_on_asgi(monkeypatch, capsys):
    captured = {}

    class _FakeServer:
        def __init__(self, config):
            captured["config"] = config

        def run(self):
            captured["ran"] = True

    monkeypatch.setattr(uvicorn, "Server", _FakeServer)
    app = _app(backend="fastapi", port=8093)
    app.run()
    assert captured["ran"] is True
    assert captured["config"].app is app.server
    assert captured["config"].port == 8093
    assert "http://127.0.0.1:8093/" in capsys.readouterr().out

    _app(backend="fastapi").run(port=8094)
    assert captured["config"].port == 8094


def test_mcp_drives_an_asgi_dynamic_app():
    app = _app(backend="fastapi", mcp_server=True)
    with app.mcp_test_client() as client:
        assert client.set_form([{"name": "x", "type": "NumberInput", "value": 2}])["ok"]
        out = client.invoke(inputs={"x": 5})
        assert out["ok"] is True, out


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_issue_script_serves_over_http(tmp_path):
    port = _free_port()
    script = tmp_path / "app.py"
    script.write_text(textwrap.dedent(f"""
        from fast_dash import DynamicDash, Markdown

        def score(**scores):
            return str(scores)

        app = DynamicDash(callback_fn=score, output_components=[Markdown],
                          mcp_server=True, backend="fastapi")
        app.run(port={port})
    """))
    proc = subprocess.Popen([sys.executable, str(script)], cwd=tmp_path,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    try:
        status = None
        deadline = time.time() + 60
        while time.time() < deadline and proc.poll() is None:
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=2) as r:
                    status = r.status
                    break
            except OSError:
                time.sleep(0.5)
        assert status == 200, (proc.poll(), proc.stdout.read().decode(errors="replace")
                               if proc.poll() is not None else "still running")
    finally:
        proc.terminate()
        proc.wait(timeout=20)
