#!/usr/bin/env bash
# Start the RPi-FED3 web UI if needed, then open it in the browser.
# Designed to be invoked from a .desktop shortcut on Raspberry Pi OS.
set -uo pipefail

PI_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PORT="${RPI_FED3_PORT:-8080}"
URL="http://127.0.0.1:${PORT}"
LOG="${PI_DIR}/.app.log"

notify() {
  local msg="$1"
  echo "${msg}" >>"${LOG}"
  if command -v notify-send >/dev/null 2>&1; then
    notify-send "RPi-FED3" "${msg}" 2>/dev/null || true
  fi
}

is_up() {
  if command -v curl >/dev/null 2>&1; then
    curl -fsS --max-time 1 "${URL}/api/state" >/dev/null 2>&1
  else
    # Fallback without curl
    python3 - <<PY >/dev/null 2>&1
import urllib.request
urllib.request.urlopen("${URL}/api/state", timeout=1)
PY
  fi
}

open_browser() {
  # Prefer Chromium builds shipped on Raspberry Pi OS, then xdg-open.
  if command -v chromium-browser >/dev/null 2>&1; then
    chromium-browser --new-window "${URL}" >>"${LOG}" 2>&1 &
    return 0
  fi
  if command -v chromium >/dev/null 2>&1; then
    chromium --new-window "${URL}" >>"${LOG}" 2>&1 &
    return 0
  fi
  if command -v xdg-open >/dev/null 2>&1; then
    xdg-open "${URL}" >>"${LOG}" 2>&1 &
    return 0
  fi
  if command -v firefox >/dev/null 2>&1; then
    firefox "${URL}" >>"${LOG}" 2>&1 &
    return 0
  fi
  return 1
}

{
  echo "---- $(date) launch-ui ----"
  echo "PI_DIR=${PI_DIR} URL=${URL}"
} >>"${LOG}"

if ! is_up; then
  if [[ -x "${PI_DIR}/.venv/bin/python" ]]; then
    PY="${PI_DIR}/.venv/bin/python"
  else
    PY="python3"
  fi
  echo "Starting ${PY} app.py ..." >>"${LOG}"
  cd "${PI_DIR}" || exit 1
  # Bind on all interfaces so lab laptops can reach the Pi.
  nohup "${PY}" app.py --host 0.0.0.0 --port "${PORT}" >>"${LOG}" 2>&1 &
  echo "app.py pid $!" >>"${LOG}"

  up=0
  for _ in $(seq 1 40); do
    if is_up; then
      up=1
      break
    fi
    sleep 0.25
  done
  if [[ "${up}" -ne 1 ]]; then
    notify "Server failed to start. See ${LOG}"
    exit 1
  fi
fi

if open_browser; then
  echo "Opened browser for ${URL}" >>"${LOG}"
else
  notify "Server is up at ${URL}, but no browser was found"
  exit 1
fi
