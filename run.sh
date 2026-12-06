#!/usr/bin/env bash
# Usage: LLM_API_KEY=... ./run.sh "your task"
set -euo pipefail
docker build -t sbagent .
mkdir -p runs
docker run --rm --read-only --tmpfs /tmp --security-opt no-new-privileges --cap-drop ALL \
  --memory 2g --pids-limit 512 --shm-size 1g \
  -e LLM_API_KEY -e LLM_BASE_URL -e LLM_MODEL \
  -v "$PWD/runs:/app/runs" sbagent "$@"
