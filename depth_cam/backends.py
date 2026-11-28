from contextlib import nullcontext
from dataclasses import replace
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np


class GraphRunner:
    """Replay a fixed-shape CUDA forward, with one graph per temporal cache slot."""

    def __init__(self, slots):
        self.slots = slots
        self.step = 0
        self.graphs = []
        self.input = None

    def run(self, frame, forward):
        import torch

        # The temporal cache needs a full window of genuine frames before capture.
        if self.step < max(3, self.slots):
            self.step += 1
            return forward(frame)
        slot = (self.step - max(3, self.slots)) % self.slots
        if self.input is None:
            self.input = torch.empty_like(frame)
        self.input.copy_(frame)
        if slot == len(self.graphs):
            graph = torch.cuda.CUDAGraph()
            with torch.cuda.graph(graph):
                output = forward(self.input)
            self.graphs.append((graph, output))
        graph, output = self.graphs[slot]
        graph.replay()
        self.step += 1
        return output


class DepthPro:
    def __init__(self, p):
        import torch
        from depth_pro_2.model import PRESETS, create_model_and_transforms

        config = PRESETS[p["depth_pro.model"]]
        config = replace(
            config,
            fov_checkpoint_uri=None,
            checkpoint_uri=p["depth_pro.weights"] or config.checkpoint_uri,
        )
        precision = {"fp32": torch.float32, "fp16": torch.float16, "bf16": torch.bfloat16}
        if p["depth_pro.precision"] not in precision:
            raise ValueError("depth_pro.precision must be fp32, fp16 or bf16")
        torch.set_num_threads(p["cpu_threads"])
        self.model, self.transform = create_model_and_transforms(
            config,
            device=p["depth_pro.device"],
            precision=precision[p["depth_pro.precision"]],
        )
        self.window = p["depth_pro.window"]
        self.max_side = p["depth_pro.max_side"]
        self.inference_context = (
            torch.inference_mode if p["depth_pro.device"] == "cpu" else nullcontext
        )
        self.use_graph = p.get("cuda_graph", False) and p["depth_pro.device"] == "cuda"
        if self.use_graph or p["depth_pro.device"] == "cpu":
            # At eval the rotary embedding depends only on the spatial grid. timm
            # otherwise rebuilds coordinates on every frame of the same size.
            rope = self.model.encoder.rope
            rope.get_embed = lru_cache(maxsize=1)(rope.get_embed)
        self.reset()

    def reset(self):
        self.stream = None
        self.runner = GraphRunner(self.window) if self.use_graph else None

    def predict(self, rgb, fx):
        import torch

        h, w = rgb.shape[:2]
        if 0 < self.max_side < max(w, h):
            scale = self.max_side / max(w, h)
            rgb = cv2.resize(
                rgb,
                (max(1, round(w * scale)), max(1, round(h * scale))),
                interpolation=cv2.INTER_AREA,
            )
        if self.stream is None:
            focal = fx * rgb.shape[1] / w
            if self.use_graph:
                focal = torch.tensor(focal, device="cuda", dtype=torch.float32)
            self.stream = self.model.stream(mode="unbuffered", window=self.window, f_px=focal)
        with self.inference_context():
            frame = self.transform(rgb)
            if self.runner is None:
                result = self.stream.step(frame)[0]["depth"]
            else:
                result = self.runner.run(frame, lambda f: self.stream.step(f)[0]["depth"])
        depth = result.float().cpu().numpy()
        return cv2.resize(depth, (w, h)) if depth.shape != (h, w) else depth


def metric_shape(short_side, canvas_width=0):
    if short_side < 14 or short_side % 14:
        raise ValueError("dav2.short_side must be a positive multiple of 14")
    if canvas_width < 0 or canvas_width % 14:
        raise ValueError("dav2.canvas_width must be zero or a positive multiple of 14")
    return short_side, canvas_width or 14 * round(short_side * 16 / 9 / 14)


def ir_path(directory, scene, short_side, precision, canvas_width=0):
    if scene not in ("indoor", "outdoor") or precision not in ("fp32", "int8"):
        raise ValueError("invalid dav2 scene or precision")
    h, w = metric_shape(short_side, canvas_width)
    return Path(directory).expanduser() / f"dav2-metric-{scene}-{h}x{w}-{precision}.xml"


MEAN = np.array([0.485, 0.456, 0.406], np.float32)
STD = np.array([0.229, 0.224, 0.225], np.float32)
RGB_NORMALIZATION = (np.arange(256, dtype=np.float32)[:, None, None] / 255 - MEAN) / STD


def metric_input(rgb, shape):
    h, w = rgb.shape[:2]
    oh, ow = shape
    scale = min(ow / w, oh / h)
    rw, rh = max(1, round(w * scale)), max(1, round(h * scale))
    x, y = (ow - rw) // 2, (oh - rh) // 2
    resized = cv2.resize(rgb, (rw, rh), interpolation=cv2.INTER_CUBIC)
    channels = cv2.LUT(resized, RGB_NORMALIZATION).transpose(2, 0, 1)
    if (rh, rw) == (oh, ow):
        tensor = np.ascontiguousarray(channels[None])
    else:
        tensor = np.zeros((1, 3, oh, ow), np.float32)
        tensor[0, :, y : y + rh, x : x + rw] = channels
    return tensor, (x, y, rw, rh)


class MetricSmall:
    def __init__(self, p):
        self.shape = metric_shape(p["dav2.short_side"], p["dav2.canvas_width"])
        self.device = p["dav2.device"]
        self.precision = p["dav2.precision"]
        if self.device == "cuda":
            import torch
            from .prepare import fetch_reference

            if self.precision not in ("fp16", "fp32"):
                raise ValueError("CUDA metric precision must be fp32 or fp16")
            torch.set_num_threads(p["cpu_threads"])
            cache = Path.home() / ".cache/depth_cam"
            cache.mkdir(parents=True, exist_ok=True)
            self.runner = GraphRunner(1) if p.get("cuda_graph", False) else None
            self.net = fetch_reference(p["dav2.scene"], cache).to("cuda")
            return
        if self.device != "cpu":
            raise ValueError("dav2.device must be cpu or cuda")
        import openvino as ov

        self.path = ir_path(
            p["dav2.model_dir"],
            p["dav2.scene"],
            p["dav2.short_side"],
            p["dav2.precision"],
            p["dav2.canvas_width"],
        )
        if not (self.path.is_file() and self.path.with_suffix(".bin").is_file()):
            raise FileNotFoundError(
                f"Missing OpenVINO XML/BIN pair for {self.path}. Run prepare_metric with "
                "the matching scene, short side, canvas width and precision, or copy both files."
            )
        compiled = ov.Core().compile_model(
            self.path,
            "CPU",
            {
                "PERFORMANCE_HINT": "LATENCY",
                "INFERENCE_NUM_THREADS": p["cpu_threads"],
                "NUM_STREAMS": "1",
                "INFERENCE_PRECISION_HINT": "f32",
            },
        )

        self.request = compiled.create_infer_request()

    def reset(self):
        pass

    def predict(self, rgb, fx):
        tensor, (x, y, w, h) = metric_input(rgb, self.shape)
        if self.device == "cuda":
            import torch

            with (
                torch.inference_mode(),
                torch.autocast("cuda", dtype=torch.float16, enabled=self.precision == "fp16"),
            ):
                frame = torch.from_numpy(tensor).to("cuda")
                value = self.net(frame) if self.runner is None else self.runner.run(frame, self.net)
                result = value.float().cpu().numpy()
        else:
            # resize below returns independent storage before the next request.
            result = self.request.infer(tensor, share_inputs=True, share_outputs=True)[0]
        depth = result[0, y : y + h, x : x + w]
        return cv2.resize(depth, (rgb.shape[1], rgb.shape[0]))
