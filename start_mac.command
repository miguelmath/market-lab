#!/bin/bash
# Market Lab launcher for Mac. Double-click to start (first run sets everything up).
cd "$(dirname "$0")" || exit 1
echo "=========================================="
echo "  Market Lab"
echo "=========================================="

PY=""
for c in python3.13 python3.12 python3.11 python3; do
  if command -v "$c" >/dev/null 2>&1 && "$c" -c "import sys; sys.exit(sys.version_info < (3, 10))" 2>/dev/null; then
    PY="$c"; break
  fi
done
if [ -z "$PY" ]; then
  echo ""
  echo "Python 3.10 or newer was not found."
  echo "Install it from https://www.python.org/downloads/ then double-click this file again."
  read -r -p "Press Enter to close..."
  exit 1
fi

if [ ! -f ".venv/installed.ok" ]; then
  echo ""
  echo "First run: setting up (this takes 2-5 minutes, only happens once)..."
  rm -rf .venv
  if "$PY" -m venv .venv \
     && .venv/bin/python -m pip install --upgrade pip \
     && .venv/bin/python -m pip install -r requirements.txt; then
    touch .venv/installed.ok
    echo "Setup complete."
  else
    rm -rf .venv
    echo ""
    echo "Setup failed. Take a screenshot of this window and send it to Claude."
    read -r -p "Press Enter to close..."
    exit 1
  fi
fi

echo ""
echo "Starting... your browser will open at http://localhost:8501"
echo "KEEP THIS WINDOW OPEN while you use the app. Close it (or press Ctrl+C) to stop."
echo ""
echo "" | .venv/bin/python -m streamlit run app.py
