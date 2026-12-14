#!/usr/bin/env bash
# Start, stop and check the OTel Demo while keeping memory pressure low.
#
# Usage (the Makefile wraps these as make up / make down / make status):
#   scripts/demo.sh up      # unload local LLMs, start OrbStack, start the demo, wait until healthy
#   scripts/demo.sh down    # stop the demo, then quit OrbStack so macOS gets its memory back
#   scripts/demo.sh status  # what is running, top memory users, macOS free-memory level
#
# Why: on an 8 GB Mac, Docker (3-5 GB), a local model (~3 GB) and an editor don't fit
# together. Only one heavy thing runs at a time.

# Stop on any error (-e), on unset variables (-u), and if any part of a pipe fails.
set -euo pipefail

# Always run from the repo root, so relative paths work wherever the script is called from.
cd "$(dirname "$0")/.."

# Demo folder: OTEL_DEMO_DIR from .env if it is set there, otherwise the default.
DEMO_DIR="../opentelemetry-demo"
if [[ -f .env ]] && grep -qE '^OTEL_DEMO_DIR=' .env; then
  DEMO_DIR="$(grep -E '^OTEL_DEMO_DIR=' .env | tail -1 | cut -d= -f2- | tr -d '"')"
fi
DEMO_URL="http://localhost:8080/"
# First boot can take ~10 minutes while images load; later boots are much faster.
HEALTH_TIMEOUT_S=900

log() { printf '[demo] %s\n' "$*"; }

# True when the Docker engine inside OrbStack answers.
docker_ready() { docker info >/dev/null 2>&1; }

stop_local_models() {
  # Unload Ollama models from RAM. Skipped quietly if Ollama isn't installed or running.
  command -v ollama >/dev/null 2>&1 || return 0
  local models
  # `ollama ps` prints a header line, then one model per line; the name is column 1.
  models="$(ollama ps 2>/dev/null | awk 'NR > 1 {print $1}')" || return 0
  for model in $models; do
    log "unloading local model $model"
    ollama stop "$model"
  done
}

start_orbstack() {
  docker_ready && return 0
  log "starting OrbStack"
  orb start
  # `orb start` can return before Docker is ready, so poll for up to 2 minutes.
  for _ in $(seq 1 60); do
    docker_ready && return 0
    sleep 2
  done
  log "Docker did not become ready within 2 minutes"
  exit 1
}

wait_until_healthy() {
  # Healthy = the shop answers on :8080 AND no container is still in a 'starting' health check.
  log "waiting for the demo to become healthy (first boot can take ~10 min)"
  local waited=0 starting
  while ((waited < HEALTH_TIMEOUT_S)); do
    starting="$(docker ps --filter health=starting -q | wc -l | tr -d ' ')"
    if curl -sf -o /dev/null "$DEMO_URL" && [[ "$starting" == "0" ]]; then
      log "demo is healthy after ${waited}s: $DEMO_URL"
      return 0
    fi
    sleep 10
    waited=$((waited + 10))
  done
  log "not healthy after ${HEALTH_TIMEOUT_S}s; run 'make status' and 'docker ps' to see why"
  exit 1
}

cmd_up() {
  [[ -d "$DEMO_DIR" ]] || { log "demo folder not found: $DEMO_DIR"; exit 1; }
  stop_local_models
  start_orbstack
  log "starting the demo in minimal mode"
  make -C "$DEMO_DIR" start-minimal
  wait_until_healthy
}

cmd_down() {
  # Only ask Docker to stop the demo if Docker is actually running.
  if docker_ready; then
    log "stopping the demo"
    make -C "$DEMO_DIR" stop
  fi
  log "quitting OrbStack to give its memory back to macOS"
  orb stop
}

cmd_status() {
  if docker_ready; then
    log "OrbStack: running, $(docker ps -q | wc -l | tr -d ' ') containers up; top memory users:"
    docker stats --no-stream --format '{{.MemUsage}}\t{{.Name}}' | sort -hr | head -5
  else
    log "OrbStack: stopped"
  fi
  if command -v ollama >/dev/null 2>&1; then
    log "local models loaded in RAM:"
    ollama ps 2>/dev/null || log "Ollama is not running"
  fi
  # macOS built-in tool; its last line is the share of RAM that is free right now.
  memory_pressure | tail -1
}

case "${1:-}" in
  up) cmd_up ;;
  down) cmd_down ;;
  status) cmd_status ;;
  *)
    echo "usage: $0 {up|down|status}" >&2
    exit 2
    ;;
esac
