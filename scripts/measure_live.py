"""Measure arrival rates and matching RGB timestamps on three running ROS topics."""

import argparse
import json
import time
from pathlib import Path

import numpy as np
import rclpy
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import CompressedImage, Image

from depth_cam.node import stamp_ns


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rgb", default="/camera/color/image_raw")
    parser.add_argument("--raw", default="/mono_depth/image")
    parser.add_argument("--compressed", default="/mono_depth/image/compressedDepth")
    parser.add_argument("--seconds", type=float, default=60)
    parser.add_argument("--warmup", type=float, default=8)
    parser.add_argument("--json", type=Path, required=True)
    args = parser.parse_args()
    rclpy.init(args=[])
    node = Node("depth_cam_live_probe")
    arrivals = {name: {} for name in ("rgb", "raw", "compressed")}
    sizes = {}

    def observe(name, msg):
        arrivals[name].setdefault((msg.header.frame_id, stamp_ns(msg.header)), time.monotonic())
        if name != "compressed":
            sizes[name] = (msg.width, msg.height)

    for name, topic, cls in [
        ("rgb", args.rgb, Image),
        ("raw", args.raw, Image),
        ("compressed", args.compressed, CompressedImage),
    ]:
        node.create_subscription(
            cls, topic, lambda msg, k=name: observe(k, msg), qos_profile_sensor_data
        )

    def spin(seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            rclpy.spin_once(node, timeout_sec=min(0.05, max(0, end - time.monotonic())))

    try:
        deadline = time.monotonic() + 100
        while not all(arrivals.values()):
            if time.monotonic() > deadline:
                raise TimeoutError(
                    f"Waiting for RGB and both depths: {list(map(len, arrivals.values()))}"
                )
            spin(0.1)
        spin(args.warmup)
        for observed in arrivals.values():
            observed.clear()
        start = time.monotonic()
        spin(args.seconds)
        end = time.monotonic()
        spin(1)
        source = {k for k, t in arrivals["rgb"].items() if start <= t < end}
        pairs = source.intersection(arrivals["raw"], arrivals["compressed"])
        if not pairs:
            raise RuntimeError("No matching timestamps")
        paired_rx = [max(arrivals["raw"][k], arrivals["compressed"][k]) for k in pairs]
        counts = {name: sum(start <= t < end for t in v.values()) for name, v in arrivals.items()}
        report = dict(
            seconds=end - start,
            resolution=sizes,
            unique_in_window=counts,
            hz={k: n / (end - start) for k, n in counts.items()},
            source_matched_after_drain=len(pairs),
            paired_in_window=sum(t < end for t in paired_rx),
            arrival_interval_p95_ms={
                name: float(np.percentile(np.diff(sorted(v.values())) * 1000, 95))
                for name, v in arrivals.items()
                if len(v) > 1
            },
        )
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(report, indent=2) + "\n")
        print(report)
    finally:
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == "__main__":
    main()
