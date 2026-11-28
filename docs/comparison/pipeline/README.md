# 720p ROS 双路吞吐与延迟

[English](README.en.md) · [项目配置](../../../README.zh-CN.md) · [JSON](measurements.json)

2026-11-28，RTX 3080 Laptop、Ryzen 9 5900HX、Windows / WSL2、Ubuntu 24.04、ROS 2 Jazzy。30 Hz 输入，每帧推理，输出 1280×720 的米制 32FC1 和标准 inverse-depth PNG。模型和内部推理尺寸保持一致，Apple S 最长边 512、窗口 4，DAV2 Metric Small 室内画布 476×266，GPU FP16。显卡上跑得过 30 Hz 只说明模型单独运行时的吞吐。原节点每帧还串行承担量化、PNG 和两次 DDS 发布，因此输入回调不断覆盖等待推理的帧。

## 实收与漂移

源时间戳去重。原始/压缩帧数为停止输入并排空 2–3 秒后的计数；双路 Hz 只统计测量窗口结束前两路都收到的帧。延迟从 RGB 开始发布到较晚的输出回调。每次使用独立子进程运行节点，预热后开始计数。

| 配置 | 模型 | 输入 | 原始 / 压缩 | 排空后配对 | 窗口内双路 Hz | 配对延迟 P50 / P95 ms |
|---|---|---:|---:|---:|---:|---:|
| 串行 / 固定图 | Depth Pro 2 | 900 | 323 / 323 | 323 | 10.70 | 120.0 / 175.7 |
| 串行 / 固定图 | DAV2 | 900 | 400 / 400 | 400 | 13.26 | 107.6 / 131.5 |
| 原生 PNG + 推理与输出重叠 | Depth Pro 2 | 900 | 700 / 700 | 700 | 23.27 | 89.6 / 120.1 |
| 原生 PNG + 推理与输出重叠 | DAV2 | 900 | 577 / 578 | 577 | 19.17 | 109.9 / 189.1 |
| 再加 CUDA Graph / 队列 4 | Depth Pro 2 | 900 | 872 / 871 | 862 | 28.60 | 100.4 / 258.6 |
| 再加 CUDA Graph / 队列 4 | DAV2 | 900 | 893 / 892 | 891 | 29.63 | 63.8 / 226.9 |
| 两阶段 + Cyclone 本机 / 队列 6 | Depth Pro 2 | 1800 | 1741 / 1741 | 1741 | 29.00 | 54.6 / 345.9 |
| 两阶段 + Cyclone 本机 / 队列 6 | DAV2 | 1800 | 1783 / 1783 | 1783 | 29.70 | 55.7 / 309.9 |
| 最终三阶段 / Cyclone 固定图 | Depth Pro 2 | 1800 | 1697 / 1697 | 1697 | 28.27 | 60.0 / 320.1 |
| 最终三阶段 / Cyclone 固定图 | DAV2 | 1800 | 1794 / 1794 | 1794 | 29.86 | 61.1 / 281.0 |
| 最终三阶段 / Fast DDS 共享内存固定图 | Depth Pro 2 | 1800 | 1800 / 1800 | 1800 | 29.98 | 41.5 / 56.6 |
| 最终三阶段 / Fast DDS 共享内存固定图 | DAV2 | 1800 | 1800 / 1800 | 1800 | 29.98 | 44.1 / 57.1 |
| 最终三阶段 / Cyclone 实拍序列 | Depth Pro 2 | 1800 | 1800 / 1800 | 1800 | 29.97 | 60.7 / 99.7 |
| 最终三阶段 / Cyclone 实拍序列 | DAV2 | 1800 | 1800 / 1800 | 1800 | 29.98 | 53.7 / 88.4 |
| CPU FP32 / 固定图 | Depth Pro 2 | 600 | 51 / 51 | 51 | 2.45 | 448.1 / 530.8 |
| CPU FP32 / 固定图 | DAV2 | 600 | 84 / 84 | 84 | 4.10 | 287.1 / 382.3 |
| 最终三阶段 / 共享内存实拍序列复测 | Depth Pro 2 | 1800 | 1798 / 1798 | 1798 | 29.95 | 66.0 / 202.8 |
| 最终三阶段 / 共享内存实拍序列复测 | DAV2 | 1800 | 1798 / 1798 | 1798 | 29.95 | 72.6 / 196.8 |

固定图在计时前载入并缩放，使用合成标定、已校正输入，适合复测传输和编码成本。序列回放预载 32 张不同的 Astra 720p RGB，按 30 Hz 循环发送，使用实机 K/D，计入去畸变和恢复深度到原像素网格的成本。两个模型分别运行。测试机同时承担桌面工作，部分固定图实验期间还运行其他相机采集，逐秒波动和丢帧均保留。

同一 CPU、同一图像与 20 秒窗口下，DAV2 短边 196 得到 4.90 Hz，为 Depth Pro 2 的 2.00 倍；短边 140 为 11.70 Hz（4.78 倍），输入到网络的细节随之减少。155H 仍需目标硬件实测。

## 逐段耗时

| 阶段（ms，P50 / P95） | 串行 Apple | Cyclone Apple | 共享内存 Apple | 串行 DAV2 | Cyclone DAV2 | 共享内存 DAV2 |
|---|---:|---:|---:|---:|---:|---:|
| 输入 publish 调用 | 3.8 / 6.0 | 2.9 / 5.2 | 2.3 / 3.7 | 3.7 / 6.0 | 3.1 / 5.9 | 2.4 / 3.8 |
| 输入 publish 入口 → RGB 回调 | 6.4 / 13.2 | 5.4 / 10.8 | 4.0 / 7.1 | 6.2 / 12.6 | 5.0 / 10.7 | 4.4 / 7.6 |
| 等待推理 | 18.6 / 31.3 | 0.6 / 175.4 | 0.5 / 0.8 | 15.5 / 29.9 | 0.5 / 154.4 | 0.5 / 0.9 |
| 颜色转换与校正 | 0.6 / 2.1 | 0.6 / 4.8 | 0.5 / 3.0 | 0.5 / 1.1 | 0.5 / 2.1 | 0.5 / 3.3 |
| 模型含缩放、传输与读回 | 35.1 / 67.0 | 16.1 / 24.7 | 12.1 / 17.0 | 28.1 / 48.4 | 21.0 / 25.5 | 15.7 / 21.2 |
| 等待编码线程 | — | 0.2 / 53.9 | 0.1 / 0.8 | — | 0.1 / 40.3 | 0.1 / 0.2 |
| 深度恢复、无效值与原始消息 | 5.2 / 8.4 | 3.5 / 15.2 | 2.1 / 3.9 | 1.8 / 3.4 | 1.3 / 11.4 | 0.9 / 1.9 |
| 逆深度量化（快速路径含行滤波） | 7.9 / 13.2 | 3.5 / 7.1 | 2.3 / 3.2 | 5.3 / 9.8 | 2.7 / 5.0 | 1.6 / 2.5 |
| PNG 编码和压缩消息打包 | 29.3 / 39.3 | 13.2 / 22.3 | 7.9 / 11.5 | 28.5 / 34.0 | 13.9 / 22.2 | 8.2 / 11.8 |
| 等待发布线程 | — | 0.4 / 1.3 | 0.6 / 1.0 | — | 0.2 / 0.5 | 0.1 / 0.3 |
| 原始深度 publish 调用 | 5.7 / 9.2 | 3.8 / 6.8 | 2.0 / 3.3 | 5.1 / 7.9 | 3.9 / 6.3 | 2.1 / 3.3 |
| 压缩深度 publish 调用 | 0.9 / 1.6 | 0.7 / 1.7 | 0.4 / 0.8 | 0.8 / 1.6 | 0.7 / 1.6 | 0.5 / 0.8 |
| 原始 publish 入口 → 原始订阅回调 | 12.4 / 19.5 | 13.1 / 21.6 | 8.1 / 12.3 | 12.0 / 17.4 | 13.0 / 21.5 | 8.6 / 11.7 |
| 压缩 publish 入口 → 压缩订阅回调 | 9.0 / 17.1 | 11.3 / 21.6 | 9.2 / 12.6 | 8.9 / 19.7 | 11.2 / 22.9 | 9.0 / 11.8 |

同一台机器的单调时钟，按时间戳连接进程内外的事件。这里只对双路实际收到的帧取分位数。publish 调用与传输区间互相重叠，各行的 P95 不能相加。三个有界阶段分别做推理、编码、按序成对发布。输入等待队列满时覆盖最老的待推理帧，输出阶段有背压。CUDA Graph 重放固定形状的网络计算，Apple 在时序缓存填满后逐槽捕获。PNG 仍使用相同逆深度量化，原生编码采用 Sub 行滤波和 libdeflate。

固定图的平均压缩负载从 647 到 682 KiB（Apple）、631 到 741 KiB（DAV2）。原始 32FC1 每帧 3,600 KiB。压缩速度的收益伴随一定带宽增加。

## Astra Pro · 实机在线

另启相机驱动的 fast720 实时档，UVC 彩色 1280×800、OpenNI 深度 640×480 标称 30 Hz，驱动发布裁剪后的 1280×720 彩图和标定。关闭深度平滑与补洞。第三个进程直接订阅 RGB、原始和压缩深度，使用 sensor-data QoS；连续测 30 秒，按源戳再排空 1 秒。开始和结束窗口附近有在途帧，因此窗口内单路计数可比该窗口的源帧数略高。

| 模型 | 输入 Hz | 原始 Hz | 压缩 Hz | 输入戳匹配 / 输入 | 到达间隔 P95，原始 / 压缩 ms |
|---|---:|---:|---:|---:|---:|
| Depth Pro 2 | 29.53 | 29.47 | 29.47 | 885 / 886 | 64.1 / 65.5 |
| DAV2 | 29.66 | 29.70 | 29.66 | 890 / 890 | 59.3 / 60.7 |

在 Cyclone DDS 的 60 秒实拍回放中，每个模型的每路均收齐 1,800 帧；原始/压缩最大间隔分别是 Apple 76.8/82.2 ms、DAV2 81.1/77.5 ms。实机在线输入本身约 29.5–29.7 Hz，输出基本跟随。平均吞吐达到相机帧率，但无法承诺每一帧都在 33.3 ms 内到达。[独立实拍误差测试](../astra/README.md)

## 复测与校验

```bash
# From the package root, after sourcing Jazzy, the GPU venv and workspace.
export RMW_IMPLEMENTATION=rmw_cyclonedds_cpp ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST
export CYCLONEDDS_URI="file://$(pwd)/config/cyclone-loopback.xml"
export OMP_NUM_THREADS=4 OPENBLAS_NUM_THREADS=1
# 使用自己的 RGB 测试图。PNG 编码耗时随画面内容变化。
for model in depth_pro_2 dav2_metric; do
  ros2 run depth_cam benchmark --image /path/to/your/rgb.png \
    --backend "$model" --device cuda --precision fp16 --cuda-graph --input-queue-depth 6 \
    --hz 30 --seconds 60 --warmup 10 --drain 2 --stages --json "results/$model.json"
done
# Calibrated replay: replace --image ... with --sequence results/astra-720/astra.json.
# Optional --trace results/timing.jsonl keeps an entry for every source timestamp.
# An already running camera driver and depth node:
python scripts/measure_live.py --seconds 30 --json results/live.json
# Official Jazzy decoder in its own process:
ros2 run depth_cam benchmark --image /path/to/your/rgb.png --backend dav2_metric \
  --device cuda --precision fp16 --cuda-graph --transport compressed --sample 3 --hz 0 --verify-codec
```

共享内存实验在所有进程设置 `RMW_IMPLEMENTATION=rmw_fastrtps_cpp` 和 `FASTRTPS_DEFAULT_PROFILES_FILE=$PWD/config/fastdds-shm.xml`，使用同主机的 64 MiB 共享内存段。GPU 图与即时推理用 16 张不同实拍图加重置后的 4 张进行逐像素对照，两模型最大绝对差都是 0 m。官方 Jazzy 插件解码后逐像素验证有效域和量化误差。
