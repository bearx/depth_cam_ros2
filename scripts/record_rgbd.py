"""Record registered RGB and sensor Z topics with identical ROS timestamps for evaluation."""

import argparse
import json
import time
from collections import OrderedDict, deque
from pathlib import Path

import cv2
import numpy as np
import rclpy
from cv_bridge import CvBridge
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import CameraInfo, Image

from depth_cam.geometry import Intrinsics
from depth_cam.node import stamp_ns


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rgb", default="/camera/color/image_raw")
    parser.add_argument("--info", default="/camera/color/camera_info")
    parser.add_argument(
        "--reference",
        default="/camera/depth/image_raw",
        help="Registered 16UC1 optical-axis Z in millimeters",
    )
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--frames", type=int, default=32)
    parser.add_argument("--rectified", action="store_true")
    args = parser.parse_args()
    if args.frames < 2:
        parser.error("Record at least two frames")
    args.output.mkdir(parents=True, exist_ok=False)
    rclpy.init(args=[])
    node = Node("depth_cam_record_rgbd")
    bridge = CvBridge()
    infos, pending, rows = deque(maxlen=16), OrderedDict(), []

    def receive(kind, msg):
        stamp = stamp_ns(msg.header)
        frame = msg.header.frame_id
        key = (frame, stamp)
        group = pending.setdefault(key, {})
        group[kind] = msg
        while len(pending) > 20:
            pending.popitem(last=False)
        if len(group) != 2:
            return
        info = next(
            (
                m
                for m in reversed(infos)
                if m.header.frame_id == frame and stamp_ns(m.header) <= stamp
            ),
            None,
        )
        if info is None:
            return
        del pending[key]
        camera = Intrinsics.from_info(info, args.rectified)
        rgb = bridge.imgmsg_to_cv2(group["rgb"], desired_encoding="bgr8")
        reference = bridge.imgmsg_to_cv2(group["depth"], desired_encoding="passthrough")
        if (
            group["depth"].encoding != "16UC1"
            or reference.shape != rgb.shape[:2]
            or reference.shape != (camera.height, camera.width)
        ):
            raise ValueError(
                "Expected 16UC1 millimeters registered on the RGB and CameraInfo pixel grid"
            )
        if rows and stamp <= rows[-1]["stamp_ns"]:
            return
        row = dict(
            sequence="astra",
            distortion_model=camera.model,
            k=list(camera.k),
            d=list(camera.distortion),
            meters_per_unit=0.001,
            timestamp=stamp / 1e9,
            depth_timestamp=stamp / 1e9,
            stamp_ns=stamp,
        )
        for field, array in [("rgb", rgb), ("depth", reference)]:
            row[field] = f"{len(rows):04d}-{field}.png"
            if not cv2.imwrite(
                str(args.output / row[field]),
                np.ascontiguousarray(array),
                [cv2.IMWRITE_PNG_COMPRESSION, 1],
            ):
                raise OSError(row[field])
        rows.append(row)

    node.create_subscription(
        CameraInfo, args.info, lambda msg: infos.append(msg), qos_profile_sensor_data
    )
    for kind, topic in [("rgb", args.rgb), ("depth", args.reference)]:
        node.create_subscription(
            Image, topic, lambda msg, k=kind: receive(k, msg), qos_profile_sensor_data
        )
    try:
        last, deadline = 0, time.monotonic() + 30
        while len(rows) < args.frames:
            rclpy.spin_once(node, timeout_sec=0.2)
            if len(rows) > last:
                last, deadline = len(rows), time.monotonic() + 30
            if time.monotonic() > deadline:
                raise TimeoutError(
                    "No matching registered RGB/depth/header and CameraInfo for 30 seconds"
                )
        (args.output / "astra.json").write_text(json.dumps(rows, indent=2) + "\n")
    finally:
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == "__main__":
    main()
