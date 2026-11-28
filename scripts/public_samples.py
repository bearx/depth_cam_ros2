#!/usr/bin/env python3
"""Prepare deterministic TUM RGB-D video and KITTI validation subsets. No model required."""

import argparse
import bisect
import json
import tarfile
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.request import urlretrieve

import fsspec
import numpy as np

TUM = "rgbd_dataset_freiburg1_desk"
TUM_URL = f"https://cvg.cit.tum.de/rgbd/dataset/freiburg1/{TUM}.tgz"
KITTI_URL = "https://s3.eu-central-1.amazonaws.com/avg-kitti/data_depth_selection.zip"
BASE = "depth_selection/val_selection_cropped/"


def timestamps(path):
    return sorted(
        (float(line.split()[0]), line.split()[1])
        for line in path.read_text().splitlines()
        if line.strip() and not line.startswith("#")
    )


def tum(root):
    archive = root / (TUM + ".tgz")
    if not archive.exists():
        temporary = archive.with_suffix(".download")
        urlretrieve(TUM_URL, temporary)
        temporary.replace(archive)
    with tarfile.open(archive) as tar:
        for member in tar:
            chunks = Path(member.name).parts
            if (
                member.isfile()
                and chunks[0] == TUM
                and ".." not in chunks
                and (
                    chunks[1:] in (("rgb.txt",), ("depth.txt",))
                    or len(chunks) == 3
                    and chunks[1] in ("rgb", "depth")
                )
            ):
                target = root / member.name
                if not target.is_file() or target.stat().st_size != member.size:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(tar.extractfile(member).read())
    rgb = timestamps(root / TUM / "rgb.txt")
    depth = timestamps(root / TUM / "depth.txt")
    times = [t for t, _ in depth]
    # One-to-one nearest-depth associations in chronological order within 20 ms.
    previous = -1
    pairs = []
    for ts, path in rgb:
        at = bisect.bisect_left(times, ts)
        candidates = [i for i in (at - 1, at) if previous < i < len(depth)]
        if not candidates:
            continue
        best = min(candidates, key=lambda i: abs(times[i] - ts))
        if abs(times[best] - ts) <= 0.020:
            previous = best
            pairs.append(
                dict(
                    rgb=TUM + "/" + path,
                    depth=TUM + "/" + depth[best][1],
                    timestamp=ts,
                    depth_timestamp=times[best],
                    sequence=TUM,
                    meters_per_unit=0.0002,
                    k=[517.3, 0, 318.6, 0, 516.5, 255.3, 0, 0, 1],
                    d=[0.2624, -0.9531, -0.0054, 0.0026, 1.1633],
                )
            )
    start = len(pairs) // 3
    return pairs[start : start + 96]


def kitti(root):
    def remote():
        return fsspec.open(KITTI_URL, "rb", block_size=512 * 1024).open()

    with remote() as stream, zipfile.ZipFile(stream) as archive:
        names = sorted(
            Path(n).name
            for n in archive.namelist()
            if n.startswith(BASE + "image/") and n.endswith(".png")
        )
    chosen = [names[i] for i in np.linspace(0, len(names) - 1, 24, dtype=int)]

    def fetch_chunk(chunk):
        records = []
        with remote() as stream, zipfile.ZipFile(stream) as archive:
            for name in chunk:
                gt = name.replace("_sync_image_", "_sync_groundtruth_depth_")
                files = [
                    "image/" + name,
                    "groundtruth_depth/" + gt,
                    "intrinsics/" + name[:-4] + ".txt",
                ]
                for item in files:
                    path = root / "kitti" / item
                    path.parent.mkdir(parents=True, exist_ok=True)
                    if (
                        not path.exists()
                        or path.stat().st_size != archive.getinfo(BASE + item).file_size
                    ):
                        temporary = path.with_suffix(".partial")
                        temporary.write_bytes(archive.read(BASE + item))
                        temporary.replace(path)
                records.append(
                    dict(
                        rgb="kitti/" + files[0],
                        depth="kitti/" + files[1],
                        meters_per_unit=1 / 256,
                        k=np.loadtxt(root / "kitti" / files[2]).flatten().tolist(),
                    )
                )
        return records

    with ThreadPoolExecutor(max_workers=4) as pool:
        groups = pool.map(fetch_chunk, [chosen[i::4] for i in range(4)])
        return sorted((r for group in groups for r in group), key=lambda r: r["rgb"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    parser.add_argument("--dataset", choices=("tum", "kitti", "both"), default="both")
    args = parser.parse_args()
    args.destination.mkdir(parents=True, exist_ok=True)
    for name, make in [("tum", tum), ("kitti", kitti)]:
        if args.dataset in (name, "both"):
            records = make(args.destination)
            path = args.destination / f"{name}.json"
            path.write_text(json.dumps(records, indent=2) + "\n")
            print(path, len(records), flush=True)
