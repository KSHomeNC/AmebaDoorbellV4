#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

PYTHON_BIN="${SCRIPT_DIR}/.venv/bin/python"

if [[ ! -x "$PYTHON_BIN" ]]; then
  if command -v python3 >/dev/null 2>&1; then
    BOOTSTRAP_PYTHON="python3"
  elif command -v python >/dev/null 2>&1; then
    BOOTSTRAP_PYTHON="python"
  else
    echo "[ERROR] python3/python not found. Install Python first."
    exit 1
  fi

  echo "[INFO] .venv not found. Creating virtual environment..."
  "$BOOTSTRAP_PYTHON" -m venv "$SCRIPT_DIR/.venv"
fi

echo "[1/4] Upgrading pip tooling..."
"$PYTHON_BIN" -m pip install --upgrade pip setuptools wheel

echo "[2/4] Installing build/runtime dependencies..."
"$PYTHON_BIN" -m pip install --upgrade pyinstaller pillow numpy opencv-python paho-mqtt

echo "[3/4] Building Linux one-file executable..."
"$PYTHON_BIN" -m PyInstaller \
  --noconfirm \
  --clean \
  --onefile \
  --name amb82_configurator \
  amb82_configurator.py \
  --hidden-import=paho.mqtt.client \
  --hidden-import=cv2 \
  --hidden-import=numpy

echo "[4/4] Verifying output..."
if [[ ! -f "$SCRIPT_DIR/dist/amb82_configurator" ]]; then
  echo "[ERROR] Build finished but output file is missing: dist/amb82_configurator"
  exit 1
fi

chmod +x "$SCRIPT_DIR/dist/amb82_configurator" || true

echo "[OK] Build complete:"
echo "     $SCRIPT_DIR/dist/amb82_configurator"
echo "[NOTE] This app uses Tkinter GUI. Run it from a desktop/X session (or VNC/X11 forwarding)."
