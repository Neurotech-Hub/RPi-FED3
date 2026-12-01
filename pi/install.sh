#!/usr/bin/env bash
# Install RPi-FED3 Pi host dependencies and a Desktop / app-menu shortcut.
set -euo pipefail

PI_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$(cd "${PI_DIR}/.." && pwd)"
PORT="${RPI_FED3_PORT:-8080}"
LAUNCH="${PI_DIR}/launch-ui.sh"
DESKTOP_NAME="RPi-FED3.desktop"

echo "==> Repo: ${REPO_DIR}"
chmod +x "${PI_DIR}/install.sh" "${PI_DIR}/launch-ui.sh"

echo "==> Installing apt packages (python3-serial, python3-yaml, python3-flask, curl)..."
sudo apt update
sudo apt install -y python3-serial python3-yaml python3-flask curl

echo "==> Checking Python imports..."
python3 -c "import serial, yaml, flask; print('  ok:', serial.__name__, yaml.__name__, flask.__name__)"

# Serial access on Raspberry Pi OS
if getent group dialout >/dev/null 2>&1; then
  if id -nG "$USER" | tr ' ' '\n' | grep -qx dialout; then
    echo "==> User ${USER} already in dialout"
  else
    echo "==> Adding ${USER} to dialout (log out/in for serial ports)..."
    sudo usermod -aG dialout "$USER"
  fi
fi

# Seed runtime rules without touching the git-tracked example
if [[ ! -f "${REPO_DIR}/rules/active.yaml" ]]; then
  echo "==> Seeding rules/active.yaml from example.yaml"
  cp "${REPO_DIR}/rules/example.yaml" "${REPO_DIR}/rules/active.yaml"
fi

write_desktop() {
  local dest="$1"
  cat >"${dest}" <<EOF
[Desktop Entry]
Version=1.0
Type=Application
Name=RPi-FED3
Comment=Dual FED3 Bandit controller (web UI)
Exec=${LAUNCH}
Path=${PI_DIR}
Icon=applications-science
Terminal=false
Categories=Science;Education;
StartupNotify=true
EOF
  chmod +x "${dest}"
}

# Application menu entry (always useful)
APP_DIR="${HOME}/.local/share/applications"
mkdir -p "${APP_DIR}"
APP_FILE="${APP_DIR}/rpi-fed3.desktop"
if [[ -f "${APP_FILE}" ]]; then
  echo "==> App menu shortcut already exists: ${APP_FILE}"
else
  echo "==> Creating app menu shortcut: ${APP_FILE}"
  write_desktop "${APP_FILE}"
fi

# Desktop / home-screen icon when a Desktop folder exists (Raspberry Pi OS GUI)
DESKTOP_DIR=""
if [[ -d "${HOME}/Desktop" ]]; then
  DESKTOP_DIR="${HOME}/Desktop"
elif [[ -d "${HOME}/desktop" ]]; then
  DESKTOP_DIR="${HOME}/desktop"
fi

if [[ -n "${DESKTOP_DIR}" ]]; then
  DESK_FILE="${DESKTOP_DIR}/${DESKTOP_NAME}"
  if [[ -f "${DESK_FILE}" ]]; then
    echo "==> Desktop shortcut already exists: ${DESK_FILE}"
  else
    echo "==> Creating Desktop shortcut: ${DESK_FILE}"
    write_desktop "${DESK_FILE}"
    # Mark as trusted / allow launching on Raspberry Pi OS / GNOME
    if command -v gio >/dev/null 2>&1; then
      gio set "${DESK_FILE}" metadata::trusted true 2>/dev/null || true
    fi
  fi
else
  echo "==> No Desktop folder found; skipped home-screen icon (app menu entry still installed)"
fi

echo
echo "Done."
echo "  Launch:  ${LAUNCH}"
echo "  Or:      cd ${PI_DIR} && python3 app.py"
echo "  UI URL:  http://127.0.0.1:${PORT}  (also http://<pi-hostname>:${PORT} when app binds 0.0.0.0)"
echo
echo "The UI listens on 0.0.0.0 (LAN reachable). Desktop icon opens http://127.0.0.1:${PORT}."
echo "If you were added to dialout, log out and back in before using USB serial."
