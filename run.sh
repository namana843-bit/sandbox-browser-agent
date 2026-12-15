#!/usr/bin/env bash
# Run one task in the sandbox.
#   LLM_API_KEY=... LLM_BASE_URL=... LLM_MODEL=... ./run.sh "your task"
# The key is read from the environment at run time; it is never written to a file
# here. Add --script scripts/form.json to replay a fixed action list instead of a model.
set -euo pipefail
mkdir -p runs uploads downloads state
docker run --rm --read-only --tmpfs /tmp --security-opt no-new-privileges --cap-drop ALL \
  --memory 2g --pids-limit 512 --shm-size 1g \
  -e LLM_API_KEY -e LLM_BASE_URL -e LLM_MODEL -e SBAGENT_SECRET_CMD -e SBAGENT_VISION \
  -e SBAGENT_KEEP_IMAGES \
  -v "$PWD/runs:/app/runs" -v "$PWD/uploads:/app/uploads:ro" \
  -v "$PWD/downloads:/app/downloads" -v "$PWD/state:/app/state" \
  sbagent "$@"
