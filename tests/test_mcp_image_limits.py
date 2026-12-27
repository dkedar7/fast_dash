"""Image outputs an agent can always see, or is told why not (#483, #468)."""
import base64
from io import BytesIO

import PIL.Image
import pytest

np = pytest.importorskip("numpy")

from fast_dash import FastDash, utils


def _photo(width, mode="RGB", seed=0):
    """A noisy gradient: compresses about as badly as a real photo."""
    h = width * 3 // 4
    y, x = np.mgrid[0:h, 0:width]
    base = np.stack([x * 255 / width, y * 255 / h, np.full((h, width), 120)], -1)
    noisy = base + np.random.default_rng(seed).normal(0, 3, (h, width, 1))
    return PIL.Image.fromarray(noisy.clip(0, 255).astype("uint8")).convert(mode)


def _decode(b64):
    return PIL.Image.open(BytesIO(base64.b64decode(b64)))


def test_small_image_is_attached_unchanged():
    b64, mime, note = utils._image_for_mcp_detail(_photo(200))
    assert mime == "image/png" and note is None
    assert _decode(b64).size == (200, 150)


def test_oversized_photo_is_downscaled_and_says_so():
    b64, mime, note = utils._image_for_mcp_detail(_photo(1920))
    assert len(b64) <= utils.MCP_IMAGE_CAP
    assert max(_decode(b64).size) == utils.MCP_IMAGE_MAX_SIDE
    assert "downscaled from 1920x1440 to 1568x1176" in note
    assert note.isascii()


def test_downscale_falls_back_to_jpeg_when_png_is_still_too_big(monkeypatch):
    monkeypatch.setattr(utils, "MCP_IMAGE_CAP", 1_500_000)
    b64, mime, note = utils._image_for_mcp_detail(_photo(2000, "RGBA"))
    assert mime == "image/jpeg" and "as JPEG" in note
    assert len(b64) <= utils.MCP_IMAGE_CAP
    assert _decode(b64).mode == "RGB"


def test_oversized_data_url_is_downscaled():
    buf = BytesIO()
    _photo(1920).save(buf, format="PNG")
    url = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()
    assert len(url) > utils.MCP_IMAGE_CAP
    b64, mime, note = utils._image_for_mcp_detail(url)
    assert b64 and "downscaled" in note


def test_undecodable_oversized_image_gives_a_reason():
    big = "data:image/svg+xml;base64," + "A" * (utils.MCP_IMAGE_CAP + 1)
    assert utils._image_for_mcp_detail(big) == (None, None, "not attached: over the MCP image size limit (about 3 MB)")


def test_non_images_are_not_reported():
    assert utils._image_for_mcp_detail("plain text") is None
    assert utils._image_for_mcp_detail(3) is None


@pytest.mark.parametrize("mode", ["CMYK", "F", "I", "PA", "RGBX", "YCbCr", "LAB", "HSV", "La", "RGBa"])
def test_any_pil_mode_renders_as_png(mode):
    img = PIL.Image.new(mode, (8, 8))
    url = utils._pil_to_b64(img)
    assert _decode(url.split(",", 1)[1]).format == "PNG"


def test_float_image_is_stretched_to_full_grey_range():
    arr = np.linspace(0.0, 1.0, 64, dtype="float32").reshape(8, 8)
    out = _decode(utils._pil_to_b64(PIL.Image.fromarray(arr, "F")).split(",", 1)[1])
    assert out.mode == "L" and out.getextrema() == (0, 255)


def test_invoke_reports_downscale_and_attaches_the_image():
    def render(width: int = 1920) -> PIL.Image.Image:
        return _photo(width)

    with FastDash(callback_fn=render, mcp_server=True).mcp_test_client() as c:
        r = c.invoke(inputs={"width": 1920})
    (entry,) = r["outputs"].values()
    assert r["ok"] and len(r.images) == 1
    assert "downscaled from 1920x1440" in entry["image"]


def test_invoke_attaches_cmyk_image():
    def render() -> PIL.Image.Image:
        return PIL.Image.new("CMYK", (50, 50))

    with FastDash(callback_fn=render, mcp_server=True).mcp_test_client() as c:
        r = c.invoke(inputs={})
    (entry,) = r["outputs"].values()
    assert r["ok"] and len(r.images) == 1
    assert entry["image"] == "attached as an image content block"


def test_unrenderable_image_says_why(monkeypatch):
    def boom(img):
        raise OSError("cannot write this")
    monkeypatch.setattr(utils, "_pil_to_b64", boom)
    assert utils._image_for_mcp_detail(PIL.Image.new("RGB", (4, 4))) == (
        None, None, "not attached: the image could not be rendered (OSError: cannot write this)")
