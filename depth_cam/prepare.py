"""Export the official metric head at a fixed shape, or calibrate an existing IR."""

import argparse
from copy import copy
import fcntl
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.request import urlretrieve

import cv2
import numpy as np

from .backends import ir_path, metric_input, metric_shape

REVISION = "a561b849ebae10a6f5ef49e26c83cbbcd36c71bf"
WEIGHT_SHA256 = {
    "indoor": "b782898d8a3e8be1f639de33837ed85e9b4b73e40f8f5e5cd99067588d722545",
    "outdoor": "9203e538d35255c90dda4b7fedb47ff33fe725497bcca3b1e53b3a65ee63f0cb",
}


def verify_weights(path, scene):
    with path.open("rb") as file:
        digest = hashlib.file_digest(file, "sha256").hexdigest()
    if digest != WEIGHT_SHA256[scene]:
        raise ValueError(f"Unexpected SHA-256 for {path}: {digest}")


def reference(scene, source, weights):
    import torch

    sys.path.insert(0, str(source / "metric_depth"))
    from depth_anything_v2.dpt import DepthAnythingV2

    model = DepthAnythingV2(
        encoder="vits",
        features=64,
        out_channels=[48, 96, 192, 384],
        max_depth=20 if scene == "indoor" else 80,
    )
    model.load_state_dict(torch.load(weights, map_location="cpu", weights_only=True))
    return model.eval()


def _reference_files(scene, cache):
    source = cache / "src" / "Depth-Anything-V2"
    if not source.exists():
        source.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=source.parent) as tmp:
            checkout = Path(tmp) / "source"
            subprocess.run(
                [
                    "git",
                    "clone",
                    "https://github.com/DepthAnything/Depth-Anything-V2",
                    str(checkout),
                ],
                check=True,
            )
            subprocess.run(
                ["git", "-C", str(checkout), "checkout", "--detach", REVISION], check=True
            )
            checkout.rename(source)
    rev = subprocess.check_output(
        ["git", "-C", str(source), "rev-parse", "HEAD"], text=True
    ).strip()
    if rev != REVISION:
        raise RuntimeError(f"Expected {REVISION} in {source}, found {rev}")
    weights = cache / f"{scene}.pth"
    if not weights.is_file():
        domain, suffix = ("Hypersim", "hypersim") if scene == "indoor" else ("VKITTI", "vkitti")
        url = (
            f"https://huggingface.co/depth-anything/Depth-Anything-V2-Metric-{domain}-Small/"
            f"resolve/main/depth_anything_v2_metric_{suffix}_vits.pth"
        )
        with tempfile.TemporaryDirectory(dir=cache) as tmp:
            candidate = Path(tmp) / weights.name
            urlretrieve(url, candidate)
            verify_weights(candidate, scene)
            candidate.replace(weights)
    else:
        verify_weights(weights, scene)
    return source, weights


def reference_files(scene, cache):
    if scene not in ("indoor", "outdoor"):
        raise ValueError("scene must be indoor or outdoor")
    cache.mkdir(parents=True, exist_ok=True)
    with (cache / ".source.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        return _reference_files(scene, cache)


def fetch_reference(scene, cache):
    return reference(scene, *reference_files(scene, cache))


def export(args, *, prepare_fp32=False):
    shape = metric_shape(args.short_side, args.canvas_width)
    fp = ir_path(args.output, args.scene, args.short_side, "fp32", args.canvas_width)
    path = ir_path(args.output, args.scene, args.short_side, args.precision, args.canvas_width)
    if path.is_file() and path.with_suffix(".bin").is_file():
        print(f"Using {path}")
        return

    if args.precision == "int8" and prepare_fp32:
        if not args.calibration or not args.calibration.is_dir():
            raise ValueError("Creating a new INT8 model requires --calibration RGB_DIRECTORY")
        baseline = copy(args)
        baseline.precision = "fp32"
        export(baseline)

    import openvino as ov
    import torch

    torch.set_num_threads(args.threads)
    report = {}
    if args.precision == "fp32":
        model = fetch_reference(args.scene, args.cache)
        sample = torch.randn(1, 3, *shape, generator=torch.Generator().manual_seed(42))
        with torch.inference_mode():
            expected = model(sample).numpy()
            ir = ov.convert_model(model, example_input=sample, input=[tuple(sample.shape)])
            compiled = ov.Core().compile_model(
                ir,
                "CPU",
                {"INFERENCE_PRECISION_HINT": "f32", "INFERENCE_NUM_THREADS": args.threads},
            )
            actual = compiled(sample.numpy())[0]
        np.testing.assert_allclose(actual, expected, rtol=0.008, atol=0.01)
        report["reference_max_error_m"] = float(np.max(abs(actual - expected)))
    else:
        import nncf

        if not fp.exists() or not args.calibration:
            raise ValueError("INT8 requires the matching FP32 IR and --calibration RGB directory")
        paths = sorted(
            p
            for p in args.calibration.rglob("*")
            if p.suffix.lower() in (".png", ".jpg", ".jpeg", ".bmp")
        )
        if not paths:
            raise ValueError("No calibration images")

        def transform(p):
            img = cv2.imread(str(p))
            if img is None:
                raise ValueError(f"Cannot read {p}")
            return metric_input(cv2.cvtColor(img, cv2.COLOR_BGR2RGB), shape)[0]

        dataset = nncf.Dataset(paths, transform)
        ir = nncf.quantize(
            ov.Core().read_model(fp),
            dataset,
            subset_size=min(300, len(paths)),
            preset=nncf.QuantizationPreset.MIXED,
        )
        report["calibration_images"] = min(300, len(paths))
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        candidate = Path(tmp) / path.name
        ov.save_model(ir, candidate, compress_to_fp16=False)
        os.replace(candidate.with_suffix(".bin"), path.with_suffix(".bin"))
        os.replace(candidate, path)
    print(json.dumps(dict(path=str(path), **report)))


def prepare(args, *, prepare_fp32=False):
    args.cache.mkdir(parents=True, exist_ok=True)
    args.output.mkdir(parents=True, exist_ok=True)
    with (args.cache / ".prepare.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        export(args, prepare_fp32=prepare_fp32)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scene", choices=("indoor", "outdoor"), required=True)
    parser.add_argument("--short-side", type=int, default=266)
    parser.add_argument(
        "--canvas-width", type=int, default=0, help="network width, multiple of 14; 0 uses 16:9"
    )
    parser.add_argument("--precision", choices=("fp32", "int8"), default="fp32")
    parser.add_argument("--cache", type=Path, default=Path.home() / ".cache/depth_cam")
    parser.add_argument("--output", type=Path, default=Path.home() / ".cache/depth_cam/ir")
    parser.add_argument("--calibration", type=Path)
    parser.add_argument("--threads", type=int, default=4)
    prepare(parser.parse_args())


if __name__ == "__main__":
    main()
