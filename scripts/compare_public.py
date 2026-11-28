#!/usr/bin/env python3
"""Compare the two deployed models on a common pixel mask, with exact pooled medians."""

import argparse
import csv
import json
import subprocess
from pathlib import Path

import cv2
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.colors import LinearSegmentedColormap, Normalize
import numpy as np

from depth_cam.backends import DepthPro, MetricSmall
from depth_cam.geometry import Geometry, Intrinsics
from depth_cam.node import defaults, read_params

MODELS = ("Depth Pro 2 S", "DAV2 Metric Small")
MISSING = "#686e78"


def stats(residual):
    mag = abs(residual)
    return dict(
        pixels=int(residual.size),
        signed_min_m=float(residual.min()),
        signed_max_m=float(residual.max()),
        signed_mean_m=float(residual.mean(dtype=np.float64)),
        signed_median_m=float(np.median(residual)),
        abs_min_m=float(mag.min()),
        abs_max_m=float(mag.max()),
        mae_m=float(mag.mean(dtype=np.float64)),
        abs_median_m=float(np.median(mag)),
        abs_p95_m=float(np.percentile(mag, 95)),
        rmse_m=float(np.sqrt(np.mean(np.square(residual, dtype=np.float64)))),
    )


class Panels:
    def __init__(self, dataset, shape, depth_max, error_max):
        self.fig, axes = plt.subplots(2, 3, figsize=(12, 8.1 if dataset == "tum" else 5.6), dpi=110)
        self.fig.subplots_adjust(
            left=0.025, right=0.985, top=0.86, bottom=0.17, wspace=0.035, hspace=0.24
        )
        self.title = self.fig.suptitle(
            "", x=0.025, y=0.98, ha="left", fontsize=16, fontweight="bold"
        )
        depth = plt.get_cmap("viridis").with_extremes(bad=MISSING)
        error = LinearSegmentedColormap.from_list(
            "signed_depth", ["#123a79", "#709ad0", "#fdfdfc", "#dc8a79", "#82182b"]
        ).with_extremes(bad=MISSING)
        zn, en = Normalize(0, depth_max, clip=True), Normalize(-error_max, error_max, clip=True)
        self.images = []
        for i, (ax, label) in enumerate(
            zip(
                axes.flat,
                [
                    "RGB",
                    "Depth Pro 2 S",
                    "DAV2 Metric Small",
                    "Measured Z",
                    "Depth Pro 2 S error",
                    "DAV2 Metric Small error",
                ],
            )
        ):
            arr = np.zeros((*shape, 3), np.uint8) if i == 0 else np.zeros(shape, np.float32)
            self.images.append(
                ax.imshow(
                    arr,
                    cmap=depth if i < 4 else error,
                    norm=zn if i < 4 else en,
                    interpolation="nearest",
                )
            )
            ax.set_title(label, fontsize=11, loc="left", pad=4)
            ax.set_axis_off()
        bar_y = 0.095 if dataset == "tum" else 0.12
        for image, rect, label in [
            (1, [0.07, bar_y, 0.34, 0.018], "Optical-axis depth (m)"),
            (4, [0.53, bar_y, 0.39, 0.018], "Prediction minus reference (m)   |   near  /  far"),
        ]:
            cb = self.fig.colorbar(
                self.images[image], cax=self.fig.add_axes(rect), orientation="horizontal"
            )
            cb.set_label(label, fontsize=9, labelpad=2)
            cb.ax.tick_params(labelsize=8)
        self.fig.text(
            0.025,
            0.012,
            "Gray = missing reference or invalid prediction",
            fontsize=8,
            color="#484f58",
        )

    def draw(self, title, rgb, gt, predictions, valid):
        self.title.set_text(title)
        frames = [rgb, *predictions, np.ma.masked_invalid(gt)]
        frames.extend(np.ma.masked_where(~valid, z - gt) for z in predictions)
        for im, data in zip(self.images, frames):
            im.set_data(data)
        self.fig.canvas.draw()

    def close(self):
        plt.close(self.fig)


def run(args):
    root = args.manifest.parent
    samples = json.loads(args.manifest.read_text())
    if not samples:
        raise ValueError("Empty manifest")
    indoor = args.dataset in ("tum", "astra")
    max_z, limit = (10.0, 1.0) if indoor else (80.0, 10.0)
    cfg = defaults()
    if args.config:
        cfg.update(read_params(args.config))
    cfg["dav2.scene"] = "indoor" if indoor else "outdoor"
    if args.short_side is not None:
        cfg["dav2.short_side"] = args.short_side
    if args.canvas_width is not None:
        cfg["dav2.canvas_width"] = args.canvas_width
    models = (DepthPro(cfg), MetricSmall(cfg))
    args.output.mkdir(parents=True, exist_ok=True)
    pooled = [[], []]
    rows = []
    refs = 0
    individual = [0, 0]
    panels = writer = geometry = None
    last_sequence = None
    pairs = [abs(s["timestamp"] - s["depth_timestamp"]) for s in samples if "timestamp" in s]
    fps = (
        (len(samples) - 1) / (samples[-1]["timestamp"] - samples[0]["timestamp"]) if pairs else None
    )
    try:
        for i, s in enumerate(samples):
            bgr = cv2.imread(str(root / s["rgb"]))
            raw = cv2.imread(str(root / s["depth"]), cv2.IMREAD_UNCHANGED)
            if bgr is None or raw is None or raw.shape != bgr.shape[:2]:
                raise ValueError(f"Unregistered or unreadable pair: {s['rgb']}")
            rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
            gt = raw.astype(np.float32) * s["meters_per_unit"]
            ref = (gt > 0) & (gt <= max_z) & np.isfinite(gt)
            gt[~ref] = np.nan
            refs += int(ref.sum())
            h, w = gt.shape
            camera = Intrinsics(
                w,
                h,
                tuple(s["k"]),
                tuple(s.get("d", [])),
                s.get("distortion_model", "plumb_bob"),
                "optical",
            )
            changed = geometry is None or geometry.camera != camera
            if changed:
                geometry = Geometry(camera)
            sequence = s.get("sequence")
            if changed or not sequence or sequence != last_sequence:
                for model in models:
                    model.reset()
            last_sequence = sequence
            rect = geometry.rectify(rgb)
            predictions = [geometry.restore(model.predict(rect, camera.k[0])) for model in models]
            if args.predictions:
                args.predictions.mkdir(parents=True, exist_ok=True)
                np.savez_compressed(
                    args.predictions / f"{i:04d}.npz",
                    depth_pro_2=predictions[0],
                    dav2_metric=predictions[1],
                )
            masks = [np.isfinite(z) & (z > 0) for z in predictions]
            common = ref & masks[0] & masks[1]
            if not common.any():
                raise ValueError(f"No common valid pixels: {s['rgb']}")
            for j, z in enumerate(predictions):
                residual = z[common] - gt[common]
                pooled[j].append(residual)
                individual[j] += int((ref & masks[j]).sum())
                rows.append(
                    dict(
                        frame=i,
                        rgb=s["rgb"],
                        model=MODELS[j],
                        reference_pixels=int(ref.sum()),
                        **stats(residual),
                        abs_rel=float(np.mean(abs(residual) / gt[common], dtype=np.float64)),
                    )
                )
            snapshots = (len(samples) // 3, 2 * len(samples) // 3)
            if not args.stats_only and (indoor or i in snapshots):
                if panels is None:
                    panels = Panels(args.dataset, gt.shape, max_z, limit)
                label = {
                    "tum": "TUM RGB-D  /  Freiburg 1 desk",
                    "astra": "Orbbec Astra Pro  /  optical-axis Z",
                    "kitti": "KITTI  /  cropped validation",
                }[args.dataset]
                panels.draw(
                    f"{label}     ·     {i + 1:03d} / {len(samples):03d}",
                    rgb,
                    gt,
                    predictions,
                    common,
                )
                if i in snapshots:
                    panels.fig.savefig(args.output / f"{args.dataset}-{i + 1:03d}.png")
                if indoor:
                    if writer is None:
                        width, height = panels.fig.canvas.get_width_height()
                        writer = subprocess.Popen(
                            [
                                "ffmpeg",
                                "-loglevel",
                                "error",
                                "-y",
                                "-f",
                                "rawvideo",
                                "-pixel_format",
                                "rgba",
                                "-video_size",
                                f"{width}x{height}",
                                "-framerate",
                                str(fps),
                                "-i",
                                "-",
                                "-vf",
                                "pad=ceil(iw/2)*2:ceil(ih/2)*2",
                                "-an",
                                "-c:v",
                                "libx264",
                                "-threads",
                                "2",
                                "-crf",
                                "21",
                                "-pix_fmt",
                                "yuv420p",
                                "-movflags",
                                "+faststart",
                                str(args.output / f"{args.dataset}-errors.mp4"),
                            ],
                            stdin=subprocess.PIPE,
                        )
                    writer.stdin.write(panels.fig.canvas.buffer_rgba())
    finally:
        if panels:
            panels.close()
        if writer:
            writer.stdin.close()
            if writer.wait():
                raise RuntimeError("video encoding failed")
    with (args.output / f"{args.dataset}-frames.csv").open("w", newline="") as file:
        csvwriter = csv.DictWriter(file, fieldnames=rows[0].keys())
        csvwriter.writeheader()
        csvwriter.writerows(rows)
    report = dict(
        dataset=args.dataset,
        frames=len(samples),
        reference_pixels=refs,
        max_reference_m=max_z,
        display_error_limit_m=limit,
        depth_pro_max_side=cfg["depth_pro.max_side"],
        depth_pro_precision=cfg["depth_pro.precision"],
        depth_pro_window=cfg["depth_pro.window"],
        dav2_precision=cfg["dav2.precision"],
        dav2_short_side=cfg["dav2.short_side"],
        dav2_canvas_width=models[1].shape[1],
        video_fps=fps,
        max_pair_delta_ms=max(pairs) * 1000 if pairs else None,
        models={},
    )
    for j, label in enumerate(MODELS):
        values = np.concatenate(pooled[j])
        rows_j = [r for r in rows if r["model"] == label]
        report["models"][label] = dict(
            **stats(values),
            abs_rel=float(
                np.average([r["abs_rel"] for r in rows_j], weights=[r["pixels"] for r in rows_j])
            ),
            prediction_coverage=individual[j] / refs,
            common_coverage=values.size / refs,
        )
    (args.output / f"{args.dataset}-summary.json").write_text(json.dumps(report, indent=2) + "\n")
    (args.output / f"{args.dataset}-manifest.json").write_text(json.dumps(samples, indent=2) + "\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--dataset", choices=["tum", "kitti", "astra"], required=True)
    parser.add_argument("--output", type=Path, default=Path("docs/comparison"))
    parser.add_argument(
        "--predictions",
        type=Path,
        help="Save both full-resolution float depths in meters per frame",
    )
    parser.add_argument(
        "--config", type=Path, help="Load model settings from a depth_cam ROS parameter file"
    )
    parser.add_argument(
        "--stats-only", action="store_true", help="Skip rendering figures and video"
    )
    parser.add_argument("--short-side", type=int)
    parser.add_argument("--canvas-width", type=int)
    run(parser.parse_args())
