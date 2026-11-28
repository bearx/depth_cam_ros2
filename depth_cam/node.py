import threading
import queue
import json
import os
from time import monotonic
from collections import Counter, deque

import cv2
import numpy as np
import rclpy
import yaml
from ament_index_python.packages import get_package_share_path
from cv_bridge import CvBridge
from rcl_interfaces.msg import ParameterDescriptor
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy, qos_profile_sensor_data
from sensor_msgs.msg import CameraInfo, CompressedImage, Image

from .backends import DepthPro, MetricSmall
from .codec import compress_depth
from .geometry import Geometry, Intrinsics


def read_params(path):
    with path.open() as file:
        config = yaml.safe_load(file)["depth_cam"]["ros__parameters"]
    out = {}
    for name, value in config.items():
        if isinstance(value, dict):
            out.update({f"{name}.{k}": v for k, v in value.items()})
        else:
            out[name] = value
    return out


def defaults():
    return read_params(get_package_share_path("depth_cam") / "config" / "depth.yaml")


def stamp_ns(header):
    return header.stamp.sec * 1_000_000_000 + header.stamp.nanosec


class DepthNode(Node):
    def __init__(self):
        super().__init__("depth_cam")
        descriptor = ParameterDescriptor(read_only=True)
        self.p = {k: self.declare_parameter(k, v, descriptor).value for k, v in defaults().items()}
        p = self.p
        if (
            min(
                p["input_queue_depth"], p["sample_every_n"], p["cpu_threads"], p["depth_pro.window"]
            )
            < 1
        ):
            raise ValueError("sampling, threads and window must be >= 1")
        if (
            not 0 <= p["compression.png_level"] <= 9
            or p["depth_pro.max_side"] < 0
            or not 0 < p["compression.max_m"] <= 1e6
            or not 0 < p["compression.quantization"] <= 1e4
        ):
            raise ValueError("invalid depth resize or compression settings")
        msg_type = {"raw": Image, "compressed": CompressedImage}[p["input_transport"]]
        topics = [
            self.resolve_topic_name(p[k])
            for k in ("rgb_topic", "camera_info_topic", "depth_topic", "compressed_depth_topic")
        ]
        if len(set(topics)) != len(topics):
            raise ValueError("input and output topics must be distinct")
        cv2.setNumThreads(1)
        self.backend = {"depth_pro_2": DepthPro, "dav2_metric": MetricSmall}[p["backend"]](p)
        self.bridge = CvBridge()
        self.geometry = None
        self.last_stamp = None
        self.infos = deque(maxlen=32)
        self.counts = Counter()
        self.condition = threading.Condition()
        self.pending = deque(maxlen=p["input_queue_depth"])
        self.stopping = False
        trace_file = os.environ.get("DEPTH_CAM_STAGE_TRACE")
        self.trace = open(trace_file, "w", buffering=1) if trace_file else None
        output_qos = QoSProfile(
            depth=max(2, p["input_queue_depth"]), reliability=ReliabilityPolicy.RELIABLE
        )
        self.raw_pub = self.create_publisher(Image, topics[2], output_qos)
        self.zip_pub = self.create_publisher(CompressedImage, topics[3], output_qos)
        info_qos = QoSProfile(
            depth=5,
            reliability=ReliabilityPolicy.RELIABLE
            if p["camera_info_reliable"]
            else ReliabilityPolicy.BEST_EFFORT,
            durability=DurabilityPolicy.TRANSIENT_LOCAL
            if p["camera_info_transient_local"]
            else DurabilityPolicy.VOLATILE,
        )
        self.create_subscription(CameraInfo, topics[1], self.on_info, info_qos)
        input_qos = (
            QoSProfile(depth=max(2, p["input_queue_depth"]), reliability=ReliabilityPolicy.RELIABLE)
            if p["input_reliable"]
            else qos_profile_sensor_data
        )
        self.create_subscription(msg_type, topics[0], self.on_rgb, input_qos)
        self.create_timer(5, self.log_stats)
        self.worker = threading.Thread(target=self.work, name="depth-inference")
        self.outputs = queue.Queue(maxsize=1)
        self.messages = queue.Queue(maxsize=1)
        self.codec_worker = threading.Thread(target=self.encode_loop, name="depth-encode")
        self.publisher_worker = threading.Thread(target=self.publish_loop, name="depth-publish")
        self.codec_worker.start()
        self.publisher_worker.start()
        self.worker.start()
        self.get_logger().info(f"Ready: {p['backend']}, {topics[0]} -> {topics[2:]}")

    def log_stats(self):
        with self.condition:
            counts = dict(self.counts)
        self.get_logger().info(f"Frame counters: {counts}")

    def on_info(self, msg):
        try:
            camera = Intrinsics.from_info(msg, self.p["input_rectified"])
        except ValueError as error:
            self.get_logger().warning(str(error), throttle_duration_sec=5)
            camera = None
        self.infos.append((stamp_ns(msg.header), msg.header.frame_id, camera))

    def on_rgb(self, msg):
        arrival = monotonic()
        with self.condition:
            self.counts["received"] += 1
            if (self.counts["received"] - 1) % self.p["sample_every_n"]:
                self.counts["sampled_out"] += 1
                return
            t = stamp_ns(msg.header)
            candidates = (
                (s, c)
                for s, frame, c in reversed(self.infos)
                if frame == msg.header.frame_id and (s == 0 or s <= t)
            )
            _, camera = max(candidates, key=lambda item: item[0], default=(0, None))
            if camera is None:
                self.counts["no_camera_info"] += 1
                self.get_logger().warning(
                    "Waiting for matching CameraInfo", throttle_duration_sec=5
                )
                return
            if len(self.pending) == self.pending.maxlen:
                self.counts["overwritten"] += 1
            self.pending.append((msg, camera, arrival))
            self.condition.notify()

    def work(self):
        while True:
            with self.condition:
                self.condition.wait_for(lambda: self.pending or self.stopping)
                if self.stopping:
                    return
                msg, camera, arrival = self.pending.popleft()
            try:
                self.process(msg, camera, arrival)
                continue
            except Exception as error:
                self.backend.reset()
                self.get_logger().error(f"Frame failed: {error}", throttle_duration_sec=3)
                status = "failed"
            with self.condition:
                self.counts[status] += 1

    def process(self, msg, camera, arrival):
        times = {"arrival": arrival, "work": monotonic()} if self.trace else None
        if isinstance(msg, Image):
            if msg.encoding in ("bgr8", "rgb8"):
                if msg.step < msg.width * 3 or len(msg.data) < msg.height * msg.step:
                    raise ValueError("invalid RGB stride or buffer length")
                rgb = np.ndarray(
                    (msg.height, msg.width, 3), np.uint8, buffer=msg.data, strides=(msg.step, 3, 1)
                )
                if msg.encoding == "bgr8":
                    rgb = cv2.cvtColor(rgb, cv2.COLOR_BGR2RGB)
                else:
                    rgb = np.ascontiguousarray(rgb)
            else:
                rgb = self.bridge.imgmsg_to_cv2(msg, desired_encoding="rgb8")
        else:
            if "compressedDepth" in msg.format:
                raise ValueError("expected compressed RGB")
            bgr = cv2.imdecode(np.frombuffer(msg.data, np.uint8), cv2.IMREAD_COLOR)
            if bgr is None:
                raise ValueError("invalid compressed RGB")
            rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
        if rgb.shape[:2] != (camera.height, camera.width):
            raise ValueError(
                f"RGB {rgb.shape[:2]} and CameraInfo {(camera.height, camera.width)} differ"
            )
        t = stamp_ns(msg.header)
        if self.geometry is None or self.geometry.camera != camera:
            self.geometry = Geometry(camera)
            self.backend.reset()
        elif self.last_stamp is not None and t < self.last_stamp:
            self.backend.reset()
        self.last_stamp = t
        rgb = self.geometry.rectify(rgb)
        if times is not None:
            times["infer"] = monotonic()
        depth = self.backend.predict(rgb, camera.k[0])
        if times is not None:
            times["restore"] = monotonic()
        if times is not None:
            times["enqueue"] = monotonic()
        self.outputs.put((msg.header, self.geometry, depth, times))

    def encode_loop(self):
        while True:
            item = self.outputs.get()
            if item is None:
                return
            try:
                self.encode_depth(*item)
                continue
            except Exception as error:
                self.get_logger().error(f"Output failed: {error}", throttle_duration_sec=3)
                status = "failed"
            with self.condition:
                self.counts[status] += 1

    def encode_depth(self, header, geometry, depth, times):
        if times is not None:
            times["dequeue"] = monotonic()
        z = np.ascontiguousarray(geometry.restore(depth), dtype=np.float32)
        z[(z <= 0) | ~np.isfinite(z)] = np.nan
        raw = Image(
            header=header,
            width=z.shape[1],
            height=z.shape[0],
            step=z.strides[0],
            encoding="32FC1",
            is_bigendian=int(not np.little_endian),
        )
        raw.data.frombytes(memoryview(z).cast("B"))
        if times is not None:
            times["quantize"] = monotonic()
        packed = compress_depth(
            z,
            self.p["compression.max_m"],
            self.p["compression.quantization"],
            self.p["compression.png_level"],
            times,
        )
        compressed = CompressedImage(header=header, format="32FC1; compressedDepth png")
        compressed.data.frombytes(packed)
        if times is not None:
            times["encoded"] = monotonic()
        self.messages.put((raw, compressed, times))

    def publish_loop(self):
        while True:
            item = self.messages.get()
            if item is None:
                return
            if not self.context.ok():
                continue
            try:
                self.publish_pair(*item)
                status = "published_pairs"
            except Exception as error:
                if not self.context.ok():
                    continue
                self.get_logger().error(f"Publish failed: {error}", throttle_duration_sec=3)
                status = "failed"
            with self.condition:
                self.counts[status] += 1

    def publish_pair(self, raw, compressed, times):
        if times is not None:
            times["raw_publish"] = monotonic()
        self.raw_pub.publish(raw)
        if times is not None:
            times["raw_return"] = monotonic()
            times["zip_publish"] = monotonic()
        self.zip_pub.publish(compressed)
        if times is not None:
            times.update(
                zip_return=monotonic(), stamp=stamp_ns(raw.header), zip_bytes=len(compressed.data)
            )
            self.trace.write(json.dumps(times) + "\n")

    def destroy_node(self):
        with self.condition:
            self.stopping = True
            self.condition.notify()
        self.worker.join()
        self.outputs.put(None)
        self.codec_worker.join()
        self.messages.put(None)
        self.publisher_worker.join()
        if self.trace:
            self.trace.close()
        return super().destroy_node()


def main(args=None):
    rclpy.init(args=args)
    node = None
    try:
        node = DepthNode()
        rclpy.spin(node)
    except (KeyboardInterrupt, ExternalShutdownException):
        pass
    finally:
        if node is not None:
            node.destroy_node()
        rclpy.try_shutdown()


if __name__ == "__main__":
    main()
