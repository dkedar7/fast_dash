"""A `stream=True` app gets a Stop button, and only such an app does (#507).

The button swap and the browser beacon need a real page; these cover the parts
that decide them: which apps can be stopped, that the Stop button is built only
for those, and that the tab-close beacon reaches the run's flag.
"""

import pytest

from fast_dash import FastDash
from fast_dash.utils import _make_input_groups


def _job(n: int = 3) -> str:
    for i in range(1, n + 1):
        yield f"step {i}"


def _plain(n: int = 3) -> str:
    return f"step {n}"


def _ids(groups):
    found = []

    def walk(node):
        if node is None or isinstance(node, str):
            return
        if isinstance(node, (list, tuple)):
            for item in node:
                walk(item)
            return
        component_id = getattr(node, "id", None)
        if component_id:
            found.append(component_id)
        walk(getattr(node, "children", None))

    walk(groups)
    return found


def test_a_yielding_callback_can_be_stopped():
    assert FastDash(_job)._can_stop is True


def test_a_plain_callback_cannot_be_stopped():
    assert FastDash(_plain)._can_stop is False


def test_the_stop_button_is_built_only_for_a_stoppable_app():
    inputs = FastDash(_job).inputs_with_ids
    assert "stop_inputs" in _ids(_make_input_groups(inputs, False, can_stop=True))
    assert "stop_inputs" not in _ids(_make_input_groups(inputs, False, can_stop=False))


def test_the_tab_close_beacon_stops_that_tabs_run():
    app = FastDash(_job)
    flag = app._begin_stoppable_run("tab-a")

    client = app.app.server.test_client()
    response = client.post("/_fast_dash/stop/tab-a")

    assert response.status_code == 204
    assert flag.is_set()


def test_one_visitor_cannot_stop_another_visitors_run():
    # The app object is shared by everyone who has the page open.
    app = FastDash(_job)
    mine = app._begin_stoppable_run("tab-a")
    theirs = app._begin_stoppable_run("tab-b")

    app._request_stop("tab-b")
    app.app.server.test_client().post("/_fast_dash/stop/tab-b")

    assert theirs.is_set()
    assert not mine.is_set()


def test_a_tab_with_no_run_in_progress_is_ignored():
    app = FastDash(_job)

    assert app._request_stop("tab-a") is False
    assert app._request_stop(None) is False
    response = app.app.server.test_client().post("/_fast_dash/stop/tab-a")

    assert response.status_code == 204
    assert app._stop_flags == {}


def test_a_stop_does_not_carry_over_to_the_tabs_next_run():
    app = FastDash(_job)
    first = app._begin_stoppable_run("tab-a")
    app._request_stop("tab-a")
    app._end_stoppable_run("tab-a", first)

    second = app._begin_stoppable_run("tab-a")

    assert first.is_set()
    assert not second.is_set()
    app._end_stoppable_run("tab-a", second)
    assert app._stop_flags == {}


def test_a_plain_callback_has_no_stop_flag_or_route():
    app = FastDash(_plain)

    assert app._begin_stoppable_run("tab-a") is None
    response = app.app.server.test_client().post("/_fast_dash/stop/tab-a")
    assert response.status_code in (404, 405)


def test_the_beacon_follows_a_url_prefix():
    app = FastDash(_job, url_base_pathname="/tools/job/")
    flag = app._begin_stoppable_run("tab-a")

    response = app.app.server.test_client().post("/tools/job/_fast_dash/stop/tab-a")

    assert response.status_code == 204
    assert flag.is_set()
    assert app._stop_beacon_path(requests=True) == "/tools/job/_fast_dash/stop/"


def test_the_beacon_works_on_fastapi():
    pytest.importorskip("fastapi")
    try:
        app = FastDash(_job, backend="fastapi")
    except Exception as exc:                  # an older Dash without ASGI
        pytest.skip(f"no ASGI backend here: {exc}")
    flag = app._begin_stoppable_run("tab-a")

    # The route sits ahead of Dash's catch-all page route, which would
    # otherwise answer the POST with 405. Called directly, so the test needs
    # no HTTP client.
    route = app.app.server.router.routes[0]
    assert route.path == "/_fast_dash/stop/{page}"
    assert "POST" in route.methods
    response = route.endpoint("tab-a")

    assert response.status_code == 204
    assert flag.is_set()
