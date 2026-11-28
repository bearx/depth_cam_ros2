import struct

import cv2
import numpy as np
import pytest
from sensor_msgs.msg import CameraInfo

from depth_cam.codec import compress_depth
from depth_cam.geometry import Geometry, Intrinsics
from depth_cam.backends import metric_input, metric_shape


def test_compressed_depth_invalid_and_range():
    z = np.asarray([[np.nan, -1.0, 0.0, 0.01, 0.5, 5.0, 80.0, 85.0, np.inf]], np.float32)
    data = compress_depth(z, 85.0, 100.0, 1)
    kind, a, b = struct.unpack_from("=iff", data)
    encoded = cv2.imdecode(np.frombuffer(data, np.uint8, offset=12), cv2.IMREAD_UNCHANGED)
    assert kind == 0 and encoded.dtype == np.uint16
    np.testing.assert_array_equal(encoded[0] > 0, [0, 0, 0, 0, 1, 1, 1, 0, 0])
    np.testing.assert_allclose(a / (encoded[0, 4:7] - b), z[0, 4:7], rtol=0.009)


@pytest.mark.parametrize("rectified,fx", [(False, 600.0), (True, 580.0)])
def test_effective_camera_intrinsics(rectified, fx):
    msg = CameraInfo(
        width=1280,
        height=720,
        k=[600.0, 0.0, 620.0, 0.0, 610.0, 360.0, 0.0, 0.0, 1.0],
        p=[580.0, 0.0, 620.0, 0.0, 0.0, 590.0, 360.0, 0.0, 0.0, 0.0, 1.0, 0.0],
    )
    msg.binning_x, msg.binning_y = 2, 2
    msg.roi.x_offset, msg.roi.width, msg.roi.height = 20, 1200, 720
    c = Intrinsics.from_info(msg, rectified)
    assert (c.width, c.height, c.k[0], c.k[2]) == (600, 360, fx / 2, 300.0)
    assert Geometry(c).restore_maps is None


@pytest.mark.parametrize(
    "model,d",
    [("plumb_bob", (0.12, -0.03, 0.0, 0.0, 0.0)), ("equidistant", (0.04, -0.003, 0.0, 0.0))],
)
def test_depth_returns_to_distorted_rgb_pixel(model, d):
    k = (160.0, 0.0, 160.0, 0.0, 160.0, 120.0, 0.0, 0.0, 1.0)
    g = Geometry(Intrinsics(320, 240, k, d, model, "optical"))
    depth = np.zeros((240, 320), np.float32)
    depth[72:90, 78:98] = 2.0
    restored = g.restore(g.rectify(depth))
    assert np.unravel_index(np.nanargmax(restored), depth.shape)[0] in range(72, 90)
    assert np.nanmean(abs(restored - depth)) < 0.003


def test_letterbox_keeps_source_aspect_and_mean_pads():
    tensor, (x, y, w, h) = metric_input(np.full((240, 320, 3), 127, np.uint8), metric_shape(266))
    assert tensor.shape == (1, 3, 266, 476) and tensor.flags.c_contiguous
    assert y == 0 and x > 0 and abs(w / h - 4 / 3) < 0.01
    assert np.all(tensor[:, :, 0, :x] == 0)


@pytest.mark.parametrize("source_shape", [(140, 252), (240, 320)])
def test_metric_input_matches_float_reference(source_shape):
    from depth_cam.backends import MEAN, STD

    img = np.random.default_rng(42).integers(0, 256, (*source_shape, 3), dtype=np.uint8)
    tensor, (x, y, w, h) = metric_input(img, (140, 252))
    resized = cv2.resize(img, (w, h), interpolation=cv2.INTER_CUBIC)
    expected = np.zeros((140, 252, 3), np.float32)
    expected[y : y + h, x : x + w] = (resized.astype(np.float32) / 255 - MEAN) / STD
    np.testing.assert_array_equal(tensor[0], expected.transpose(2, 0, 1))
    assert tensor.flags.c_contiguous


def test_custom_metric_canvas():
    assert metric_shape(266, 924) == (266, 924)
    with pytest.raises(ValueError):
        metric_shape(266, 925)


def test_fast_png_codes_match_fallback(monkeypatch):
    from depth_cam import codec

    if codec._png is None:
        pytest.skip("libdeflate extension unavailable")
    rng = np.random.default_rng(212)
    for shape in ((1, 1), (23, 19), (32, 97)):
        z = rng.uniform(-1, 100, shape).astype(np.float32)
        z.flat[::11] = np.nan
        fast = codec.compress_depth(z, 85.0, 100.0, 1)
        with monkeypatch.context() as patch:
            patch.setattr(codec, "_png", None)
            portable = codec.compress_depth(z, 85.0, 100.0, 1)
        assert fast[:12] == portable[:12]

        def codes(blob):
            return cv2.imdecode(np.frombuffer(blob, np.uint8, offset=12), cv2.IMREAD_UNCHANGED)

        np.testing.assert_array_equal(codes(fast), codes(portable))
