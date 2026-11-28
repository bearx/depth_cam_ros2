# Orbbec Astra Pro · 1280×720

[中文项目说明](../../../README.zh-CN.md) · [English project guide](../../../README.md) · [32-frame video](astra-errors.mp4) · [Per-frame errors](astra-frames.csv) · [Pooled statistics](astra-summary.json) · [Camera intrinsics and timestamps](astra-manifest.json)

![RGB, registered sensor Z, both predictions and signed error at frame 11](astra-011.png)

## 实机采集与对比

2026-11-28 采集。本机 Astra Pro 的彩色端点以 1280×800 MJPEG 模式采集，OpenNI 2 深度端点使用 1280×1024、标称 7 Hz。两端按主机到达时间就近配对，32 对的有效速率为 6.86 Hz，最大到达时间差 31.7 ms。深度按出厂内外参、畸变和本机模式标定投影到 RGB 光学坐标，用每个像素最近的表面。再从 RGB 和参考深度各裁去上下 40 行，主点纵坐标同步减去 40。参考以毫米存储，保留空洞，模型输入只有彩色图与相机标定。

统计采用 0–10 m 内传感器和两个模型都有效的 2,607,159 个像素，占全部 32×1280×720 像素的 8.84%。红色表示预测偏远，蓝色偏近，色标 ±1 m，灰色是无参考或无有效预测。Depth Pro 2 S 和 DAV2 的平均有向误差分别是 +0.242 m、+0.606 m。这段近景的参考覆盖集中在右侧物体，左侧和背景大多没有可核验深度。分位数在所有共同有效像素上计算。完整的绝对和有向最小值、最大值、均值、中位数见上方 JSON。

## Capture and interpretation

The physical camera supplied 32 host-time-matched RGB-D pairs. The color stream used 1280×800 MJPEG and depth used the nominal 7 Hz 1280×1024 OpenNI mode. Effective paired rate was 6.86 Hz, with at most 31.7 ms between host arrivals. Factory intrinsics, distortion, depth-to-color extrinsics and camera-specific mode transforms registered measured optical-axis Z to the color image. The central 720 rows and the adjusted principal point are shared by the color image and reference. The reference retains sensor holes.

On the 2,607,159 jointly valid pixels (8.84% of the raster across frames), signed mean errors were +0.242 m and +0.606 m for Depth Pro 2 S and DAV2 Metric Small. Most sensor returns were on the near object at the right. Red means too far, blue too near, gray unavailable. The color scale saturates at ±1 m. The JSON retains the full values. Model settings match the TUM indoor CPU FP32 comparison (Apple 512/window 4, DAV2 476×266). The GPU throughput experiments use separate FP16 runs.

## 实时 720p / Live 720p

本机在线对比使用外部 Astra OpenNI 驱动的 `fast720` 档，原始传感器深度 640×480，彩色与标定输出 1280×720。先设置与深度节点相同的 ROS domain 和 DDS，再启动相机。若已有其他 ROS RGB-D 驱动，直接填写它实际发布的话题即可。在独立终端启动 wrapper 和观测器。The runtime throughput test used this mode; the saved accuracy sequence above uses the higher-resolution depth sensor mode.

```bash
# In the external ob_astra driver directory, with its OpenNI runtime installed:
bash run_ros2.sh --camera --ros-args -p profile:=fast720 -p enhance:=false -p near_fill:=false
# From the depth_cam checkout in a sourced ROS + CUDA terminal:
ros2 launch depth_cam depth.launch.py config:="$(pwd)/config/gpu-720p.yaml"
# In a third terminal:
python scripts/measure_live.py --seconds 30 --json results/live.json
```

## 复现 / Reproduce

Start your RGB-D ROS driver. Select depth registered on the color grid in millimeters. Use the measured depth topic with any temporal smoothing and hole filling disabled. The recorder expects matching timestamps and optical frames plus a published CameraInfo. For the local Astra driver, the full-mode capture in this report used the OpenNI helper below. A ROS driver that already publishes 720p registered depth can use the first command instead. Run commands from the package root with the built ROS workspace and model environment active.

```bash
python scripts/record_rgbd.py --rgb /camera/color/image_raw \
  --info /camera/color/camera_info --reference /camera/depth/image_raw \
  --frames 32 --output results/new-astra
# Alternative with the external Astra OpenNI capture helper used for this experiment:
# python scripts/capture_astra_sequence.py --driver-dir /path/to/ob_astra --frames 32 --output results/new-astra
ros2 run depth_cam prepare_metric --scene indoor --short-side 266
python -m pip install matplotlib
# Install the ffmpeg executable for MP4 generation.
python scripts/compare_public.py results/new-astra/astra.json --dataset astra \
  --output results/new-astra/report --predictions results/new-astra/predictions
```

仓库包含差分图、比较视频、相机参数和逐帧统计。本次实机的 RGB PNG、配准参考 PNG 和 32 个米制浮点预测文件保存在本地 `results/astra-720/`。每个 NPZ 包含 `depth_pro_2` 和 `dav2_metric` 两个数组。The raw capture and full-resolution float predictions remain in this local results directory, excluded from Git.
