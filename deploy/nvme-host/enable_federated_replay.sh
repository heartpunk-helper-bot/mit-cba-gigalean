#!/usr/bin/env bash
# Stage 1 / Stage 2 rollout helper for GigaLean Federated T0 Kernel Replay (`t0-certify` + OIDC).
#
# Installs & starts the isolated host replay daemon (`gigalean-t0-replay.service`) listening on
# /mnt/gigalean-data/t0-replay.sock (bwrap --unshare-all, elan, GCS Mathlib base pools, max_concurrency=2)
# and then rolls `gigalean-api` with Unix-socket replay forwarding + zero-secret GitHub Actions OIDC.
#
# Usage (on gigalean-api-host):
#   sudo bash deploy/nvme-host/enable_federated_replay.sh               # full rollout (defers API restart if Spot backfill leases active)
#   sudo bash deploy/nvme-host/enable_federated_replay.sh --daemon-only # install & verify host replay daemon without restarting API
#   sudo bash deploy/nvme-host/enable_federated_replay.sh --force       # full rollout even if active Spot leases exist
set -euo pipefail

REPO_DIR="${GIGALEAN_REPO_DIR:-/opt/gigalean}"
DATA_DIR="${GIGALEAN_DATA_DIR:-/mnt/gigalean-data}"
SOCK_PATH="${DATA_DIR}/t0-replay.sock"
DAEMON_ONLY=0
FORCE=0

for arg in "$@"; do
  case "$arg" in
    --daemon-only) DAEMON_ONLY=1 ;;
    --force) FORCE=1 ;;
    *) echo "Unknown option: $arg" >&2; exit 2 ;;
  esac
done

echo "[federated-replay] Checking host prerequisites..."
command -v bwrap >/dev/null || { echo "ERROR: bubblewrap (bwrap) not installed on host." >&2; exit 1; }
[[ -x "${DATA_DIR}/elan/bin/elan" ]] || { echo "ERROR: elan not found under ${DATA_DIR}/elan/bin/elan." >&2; exit 1; }
mkdir -p "${DATA_DIR}/t0-pools"
chown ricfulop:ricfulop "${DATA_DIR}/t0-pools"

if [[ -d "${REPO_DIR}/.git" ]]; then
  echo "[federated-replay] Syncing ${REPO_DIR} to latest origin/main..."
  sudo -u ricfulop git -C "${REPO_DIR}" fetch origin main
  sudo -u ricfulop git -C "${REPO_DIR}" pull --ff-only origin main
fi

echo "[federated-replay] Installing & starting gigalean-t0-replay.service..."
install -m 0644 "${REPO_DIR}/deploy/nvme-host/gigalean-t0-replay.service" /etc/systemd/system/gigalean-t0-replay.service
systemctl daemon-reload
systemctl enable --now gigalean-t0-replay.service
systemctl restart gigalean-t0-replay.service

echo "[federated-replay] Waiting for unix://${SOCK_PATH} /health..."
for _ in $(seq 1 20); do
  if [[ -S "${SOCK_PATH}" ]]; then
    break
  fi
  sleep 0.5
done

python3 - "${SOCK_PATH}" <<'PY'
import sys, json
sys.path.insert(0, "/opt/gigalean")
from gigalean.t0_replay import query_replay_daemon_health

st, doc = query_replay_daemon_health(sys.argv[1])
print(f"[federated-replay] Daemon /health HTTP {st}: {json.dumps(doc)}")
if st != 200 or not doc.get("ok") or not doc.get("bwrap"):
    raise SystemExit("ERROR: replay daemon unhealthy or bwrap unavailable")
PY

if [[ "${DAEMON_ONLY}" -eq 1 ]]; then
  echo "[federated-replay] --daemon-only complete. API container untouched."
  exit 0
fi

# Guard against interrupting an active Spot backfill wave unless --force is passed
if [[ "${FORCE}" -eq 0 && -f "${DATA_DIR}/gigalean_t0_receipts.db" ]]; then
  ACTIVE_LEASES="$(python3 - "${DATA_DIR}/gigalean_t0_receipts.db" <<'PY'
import sqlite3, sys, time
con = sqlite3.connect(f"file:{sys.argv[1]}?mode=ro", uri=True, timeout=5)
cur = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime())
cnt = con.execute("SELECT COUNT(*) FROM t0_project_leases WHERE expires_at_utc > ?", (cur,)).fetchone()[0]
print(cnt)
PY
)"
  if [[ "${ACTIVE_LEASES}" -gt 0 ]]; then
    echo "[federated-replay] Detected ${ACTIVE_LEASES} active Spot backfill leases; deferring gigalean-api container restart."
    echo "[federated-replay] Re-run once backfill finishes (or pass --force)."
    exit 0
  fi
fi

echo "[federated-replay] Rebuilding & restarting gigalean-api container..."
cd "${REPO_DIR}/deploy/nvme-host"
docker compose up -d --build gigalean-api

echo "[federated-replay] Verifying live API health..."
for _ in $(seq 1 30); do
  if curl -sf http://127.0.0.1:8420/api/v1/health >/dev/null 2>&1; then
    break
  fi
  sleep 1
done
curl -sf http://127.0.0.1:8420/api/v1/health && echo ""
echo "[federated-replay] Federated T0 kernel replay + zero-secret GitHub OIDC is LIVE."
