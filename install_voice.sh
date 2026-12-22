#!/usr/bin/env bash
set -euo pipefail
dir="${1:?model directory}"
mkdir -p "$dir"
base=https://huggingface.co/ozgurguler/piper-tr-antalia-medium/resolve/22b2a016887632416c2a5fb2de515c3957077e47
file=tr_TR-antalia-medium.onnx
curl -fLsS --retry 2 --max-time 80 "$base/$file" -o "$dir/$file"
printf '%s  %s\n' 8da26b23b8855ce9fcd600a8756dc2cbeed6f9014e899d90df637c899e03cdf4 "$dir/$file" | sha256sum -c -
curl -fLsS --retry 2 --max-time 30 "$base/$file.json" -o "$dir/$file.json"
printf '%s  %s\n' e6ff7446c60e0f7e62fc972bd99f3c68a9f0a45ee48d3f508dcde764e8501f3f "$dir/$file.json" | sha256sum -c -
