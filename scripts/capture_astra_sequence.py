"""Record matched Astra Pro RGB and measured Z using the local OpenNI 2 capture helper."""

import argparse
import json
import sys
import threading
from contextlib import closing
from pathlib import Path

import cv2
import numpy as np


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--driver-dir",
        type=Path,
        required=True,
        help="Directory containing capture_astra.py and astra_openni.py",
    )
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--frames", type=int, default=32)
    args = parser.parse_args()
    if args.frames < 2:
        parser.error("A sequence needs at least two frames")
    sys.path.insert(0, str(args.driver_dir.resolve()))
    from capture_astra import RGB_VGA_TO_FULL, DepthProjector, frame_pairs, open_camera

    rows = []
    with open_camera(None) as (device, _, calibration):
        args.output.mkdir(parents=True, exist_ok=False)
        projector = DepthProjector(calibration)
        fx, fy, cx, cy = calibration[4:8]
        k = np.vstack((RGB_VGA_TO_FULL, [0, 0, 1])) @ np.array(
            [[fx, 0, cx], [0, fy, cy], [0, 0, 1]]
        )
        k[1, 2] -= 40
        d = np.asarray(calibration[25:30])[[0, 1, 3, 4, 2]].tolist()
        with closing(frame_pairs(device, threading.Event())) as pairs:
            for i, (rgb, raw, timing) in enumerate(pairs):
                if rgb.shape[:2] != (800, 1280):
                    raise ValueError("Expected full-mode 1280x800 calibrated RGB")
                aligned = projector.align(raw)
                row = {
                    "sequence": "astra",
                    "k": k.ravel().tolist(),
                    "d": d,
                    "meters_per_unit": 0.001,
                    **timing,
                }
                row["depth_timestamp"] = timing["host_stamp_ns"] / 1e9
                row["timestamp"] = (
                    row["depth_timestamp"] + timing["rgb_minus_depth_host_arrival_ms"] / 1000
                )
                for field, image in [("rgb", rgb), ("depth", aligned)]:
                    row[field] = f"{i:04d}-{field}.png"
                    if not cv2.imwrite(
                        str(args.output / row[field]),
                        image[40:760],
                        [cv2.IMWRITE_PNG_COMPRESSION, 1],
                    ):
                        raise OSError(row[field])
                rows.append(row)
                if len(rows) == args.frames:
                    break
    (args.output / "astra.json").write_text(json.dumps(rows, indent=2))
    print(f"Recorded {len(rows)} pairs in {args.output}")


if __name__ == "__main__":
    main()
