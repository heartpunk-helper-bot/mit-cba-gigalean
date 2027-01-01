#!/usr/bin/env bash
# Non-disruptive catalog & code sync for GCP gigalean-api-host.
#
# Runs on a systemd timer (every 30 min):
#   1. Fetches origin/main in /opt/gigalean (exits immediately if unchanged).
#   2. Checks /mnt/gigalean-data/.decl_autosync.lock with non-blocking flock:
#      if a declaration indexing wave is currently running, defers cleanly so an
#      in-flight wave is NEVER interrupted!
#   3. When idle and new commits exist: fast-forwards /opt/gigalean, rebuilds
#      the gigalean-api Docker image in the background while live traffic keeps
#      serving, then swaps only the gigalean-api container (~2s) so new repos
#      begin indexing automatically.
set -euo pipefail

REPO_DIR="${GIGALEAN_REPO_DIR:-/opt/gigalean}"
DATA_DIR="${GIGALEAN_DATA_DIR:-/mnt/gigalean-data}"
LOCK_FILE="${DATA_DIR}/.decl_autosync.lock"

retire_temp_t0_coordinator_if_ready() {
  if ! docker ps -a --format '{{.Names}}' 2>/dev/null | grep -qx 'gigalean-t0-coordinator'; then
    return 0
  fi
  # Only retire once main gigalean-api serves /api/v1/t0/coverage cleanly.
  if ! curl -sf --max-time 5 http://127.0.0.1:8420/api/v1/t0/coverage >/dev/null 2>&1; then
    return 0
  fi
  # Never cut off in-flight Spot workers currently pushing receipts to :8421.
  if docker logs --since 10m gigalean-t0-coordinator 2>&1 | grep -q '/api/v1/t0/'; then
    echo "[catalog-sync] gigalean-t0-coordinator served T0 traffic in the last 10m; deferring retirement."
    return 0
  fi
  echo "[catalog-sync] gigalean-api now serves /api/v1/t0/* and gigalean-t0-coordinator is idle; retiring temporary coordinator..."
  docker rm -f gigalean-t0-coordinator >/dev/null 2>&1 || true
  rm -f "${DATA_DIR}/.t0_coordinator.env"
  rm -rf "${DATA_DIR}/t0-coord-root" "${DATA_DIR}/t0-coordinator-src"
  echo "[catalog-sync] Retired temporary gigalean-t0-coordinator cleanly."
}

cd "$REPO_DIR"
git fetch -q origin main
LOCAL_SHA=$(git rev-parse HEAD)
REMOTE_SHA=$(git rev-parse origin/main)
if [ "$LOCAL_SHA" = "$REMOTE_SHA" ]; then
  retire_temp_t0_coordinator_if_ready
  exit 0
fi

# Never interrupt an active declaration indexing wave!
if [ -f "$LOCK_FILE" ]; then
  if ! flock -n "$LOCK_FILE" true 2>/dev/null; then
    echo "[catalog-sync] Active decl_autosync wave holds $LOCK_FILE; deferring update ($LOCAL_SHA -> $REMOTE_SHA) to next tick."
    exit 0
  fi
fi

echo "[catalog-sync] Updating $REPO_DIR ($LOCAL_SHA -> $REMOTE_SHA)..."
git pull --ff-only origin main

cd "$REPO_DIR/deploy/nvme-host"
docker compose build gigalean-api
docker compose up -d --no-deps gigalean-api
echo "[catalog-sync] Swapped gigalean-api to $(git -C "$REPO_DIR" rev-parse --short HEAD) cleanly."

# Wait briefly for uvicorn startup, then retire temporary coordinator if idle.
for _i in 1 2 3 4 5 6; do
  if curl -sf --max-time 3 http://127.0.0.1:8420/api/v1/t0/coverage >/dev/null 2>&1; then
    break
  fi
  sleep 2
done
retire_temp_t0_coordinator_if_ready
