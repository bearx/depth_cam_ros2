# CPU 上的 720p 双路深度

[English](README.en.md) · [配置与部署](../../../README.zh-CN.md) · [JSON](measurements.json)

测试机为 Ryzen 9 5900HX，WSL2 Ubuntu 24.04、ROS 2 Jazzy、PyTorch 2.15.0+cpu 和 OpenVINO 2026.4.1。本组使用 4 个推理线程、Cyclone DDS 本机配置、标准 PNG 和原始 32FC1。RGB、推理和两个订阅回调在同一主机，深度节点独立进程。720p 输入使用 32 张有标定的 Astra Pro 实拍图循环回放，每张到达的图都参与选择。预热后按唯一源时间戳统计双路实收。

| 配置 | 输入 fps | 时长 s | 双路配对 fps | 排空后配对 / 发送 | 推理 P50 / P95 ms | 端到端 P50 / P95 ms |
|---|---:|---:|---:|---:|---:|---:|
| Apple S 512 FP32 | 30 | 20 | 3.35 | 69 / 600 | 281.9 / 345.0 | 337.0 / 403.5 |
| DAV2 266 FP32 | 30 | 20 | 5.85 | 119 / 600 | 161.6 / 189.8 | 211.1 / 245.5 |
| Apple S 224 FP32 | 30 | 60 | 13.12 | 790 / 1800 | 68.5 / 86.2 | 150.6 / 178.4 |
| DAV2 140 FP32 | 30 | 60 | 18.33 | 1103 / 1800 | 47.0 / 64.9 | 130.3 / 159.0 |
| Apple S 224 FP32 | 10 | 60 | 10.00 | 600 / 600 | 59.0 / 72.5 | 88.3 / 109.1 |
| DAV2 140 FP32 | 10 | 60 | 9.98 | 600 / 600 | 43.6 / 65.7 | 72.3 / 107.5 |

fps 只计窗口内两路都已到达的帧。结束时仍在途的最后几帧可在排空期间补齐。30 Hz 过载时输入队列覆盖最老的等待帧，10 Hz 单独复测能否跟上源。端到端延迟从发布 RGB 开始，到同一源帧两个订阅中较晚的一次回调。JSON 含逐秒帧数和最大到达间隔。CPU 调度、相机驱动和其他进程会影响结果。155H 仍需目标机实测。

## 不降低推理分辨率时的 CPU 速度

同一台 5900HX 使用 8 个推理线程，以 10 Hz 回放有标定的 720p Astra RGB。每次预热 4 帧，按时间戳统计窗口内原始深度和压缩深度都到达的帧。Depth Pro 2 S 使用 4 帧时序窗口，DAV2 使用室内权重。每行都是独立运行。[逐段耗时与逐秒计数](fixed-resolution.json)

| 模型、网络输入或画布、精度 | 窗内配对 / 已发 | 双路配对 fps | 推理 P50 / P95（ms） |
|---|---:|---:|---:|
| Depth Pro 2 S · 512×288 · FP32 | 117 / 300 | 3.90 | 244.6 / 294.2 |
| DAV2 · 476×266 · FP32 | 163 / 300 | 5.43 | 170.6 / 227.7 |
| DAV2 · 476×266 · INT8 | 165 / 300 | 5.50 | 167.8 / 229.4 |
| Depth Pro 2 S · 1280×720 · FP32 | 11 / 350 | 0.31 | 3176.8 / 3501.9 |
| DAV2 · 1288×728 · FP32 | 11 / 300 | 0.37 | 2613.4 / 2809.0 |

所有行的相机输入和双路输出都是 1280×720。Depth Pro 2 的 `depth_pro.max_side: 0` 保留源尺寸。DAV2 要求画布宽高都是 14 的倍数，设置 `dav2.short_side: 728` 和 `dav2.canvas_width: 1288` 后，预处理将 RGB 等比例放大约 0.6%，再补齐上下边缘。10 fps 的单工作线程预算为 100 ms/帧，两种模型在默认推理尺寸下已超出预算，保留全幅细节时差距更大。155H 的 CPU 吞吐仍需实机验证。

使用下文复测环境和 Astra 序列，完整尺寸的两组命令如下。

```bash
ros2 run depth_cam prepare_metric --scene indoor --short-side 728 --canvas-width 1288
bench=(ros2 run depth_cam benchmark --sequence results/astra-720/astra.json --device cpu
       --cpu-threads 8 --hz 10 --warmup 4 --stages)
"${bench[@]}" --backend depth_pro_2 --window 4 --max-side 0 --seconds 35 --drain 14
"${bench[@]}" --backend dav2_metric --precision fp32 --short-side 728 --canvas-width 1288 --seconds 30 --drain 8
```

## Astra Pro 在线输入

| 模型 | RGB fps | 原始深度 fps | PNG fps | 排空后同时匹配到输入和两路的帧数 |
|---|---:|---:|---:|---:|
| Depth Pro 2 S | 31.59 | 11.40 | 11.40 | 342 / 948 |
| DAV2 | 31.43 | 16.13 | 16.13 | 484 / 943 |

实机使用 fast720 模式，第三个进程用 sensor-data QoS 订阅相机和两路深度，每个模型独立测 30 秒。

## 米制精度

| 数据集 | 模型 | 默认 MAE (m) | 快速 MAE (m) | 快速绝对误差中位数 (m) | 快速有向均值 (m) |
|---|---|---:|---:|---:|---:|
| TUM (96) | Depth Pro 2 S | 0.232 | 0.496 | 0.400 | +0.477 |
| TUM (96) | DAV2 Metric Small | 0.769 | 1.377 | 1.176 | +1.373 |
| KITTI (24) | Depth Pro 2 S | 2.683 | 4.918 | 2.203 | +0.545 |
| KITTI (24) | DAV2 Metric Small | 16.449 | 8.526 | 5.504 | -1.342 |
| ASTRA (32) | Depth Pro 2 S | 0.243 | 0.588 | 0.624 | +0.588 |
| ASTRA (32) | DAV2 Metric Small | 0.606 | 0.950 | 0.947 | +0.950 |

默认列来自同一批 RGB-D 数据的已发布 FP32 结果。两次均按当次两个模型与参考共同有效的像素汇总，保留原始米制尺度。短边/长边仅控制网络输入尺寸，两路输出始终使用 RGB 网格。Astra 参考覆盖约 8.8%，TUM 和 Astra 的偏远表明室内距离精度付出了明显代价。KITTI 使用室外权重。本表两档都使用约 16:9 的 DAV2 画布，另有针对宽画幅的单独对比。 [KITTI](../kitti-native/kitti-summary.json) · [TUM](tum-frames.csv) · [KITTI CSV](kitti-frames.csv) · [Astra CSV](astra-frames.csv)

同尺寸的 PyTorch 动态 INT8 全 Linear 量化试验在 TUM / KITTI / Astra 的 MAE 分别为 1.984 / 9.230 / 2.099 m。发布的 Apple 快速档使用 FP32。

![CPU 快速档，TUM 第 33 帧及有向误差](tum-fast-033.png)

[同一帧的默认配置](../tum-033.png) · [素材署名](../ATTRIBUTION.md)

## 复测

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
