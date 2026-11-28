"""Measure both ROS outputs with an isolated publisher/subscriber and a real inference node."""

import argparse
import json
import os
import platform
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import cv2
import numpy as np
import rclpy
from ament_index_python.packages import get_package_prefix, get_package_share_path
from cv_bridge import CvBridge
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy
from sensor_msgs.msg import CameraInfo, CompressedImage, Image

from .backends import DepthPro, MetricSmall
from .node import defaults, read_params, stamp_ns


def configured_params(args, settings):
    params = defaults()
    params.update(read_params(args.config))
    params.update(settings)
    return params


def model_profile(args, settings, bgr):
    params = configured_params(args, settings)
    cv2.setNumThreads(1)
    model = {"depth_pro_2": DepthPro, "dav2_metric": MetricSmall}[params["backend"]](params)
    rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
    times = []
    for i in range(args.frames + args.warmup):
        start = time.perf_counter()
        z = model.predict(rgb, args.width * 0.85)
        duration = time.perf_counter() - start
        if i >= args.warmup:
            times.append(duration)
    if z.shape != rgb.shape[:2] or not np.isfinite(z).any():
        raise RuntimeError("invalid model output")
    return dict(
        mode="model",
        width=args.width,
        height=args.height,
        frames=args.frames,
        settings=settings,
        hz=len(times) / sum(times),
        latency_ms_p50_p95=np.percentile(np.array(times) * 1000, [50, 95]).tolist(),
    )


def run(args):
    ns = f"/depth_bench_{os.getpid()}"
    raw, zip_topic = ns + "/depth", ns + "/depth/compressedDepth"
    params = ["--params-file", str(args.config)]
    settings = dict(
        rgb_topic=ns + "/rgb",
        camera_info_topic=ns + "/info",
        depth_topic=raw,
        compressed_depth_topic=zip_topic,
        input_rectified="false" if args.sequence else "true",
        camera_info_reliable="true",
        camera_info_transient_local="true",
        input_transport=args.transport,
        input_reliable="true",
        sample_every_n=args.sample,
    )
    for k in (
        "backend",
        "depth_pro.window",
        "depth_pro.max_side",
        "dav2.short_side",
        "dav2.canvas_width",
        "dav2.scene",
        "cpu_threads",
        "input_queue_depth",
    ):
        v = getattr(args, k.split(".")[-1], None)
        if v is not None:
            settings[k] = v
    if args.cuda_graph:
        settings["cuda_graph"] = True
    if args.device or args.precision:
        if not args.backend:
            raise ValueError("Select --backend with --device or --precision")
        prefix = "depth_pro" if args.backend == "depth_pro_2" else "dav2"
        for key in ("device", "precision"):
            if getattr(args, key):
                settings[f"{prefix}.{key}"] = getattr(args, key)
    for k, v in settings.items():
        params.extend(["-p", f"{k}:={v}"])
    bridge = CvBridge()
    h, w = args.height, args.width
    if args.image:
        bgr = cv2.imread(str(args.image))
        if bgr is None:
            raise ValueError(f"Cannot read {args.image}")
        bgr = cv2.resize(bgr, (w, h))
    else:
        bgr = np.random.default_rng(42).integers(0, 256, (h, w, 3), np.uint8)
    if args.model_only and args.sequence:
        raise ValueError("--sequence requires ROS mode")
    if args.model_only:
        return model_profile(args, settings, bgr)
    config = configured_params(args, settings)

    def message(image):
        if args.transport == "raw":
            msg = bridge.cv2_to_imgmsg(image, encoding="bgr8")
        else:
            msg = CompressedImage(format="jpeg", data=cv2.imencode(".jpg", image)[1].tobytes())
        msg.header.frame_id = ns[1:]
        return msg

    rgb = message(bgr)
    frames = [rgb]
    fx = w * 0.85
    info = CameraInfo(
        width=w,
        height=h,
        k=[fx, 0.0, w / 2, 0.0, fx, h / 2, 0.0, 0.0, 1.0],
        p=[fx, 0.0, w / 2, 0.0, 0.0, fx, h / 2, 0.0, 0.0, 0.0, 1.0, 0.0],
    )
    info.header.frame_id = rgb.header.frame_id
    if args.sequence:
        entries = json.loads(args.sequence.read_text())
        frames = []
        for entry in entries:
            image = cv2.imread(str(args.sequence.parent / entry["rgb"]))
            if image is None or image.shape[:2] != (h, w):
                raise ValueError("Sequence frames must match --width and --height")
            if (entry["k"], entry.get("d", [])) != (entries[0]["k"], entries[0].get("d", [])):
                raise ValueError("Paced replay requires constant camera calibration")
            frames.append(message(image))
        if not frames:
            raise ValueError("Empty replay sequence")
        info.k = entries[0]["k"]
        info.d = entries[0].get("d", [])
        info.distortion_model = entries[0].get("distortion_model", "plumb_bob")
        info.p = np.column_stack((np.asarray(info.k).reshape(3, 3), np.zeros(3))).ravel().tolist()
    node = Node(ns[1:] + "_probe")
    pub = node.create_publisher(type(rgb), ns + "/rgb", 5)
    cal = node.create_publisher(
        CameraInfo,
        ns + "/info",
        QoSProfile(
            depth=1,
            reliability=ReliabilityPolicy.RELIABLE,
            durability=DurabilityPolicy.TRANSIENT_LOCAL,
        ),
    )
    starts, observed, errors = {}, {"raw": {}, "zip": {}}, []
    returns = {}
    trace_dir = tempfile.TemporaryDirectory()
    trace_path = Path(trace_dir.name) / "stages.jsonl"
    checks, comparisons = {}, []
    if args.verify_codec:
        observed["decoded"] = {}

    def receive(kind, msg):
        end = time.monotonic()
        key = stamp_ns(msg.header)
        if key not in starts:
            return
        seen = observed[kind]
        if key in seen or msg.header.frame_id != rgb.header.frame_id:
            errors.append(f"{kind}: duplicate stamp or incorrect frame_id")
        seen[key] = end
        if kind == "zip":
            if msg.format != "32FC1; compressedDepth png":
                errors.append(f"bad compressed format {msg.format}")
            return
        if (msg.encoding, msg.width, msg.height) != ("32FC1", w, h):
            errors.append(f"{kind}: wrong encoding or size")
            return
        if args.verify_codec:
            pair = checks.setdefault(key, {})
            pair[kind] = bridge.imgmsg_to_cv2(msg)
            if len(pair) == 2:
                original, decoded = pair["raw"], pair["decoded"]
                # Use exactly the codec's representable interval and truncation bound.
                q = config["compression.quantization"]
                max_m = config["compression.max_m"]
                a = q * (q + 1)
                b = 1 - a / max_m
                with np.errstate(divide="ignore", invalid="ignore", over="ignore"):
                    code = a / original + b
                    valid = (original > 0) & (original < max_m) & (code < 65536)
                    expected = a / (np.floor(code[valid]) - b)
                if not np.array_equal(np.isfinite(decoded), valid):
                    errors.append("decoded validity differs")
                elif valid.any():
                    if not np.allclose(decoded[valid], expected, atol=0.002, rtol=0.0001):
                        errors.append("decoded values exceed inverse-depth quantization error")
                    comparisons.append(float(np.max(np.abs(decoded[valid] - original[valid]))))
                del checks[key]

    for kind, cls, topic in [
        ("raw", Image, raw),
        ("zip", CompressedImage, zip_topic),
        ("decoded", Image, ns + "/decoded"),
    ]:
        if kind in observed:
            node.create_subscription(cls, topic, lambda m, k=kind: receive(k, m), 5)
    processes = []

    def spin_until(condition, timeout):
        deadline = time.monotonic() + timeout
        while not condition() and time.monotonic() < deadline:
            if any(p.poll() is not None for p in processes):
                raise RuntimeError("benchmark child process exited")
            rclpy.spin_once(node, timeout_sec=min(0.02, max(0, deadline - time.monotonic())))
        return condition()

    def send():
        rgb = frames[len(starts) % len(frames)]
        rgb.header.stamp = node.get_clock().now().to_msg()
        key = stamp_ns(rgb.header)
        starts[key] = time.monotonic()
        pub.publish(rgb)
        returns[key] = time.monotonic()
        return key

    try:
        processes.append(
            subprocess.Popen(
                [sys.executable, "-P", "-m", "depth_cam.node", "--ros-args", *params],
                stdout=sys.stderr,
                env={
                    **os.environ,
                    **({"DEPTH_CAM_STAGE_TRACE": str(trace_path)} if args.stages else {}),
                },
            )
        )
        if args.verify_codec:
            repub = Path(get_package_prefix("image_transport")) / "lib/image_transport/republish"
            processes.append(
                subprocess.Popen(
                    [
                        str(repub),
                        "--ros-args",
                        "-p",
                        "in_transport:=compressedDepth",
                        "-p",
                        "out_transport:=raw",
                        "-r",
                        f"in/compressedDepth:={zip_topic}",
                        "-r",
                        f"out:={ns}/decoded",
                    ],
                    stdout=sys.stderr,
                )
            )
        if not spin_until(
            lambda: (
                pub.get_subscription_count() > 0
                and cal.get_subscription_count() > 0
                and node.count_publishers(raw) > 0
                and node.count_publishers(zip_topic) > 0
                and (not args.verify_codec or node.count_subscribers(zip_topic) >= 2)
            ),
            180,
        ):
            raise TimeoutError("ROS discovery timed out")
        cal.publish(info)
        spin_until(lambda: False, 0.25)
        # Finish a complete sampling period so measured frames start on a selected index.
        for _ in range(args.warmup):
            key = send()
            if not spin_until(lambda: all(key in seen for seen in observed.values()), 60):
                raise TimeoutError("warmup output timed out")
            for _ in range(args.sample - 1):
                send()
                spin_until(lambda: False, 0.02)
        for seen in observed.values():
            seen.clear()
        starts.clear()
        begin = time.monotonic()
        paced = args.hz > 0
        count = round(args.hz * args.seconds) if paced else args.frames
        for i in range(count):
            if paced:
                spin_until(
                    lambda: time.monotonic() >= begin + i / args.hz,
                    max(0, begin + i / args.hz - time.monotonic()),
                )
            key = send()
            if not paced and i % args.sample == 0:
                if not spin_until(lambda: all(key in seen for seen in observed.values()), 60):
                    raise TimeoutError(f"no output for selected frame {i + 1}")
            elif not paced:
                spin_until(lambda: False, 0.005)
        if paced:
            spin_until(lambda: False, max(0, begin + args.seconds - time.monotonic()))
        end = time.monotonic()
        spin_until(lambda: False, args.drain)
        common = set.intersection(*(set(v) for v in observed.values()))
        if not paced:
            wanted = set(list(starts)[:: args.sample])
            if any(set(v) != wanted for v in observed.values()):
                errors.append("unexpected sampled output timestamps")
        latency = [1000 * (max(v[k] for v in observed.values()) - starts[k]) for k in common]
        if not latency or errors:
            raise RuntimeError(f"verification failed: {errors[:3]}, pairs={len(common)}")
        result = dict(
            platform=platform.platform(),
            rmw=rclpy.get_rmw_implementation_identifier(),
            width=w,
            height=h,
            config=str(args.config),
            settings=settings,
            source_frames=len(frames),
            frames_sent=count,
            seconds=end - begin,
            requested_hz=args.hz,
            received={k: len(v) for k, v in observed.items()},
            paired_after_drain=len(common),
            pairs_in_window=sum(all(v[k] <= end for v in observed.values()) for k in common),
            latency_ms_p50_p95=np.percentile(latency, [50, 95]).tolist(),
        )
        result["paired_hz"] = result["pairs_in_window"] / result["seconds"]
        if args.stages:
            rows = [json.loads(line) for line in trace_path.read_text().splitlines()]
            samples = {}
            sizes = []
            result["node_published"] = sum(r["stamp"] in starts for r in rows)
            for row in rows:
                k = row["stamp"]
                if k not in common:
                    continue
                row.update(
                    send=starts[k],
                    send_return=returns[k],
                    raw_rx=observed["raw"][k],
                    zip_rx=observed["zip"][k],
                )
                sizes.append(row["zip_bytes"])
                for name, a, b in (
                    ("rgb_publish", "send", "send_return"),
                    ("rgb_delivery", "send", "arrival"),
                    ("input_queue", "arrival", "work"),
                    ("rgb_prepare", "work", "infer"),
                    ("predict", "infer", "restore"),
                    ("restore_pack_raw", "dequeue" if "dequeue" in row else "restore", "quantize"),
                    ("output_queue", "enqueue", "dequeue"),
                    ("quantize", "quantize", "encode"),
                    ("png_pack", "encode", "encoded" if "encoded" in row else "raw_publish"),
                    ("publish_queue", "encoded", "raw_publish"),
                    ("raw_publish", "raw_publish", "raw_return"),
                    ("zip_publish", "zip_publish", "zip_return"),
                    ("raw_delivery", "raw_publish", "raw_rx"),
                    ("zip_delivery", "zip_publish", "zip_rx"),
                ):
                    if a in row and b in row:
                        samples.setdefault(name, []).append((row[b] - row[a]) * 1000)
            if args.trace:
                by_stamp = {r["stamp"]: r for r in rows}
                args.trace.parent.mkdir(parents=True, exist_ok=True)
                with args.trace.open("w") as trace:
                    for k, sent in starts.items():
                        frame = dict(
                            by_stamp.get(k, {}), stamp=k, send=sent, send_return=returns[k]
                        )
                        frame.update({kind + "_rx": seen.get(k) for kind, seen in observed.items()})
                        trace.write(json.dumps(frame) + "\n")
            result["stage_frames"] = len(sizes)
            result["stage_ms_p50_p95"] = {
                name: np.percentile(v, [50, 95]).tolist() for name, v in samples.items()
            }
            result["mean_compressed_bytes"] = float(np.mean(sizes))
            for kind, seen in observed.items():
                rx = np.sort(list(seen.values()))
                result[kind + "_in_window"] = int(np.sum(rx <= end))
                result[kind + "_interval_ms_p50_p95_max"] = (
                    np.percentile(np.diff(rx) * 1000, [50, 95, 100]).tolist() if len(rx) > 1 else []
                )
                result[kind + "_per_second"] = [
                    int(np.sum((rx >= begin + i) & (rx < begin + i + 1)))
                    for i in range(int(end - begin))
                ]
        if comparisons:
            result["max_codec_difference_m"] = max(comparisons)
        return result
    finally:
        for process in processes:
            if process.poll() is None:
                process.send_signal(signal.SIGINT)
        for process in processes:
            try:
                process.wait(timeout=15)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
        node.destroy_node()
        trace_dir.cleanup()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--config", type=Path, default=get_package_share_path("depth_cam") / "config/depth.yaml"
    )
    parser.add_argument("--backend", choices=["depth_pro_2", "dav2_metric"])
    parser.add_argument("--transport", choices=["raw", "compressed"], default="raw")
    parser.add_argument("--width", type=int, default=1280)
    parser.add_argument("--height", type=int, default=720)
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--image", type=Path)
    source.add_argument(
        "--sequence",
        type=Path,
        help="Preload and cycle calibrated RGB frames from a comparison manifest",
    )
    parser.add_argument(
        "--hz", type=float, default=30, help="0 measures stop-and-wait round-trip throughput"
    )
    parser.add_argument("--seconds", type=float, default=60)
    parser.add_argument("--frames", type=int, default=40)
    parser.add_argument("--sample", type=int, default=1)
    parser.add_argument("--warmup", type=int, default=5)
    parser.add_argument("--drain", type=float, default=3)
    parser.add_argument("--window", type=int)
    parser.add_argument("--max-side", type=int)
    parser.add_argument("--short-side", type=int)
    parser.add_argument("--canvas-width", type=int)
    parser.add_argument("--scene", choices=["indoor", "outdoor"])
    parser.add_argument("--precision", choices=["fp32", "int8", "fp16", "bf16"])
    parser.add_argument("--device", choices=["cpu", "cuda"])
    parser.add_argument("--input-queue-depth", type=int)
    parser.add_argument("--cpu-threads", type=int)
    parser.add_argument("--cuda-graph", action="store_true")
    parser.add_argument(
        "--stages",
        action="store_true",
        help="join per-frame monotonic timestamps across both ROS processes",
    )
    parser.add_argument(
        "--trace",
        type=Path,
        help="Save joined per-input monotonic timings as JSON Lines (includes unpaired inputs)",
    )
    parser.add_argument("--verify-codec", action="store_true")
    parser.add_argument("--json", type=Path)
    parser.add_argument(
        "--model-only",
        action="store_true",
        help="time the backend including resize and transfer back to host memory",
    )
    args = parser.parse_args()
    args.stages = args.stages or args.trace is not None
    if args.seconds <= 0 or args.drain < 0:
        parser.error("--seconds must be positive and --drain nonnegative")
    if min(args.sample, args.warmup, args.frames, args.width, args.height) < 1 or args.hz < 0:
        parser.error("invalid benchmark settings")
    rclpy.init(args=[])
    try:
        result = json.dumps(run(args), indent=2)
        print(result)
        if args.json:
            args.json.parent.mkdir(parents=True, exist_ok=True)
            args.json.write_text(result + "\n")
    finally:
        rclpy.try_shutdown()


if __name__ == "__main__":
    main()
