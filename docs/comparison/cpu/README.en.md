# Dual-output 720p depth on CPU

[中文](README.md) · [Configuration and deployment](../../../README.md) · [JSON](measurements.json)

Ryzen 9 5900HX running WSL2 Ubuntu 24.04, ROS 2 Jazzy, PyTorch 2.15.0+cpu and OpenVINO 2026.4.1. The comparison uses four inference threads, local Cyclone DDS, raw 32FC1 and standard compressedDepth PNG. A separate depth-node process shares the host with the publisher and subscribers. Replay cycles 32 calibrated Astra Pro RGB frames at 1280×720 with sampling interval 1. Counts match unique source timestamps after warmup.

| Configuration | Source fps | Seconds | Paired fps | Pairs after drain / sent | Inference P50 / P95 ms | End-to-end P50 / P95 ms |
|---|---:|---:|---:|---:|---:|---:|
| Apple S 512 FP32 | 30 | 20 | 3.35 | 69 / 600 | 281.9 / 345.0 | 337.0 / 403.5 |
| DAV2 266 FP32 | 30 | 20 | 5.85 | 119 / 600 | 161.6 / 189.8 | 211.1 / 245.5 |
| Apple S 224 FP32 | 30 | 60 | 13.12 | 790 / 1800 | 68.5 / 86.2 | 150.6 / 178.4 |
| DAV2 140 FP32 | 30 | 60 | 18.33 | 1103 / 1800 | 47.0 / 64.9 | 130.3 / 159.0 |
| Apple S 224 FP32 | 10 | 60 | 10.00 | 600 / 600 | 59.0 / 72.5 | 88.3 / 109.1 |
| DAV2 140 FP32 | 10 | 60 | 9.98 | 600 / 600 | 43.6 / 65.7 | 72.3 / 107.5 |

Paired fps counts both deliveries inside the measurement window. Trailing frames can arrive during the drain. A 30 Hz source exercises overload and replaces the oldest waiting input. The separate 10 Hz run tests keeping up with the source. End-to-end latency spans RGB publish entry to the later of both callbacks. JSON includes one-second counts and maximum arrival gaps. Scheduler load and the camera driver affect results. Core Ultra 7 155H remains unmeasured.

## CPU throughput at default and full input resolution

The same 5900HX replayed calibrated 720p Astra RGB at 10 Hz with eight inference threads. Each run warmed up on four frames. A pair counts when both depth subscribers receive the same source timestamp inside the timing window. Depth Pro 2 S used a four-frame temporal window and DAV2 used the indoor weights. [Stage timings and one-second counts](fixed-resolution.json)

| Model, network input or canvas, precision | In-window pairs / sent | Paired fps | Inference P50 / P95 (ms) |
|---|---:|---:|---:|
| Depth Pro 2 S · 512×288 · FP32 | 117 / 300 | 3.90 | 244.6 / 294.2 |
| DAV2 · 476×266 · FP32 | 163 / 300 | 5.43 | 170.6 / 227.7 |
| DAV2 · 476×266 · INT8 | 165 / 300 | 5.50 | 167.8 / 229.4 |
| Depth Pro 2 S · 1280×720 · FP32 | 11 / 350 | 0.31 | 3176.8 / 3501.9 |
| DAV2 · 1288×728 · FP32 | 11 / 300 | 0.37 | 2613.4 / 2809.0 |

Every run received 1280×720 RGB and published both depth outputs at 1280×720. For Depth Pro 2, `depth_pro.max_side: 0` preserves the source dimensions. DAV2 requires multiples of 14. With `dav2.short_side: 728` and `dav2.canvas_width: 1288`, preprocessing enlarges RGB by about 0.6% and pads the vertical margins. Both models already exceed the single-worker budget of 100 ms/frame at their default network sizes. Full-resolution inference widens the gap. The 155H still needs an on-device CPU benchmark.

To reproduce the full-size runs, use the environment and Astra sequence in the reproduction section below.

```bash
ros2 run depth_cam prepare_metric --scene indoor --short-side 728 --canvas-width 1288
bench=(ros2 run depth_cam benchmark --sequence results/astra-720/astra.json --device cpu
       --cpu-threads 8 --hz 10 --warmup 4 --stages)
"${bench[@]}" --backend depth_pro_2 --window 4 --max-side 0 --seconds 35 --drain 14
"${bench[@]}" --backend dav2_metric --precision fp32 --short-side 728 --canvas-width 1288 --seconds 30 --drain 8
```

## Live Astra Pro input

| Model | RGB fps | Raw fps | PNG fps | Matched RGB/raw/PNG stamps after drain |
|---|---:|---:|---:|---:|
| Depth Pro 2 S | 31.59 | 11.40 | 11.40 | 342 / 948 |
| DAV2 | 31.43 | 16.13 | 16.13 | 484 / 943 |

The live camera used fast720 mode. A third process subscribed to RGB, raw and PNG with sensor-data QoS over a separate 30 s window for each model.

## Metric accuracy

| Dataset | Model | Default MAE (m) | Fast MAE (m) | Fast median absolute (m) | Fast mean signed (m) |
|---|---|---:|---:|---:|---:|
| TUM (96) | Depth Pro 2 S | 0.232 | 0.496 | 0.400 | +0.477 |
| TUM (96) | DAV2 Metric Small | 0.769 | 1.377 | 1.176 | +1.373 |
| KITTI (24) | Depth Pro 2 S | 2.683 | 4.918 | 2.203 | +0.545 |
| KITTI (24) | DAV2 Metric Small | 16.449 | 8.526 | 5.504 | -1.342 |
| ASTRA (32) | Depth Pro 2 S | 0.243 | 0.588 | 0.624 | +0.588 |
| ASTRA (32) | DAV2 Metric Small | 0.606 | 0.950 | 0.947 | +0.950 |

The default column uses the published FP32 results on the same images. Each run pools pixels valid in that run’s two predictions and reference, retaining metric scale. The network resolution changes while both outputs stay on the RGB grid. The Astra reference covers about 8.8% of all pixels. Positive bias on TUM and Astra shows the indoor distance penalty. Both DAV2 configurations in this table use an approximately 16:9 canvas and KITTI uses outdoor weights. A separate KITTI experiment used its native aspect ratio. [KITTI](../kitti-native/kitti-summary.json) · [TUM](tum-frames.csv) · [KITTI CSV](kitti-frames.csv) · [Astra CSV](astra-frames.csv)

An experimental same-size PyTorch dynamic INT8 conversion of all supported Linear layers produced TUM / KITTI / Astra MAE of 1.984 / 9.230 / 2.099 m. The shipped Apple fast profile uses FP32.

![Fast CPU predictions and signed errors on TUM frame 33](tum-fast-033.png)

[Same frame with default settings](../tum-033.png) · [Image credits](../ATTRIBUTION.md)

## Reproduction

```bash
# From the package root with Jazzy, CPU venv and workspace sourced
export OMP_NUM_THREADS=4 OPENBLAS_NUM_THREADS=1
export RMW_IMPLEMENTATION=rmw_cyclonedds_cpp ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST
export CYCLONEDDS_URI="file://$(pwd)/config/cyclone-loopback.xml"
ros2 run depth_cam prepare_metric --scene indoor --short-side 140
for model in depth_pro_2 dav2_metric; do
  for hz in 30 10; do
    ros2 run depth_cam benchmark --config config/cpu-10fps.yaml --backend "$model" --device cpu \
      --sequence results/astra-720/astra.json --hz "$hz" --seconds 60 --warmup 10 --drain 3 \
      --stages --json "results/$model-$hz.json"
  done
done
# Without a local RGB-D sequence, --image /path/to/your/rgb.png uses your own test image.
ros2 run depth_cam prepare_metric --scene outdoor --short-side 140
python scripts/compare_public.py results/astra-720/astra.json --dataset astra \
  --config config/cpu-10fps.yaml --stats-only --output results/fast-accuracy
```
