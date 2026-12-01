#!/usr/bin/env bash
# Start the RPi-FED3 web UI if needed, then open it in the browser.
set -euo pipefail

PI_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PORT="${RPI_FED3_PORT:-8080}"
URL="http://127.0.0.1:${PORT}"
LOG="${PI_DIR}/.app.log"

is_up() {
  curl -fsS --max-time 1 "${URL}/api/state" >/dev/null 2>&1
}

if ! is_up; then
  # Prefer system python3 (apt packages). Use venv if present.
  if [[ -x "${PI_DIR}/.venv/bin/python" ]]; then
    PY="${PI_DIR}/.venv/bin/python"
  else
    PY="python3"
  fi
  cd "${PI_DIR}"
  # Bind on all interfaces so lab laptops can reach the Pi; open localhost in the local browser.
  nohup "${PY}" app.py --host 0.0.0.0 --port "${PORT}" >>"${LOG}" 2>&1 &
  # Wait for the server (up to ~15s)
  for _ in $(seq 1 30); do
    if is_up; then
      break
    fi
    sleep 0.5
  done
fi

if command -v xdg-open >/dev/null 2>&1; then
  xdg-open "${URL}" >/dev/null 2>&1 || true
elif command -v chromium-browser >/dev/null 2>&1; then
  chromium-browser --new-window "${URL}" >/dev/null 2>&1 || true
elif command -v firefox >/dev/null 2>&1; then
  firefox "${URL}" >/dev/null 2>&1 || true
else
  echo "Server: ${URL} (no browser launcher found)"
fi
