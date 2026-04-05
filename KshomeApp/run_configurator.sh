#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

PYTHON_BIN="$SCRIPT_DIR/.venv/bin/python"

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

  echo "[INFO] Installing app dependencies into .venv..."
  "$PYTHON_BIN" -m pip install --upgrade pip
  "$PYTHON_BIN" -m pip install pillow numpy opencv-python paho-mqtt
fi

exec "$PYTHON_BIN" "$SCRIPT_DIR/amb82_configurator.py"
