"""#468 in a real browser: every click on a Download button downloads.

The click callback handed dcc.Download the same stored object again, and
dcc.Download only fires for a new one: three clicks gave one download.
"""
import time

from fast_dash import Download, FastDash

# FileSaver starts a download by dispatching a click on an <a download>.
# Count those instead of letting the browser save files.
COUNT_DOWNLOADS = """
window.__fdDownloads = [];
const orig = EventTarget.prototype.dispatchEvent;
EventTarget.prototype.dispatchEvent = function (ev) {
  if (this instanceof HTMLAnchorElement && this.download && ev.type === 'click') {
    window.__fdDownloads.push(this.download);
    return true;
  }
  return orig.call(this, ev);
};
"""


def export() -> Download:
    return {"content": "a,b\\n1,2\\n", "filename": "x.csv"}


def _downloads(dash_duo, n, timeout=10):
    end = time.time() + timeout
    while time.time() < end:
        got = dash_duo.driver.execute_script("return window.__fdDownloads || []")
        if len(got) >= n:
            return got
        time.sleep(0.2)
    return dash_duo.driver.execute_script("return window.__fdDownloads || []")


def test_each_click_downloads(dash_duo):
    dash_duo.start_server(FastDash(callback_fn=export).app)
    # No inputs, so the page load runs the callback and renders the button.
    btn = dash_duo.wait_for_element("#output_output_1_download_btn", timeout=20)
    dash_duo.driver.execute_script(COUNT_DOWNLOADS)
    # One click at a time: two sent back to back can reach Dash as one update,
    # which gave two downloads for three clicks on macOS.
    for n in (1, 2, 3):
        btn.click()
        assert _downloads(dash_duo, n) == ["x.csv"] * n
