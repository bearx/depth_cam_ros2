#!/usr/bin/env bash
# Usage: bash scripts/bench_cpu_gpu.sh path/to/rgb.jpg results/155h cpu
set -euo pipefail
image="${1:?provide a real RGB image}"
out="${2:-results/$(hostname)}"
devices="${3:-cpu}"
if [[ "$devices" != cpu && "$devices" != cpu+cuda ]]; then
  echo "Select cpu or cpu+cuda" >&2
  exit 2
fi
mkdir -p "$out"
{
  date -Is
  uname -a
  lscpu
  command -v nvidia-smi >/dev/null && nvidia-smi --query-gpu=name,driver_version,memory.total --format=csv
  printenv RMW_IMPLEMENTATION || true
} > "$out/hardware.txt"
run() {
  local label=$1
  shift
  ros2 run depth_cam benchmark --image "$image" --json "$out/$label.json" "$@"
}
for backend in depth_pro_2 dav2_metric; do
  for precision in fp32 $([[ "$backend" == dav2_metric ]] && echo int8); do
    if [[ "$precision" == int8 && ! -f "$HOME/.cache/depth_cam/ir/dav2-metric-indoor-266x476-int8.xml" ]]; then
      echo "Skipping INT8 until a calibrated IR is prepared" >&2
      continue
    fi
    common=(--backend "$backend" --device cpu --precision "$precision")
    run "${backend}_cpu_${precision}_model" "${common[@]}" --model-only
    run "${backend}_cpu_${precision}_throughput" "${common[@]}" --hz 0
    run "${backend}_cpu_${precision}_30hz" "${common[@]}" --hz 30 --seconds 60
  done
  if [[ "$devices" == cpu+cuda ]]; then
    for precision in fp32 fp16; do
      common=(--backend "$backend" --device cuda --precision "$precision")
      run "${backend}_cuda_${precision}_model" "${common[@]}" --model-only
      run "${backend}_cuda_${precision}_throughput" "${common[@]}" --hz 0
    done
    run "${backend}_cuda_fp16_30hz" --backend "$backend" --device cuda --precision fp16 --hz 30 --seconds 60
  fi
done
