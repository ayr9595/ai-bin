#!/bin/bash
# Makes the bin start sorting by itself whenever the Pi gets power. No computer or Wi-Fi needed.
#
#   bash autostart.sh on       start by itself from now on (and start right now)
#   bash autostart.sh off      don't start by itself anymore (and stop right now)
#   bash autostart.sh stop     stop it until the next power-up, for working on the bin
#   bash autostart.sh start    start it again after a stop
#   bash autostart.sh log      watch what it's doing (Ctrl+C closes the log, the bin keeps running)
set -e
cd "$(dirname "$(readlink -f "$0")")"
HERE="$PWD"
UNIT=/etc/systemd/system/ai-bin.service

case "$1" in
on)
  if [ "$(id -u)" = 0 ]; then echo "Run this without sudo. It asks for your password when it needs it."; exit 1; fi
  if [ ! -f positions.json ]; then echo "No positions.json yet. Teach the lid first: python 04_teach_positions.py"; exit 1; fi
  # Use whichever Python has everything the bin needs
  PY=""
  for p in "$HERE/.venv/bin/python" /usr/bin/python3; do
    if [ -x "$p" ] && "$p" -c "import picamera2, scservo_sdk, serial, onnxruntime" 2>/dev/null; then PY="$p"; break; fi
  done
  if [ -z "$PY" ]; then
    echo "Couldn't find a Python with picamera2, ftservo-python-sdk and onnxruntime. Try: pip install ftservo-python-sdk onnxruntime"
    exit 1
  fi
  sudo tee "$UNIT" > /dev/null <<UNIT_FILE
[Unit]
Description=AI trash bin
StartLimitIntervalSec=0

[Service]
User=$(id -un)
WorkingDirectory=$HERE
ExecStart="$PY" -u "$HERE/sort_bin.py" --auto
# Start again 5 seconds after any error, or if it's been stuck for 3 minutes
Restart=always
RestartSec=5
WatchdogSec=180
NotifyAccess=main
# Stop it like Ctrl+C does, so it closes the chute and parks the lid
KillMode=mixed
KillSignal=SIGINT
TimeoutStopSec=30

[Install]
WantedBy=multi-user.target
UNIT_FILE
  sudo systemctl daemon-reload
  sudo systemctl enable ai-bin
  sudo systemctl restart ai-bin
  echo "Auto start is ON. The bin is starting now. See what it's doing with: bash autostart.sh log"
  ;;
off)   sudo systemctl disable --now ai-bin; echo "Auto start is OFF." ;;
stop)  sudo systemctl stop ai-bin; echo "Stopped until the next power-up." ;;
start) sudo systemctl start ai-bin; echo "Started." ;;
log)   journalctl -u ai-bin -n 40 -f -o cat ;;
*)     sed -n '2,8p' "$0" | cut -c3- ;;
esac
