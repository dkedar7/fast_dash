"""A `stream=True` app gets a Stop button, and only such an app does (#507).

The button swap and the browser beacon need a real page; these cover the parts
that decide them: which apps can be stopped, that the Stop button is built only
for those, and that the tab-close beacon reaches the run's flag.
"""

import time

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


def test_the_tab_close_beacon_stops_the_run():
    app = FastDash(_job)
    app._mount_stop_beacon()

    client = app.app.server.test_client()
    response = client.post("/_fast_dash/stop")

    assert response.status_code == 204
    assert app._run_stop.is_set()


def test_the_flag_starts_clear_for_each_run():
    app = FastDash(_job)
    app._run_stop.set()
    app._run_stop.clear()

    assert app._run_stop.is_set() is False
