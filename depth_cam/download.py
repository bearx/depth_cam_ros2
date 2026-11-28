"""Download or prepare the active model from a depth_cam launch YAML."""

import argparse
from pathlib import Path

import yaml

from .node import defaults, read_params
from .prepare import prepare, reference_files


def download(config, calibration=None):
    p = defaults() | read_params(config)
    if p["backend"] == "depth_pro_2":
        from depth_pro_2.model import PRESETS, resolve_checkpoint

        preset = PRESETS[p["depth_pro.model"]]
        path = resolve_checkpoint(p["depth_pro.weights"] or preset.checkpoint_uri)
        print(f"Depth Pro 2 checkpoint: {path.resolve()}")
        return

    if p["backend"] != "dav2_metric":
        raise ValueError(f"Unknown backend: {p['backend']}")
    cache = Path.home() / ".cache/depth_cam"
    if p["dav2.device"] == "cuda":
        if p["dav2.precision"] not in ("fp32", "fp16"):
            raise ValueError("CUDA metric precision must be fp32 or fp16")
        source, weights = reference_files(p["dav2.scene"], cache)
        print(f"DAV2 source: {source}\nDAV2 checkpoint: {weights}")
        return

    if p["dav2.device"] != "cpu":
        raise ValueError("dav2.device must be cpu or cuda")
    prepare(
        argparse.Namespace(
            scene=p["dav2.scene"],
            short_side=p["dav2.short_side"],
            canvas_width=p["dav2.canvas_width"],
            precision=p["dav2.precision"],
            threads=p["cpu_threads"],
            output=Path(p["dav2.model_dir"]).expanduser(),
            cache=cache,
            calibration=calibration,
        ),
        prepare_fp32=True,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", type=Path, help="same YAML file passed to depth.launch.py")
    parser.add_argument("--calibration", type=Path, help="RGB directory for a new CPU INT8 export")
    args = parser.parse_args()
    try:
        download(args.config.expanduser(), args.calibration)
    except (OSError, KeyError, ValueError, yaml.YAMLError) as exc:
        parser.exit(1, f"download: {exc}\n")
