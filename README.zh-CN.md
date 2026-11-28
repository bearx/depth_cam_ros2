# depth_cam

**中文** · [English](README.md) · [实测数据、差分图和视频](docs/comparison/REPORT.zh-CN.md) · [CPU 快速配置与实测](docs/comparison/cpu/README.md)

ROS 2 Jazzy 单目公制深度节点。可接普通 RGB 相机或已有 rosbag。输入支持 720p、VGA、QVGA 以及其他相机尺寸，输出与源 RGB 逐像素对齐，单位为米。

在 Ryzen 9 5900HX 上，原版串行 720p 双路往返吞吐为 Depth Pro 2 S **1.96 Hz**、DAV2 短边 196 **4.83 Hz（2.46 倍）**。GPU 流水线、逐段计时、实际到达率和抖动见[720p 性能报告](docs/comparison/pipeline/README.md)。155H CPU 尚无实机数据。

优化后，RTX 3080 Laptop 在 Cyclone DDS 的一轮 720p、30 Hz 实拍 RGB 回放中，两种模型各运行 60 秒，原始深度和压缩深度均收齐 **1,800/1,800 帧**。Astra 在线测试时，Depth Pro 2 两路各 **29.47 Hz**，DAV2 为 **29.70 / 29.66 Hz**；相机实际输入分别为 29.53 和 29.66 Hz。 换用共享内存再回放一轮，两种模型都收齐 1,798/1,800 对，最长到达间隔约 95 ms。

![TUM 室内视频的参考深度、两种模型预测及有向误差图](docs/comparison/tum-033.png)

蓝色表示预测偏近，红色表示偏远。图像和视频整段共用同一把误差色尺。[素材署名](docs/comparison/ATTRIBUTION.md)

## 安装与启动

在 Ubuntu 24.04、已配置 ROS 2 Jazzy apt 源的环境执行。先克隆仓库并进入包根目录。

```bash
git clone https://github.com/bearx/depth_cam_ros2.git
cd depth_cam_ros2
```

构建使用与 Jazzy 一致的 Python 3.12。模型缓存放在用户目录。CPU 安装示例如下。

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

新终端需重新加载 Jazzy、虚拟环境和工作区。若使用 CUDA，在虚拟环境中安装匹配驱动的 PyTorch，然后设置 `depth_pro.device: cuda` 及适用精度。节点启动时读取 YAML，修改后重启。首次运行 Apple 后端会下载配置的模型，也可用 `depth_pro.weights` 指定本地官方 .pt 权重。

CPU 与 CUDA 分别建了工作区时，在新终端加载所选虚拟环境及对应的 `install/setup.bash`。用 `ros2 pkg prefix depth_cam` 核对工作区路径，ROS 会使用该工作区构建时的 Python 解释器。

### 选择配置文件并启动

先启动相机驱动或播放 rosbag。在已加载工作区的终端运行下面这行，随后从表中选一条启动命令。这样在任意目录都能使用安装包内的配置。

```bash
CONFIG_DIR="$(ros2 pkg prefix --share depth_cam)/config"
```

**用同一份 YAML 下载模型并启动。** 将 `CONFIG` 设为下表的配置文件或自己的相机 YAML。下载命令读取 `backend`，只准备当前选中的模型。仓库包含对比图、视频和统计结果，权重从模型发布方获取并缓存在本地。

```bash
CONFIG="$CONFIG_DIR/depth.yaml"
ros2 run depth_cam download "$CONFIG"
ros2 launch depth_cam depth.launch.py config:="$CONFIG"
```

Depth Pro 2 使用官方加载器，读取 `depth_pro.weights` 指定的本地文件，或下载预设权重至 Torch Hub 缓存。CUDA 版 DAV2 在 `~/.cache/depth_cam` 准备固定版本的源码并校验所选场景权重。CPU 版 DAV2 按 YAML 中的场景、画布和精度生成 OpenVINO 模型，写入 `dav2.model_dir`。再次执行会复用已有文件。首次生成 CPU INT8 模型时运行 `ros2 run depth_cam download "$CONFIG" --calibration /path/to/representative/rgb` 并提供代表性 RGB 图片，命令会一并准备对应的 FP32 模型。

| 使用场景 | 配置文件 | Depth Pro 2 S 长边 / DAV2 画布（宽×高） | 启动命令 |
|---|---|---|---|
| CPU 默认，FP32 | [depth.yaml](config/depth.yaml) | 512 / 476×266 | `ros2 launch depth_cam depth.launch.py` |
| CPU 快速，目标 10 fps，FP32 | [cpu-10fps.yaml](config/cpu-10fps.yaml) | 224 / 252×140 | `ros2 launch depth_cam depth.launch.py config:="$CONFIG_DIR/cpu-10fps.yaml"` |
| NVIDIA GPU，720p 双路输出，CUDA FP16 | [gpu-720p.yaml](config/gpu-720p.yaml) | 512 / 476×266 | `ros2 launch depth_cam depth.launch.py config:="$CONFIG_DIR/gpu-720p.yaml"` |

三个文件默认都选 Depth Pro 2 S，每帧参与采样。相机驱动决定采集分辨率，两路深度跟随实际 RGB 尺寸。无参数启动会加载安装包的 `depth.yaml`，也可显式传入 `config:="$CONFIG_DIR/depth.yaml"`。

**使用自己的话题或切换模型。** 复制选中的文件，例如下面的 CPU 快速档。在副本的 `depth_cam.ros__parameters` 下修改参数。设置 `backend: dav2_metric` 可切换到 DAV2，按需填写 `rgb_topic`、`camera_info_topic`、`depth_topic`、`compressed_depth_topic` 和 `sample_every_n`。精简配置里省略的字段可以直接添加。

```bash
cp "$CONFIG_DIR/cpu-10fps.yaml" ./camera.yaml
nano ./camera.yaml
ros2 run depth_cam download ./camera.yaml
ros2 launch depth_cam depth.launch.py config:="$(realpath ./camera.yaml)"
```

下表列出用同一种方式启动的其他实测组合。以 `depth.yaml` 为底稿，将改动写入自己的 YAML。表内点号表示 YAML 中的嵌套层级。选用 DAV2 时同时设 `backend: dav2_metric`。最后用上例的 `config:=` 命令启动副本。

| 用途 | 模型配置 | CPU DAV2 首次准备命令 |
|---|---|---|
| 室内默认 DAV2 | `dav2.scene: indoor`，短边 266，宽度自动 | `ros2 run depth_cam prepare_metric --scene indoor --short-side 266` |
| 室外轻量 DAV2 | `dav2.scene: outdoor`，短边 196，宽度自动 | `ros2 run depth_cam prepare_metric --scene outdoor --short-side 196` |
| 4:3 相机 DAV2 | `dav2.scene: indoor`，短边 266，宽度 350 | `ros2 run depth_cam prepare_metric --scene indoor --short-side 266 --canvas-width 350` |
| 较大画布 DAV2 | `dav2.scene: indoor`，短边 392 或 518，宽度自动 | `ros2 run depth_cam prepare_metric --scene indoor --short-side 392`（518 档将末尾改为 `518`） |
| 720p 全幅 Depth Pro 2 S | `backend: depth_pro_2`，`depth_pro.max_side: 0` | 直接启动 |
| 720p 全幅 DAV2 | `dav2.scene: indoor`，短边 728，宽度 1288 | `ros2 run depth_cam prepare_metric --scene indoor --short-side 728 --canvas-width 1288` |
| KITTI 宽画幅 DAV2 | `dav2.scene: outdoor`，短边 266，宽度 924 | `ros2 run depth_cam prepare_metric --scene outdoor --short-side 266 --canvas-width 924` |

短边和宽度分别对应 `dav2.short_side` 和 `dav2.canvas_width`，宽度自动时填 `0`。以上 DAV2 例子均为 FP32。GPU 配置切换 DAV2 后可直接启动。CPU 使用 INT8 时，先按下文“模型与加速”导出并校准同场景、同尺寸的模型，再将副本中的 `dav2.precision` 改为 `int8` 并重启。

### 哪些配置需要 `prepare_metric`？

| YAML 中实际使用的模型和设备 | 首次使用 | 以后启动 |
|---|---|---|
| `depth_pro_2`，CPU 或 CUDA | 节点加载 Apple 权重。可预先设置 `depth_pro.weights`。 | 直接启动 |
| `dav2_metric`，`dav2.device: cuda` | 节点获取或读取缓存的 DAV2 PyTorch 权重。 | 直接启动 |
| `dav2_metric`，`dav2.device: cpu` | 为选定的场景、网络画布和精度准备一套 OpenVINO IR，或复制已有的 XML 和同名 BIN 到 `dav2.model_dir`。 | 复用这两个文件 |

例如，下面的 YAML 用 CPU 处理室外 JPEG 流，每三帧选一帧。首次使用这组参数时，在已加载 ROS 和模型环境的终端运行：

```bash
ros2 run depth_cam prepare_metric --scene outdoor --short-side 196
```

`outdoor` 选择室外公制权重。短边 196 配合默认画布宽度和 FP32 精度，生成 `~/.cache/depth_cam/ir/dav2-metric-outdoor-196x350-fp32.xml` 及同名 `.bin`。节点按 YAML 查找这对文件。两者已就位即可启动。更改场景、有效画布尺寸或精度时，准备对应的文件。更改采样、话题名或相机采集分辨率时，只要网络画布相同就可以继续复用。720p RGB 的两路深度仍是 1280×720。自定义存放目录时，导出的 `--output` 和运行时的 `dav2.model_dir` 应指向同一目录。如果从 GPU 示例复制配置，留意其中显式设置的 `canvas_width: 476`。要使用上述 196×350 的 IR，将 `dav2.canvas_width` 设为 `0` 或 `350`。要保留 476 的宽度，导出时也传 `--canvas-width 476`。

将以下内容保存为 `front-outdoor.yaml`，执行 `ros2 launch depth_cam depth.launch.py config:="$(realpath ./front-outdoor.yaml)"`。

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

## 相机与话题

在 `config/depth.yaml` 配置 `rgb_topic` 和 `camera_info_topic`。使用压缩 RGB 时，`input_transport` 设为 `compressed`，并填完整话题名，例如 `/camera/color/image_raw/compressed`。订阅端使用 Sensor Data QoS，支持 best-effort 和 reliable 相机。CameraInfo 与 RGB 使用相同的 optical frame。标定按 frame_id、时间戳和像素尺寸匹配，静态标定可使用零时间戳。使用只发布一次的 transient-local 标定时，请开启同名配置。标定高度和宽度按 ROS ROI 和 binning 还原到实际图像尺寸。

`input_rectified: false` 根据 K/D 对单目图像去畸变，推理后把深度放回原像素位置。已校正的 RGB 使用 `true`，从 P 读取焦距。两路输出始终使用 RGB 的 header。`depth_topic` 发布 32FC1 光轴 Z，非有限值和无效像素为 NaN。`compressed_depth_topic` 发布带 ROS ConfigHeader 的标准浮点逆深度量化 PNG。默认范围上限 85 m，量化参数 100，该组合可编码约 0.154 m 至 85 m 的深度，其他值在压缩消息中无效。原始话题保留完整量程。远距离深度的量化间隔比近处大。标准订阅器使用基础话题加 `/compressedDepth`，自定义压缩话题时需要相应 remap。

`sample_every_n: 3` 选择收到的第 1、4、7…张图像，采样在解码之前完成。默认缓存一个待推理帧；GPU 配置缓存六帧以吸收短暂抖动，队满时覆盖最老的待处理帧。节点每 5 秒记录接收数、采样跳过、过载覆盖、缺少标定、失败和成功双路发布数。模型时序窗口只包含实际参与推理的帧。

## 720p CPU 快速配置

`config/cpu-10fps.yaml` 为两个 CPU 后端分别设置推理尺寸，输出保留相机分辨率。默认选择 Depth Pro 2 S，使用 FP32、224 像素长边和 4 帧时序窗口，直接加载官方权重。

```bash
cp config/cpu-10fps.yaml camera-cpu.yaml
ros2 launch depth_cam depth.launch.py config:="$(pwd)/camera-cpu.yaml"
```

切换到 DAV2 时，把这份 YAML 的 `backend` 改为 `dav2_metric`。示例使用室内 FP32、短边 140、画布 252×140。在第一次使用这组参数前执行下方命令，再启动同一个配置。室外使用时同时修改 `dav2.scene` 和命令中的 `--scene`。

```bash
ros2 run depth_cam prepare_metric --scene indoor --short-side 140
ros2 launch depth_cam depth.launch.py config:="$(pwd)/camera-cpu.yaml"
```

Ryzen 9 5900HX 上，30 Hz 实拍回放时，Depth Pro 2 双路配对实收 **13.12 fps**，DAV2 **18.33 fps**。Astra 在线测试中原始深度分别为 11.40 和 16.13 fps。快速档减少网络输入细节，速度和米制误差应一起看。[完整 CPU 测试、三组精度和复测命令](docs/comparison/cpu/README.md)

若网络也保留 720p，在同一台 CPU 上，Depth Pro 2 S 双路配对实收为 **0.31 fps**，DAV2 Metric Small 为 **0.37 fps**（1288×728 画布）。[全尺寸与默认尺寸对照](docs/comparison/cpu/README.md#不降低推理分辨率时的-cpu-速度)

## 相机、分辨率和 GPU 配置

启动相机驱动后，用 `ros2 topic list -t` 找出彩色图和配套的 CameraInfo。复制 GPU 配置到工作目录，编辑后重启节点。默认参数文件使用 CPU；GPU 文件已经为两个模型选好 CUDA FP16。

```bash
cp config/gpu-720p.yaml camera.yaml
# 同一 Linux/WSL 实例内的收发端均执行以下两行
export RMW_IMPLEMENTATION=rmw_cyclonedds_cpp ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST
export CYCLONEDDS_URI="file://$(pwd)/config/cyclone-loopback.xml"
ros2 launch depth_cam depth.launch.py config:="$(pwd)/camera.yaml"
```

| 要改什么 | 在 camera.yaml 中设置 |
|---|---|
| 选择模型 | `backend: depth_pro_2` 或 `dav2_metric`。DAV2 用 `dav2.scene` 选择 `indoor` 或 `outdoor`。 |
| RGB 和标定话题 | 修改 `rgb_topic`、`camera_info_topic`。JPEG/PNG RGB 填完整压缩话题并将 `input_transport` 改为 `compressed`。 |
| 720p / VGA / QVGA | 在相机驱动里选 1280×720、640×480 或 320×240，并发布对应 CameraInfo。两路深度自动跟随输入宽高。 |
| 推理分辨率 | Apple 改 `depth_pro.max_side`；DAV2 改 `dav2.short_side` 和 `dav2.canvas_width`（14 的倍数）。CPU OpenVINO 需导出同尺寸 IR。 |
| 输出和采样 | 修改 `depth_topic`、`compressed_depth_topic`。每帧选 `sample_every_n: 1`，每三帧选 `3`。 |
| 延迟和吞吐 | `input_queue_depth: 1` 优先新帧；GPU 示例取 6。固定尺寸可启用 `cuda_graph: true`，Apple 每个时序窗口位置需要一个图，换标定会重新预热。 |

上述本机 DDS 配置需安装 `ros-jazzy-rmw-cyclonedds-cpp`。跨机器相机请使用部署网络的 DDS 配置。编译时安装 libdeflate 开发包后，默认 PNG level 1 启用原生快速编码；其他压缩级别或无扩展时使用 OpenCV。可执行 `python -P -c "from depth_cam import _png; print(_png.__file__)"` 检查。

另一组同机实测使用 Fast DDS 共享内存。在同一 Linux/WSL 实例内，为相机、深度节点和订阅器的终端分别执行以下命令，再按上表启动所选 YAML。使用该配置需安装 `ros-jazzy-rmw-fastrtps-cpp`。

```bash
export RMW_IMPLEMENTATION=rmw_fastrtps_cpp ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST
export FASTRTPS_DEFAULT_PROFILES_FILE="$(ros2 pkg prefix --share depth_cam)/config/fastdds-shm.xml"
```

## 模型与加速

* `backend: depth_pro_2` 使用官方流式接口，默认 S、窗口 4、最长边 512。已知焦距时省去整个 FOV 网络。窗口可设为 1、4、16；最长边 0 使用原始图像。调低最长边会减少计算，也可能降低边缘精度或改变估计尺度。支持官方 S/B/L/H+ 权重，对应名称为 `depthpro2-s/b/l/h`。[Apple Depth Pro 2](https://github.com/apple-aiml-research/ml-depth-pro-2)
* `backend: dav2_metric` 使用 OpenVINO CPU 的 Depth Anything V2 Metric Small。室内权重在 Hypersim 上训练，标称上限 20 m。室外权重在 Virtual KITTI 上训练，标称上限 80 m。通过 `dav2.scene` 选择。网络使用静态 16:9 近似画布，边长为 14 的倍数。其他宽高比保持比例并补边，输出去除补边后恢复源尺寸。使用 FP32 作为精度基准，可单独生成 INT8。[官方公制模型](https://github.com/DepthAnything/Depth-Anything-V2/tree/main/metric_depth) · [OpenVINO 转换和量化示例](https://docs.openvino.ai/2024/notebooks/depth-anything-v2-with-output.html)

```bash
ros2 run depth_cam prepare_metric --scene indoor --short-side 266
ros2 run depth_cam prepare_metric --scene outdoor --short-side 266
# calibration/rgb 中放目标场景的代表性彩色照片，精度验证使用另一批样本
ros2 run depth_cam prepare_metric --scene indoor --short-side 266 --precision int8 --calibration calibration/rgb
```

短边 140、196、266、392、518 等不同网络尺寸需分别导出，配置中的场景、短边、精度与生成的文件一致。导出 FP32 时先与同权重 PyTorch 的米制输出对照。导出产物可从生成机复制到目标机的 `dav2.model_dir`。运行快速后端仅需 ROS、OpenCV、NumPy 和 OpenVINO。PyTorch 与 NNCF 用于 Apple 模型、参考推理和离线导出。

有 NVIDIA 显卡时，两个后端均支持 CUDA。把所选后端的 `device` 改为 `cuda`，`precision` 设为 `fp16` 或 `fp32`。DAV2 在 NVIDIA 上运行相同的 PyTorch Metric Small 权重，首次启动会准备源码和权重，预处理、补边与 CPU 保持一致。本机 RTX 3080 Laptop、572.83 驱动使用的 CUDA 环境安装命令如下，在对应虚拟环境内执行。

```bash
python -m pip install --index-url https://download.pytorch.org/whl/cu128 'torch==2.11.0' 'torchvision==0.26.0'
```

低延迟可测试短边 196 或 140。若相机与 16:9 有明显差异，可按相机比例选择画布，宽高各取最接近的 14 的倍数。例如 4:3 相机使用 `--short-side 266 --canvas-width 350` 导出，YAML 设置相同的 `dav2.short_side` 和 `dav2.canvas_width`。画布和推理分辨率都可能影响公制尺度。

## 测速

复现报告所用的本机 DDS 配置时，安装 `ros-jazzy-rmw-cyclonedds-cpp`，并设置 `RMW_IMPLEMENTATION=rmw_cyclonedds_cpp`、`ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST` 两个环境变量。相机跨机器发布时按实际网络配置发现范围。对于只发布一次的可靠标定源，可同时启用 `camera_info_reliable` 与 `camera_info_transient_local`，对应发布器也需提供相同 QoS。

运行测速时无需先启动节点。命令在独立的话题上启动节点与收发程序。请用有纹理的真实照片替换下例的图像。默认的合成图只用于打通数据链路。ROS 输入、压缩和两个订阅端均计入耗时。CPU 对照务必采用相同线程数和电源模式。

```bash
ros2 run depth_cam benchmark --image rgb.jpg --backend depth_pro_2 --hz 0 --json results/pro.json
ros2 run depth_cam benchmark --image rgb.jpg --backend dav2_metric --hz 0 --json results/fast.json
ros2 run depth_cam benchmark --image rgb.jpg --backend dav2_metric --precision int8 --hz 30 --seconds 60 --json results/155h.json
ros2 run depth_cam benchmark --image rgb.jpg --backend dav2_metric --width 640 --height 480 --transport compressed --sample 3 --hz 0 --verify-codec
```

`--hz 0` 在一对输出抵达后立即提交下一帧，估计同负载下的串行往返吞吐。`--hz 30` 按时发送，分别记录窗口内双路唯一帧数、结束后排空队列的帧数，以及最后一路到达的 P50/P95 延迟。启用 `--verify-codec` 还会启动 Jazzy 官方解码器，检查尺寸、无效像素和量化值，此时统计包括解码器。纯 CPU 30 Hz 以目标机测量为准。

在已加载工作区的终端运行 `bash scripts/bench_cpu_gpu.sh rgb.jpg results/155h cpu` 可复测 CPU 全套指标；带 NVIDIA 显卡的机器把末尾参数改为 `cpu+cuda`。同一张 RGB 使用不同时间戳发送，测试图像内容影响 PNG 耗时。模型耗时包含颜色归一化、内部缩放、推理和深度回传到 CPU 内存。两个订阅端的计时还包括输入传输、压缩和输出传输。

```bash
ros2 run depth_cam benchmark --image rgb.jpg --backend depth_pro_2 --device cuda --precision fp16 --model-only
ros2 run depth_cam benchmark --image rgb.jpg --backend dav2_metric --device cuda --precision fp16 --hz 30 --seconds 60
```

## 绝对深度和视频稳定性评估

`evaluate` 接受一个 JSON 数组，每项含 `rgb`、`depth`、`meters_per_unit` 和行优先九元素相机矩阵 `k`。路径相对清单文件；两张图须已配准且尺寸相同。可附 `d` 和 `distortion_model`。毫米图的比例为 0.001，KITTI 的比例为 0.00390625。零深度无效。程序逐图比较真实米值，给出有效覆盖率、AbsRel、RMSE，以及相邻参考像素深度跳变超过 10% 的边缘 AbsRel。汇总对单张图等权。

```bash
ros2 run depth_cam evaluate samples.json --scene indoor --backend dav2_metric --precision int8 --json results/quality.json
ros2 run depth_cam evaluate samples.json --scene indoor --backend depth_pro_2 --video clip.mp4 --fx 800 --window 4
```

视频选项按连续帧计时，在相邻帧 RGB 各通道变化均不超过 2 的像素上估计深度相对变化。此数值只用于同一片段上的窗口对照。`--fx` 以视频实际像素宽度为准。

## 复现公开数据对比

```bash
sudo apt install ffmpeg
python -m pip install 'fsspec[http]' matplotlib
python scripts/public_samples.py ~/.cache/depth_cam/datasets
python scripts/compare_public.py ~/.cache/depth_cam/datasets/tum.json --dataset tum
python scripts/compare_public.py ~/.cache/depth_cam/datasets/kitti.json --dataset kitti
```

两种模型在相同有效像素上比较。报告给出带符号误差与绝对误差各自的最小值、最大值、均值和中位数，另附 RMSE、AbsRel、覆盖率及逐帧表格。[评估协议与实测报告](docs/comparison/REPORT.zh-CN.md)

## 授权与引用

ROS 节点和脚本采用 [Apache License 2.0](LICENSE-APACHE-2.0)，仓库保留[初始 MIT 许可声明](LICENSE)。模型权重、数据集及衍生图像分别遵循其来源条款。[模型与数据署名](docs/comparison/ATTRIBUTION.md)

## KITTI、TUM 与奥比 Astra Pro 实测

单位为米。每行在两种模型和传感器都有效的像素上汇总。DAV2 的画布为 476×266，KITTI 用室外权重，其他两组用室内权重。

| 数据集 / 帧数 | 模型 | 最小绝对误差 | 最大绝对误差 | 平均绝对误差 | 中位绝对误差 |
|---|---|---:|---:|---:|---:|
| TUM / 96 | Depth Pro 2 S | 0.000 | 2.815 | 0.232 | 0.178 |
| TUM / 96 | DAV2 Metric Small | 0.000 | 3.553 | 0.769 | 0.741 |
| KITTI / 24 | Depth Pro 2 S | 9.54e-07 | 4272.083 | 2.683 | 1.098 |
| KITTI / 24 | DAV2 Metric Small | 0.000134 | 56.651 | 16.449 | 14.057 |
| Astra Pro / 32 | Depth Pro 2 S | 4.77e-07 | 0.479 | 0.243 | 0.265 |
| Astra Pro / 32 | DAV2 Metric Small | 0.302 | 0.814 | 0.606 | 0.613 |

KITTI 宽画幅改用 924×266 画布时，DAV2 的 MAE 从 16.449 m 降到 3.107 m。Astra 这段近景中，有效参考只覆盖整幅图像约 8.8%，两个模型在这部分都偏远。[KITTI 画布复测](docs/comparison/kitti-native/kitti-summary.json) · [奥比差分图、视频和复现方法](docs/comparison/astra/README.md)
