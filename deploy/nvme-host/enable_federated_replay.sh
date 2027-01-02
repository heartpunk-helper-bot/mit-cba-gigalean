#!/usr/bin/env bash
# Stage 1 / Stage 2 rollout helper for GigaLean Federated T0 Kernel Replay (`t0-certify` + OIDC).
#
# Runs on `gigalean-api-host` inside Google Cloud (no dependency on any local laptop).
#
# Modes:
#   default        Install/verify `gigalean-t0-replay.service`, then roll `gigalean-api` once
#                  the Spot backfill and `decl_autosync` are completely idle.
#   --daemon-only  Install/verify `gigalean-t0-replay.service` only (never touches `gigalean-api`).
#   --auto-cutover Unattended systemd timer mode: exits cleanly on every tick while backfill or
#                  `decl_autosync` is active; once idle, rolls `gigalean-api`, verifies live
#                  replay + health, records completion, and disables its own timer automatically.
#   --force        Bypass backfill & `decl_autosync` quiescence checks and roll immediately.
set -euo pipefail

REPO_DIR="${GIGALEAN_REPO_DIR:-/opt/gigalean}"
DATA_DIR="${GIGALEAN_DATA_DIR:-/mnt/gigalean-data}"
SOCK_PATH="${DATA_DIR}/t0-replay.sock"
LOCK_FILE="${DATA_DIR}/.decl_autosync.lock"
DONE_MARKER="${DATA_DIR}/.federated_replay_cutover_done"
QUIET_MINUTES="${GIGALEAN_CUTOVER_QUIET_MINUTES:-10}"

DAEMON_ONLY=0
AUTO_CUTOVER=0
FORCE=0

for arg in "$@"; do
  case "$arg" in
    --daemon-only) DAEMON_ONLY=1 ;;
    --auto-cutover) AUTO_CUTOVER=1 ;;
    --force) FORCE=1 ;;
    *) echo "Unknown option: $arg" >&2; exit 2 ;;
  esac
done

disable_cutover_timer() {
  if systemctl list-unit-files gigalean-federated-replay-cutover.timer >/dev/null 2>&1; then
    systemctl disable --now gigalean-federated-replay-cutover.timer >/dev/null 2>&1 || true
    echo "[federated-replay] Disabled one-shot gigalean-federated-replay-cutover.timer."
  fi
}

# In unattended timer mode, exit immediately if cutover is already done.
if [[ "${AUTO_CUTOVER}" -eq 1 && "${FORCE}" -eq 0 ]]; then
  if [[ -f "${DONE_MARKER}" ]] || docker exec gigalean-api printenv GIGALEAN_T0_REPLAY_SOCKET >/dev/null 2>&1; then
    echo "[federated-replay] Cutover already active on gigalean-api; disarming timer."
    date -u +"%Y-%m-%dT%H:%M:%SZ" > "${DONE_MARKER}" || true
    disable_cutover_timer
    exit 0
  fi
fi

# In unattended timer mode, check quiescence FIRST before doing git/docker work (fast <200ms tick).
check_quiescence() {
  if [[ "${FORCE}" -eq 1 ]]; then
    return 0
  fi

  # 1. Never interrupt an active decl_autosync build wave
  if [[ -f "${LOCK_FILE}" ]]; then
    if ! flock -n "${LOCK_FILE}" true 2>/dev/null; then
      echo "[federated-replay] Deferring cutover: decl_autosync currently holds ${LOCK_FILE}."
      return 1
    fi
  fi

  # 2. Never restart gigalean-api while Spot leases OR Tier 1/legacy receipt writes are active
  if [[ -f "${DATA_DIR}/gigalean_t0_receipts.db" ]]; then
    local status_line
    status_line="$(python3 - "${DATA_DIR}/gigalean_t0_receipts.db" "${QUIET_MINUTES}" <<'PY'
import sqlite3, sys, time
db_path = sys.argv[1]
quiet_min = int(sys.argv[2])
now = time.time()
cur_iso = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(now))
quiet_iso = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(now - quiet_min * 60))
con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=5)
con.execute("PRAGMA query_only=ON")
leases = con.execute("SELECT COUNT(*) FROM t0_project_leases WHERE expires_at_utc > ?", (cur_iso,)).fetchone()[0]
if leases > 0:
    print(f"{leases} -1 -1")
else:
    recent_cones = con.execute("SELECT COUNT(*) FROM t0_cone_receipts WHERE verified_at_utc > ?", (quiet_iso,)).fetchone()[0]
    recent_runs = con.execute("SELECT COUNT(*) FROM t0_project_runs WHERE finished_at_utc > ?", (quiet_iso,)).fetchone()[0]
    print(f"0 {recent_cones} {recent_runs}")
PY
)"
    local active_leases recent_cones recent_runs
    read -r active_leases recent_cones recent_runs <<< "${status_line}"
    if [[ "${active_leases}" -gt 0 || "${recent_cones}" -gt 0 || "${recent_runs}" -gt 0 ]]; then
      echo "[federated-replay] Deferring cutover: backfill still active (leases=${active_leases}, cones_${QUIET_MINUTES}m=${recent_cones}, runs_${QUIET_MINUTES}m=${recent_runs})."
      return 1
    fi
  fi

  return 0
}

if [[ "${AUTO_CUTOVER}" -eq 1 ]]; then
  if ! check_quiescence; then
    exit 0
  fi
fi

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

echo "[federated-replay] Installing & verifying gigalean-t0-replay.service..."
install -m 0644 "${REPO_DIR}/deploy/nvme-host/gigalean-t0-replay.service" /etc/systemd/system/gigalean-t0-replay.service
systemctl daemon-reload
systemctl enable --now gigalean-t0-replay.service
if [[ "${DAEMON_ONLY}" -eq 1 ]] || ! systemctl is-active --quiet gigalean-t0-replay.service; then
  systemctl restart gigalean-t0-replay.service
fi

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

if [[ "${AUTO_CUTOVER}" -eq 0 ]]; then
  if ! check_quiescence; then
    echo "[federated-replay] Re-run once backfill finishes (or pass --force)."
    exit 0
  fi
fi

echo "[federated-replay] Building updated gigalean-api image in background..."
cd "${REPO_DIR}/deploy/nvme-host"
docker compose build gigalean-api

# Re-check decl_autosync lock right before the ~2s container swap
if [[ "${FORCE}" -eq 0 && -f "${LOCK_FILE}" ]]; then
  if ! flock -n "${LOCK_FILE}" true 2>/dev/null; then
    echo "[federated-replay] decl_autosync acquired ${LOCK_FILE} during image build; deferring swap to next tick."
    exit 0
  fi
fi

echo "[federated-replay] Swapping gigalean-api container (~2s)..."
docker compose up -d --no-deps gigalean-api

echo "[federated-replay] Verifying live API health & container->daemon Unix socket..."
for _ in $(seq 1 30); do
  if curl -sf http://127.0.0.1:8420/api/v1/health >/dev/null 2>&1; then
    break
  fi
  sleep 1
done
curl -sf http://127.0.0.1:8420/api/v1/health && echo ""
docker exec gigalean-api python3 -c '
import os, socket
sock_p = os.environ["GIGALEAN_T0_REPLAY_SOCKET"]
s = socket.socket(socket.AF_UNIX)
s.settimeout(5)
s.connect(sock_p)
s.sendall(b"GET /health HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n")
resp = s.recv(4096).decode()
assert "200 OK" in resp and "\"bwrap\": true" in resp, resp
print("[federated-replay] Verified container -> unix://" + sock_p + " OK")
'

COMMIT_SHA="$(git -C "${REPO_DIR}" rev-parse --short HEAD 2>/dev/null || echo unknown)"
printf '%s commit=%s\n' "$(date -u +"%Y-%m-%dT%H:%M:%SZ")" "${COMMIT_SHA}" > "${DONE_MARKER}"
if [[ "${AUTO_CUTOVER}" -eq 1 ]]; then
  disable_cutover_timer
fi
echo "[federated-replay] Federated T0 kernel replay + zero-secret GitHub OIDC is LIVE (commit ${COMMIT_SHA})."
