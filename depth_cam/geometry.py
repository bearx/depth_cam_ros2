"""Camera geometry for mono lenses. Leave the published depth on the source RGB grid."""

from dataclasses import dataclass

import cv2
import numpy as np


@dataclass(frozen=True)
class Intrinsics:
    width: int
    height: int
    k: tuple
    distortion: tuple
    model: str
    frame: str

    @classmethod
    def from_info(cls, info, rectified):
        roi = info.roi
        bx, by = max(1, info.binning_x), max(1, info.binning_y)
        width, height = (roi.width or info.width) // bx, (roi.height or info.height) // by
        k = (
            np.asarray(info.p).reshape(3, 4)[:, :3]
            if rectified
            else np.asarray(info.k).reshape(3, 3)
        ).astype(np.float64)
        k[0, 2] -= roi.x_offset
        k[1, 2] -= roi.y_offset
        k[0] /= bx
        k[1] /= by
        d = () if rectified else tuple(info.d)
        if (
            min(width, height) <= 0
            or min(k[0, 0], k[1, 1]) <= 0
            or not np.isfinite(k).all()
            or not np.isfinite(d).all()
        ):
            raise ValueError("invalid CameraInfo intrinsics")
        return cls(width, height, tuple(k.ravel()), d, info.distortion_model, info.header.frame_id)


class Geometry:
    def __init__(self, camera):
        self.camera = camera
        self.undistort_maps = self.restore_maps = None
        if not any(camera.distortion):
            return
        k = np.asarray(camera.k).reshape(3, 3)
        d = np.asarray(camera.distortion)
        size = camera.width, camera.height
        grid = np.indices(size[::-1], dtype=np.float32)[::-1].transpose(1, 2, 0).copy()
        if camera.model == "equidistant":
            lens = cv2.fisheye
        elif camera.model in ("plumb_bob", "rational_polynomial"):
            lens = cv2
        else:
            raise ValueError(f"unsupported distortion model {camera.model!r}")
        maps = lens.initUndistortRectifyMap(k, d, np.eye(3), k, size, cv2.CV_32FC1)
        self.undistort_maps = cv2.convertMaps(*maps, cv2.CV_16SC2)
        restore = lens.undistortPoints(grid.reshape(-1, 1, 2), k, d, P=k)
        self.restore_maps, _ = cv2.convertMaps(
            restore.reshape(camera.height, camera.width, 2),
            None,
            cv2.CV_16SC2,
            nninterpolation=True,
        )

    def rectify(self, rgb):
        if self.undistort_maps is None:
            return rgb
        return cv2.remap(rgb, *self.undistort_maps, cv2.INTER_LINEAR)

    def restore(self, z):
        if self.restore_maps is None:
            return z
        return cv2.remap(
            z,
            self.restore_maps,
            None,
            cv2.INTER_NEAREST,
            borderMode=cv2.BORDER_CONSTANT,
            borderValue=float("nan"),
        )
