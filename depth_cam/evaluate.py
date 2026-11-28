"""Evaluate calibrated RGB/depth pairs without fitting a scale to the reference."""

import argparse
import json
import time
from pathlib import Path

import cv2
import numpy as np

from .backends import DepthPro, MetricSmall
from .geometry import Geometry, Intrinsics
from .node import defaults


def scores(z, gt):
    ref = np.isfinite(gt) & (gt > 0)
    valid = ref & np.isfinite(z) & (z > 0)
    if not valid.any():
        raise ValueError("No overlapping valid depth pixels")
    residual = z[valid] - gt[valid]
    # Only compare adjacent pairs with real measurements on both sides.
    edge = np.zeros_like(valid)
    for axis in (0, 1):
        g = np.swapaxes(gt, 0, axis)
        v = np.swapaxes(valid, 0, axis)
        jump = v[1:] & v[:-1] & (np.abs(g[1:] - g[:-1]) > 0.1 * np.minimum(g[1:], g[:-1]))
        e = np.swapaxes(edge, 0, axis)
        e[1:] |= jump
        e[:-1] |= jump
    return dict(
        abs_rel=float(np.mean(np.abs(residual) / gt[valid])),
        rmse_m=float(np.mean(residual**2) ** 0.5),
        valid_fraction=float(valid.sum() / ref.sum()),
        edge_pixels=int(edge.sum()),
        edge_abs_rel=float(np.mean(abs(z[edge] - gt[edge]) / gt[edge])) if edge.any() else None,
    )


def evaluate(args):
    p = defaults()
    p.update(
        {
            "dav2.scene": args.scene,
            "dav2.device": args.device,
            "dav2.precision": args.precision,
            "dav2.short_side": args.short_side,
            "dav2.canvas_width": args.canvas_width,
            "depth_pro.window": args.window,
            "depth_pro.device": args.device,
            "depth_pro.precision": args.precision,
            "depth_pro.max_side": args.max_side,
            "cpu_threads": args.threads,
        }
    )
    model = DepthPro(p) if args.backend == "depth_pro_2" else MetricSmall(p)
    cv2.setNumThreads(1)
    records = []
    for sample in json.loads(args.manifest.read_text()):
        img = cv2.imread(str(args.manifest.parent / sample["rgb"]))
        gt = cv2.imread(str(args.manifest.parent / sample["depth"]), cv2.IMREAD_UNCHANGED)
        if img is None or gt is None or gt.shape != img.shape[:2]:
            raise ValueError(f"Invalid registered pair {sample['rgb']}")
        gt = gt.astype(np.float32) * sample["meters_per_unit"]
        gt[gt > args.max_m] = 0
        h, w = gt.shape
        k = tuple(sample["k"])
        camera = Intrinsics(
            w,
            h,
            k,
            tuple(sample.get("d", [])),
            sample.get("distortion_model", "plumb_bob"),
            "camera",
        )
        geometry = Geometry(camera)
        rgb = geometry.rectify(cv2.cvtColor(img, cv2.COLOR_BGR2RGB))
        model.reset()
        z = geometry.restore(model.predict(rgb, k[0]))
        records.append(dict(sample=sample["rgb"], **scores(z, gt)))
    if not records:
        raise ValueError("Empty evaluation manifest")
    result = {
        "backend": args.backend,
        "scene": args.scene,
        "precision": args.precision,
        "device": args.device,
        "short_side": args.short_side,
        "canvas_width": args.canvas_width,
        "window": args.window,
        "max_side": args.max_side,
        "per_image": records,
    }
    for key in ("abs_rel", "rmse_m", "valid_fraction", "edge_abs_rel"):
        values = [r[key] for r in records if r[key] is not None]
        result[key] = float(np.mean(values)) if values else None

    if args.video:
        if not args.fx or args.fx <= 0:
            raise ValueError("--video requires --fx at the video's native width")
        model.reset()
        vid = cv2.VideoCapture(str(args.video))
        durations, jitter = [], []
        last_rgb = last_z = None
        try:
            for i in range(args.video_frames):
                ok, img = vid.read()
                if not ok:
                    break
                rgb = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
                start = time.monotonic()
                z = model.predict(rgb, args.fx)
                end = time.monotonic()
                if i >= min(16, args.video_frames // 2):
                    durations.append(end - start)
                    unchanged = np.max(cv2.absdiff(rgb, last_rgb), axis=2) <= 2
                    valid = (
                        unchanged & (z > 0) & (last_z > 0) & np.isfinite(z) & np.isfinite(last_z)
                    )
                    if valid.any():
                        jitter.append(
                            float(np.median(abs(z[valid] - last_z[valid]) / last_z[valid]))
                        )
                last_rgb, last_z = rgb, z
        finally:
            vid.release()
        if not durations:
            raise ValueError("Video too short for steady-state comparison")
        result["video_model_p50_ms"] = float(np.median(durations) * 1000)
        result["video_stable_rgb_relative_change"] = float(np.median(jitter)) if jitter else None
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--backend", choices=["dav2_metric", "depth_pro_2"], required=True)
    parser.add_argument("--scene", choices=["indoor", "outdoor"], required=True)
    parser.add_argument("--max-m", type=float, default=80)
    parser.add_argument("--threads", type=int, default=4)
    parser.add_argument("--short-side", type=int, default=266)
    parser.add_argument("--canvas-width", type=int, default=0)
    parser.add_argument("--max-side", type=int, default=512)
    parser.add_argument("--window", type=int, default=4)
    parser.add_argument("--precision", choices=["fp32", "int8", "fp16"], default="fp32")
    parser.add_argument("--device", choices=["cpu", "cuda"], default="cpu")
    parser.add_argument("--video", type=Path)
    parser.add_argument("--fx", type=float)
    parser.add_argument("--video-frames", type=int, default=32)
    parser.add_argument("--json", type=Path)
    args = parser.parse_args()
    if args.video_frames < 2:
        parser.error("--video-frames must be at least two")
    data = json.dumps(evaluate(args), indent=2)
    print(data)
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(data + "\n")


if __name__ == "__main__":
    main()
