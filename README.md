# depth_cam

[中文](README.zh-CN.md) · **English** · [Measured results and error maps](docs/comparison/REPORT.en.md) · [Fast CPU profile and results](docs/comparison/cpu/README.en.md)

A ROS 2 Jazzy node that turns one calibrated RGB stream into **two synchronized metric depth topics**. Depth Pro 2 uses recent frames for temporal consistency. Depth Anything V2 Metric Small provides a faster alternative with indoor and outdoor weights. Both publish optical-axis Z in meters on the input RGB pixel grid.

On a Ryzen 9 5900HX the original sequential 720p ROS round trip delivered **1.96 Hz** with Depth Pro 2 S and **4.83 Hz (2.46×)** with DAV2 at short side 196. The [720p pipeline measurements](docs/comparison/pipeline/README.en.md) cover GPU throughput, latency at each stage and subscriber jitter. The Core Ultra 7 155H CPU has not been measured.

In the 720p Cyclone DDS recorded-RGB replay at 30 Hz, both GPU models delivered **1,800/1,800 frames on each output** over separate 60 s runs. With a live Astra Pro, Depth Pro 2 delivered **29.47 Hz** on both topics and DAV2 **29.70 / 29.66 Hz**, with camera inputs of 29.53 and 29.66 Hz respectively. A repeat over shared memory delivered 1,798/1,800 pairs for each model. The longest interarrival gap was about 95 ms.

![Measured depth and signed errors on a TUM RGB-D video frame](docs/comparison/tum-033.png)

Blue pixels are predicted too near, red too far. The comparison report includes the matching video, outdoor results and per-frame measurements. [Figure credits](docs/comparison/ATTRIBUTION.md)

## Deploy on Ubuntu 24.04

Start with the ROS 2 Jazzy apt repository configured. Clone the package and enter its root:

```bash
git clone https://github.com/bearx/depth_cam_ros2.git
cd depth_cam_ros2
```

Install the CPU wheel for a CPU-only machine. On the tested RTX 3080 Laptop with driver 572.83, replace the CPU wheel command with the CUDA command shown below **before building the package**.

```bash
sudo apt install ros-jazzy-rclpy ros-jazzy-cv-bridge ros-jazzy-launch-ros ros-jazzy-ros2launch \
  ros-jazzy-ros2run ros-jazzy-image-transport ros-jazzy-compressed-depth-image-transport \
  python3-colcon-common-extensions python3-venv python3-dev build-essential libdeflate-dev git
source /opt/ros/jazzy/setup.bash
python3 -m venv --system-site-packages ~/.local/share/depth_cam/venv
source ~/.local/share/depth_cam/venv/bin/activate
python -m pip install --index-url https://download.pytorch.org/whl/cpu torch torchvision
python -m pip install 'numpy<2' 'opencv-python-headless<4.12' 'setuptools<80' openvino nncf \
  'depth_pro_2 @ git+https://github.com/apple-aiml-research/ml-depth-pro-2@aa389cbb0b74341664ed663a0966c859905cd6c0'
python "$(command -v colcon)" build --packages-select depth_cam --symlink-install
source install/setup.bash
```

CUDA wheel command for the tested driver:

```bash
python -m pip install --index-url https://download.pytorch.org/whl/cu128 'torch==2.11.0' 'torchvision==0.26.0'
```

In a new shell, source Jazzy, the virtual environment used to build the package, and `install/setup.bash`. Parameters are read at startup. Launch separate cameras with separate configurations and topics.

If you keep separate CPU and CUDA workspaces, open a fresh terminal and source the chosen virtual environment and its matching workspace. Check `ros2 pkg prefix depth_cam` to see which installation supplies the executable and its build-time Python interpreter.

### Choose a configuration and launch

Start the camera driver or play your rosbag. Run the following line in a terminal with the workspace sourced, then choose one launch command from the table. The installed configurations work from any directory.

```bash
CONFIG_DIR="$(ros2 pkg prefix --share depth_cam)/config"
```

**Download the selected model and launch it with the same YAML.** Set `CONFIG` to any profile below or your edited camera YAML. The command reads `backend` and prepares only that model. The repository includes comparison figures, videos and metrics. Weights are obtained from their upstream publishers and cached locally.

```bash
CONFIG="$CONFIG_DIR/depth.yaml"
ros2 run depth_cam download "$CONFIG"
ros2 launch depth_cam depth.launch.py config:="$CONFIG"
```

Depth Pro 2 uses its checkpoint resolver (local `depth_pro.weights` or the preset's Torch Hub cache). DAV2 on CUDA downloads the pinned source and checks the scene weights under `~/.cache/depth_cam`. DAV2 on CPU prepares the exact scene, canvas and precision in `dav2.model_dir`. Subsequent runs reuse the files. To create a new CPU INT8 model, use `ros2 run depth_cam download "$CONFIG" --calibration /path/to/representative/rgb`. This also prepares the matching FP32 model.

| Use case | Configuration file | Depth Pro 2 S longest side / DAV2 canvas (W×H) | Launch command |
|---|---|---|---|
| Default CPU, FP32 | [depth.yaml](config/depth.yaml) | 512 / 476×266 | `ros2 launch depth_cam depth.launch.py` |
| Fast CPU, 10 fps target, FP32 | [cpu-10fps.yaml](config/cpu-10fps.yaml) | 224 / 252×140 | `ros2 launch depth_cam depth.launch.py config:="$CONFIG_DIR/cpu-10fps.yaml"` |
| NVIDIA GPU, dual 720p outputs, CUDA FP16 | [gpu-720p.yaml](config/gpu-720p.yaml) | 512 / 476×266 | `ros2 launch depth_cam depth.launch.py config:="$CONFIG_DIR/gpu-720p.yaml"` |

All three files start Depth Pro 2 S and select every RGB frame by default. The camera driver sets capture resolution, and both depth topics follow the incoming RGB dimensions. Launching without arguments loads the installed `depth.yaml`. To select it explicitly, pass `config:="$CONFIG_DIR/depth.yaml"`.

**Use your own topics or switch models.** Copy the profile you want, as in the fast CPU example below. Edit parameters under `depth_cam.ros__parameters` in your copy. Choose `backend: dav2_metric` for DAV2. Set `rgb_topic`, `camera_info_topic`, `depth_topic`, `compressed_depth_topic` and `sample_every_n` as needed. You can add any omitted fields to the shorter profiles.

```bash
cp "$CONFIG_DIR/cpu-10fps.yaml" ./camera.yaml
nano ./camera.yaml
ros2 run depth_cam download ./camera.yaml
ros2 launch depth_cam depth.launch.py config:="$(realpath ./camera.yaml)"
```

To use another measured configuration, copy `depth.yaml`, apply the changes below and launch the copy with the same `config:=` command. Dotted names denote nested YAML keys. Set `backend: dav2_metric` for the DAV2 rows.

| Use case | Model settings | First-time CPU DAV2 preparation |
|---|---|---|
| Default indoor DAV2 | `dav2.scene: indoor`, short side 266, automatic width | `ros2 run depth_cam prepare_metric --scene indoor --short-side 266` |
| Lightweight outdoor DAV2 | `dav2.scene: outdoor`, short side 196, automatic width | `ros2 run depth_cam prepare_metric --scene outdoor --short-side 196` |
| DAV2 for a 4:3 camera | `dav2.scene: indoor`, short side 266, width 350 | `ros2 run depth_cam prepare_metric --scene indoor --short-side 266 --canvas-width 350` |
| Larger DAV2 canvas | `dav2.scene: indoor`, short side 392 or 518, automatic width | `ros2 run depth_cam prepare_metric --scene indoor --short-side 392` (use `518` for the larger size) |
| Full 720p Depth Pro 2 S | `backend: depth_pro_2`, `depth_pro.max_side: 0` | Launch directly |
| Full 720p DAV2 | `dav2.scene: indoor`, short side 728, width 1288 | `ros2 run depth_cam prepare_metric --scene indoor --short-side 728 --canvas-width 1288` |
| Wide KITTI frames with DAV2 | `dav2.scene: outdoor`, short side 266, width 924 | `ros2 run depth_cam prepare_metric --scene outdoor --short-side 266 --canvas-width 924` |

Short side and width correspond to `dav2.short_side` and `dav2.canvas_width`. Use `0` for automatic width. All DAV2 examples in this table use FP32. The GPU profile can launch DAV2 directly after switching the backend. For CPU INT8, export and calibrate the same scene and size using the commands under “Model selection”, then set `dav2.precision` to `int8` in your copy and relaunch.

### When do I run `prepare_metric`?

| Active model and device in YAML | First use | Subsequent launches |
|---|---|---|
| `depth_pro_2` on CPU or CUDA | The node loads Apple weights. Set `depth_pro.weights` to use a local checkpoint. | Launch directly |
| `dav2_metric` with `dav2.device: cuda` | The node fetches or loads cached DAV2 PyTorch weights. | Launch directly |
| `dav2_metric` with `dav2.device: cpu` | Export an OpenVINO IR for the selected scene, network canvas and precision, or copy an existing XML/BIN pair into `dav2.model_dir`. | Reuse the pair |

For example, the YAML below runs outdoor DAV2 on the CPU on every third JPEG frame. To prepare that combination for the first time, run this in the sourced ROS and model environment:

```bash
ros2 run depth_cam prepare_metric --scene outdoor --short-side 196
```

`outdoor` selects the outdoor metric weights. Short side 196 with the default canvas width and FP32 produces `~/.cache/depth_cam/ir/dav2-metric-outdoor-196x350-fp32.xml` and its matching `.bin`. Once both exist, launch using the YAML below. Changing the scene, effective canvas dimensions or precision requires the corresponding pair. Changing sampling, topic names or camera resolution reuses the pair when the network canvas stays the same. Both depth outputs for a 720p RGB source remain 1280×720. For a custom directory, set the exporter’s `--output` and the node’s `dav2.model_dir` to the same location. When copying the GPU example, check its explicit `canvas_width: 476`. To use the 196×350 IR above, set `dav2.canvas_width` to `0` or `350`. To keep width 476, also pass `--canvas-width 476` at export.

Save the following as `front-outdoor.yaml` and run `ros2 launch depth_cam depth.launch.py config:="$(realpath ./front-outdoor.yaml)"`.

```yaml
depth_cam:
  ros__parameters:
    rgb_topic: /front/image_raw/compressed
    camera_info_topic: /front/camera_info
    input_transport: compressed
    depth_topic: /front/mono_depth
    compressed_depth_topic: /front/mono_depth/compressedDepth
    sample_every_n: 3
    backend: dav2_metric
    dav2:
      device: cpu
      scene: outdoor
      short_side: 196
      precision: fp32
```

## Fast CPU profile for 720p

`config/cpu-10fps.yaml` sets a compute budget for each CPU backend and retains the camera's output dimensions. It selects Depth Pro 2 S by default, loads the official weights in FP32 and uses longest side 224 with a four-frame temporal window.

```bash
cp config/cpu-10fps.yaml camera-cpu.yaml
ros2 launch depth_cam depth.launch.py config:="$(pwd)/camera-cpu.yaml"
```

To switch to DAV2, set `backend: dav2_metric` in that YAML. This profile uses indoor FP32 with short side 140 and a 252×140 canvas. Run the export below once for that combination and launch the same file again. For outdoor scenes, change both `dav2.scene` in YAML and `--scene` on the export command.

```bash
ros2 run depth_cam prepare_metric --scene indoor --short-side 140
ros2 launch depth_cam depth.launch.py config:="$(pwd)/camera-cpu.yaml"
```

On the Ryzen 9 5900HX, a 30 Hz recorded-frame replay delivered **13.12 paired fps** for Depth Pro 2 and **18.33 paired fps** for DAV2. Live Astra raw depth arrived at 11.40 and 16.13 fps respectively. Reducing network resolution trades detail and metric accuracy for throughput. [CPU measurements, three accuracy datasets and reproduction](docs/comparison/cpu/README.en.md)

With full 720p input to the network, the same CPU delivered **0.31 paired fps** for Depth Pro 2 S and **0.37 paired fps** for DAV2 Metric Small (1288×728 canvas). [Full-size and default-resolution measurements](docs/comparison/cpu/README.en.md#cpu-throughput-at-default-and-full-input-resolution)

## Camera, resolution and GPU configuration

Start the camera driver and find its color image and CameraInfo using `ros2 topic list -t`. Copy the GPU profile, edit it and restart the node. The default YAML uses CPU. The GPU profile selects CUDA FP16 for both models.

```bash
cp config/gpu-720p.yaml camera.yaml
# Set these in each terminal on the same Linux/WSL instance.
export RMW_IMPLEMENTATION=rmw_cyclonedds_cpp ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST
export CYCLONEDDS_URI="file://$(pwd)/config/cyclone-loopback.xml"
ros2 launch depth_cam depth.launch.py config:="$(pwd)/camera.yaml"
```

| Change | Setting in camera.yaml |
|---|---|
| Model | Select `backend: depth_pro_2` or `dav2_metric`. Set `dav2.scene` to `indoor` or `outdoor`. |
| Camera topics | Set `rgb_topic` and `camera_info_topic`. For JPEG/PNG RGB, give the full compressed topic and select `input_transport: compressed`. |
| 720p / VGA / QVGA | Select 1280×720, 640×480 or 320×240 in the camera driver and publish matching CameraInfo. Both depth outputs follow the input dimensions. |
| Inference size | Set `depth_pro.max_side` or DAV2's `short_side` and `canvas_width` (multiples of 14 for DAV2). Export an IR of matching dimensions for OpenVINO CPU. |
| Output and sampling | Set `depth_topic` and `compressed_depth_topic`. Select every frame with `sample_every_n: 1`, or every third frame with `3`. |
| Queue and CUDA | `input_queue_depth: 1` favors freshness. The GPU profile uses 6. Fixed-shape CUDA Graph replay is enabled with `cuda_graph: true`. Apple allocates one graph per window slot and warms up again after a calibration change. |

Install `ros-jazzy-rmw-cyclonedds-cpp` for this local DDS profile. For cameras on another host, use your network DDS configuration. Building with libdeflate development headers enables native level-1 PNG. Other levels and installs without the extension use OpenCV. Check the build with `python -P -c "from depth_cam import _png; print(_png.__file__)"`.

The second same-host benchmark used Fast DDS shared memory. Install `ros-jazzy-rmw-fastrtps-cpp`, set the following in each camera, depth node and subscriber terminal on the same Linux/WSL instance, then launch the selected YAML as above.

```bash
export RMW_IMPLEMENTATION=rmw_fastrtps_cpp ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST
export FASTRTPS_DEFAULT_PROFILES_FILE="$(ros2 pkg prefix --share depth_cam)/config/fastdds-shm.xml"
```

## Input and output contract

| Parameter | Behavior |
|---|---|
| `rgb_topic`, `input_transport` | Select `raw` for `sensor_msgs/Image`, or `compressed` for JPEG/PNG `sensor_msgs/CompressedImage`. Supply the full topic, including `/compressed` when appropriate. |
| `camera_info_topic`, `input_rectified` | The image and calibration must share an optical frame. Raw input uses K/D, rectified input uses P. The node adjusts for ROI and binning, rectifies for inference, then maps Z back onto the input grid. |
| `camera_info_transient_local`, `input_reliable` | Enable transient-local reception for a latched calibration publisher. Image subscriptions default to sensor-data QoS. Enable reliable input with a compatible reliable publisher. |
| `depth_topic` | A `32FC1` Image in meters. Dimensions, timestamp and frame ID match the source. Invalid depth is NaN. 1280×720, 640×480 and 320×240 are integration-tested. |
| `compressed_depth_topic` | The same prediction with the Jazzy `32FC1; compressedDepth png` wire format. Both outputs use reliable QoS. Standard transport subscribers expect a `/compressedDepth` suffix or an explicit remap. |
| `sample_every_n` | A value of 3 selects received frames 1, 4, 7, … before decoding. The default holds one pending selection. The GPU profile holds six and replaces the oldest pending selection when full. The log separates sampling skips from overwritten pending frames. |

CameraInfo may arrive once with a zero timestamp or at camera rate. Missing or incompatible calibration is reported. Calibration or frame size changes rebuild the camera maps and reset the temporal stream. Downsampling for inference preserves aspect ratio and adjusts focal length. Published depth keeps the source resolution.

Compressed depth uses inverse-depth quantization. With `compression.max_m=85` and `quantization=100`, roughly 0.154–85 m is representable. Zero code means invalid. Quantization intervals increase with distance. The float topic retains the model's full positive finite range.

## Model selection

| YAML backend | CPU | NVIDIA GPU | Controls |
|---|---|---|---|
| `depth_pro_2` | PyTorch FP32 | PyTorch FP32, FP16 or BF16 on compatible hardware | Defaults to S, window 4, longest side 512. Choose S/B/L/H+, change the window, or set longest side 0 for full resolution. |
| `dav2_metric` | OpenVINO FP32 or calibrated INT8 | PyTorch FP32 or FP16 | Choose `indoor` (Hypersim, 20 m) or `outdoor` (Virtual KITTI, 80 m), and a matching network short side. |

Depth Pro 2 uses the official unbuffered stream and the calibrated horizontal focal length. This removes the FOV estimator. The first run downloads the official model into the Torch cache, or `depth_pro.weights` may point to a local checkpoint. [Apple Depth Pro 2](https://github.com/apple-aiml-research/ml-depth-pro-2)

For the OpenVINO backend, first export the scene and size required by the YAML:

```bash
ros2 run depth_cam prepare_metric --scene indoor --short-side 266
ros2 run depth_cam prepare_metric --scene outdoor --short-side 266
ros2 run depth_cam prepare_metric --scene indoor --short-side 266 --precision int8 --calibration calibration/rgb
```

The exporter checks the upstream revision, checkpoint hash, and FP32 predictions against PyTorch. The 16:9 network canvas uses multiples of 14. Other aspect ratios are padded, then cropped back before output. Copy the XML/BIN pairs to `dav2.model_dir` for offline CPU deployment. INT8 requires representative RGB calibration frames separate from evaluation data. For CUDA set `dav2.device: cuda` and select `fp16` or `fp32`. It uses the same metric checkpoint, resize and normalization as CPU. [Depth Anything V2 metric models](https://github.com/DepthAnything/Depth-Anything-V2/tree/main/metric_depth) · [OpenVINO conversion example](https://docs.openvino.ai/2024/notebooks/depth-anything-v2-with-output.html)

For lower latency, try a short side of 196 or 140. To fit a different camera aspect ratio, set both dimensions to multiples of 14. A 4:3 example is `prepare_metric --scene indoor --short-side 266 --canvas-width 350`. Set the matching `dav2.canvas_width` in YAML. Both resolution and padding can affect metric scale.

## Reproduce the measurements

For the measured local DDS setup, install `ros-jazzy-rmw-cyclonedds-cpp` and export `RMW_IMPLEMENTATION=rmw_cyclonedds_cpp` and `ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST`. Use the discovery range appropriate to your network for a remote camera. For a reliable, latched calibration publisher, enable both `camera_info_reliable` and `camera_info_transient_local`.

```bash
# Full CPU test, or replace cpu with cpu+cuda
bash scripts/bench_cpu_gpu.sh rgb.jpg results/target cpu
# Decode with the official ROS plugin and verify selected timestamps, validity and error
ros2 run depth_cam benchmark --image rgb.jpg --backend dav2_metric --transport compressed \
  --width 640 --height 480 --sample 3 --hz 0 --verify-codec
# Public RGB-D datasets, exact pixel errors, figures and video
sudo apt install ffmpeg
python -m pip install 'fsspec[http]' matplotlib
python scripts/public_samples.py ~/.cache/depth_cam/datasets
python scripts/compare_public.py ~/.cache/depth_cam/datasets/tum.json --dataset tum
python scripts/compare_public.py ~/.cache/depth_cam/datasets/kitti.json --dataset kitti
```

`benchmark --model-only` includes preprocessing, model execution, CPU readback and resizing. `--hz 0` measures sequential ROS round trips. `--hz 30 --seconds 60` counts unique pairs arriving during the measurement window and reports P50/P95 last-output latency. It starts its own node on isolated topics. For custom registered pairs, `ros2 run depth_cam evaluate --help` describes the CLI. Each JSON manifest entry carries image and depth paths, meters per stored unit, a row-major 3×3 camera matrix and optional distortion coefficients. [Benchmark protocol, limits and data](docs/comparison/REPORT.en.md)

## Licensing

The ROS wrapper and scripts use the [Apache License 2.0](LICENSE-APACHE-2.0). The repository retains its [original MIT notice](LICENSE). Model weights and dataset-derived figures retain their upstream terms. [Upstream projects and media attribution](docs/comparison/ATTRIBUTION.md)

## KITTI, TUM and Orbbec Astra Pro results

Absolute errors in meters, pooled over pixels valid in both predictions and the sensor reference. DAV2 uses a 476×266 canvas, outdoor weights for KITTI and indoor weights for TUM and Astra.

| Dataset / frames | Model | Min absolute | Max absolute | Mean absolute | Median absolute |
|---|---|---:|---:|---:|---:|
| TUM / 96 | Depth Pro 2 S | 0.000 | 2.815 | 0.232 | 0.178 |
| TUM / 96 | DAV2 Metric Small | 0.000 | 3.553 | 0.769 | 0.741 |
| KITTI / 24 | Depth Pro 2 S | 9.54e-07 | 4272.083 | 2.683 | 1.098 |
| KITTI / 24 | DAV2 Metric Small | 0.000134 | 56.651 | 16.449 | 14.057 |
| Astra Pro / 32 | Depth Pro 2 S | 4.77e-07 | 0.479 | 0.243 | 0.265 |
| Astra Pro / 32 | DAV2 Metric Small | 0.302 | 0.814 | 0.606 | 0.613 |

On wide KITTI frames, switching DAV2 to a 924×266 canvas reduced MAE from 16.449 m to 3.107 m. In the close-range Astra scene, valid reference covers about 8.8% of the full image. Both models overestimate distance on these pixels. [KITTI canvas experiment](docs/comparison/kitti-native/kitti-summary.json) · [Astra error maps, video and reproduction](docs/comparison/astra/README.md)
