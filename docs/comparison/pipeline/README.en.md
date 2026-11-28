# 720p ROS throughput and latency

[中文](README.md) · [Deployment](../../../README.md) · [JSON](measurements.json)

2026-11-28, RTX 3080 Laptop, Ryzen 9 5900HX, Windows/WSL2, Ubuntu 24.04 and ROS 2 Jazzy. A 30 Hz source selects every frame. Both outputs are 1280×720, metric 32FC1 and a standard inverse-depth PNG. The GPU runs keep FP16, Apple S at longest side 512/window 4, DAV2 indoor Metric Small at 476×266. Model-only timing excluded quantization, PNG and both DDS publications. The serial worker performed all of them before accepting its next input, overwriting waiting RGB frames under load.

## Subscriber throughput and jitter

Counts are unique source stamps after a 2–3 s drain. Paired Hz includes only stamps received on both topics before the measurement window closed. Latency runs from RGB publish entry to the later subscriber callback. Each run starts a separate depth-node process and excludes warmup.

| Configuration | Model | Sent | Raw / PNG | Paired after drain | Paired Hz in window | Pair latency P50 / P95 ms |
|---|---|---:|---:|---:|---:|---:|
| Serial / fixture | Depth Pro 2 | 900 | 323 / 323 | 323 | 10.70 | 120.0 / 175.7 |
| Serial / fixture | DAV2 | 900 | 400 / 400 | 400 | 13.26 | 107.6 / 131.5 |
| Native PNG + output worker | Depth Pro 2 | 900 | 700 / 700 | 700 | 23.27 | 89.6 / 120.1 |
| Native PNG + output worker | DAV2 | 900 | 577 / 578 | 577 | 19.17 | 109.9 / 189.1 |
| Add CUDA Graph / queue 4 | Depth Pro 2 | 900 | 872 / 871 | 862 | 28.60 | 100.4 / 258.6 |
| Add CUDA Graph / queue 4 | DAV2 | 900 | 893 / 892 | 891 | 29.63 | 63.8 / 226.9 |
| Two workers + Cyclone loopback / queue 6 | Depth Pro 2 | 1800 | 1741 / 1741 | 1741 | 29.00 | 54.6 / 345.9 |
| Two workers + Cyclone loopback / queue 6 | DAV2 | 1800 | 1783 / 1783 | 1783 | 29.70 | 55.7 / 309.9 |
| Final three workers / Cyclone fixture | Depth Pro 2 | 1800 | 1697 / 1697 | 1697 | 28.27 | 60.0 / 320.1 |
| Final three workers / Cyclone fixture | DAV2 | 1800 | 1794 / 1794 | 1794 | 29.86 | 61.1 / 281.0 |
| Final three workers / Fast DDS SHM fixture | Depth Pro 2 | 1800 | 1800 / 1800 | 1800 | 29.98 | 41.5 / 56.6 |
| Final three workers / Fast DDS SHM fixture | DAV2 | 1800 | 1800 / 1800 | 1800 | 29.98 | 44.1 / 57.1 |
| Final three workers / Cyclone real-frame replay | Depth Pro 2 | 1800 | 1800 / 1800 | 1800 | 29.97 | 60.7 / 99.7 |
| Final three workers / Cyclone real-frame replay | DAV2 | 1800 | 1800 / 1800 | 1800 | 29.98 | 53.7 / 88.4 |
| CPU FP32 / fixture | Depth Pro 2 | 600 | 51 / 51 | 51 | 2.45 | 448.1 / 530.8 |
| CPU FP32 / fixture | DAV2 | 600 | 84 / 84 | 84 | 4.10 | 287.1 / 382.3 |
| Final three workers / SHM real-frame repeat | Depth Pro 2 | 1800 | 1798 / 1798 | 1798 | 29.95 | 66.0 / 202.8 |
| Final three workers / SHM real-frame repeat | DAV2 | 1800 | 1798 / 1798 | 1798 | 29.95 | 72.6 / 196.8 |

The fixture was resized before timing and uses synthetic calibration with rectified input. The 30 Hz replay cycles 32 distinct Astra RGB frames with the measured calibration, including rectification and restoration to the original pixel grid. Models run separately. This desktop also handled other work, including concurrent camera acquisition during parts of the fixed-image experiments. The JSON retains drops and one-second counts.

On the same CPU, fixture and 20 s window, DAV2 at short side 196 delivered 4.90 Hz (2.00× Depth Pro 2). Short side 140 delivered 11.70 Hz (4.78×) at reduced network resolution. Core Ultra 7 155H remains unmeasured.

## Stage timings

| Stage (ms, P50 / P95) | Serial Apple | Cyclone Apple | SHM Apple | Serial DAV2 | Cyclone DAV2 | SHM DAV2 |
|---|---:|---:|---:|---:|---:|---:|
| Source publish call | 3.8 / 6.0 | 2.9 / 5.2 | 2.3 / 3.7 | 3.7 / 6.0 | 3.1 / 5.9 | 2.4 / 3.8 |
| Source publish entry → RGB callback | 6.4 / 13.2 | 5.4 / 10.8 | 4.0 / 7.1 | 6.2 / 12.6 | 5.0 / 10.7 | 4.4 / 7.6 |
| Inference queue | 18.6 / 31.3 | 0.6 / 175.4 | 0.5 / 0.8 | 15.5 / 29.9 | 0.5 / 154.4 | 0.5 / 0.9 |
| Color conversion / rectification | 0.6 / 2.1 | 0.6 / 4.8 | 0.5 / 3.0 | 0.5 / 1.1 | 0.5 / 2.1 | 0.5 / 3.3 |
| Model including resize and transfers | 35.1 / 67.0 | 16.1 / 24.7 | 12.1 / 17.0 | 28.1 / 48.4 | 21.0 / 25.5 | 15.7 / 21.2 |
| Wait for encoder | — | 0.2 / 53.9 | 0.1 / 0.8 | — | 0.1 / 40.3 | 0.1 / 0.2 |
| Restore, sanitize and pack raw | 5.2 / 8.4 | 3.5 / 15.2 | 2.1 / 3.9 | 1.8 / 3.4 | 1.3 / 11.4 | 0.9 / 1.9 |
| Inverse quantization (fast path includes row filter) | 7.9 / 13.2 | 3.5 / 7.1 | 2.3 / 3.2 | 5.3 / 9.8 | 2.7 / 5.0 | 1.6 / 2.5 |
| PNG encode and message assembly | 29.3 / 39.3 | 13.2 / 22.3 | 7.9 / 11.5 | 28.5 / 34.0 | 13.9 / 22.2 | 8.2 / 11.8 |
| Wait for publisher | — | 0.4 / 1.3 | 0.6 / 1.0 | — | 0.2 / 0.5 | 0.1 / 0.3 |
| Raw publish call | 5.7 / 9.2 | 3.8 / 6.8 | 2.0 / 3.3 | 5.1 / 7.9 | 3.9 / 6.3 | 2.1 / 3.3 |
| PNG publish call | 0.9 / 1.6 | 0.7 / 1.7 | 0.4 / 0.8 | 0.8 / 1.6 | 0.7 / 1.6 | 0.5 / 0.8 |
| Raw publish entry → raw callback | 12.4 / 19.5 | 13.1 / 21.6 | 8.1 / 12.3 | 12.0 / 17.4 | 13.0 / 21.5 | 8.6 / 11.7 |
| PNG publish entry → PNG callback | 9.0 / 17.1 | 11.3 / 21.6 | 9.2 / 12.6 | 8.9 / 19.7 | 11.2 / 22.9 | 9.0 / 11.8 |

Both processes share one host monotonic clock. Percentiles use paired, delivered stamps. Publish calls overlap delivery intervals and stage percentiles cannot be added. Bounded queues connect inference, encoding and ordered paired publication. Input overflow replaces the oldest waiting frame. Output queues exert backpressure. CUDA Graphs replay fixed-shape operations, with one graph per filled Apple temporal-cache slot. Native PNG uses the same quantization with a Sub scanline filter and libdeflate.

Mean fixed-image payload grew from 647 to 682 KiB (Apple) and from 631 to 741 KiB (DAV2). Raw 32FC1 is 3,600 KiB per frame. The faster encoder uses more bandwidth.

## Astra Pro · live camera

The live fast720 driver mode captures 1280×800 UVC RGB and nominal 30 Hz 640×480 depth, and publishes cropped 1280×720 color and calibration. Sensor smoothing and hole filling were disabled. A third process subscribed directly to RGB, raw depth and PNG with sensor-data QoS for 30 s, then matched stamps after a 1 s drain. Frames in flight at the window boundaries can make a per-topic count slightly higher than the concurrent RGB count.

| Model | RGB Hz | Raw Hz | PNG Hz | Matched source stamps / observed RGB | Interarrival P95, raw / PNG ms |
|---|---:|---:|---:|---:|---:|
| Depth Pro 2 | 29.53 | 29.47 | 29.47 | 885 / 886 | 64.1 / 65.5 |
| DAV2 | 29.66 | 29.70 | 29.66 | 890 / 890 | 59.3 / 60.7 |

In the Cyclone DDS 60 s recorded-frame replays both topics received all 1,800 frames per model. Maximum interarrival gaps for raw/PNG were 76.8/82.2 ms (Apple) and 81.1/77.5 ms (DAV2). The physical camera supplied about 29.5–29.7 Hz live and output rates tracked it. These are sustained average rates with measurable jitter. [Separate sensor-depth accuracy test](../astra/README.md)

## Reproduction and validation

```bash
# From the package root, after sourcing Jazzy, the GPU venv and workspace.
export RMW_IMPLEMENTATION=rmw_cyclonedds_cpp ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST
export CYCLONEDDS_URI="file://$(pwd)/config/cyclone-loopback.xml"
export OMP_NUM_THREADS=4 OPENBLAS_NUM_THREADS=1
# Supply your own RGB image. PNG encoding time depends on scene content.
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

For the same-host shared memory run, all processes used `RMW_IMPLEMENTATION=rmw_fastrtps_cpp` and `FASTRTPS_DEFAULT_PROFILES_FILE=$PWD/config/fastdds-shm.xml` with a 64 MiB SHM segment. Both GPU models matched eager inference pixel-for-pixel on 16 distinct frames plus four after a reset (maximum absolute difference 0 m). A separate official Jazzy decoder verified per-pixel validity and inverse quantization.
