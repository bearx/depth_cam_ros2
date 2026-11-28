# Monocular depth comparison

[中文](REPORT.zh-CN.md) · [Installation and configuration](../../README.md) · [Dataset and media credits](ATTRIBUTION.md)

See the [Astra Pro RGB-D comparison](astra/README.md) and [720p ROS stage measurements](pipeline/README.en.md) for the camera test and optimized pipeline. The historical CPU/GPU throughput measurements below describe the serial implementation.

**Depth Pro 2 S had the lower metric error on both public subsets.** Its median absolute error was 0.178 m indoors and 1.098 m outdoors. DAV2 at short side 266 reached 0.741 m and 14.057 m, respectively, with substantial outdoor overestimation. Lower DAV2 resolutions more than doubled local CPU throughput, with a measurable trade-off in metric scale.

## Reading the figures

The top row shows RGB, Depth Pro 2 S and DAV2 predictions. The bottom row shows registered sensor depth and the two signed error maps. **Blue is too near, red too far, white is close to zero, and gray marks missing evidence.** Both models share a fixed scale throughout each dataset. Color saturates at ±1 m indoors and ±10 m outdoors. Statistics retain the full error beyond these limits.

![TUM Freiburg 1 desk, frame 33](tum-033.png)

[96-frame error video (H.264 MP4)](tum-errors.mp4) · [Indoor frame 65](tum-065.png) · [Per-frame measurements](tum-frames.csv)

![KITTI cropped validation, sample 9](kitti-009.png)

[Outdoor sample 17](kitti-017.png) · [Outdoor per-frame measurements](kitti-frames.csv)

## Protocol

- **TUM RGB-D Freiburg 1 desk**. Associate the nearest unused depth timestamp in chronological order within 20 ms. Start one-third of the way through the paired sequence and take 96 consecutive pairs. The maximum time difference was 19.94 ms. Images are 640×480. Divide depth PNG values by 5000 for meters and score positive references up to 10 m. Use the Freiburg 1 RGB calibration and map predictions back to the original registered grid. Depth Pro 2 retains its temporal state. The video plays at the mean source cadence of 28.79 Hz. [Format and calibration](https://cvg.cit.tum.de/data/datasets/rgbd-dataset/file_formats) · [Frame manifest](tum-manifest.json)
- **KITTI cropped validation**. Sort the 1000 sample names and select 24 evenly spaced indices including both endpoints. Images are 1216×352. Use each supplied intrinsic matrix, divide PNG values by 256 for meters, and score positive references up to 80 m. Reset the model between independent samples. LiDAR-derived references cover part of the image. [Dataset](https://www.cvlibs.net/datasets/kitti/eval_depth.php?benchmark=depth_prediction) · [Sample manifest](kitti-manifest.json)
- The primary comparison uses FP32. Depth Pro 2 S runs at longest side 512 with a four-frame window. DAV2 Metric Small uses a 476×266 canvas and the indoor Hypersim or outdoor Virtual KITTI weights. Score both models on the same positive finite predictions and valid references, at their native metric scale. The pooled sample contains 20,857,139 pixels on TUM and 1,739,092 of 1,739,368 valid references on KITTI (99.984%). Signed error is predicted Z minus measured Z.

### Absolute error in meters

| Dataset | Model | Min | Max | Mean (MAE) | Median | P95 | RMSE | AbsRel |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| TUM | Depth Pro 2 S | 0 | 2.815 | 0.232 | 0.178 | 0.601 | 0.298 | 26.63% |
| TUM | DAV2 Metric Small | 0 | 3.553 | 0.769 | 0.741 | 1.273 | 0.816 | 90.04% |
| KITTI | Depth Pro 2 S | 9.54e-7 | 4272.083 | 2.683 | 1.098 | 10.699 | 8.303 | 13.90% |
| KITTI | DAV2 Metric Small | 1.34e-4 | 56.651 | 16.449 | 14.057 | 34.058 | 18.526 | 121.62% |

### Signed error in meters

| Dataset | Model | Minimum | Maximum | Mean bias | Median bias |
|---|---|---:|---:|---:|---:|
| TUM | Depth Pro 2 S | -1.548 | 2.815 | 0.203 | 0.172 |
| TUM | DAV2 Metric Small | -1.120 | 3.553 | 0.759 | 0.740 |
| KITTI | Depth Pro 2 S | -58.917 | 4272.083 | -0.986 | -0.541 |
| KITTI | DAV2 Metric Small | -32.997 | 56.651 | 16.325 | 14.033 |

The largest KITTI error was reproduced at pixel (431, 125) of sample 22. The sensor measured 15.512 m and Depth Pro 2 S predicted 4287.595 m. The raw maximum is retained. The same model's 95th-percentile absolute error was 10.699 m. These figures describe the sampled scenes. [Outlier record](kitti-outlier.json) · [TUM statistics](tum-summary.json) · [KITTI statistics](kitti-summary.json)

## CPU and GPU measurements

The test machine had an AMD Ryzen 9 5900HX and NVIDIA GeForce RTX 3080 Laptop 16 GB, driver 572.83. ROS 2 Jazzy ran under WSL2 Ubuntu 24.04 with local CycloneDDS transport. CPU inference used four threads, PyTorch 2.15.0+cpu for Apple and OpenVINO 2026.4.1 for DAV2. CUDA used PyTorch 2.11.0+cu128. Desktop workloads remained active. Apple sizes below are **longest side** and DAV2 sizes are **canvas height**.

| Device | Model and network size | Precision | Model Hz | Paired round-trip Hz | Paired Hz at 30 Hz input | Arrival P50 / P95 (ms) |
|---|---|---|---:|---:|---:|---:|
| CPU | Depth Pro 2 S · 512 | FP32 | 2.60 | 1.96 | 1.85 | 525 / 912 |
| CPU | DAV2 · 266 | FP32 | 4.80 | 3.26 | 2.68 | 360 / 745 |
| CPU | DAV2 · 266 | INT8 | 5.23 | 3.28 | 2.82 | 383 / 552 |
| CPU | DAV2 · 196 | FP32 | 9.94 | 4.83 | — | — |
| CPU | DAV2 · 140 | FP32 | 15.84 | 8.31 | 8.05 | 158 / 210 |
| GPU | Depth Pro 2 S · 512 | FP32 | 41.97 | 8.58 | — | — |
| GPU | Depth Pro 2 S · 512 | FP16 | 35.68 | 10.34 | 10.07 | 132 / 185 |
| GPU | DAV2 · 266 | FP32 | 43.10 | 10.53 | — | — |
| GPU | DAV2 · 266 | FP16 | 34.57 | 11.59 | 12.35 | 118 / 166 |

The columns are separate runs. Model throughput includes preprocessing, inference, host readback and restoring the 720p output. The round-trip probe waits for both topics before sending the next frame. Paced tests replayed 1800 copies of the same 1280×720 raw RGB image with distinct timestamps over 60 seconds, sampling N=1. They used rectified input and reliable delivery. Only pairs received within the measurement window count toward output rate. New frames replace pending work under load. Arrival latency starts before publishing RGB and ends when the last output arrives. Official decoding is exercised in a separate interoperability test. The timing image was a local Astra capture. PNG cost can change with image content. [Machine-readable performance data](performance.csv)

On this CPU, DAV2 at short side 196 reached 4.83 Hz and at 140 reached 8.31 Hz, or 2.46× and 4.24× the 1.96 Hz Depth Pro 2 S round trip. INT8 brought little end-to-end benefit at 266. Both GPU models exceeded 30 Hz in isolation; the paired ROS path had substantial additional cost. A sustained 30 Hz on an Intel 155H requires a run on that processor.

### Input resolution and INT8

A separate diagnostic used two local registered Astra indoor images and five KITTI validation images. Compute AbsRel per image and average images equally. An edge pixel has a valid neighbor differing by over 10% in measured depth. INT8 calibration used 31 images from Apple's public example video. An AbsRel of 1.0 represents 100% mean relative error.

| DAV2 precision · short side | Indoor AbsRel | Outdoor AbsRel | Indoor edge AbsRel | Outdoor edge AbsRel |
|---|---:|---:|---:|---:|
| FP32 · 266 | 1.835 | 1.201 | 1.531 | 0.686 |
| FP32 · 392 | 1.004 | 1.028 | 1.030 | 0.633 |
| FP32 · 518 | 0.635 | 0.766 | 0.609 | 0.506 |
| INT8 · 266 | 3.489 | 1.266 | 3.028 | 0.593 |

### Camera aspect ratio and metric scale

On the same 96 TUM pairs and 24 KITTI images, compute AbsRel for each frame, then average frames equally. The last row uses the same metric weights on CUDA FP32; the other rows use OpenVINO CPU FP32. Dimensions are network width × height. All depth outputs retain the original image grid.

| TUM canvas | KITTI canvas | TUM AbsRel | KITTI AbsRel |
|---|---|---:|---:|
| 252×140 | 252×140 | 172.16% | 53.01% |
| 350×196 | 350×196 | 93.41% | 150.27% |
| 476×266 | 476×266 | 90.34% | 121.00% |
| 350×266 | 924×266 | 83.79% | 18.49% |
| 686×518 | 1792×518 | 55.39% | 12.71% |

**Match the canvas to the camera aspect ratio** when deploying DAV2 on a wide camera. Changing only the canvas width at height 266 reduced KITTI median absolute error from 14.057 m to 1.657 m and mean absolute error from 16.449 m to 3.107 m. At 1792×518, frame-averaged outdoor AbsRel was close to the 13.19% of Depth Pro 2 S; the indoor desk sequence still had a substantial metric-scale gap. Larger canvases cost more compute. The 720p speed results apply to the specific network sizes shown in the throughput table. [Per-frame canvas sweep](canvas-sweep.csv) · [Full aspect-matched error statistics](kitti-native/kitti-summary.json)

![Same KITTI sample with a 924×266 DAV2 canvas](kitti-native/kitti-009.png)

Reproduce the aspect-matched comparison on the 24 outdoor images:

```bash
ros2 run depth_cam prepare_metric --scene outdoor --short-side 266 --canvas-width 924
python scripts/compare_public.py ~/.cache/depth_cam/datasets/kitti.json --dataset kitti \
  --short-side 266 --canvas-width 924 --output docs/comparison/kitti-native
```

### Depth Pro 2 streaming settings

This CPU test used the same first 32 consecutive frames of Apple's example video resized to 960×720 (4:3), with a fixed comparison focal length of 800 px. The first 16 frames filled the temporal cache. Record the median model time over the last 16. For pixels whose RGB channels each changed by at most 2, compute the median absolute relative depth change per frame and then across frames. Camera motion and lighting can still influence this proxy.

| Longest inference side (px) | Window | Median model time (ms) | Stable-RGB depth change |
|---:|---:|---:|---:|
| 960 | 4 | 3001.8 | 1.12% |
| 512 | 1 | 558.5 | 2.36% |
| 512 | 4 | 500.8 | 1.90% |
| 512 | 16 | 899.5 | 0.95% |
| 384 | 4 | 284.9 | 1.52% |

At window 4, reducing the longest side from 960 to 512 cut median time from 3002 to 501 ms on this clip (6.0×). Window 16 reduced the measured depth variation at 512 px and increased latency. The measurements include desktop load and capture one run per setting. [Official streaming settings](https://github.com/apple-aiml-research/ml-depth-pro-2#choosing-settings)

## ROS interoperability

Both models were tested at 1280×720, 640×480 and 320×240, using raw input on every frame and JPEG input with a sampling interval of three. All 12 cases checked source timestamps, frame IDs, dimensions and 32FC1 encoding. A separate subscriber decoded the PNG with the official Jazzy compressedDepth plugin. Validity and decoded values were checked against the inverse-depth quantization formula pixel by pixel. [Reproduction commands](../../README.md)
