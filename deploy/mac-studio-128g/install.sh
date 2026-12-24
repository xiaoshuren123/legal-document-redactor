#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
PREFIX="${LEGAL_PLATFORM_ROOT:-/opt/legal-platform}"
LAUNCH_DIR="${LAUNCH_DIR:-/Library/LaunchDaemons}"
LOG_DIR="${LEGAL_PLATFORM_LOG_DIR:-/var/log/legal-platform}"
DATA_DIR="${LEGAL_PLATFORM_DATA:-/var/legal-platform}"

if [[ "$(uname -s)" != "Darwin" ]]; then
  echo "install.sh is for macOS launchd. On Linux, run the platform directly." >&2
  exit 1
fi

sudo mkdir -p "$PREFIX" "$LOG_DIR" "$DATA_DIR" "$DATA_DIR/prometheus" "$DATA_DIR/grafana"
sudo rsync -a --delete --exclude '.venv' --exclude '.git' "$ROOT/" "$PREFIX/"
if [[ ! -x "$PREFIX/.venv/bin/python" ]]; then
  sudo python3 -m venv "$PREFIX/.venv"
  sudo "$PREFIX/.venv/bin/pip" install -r "$PREFIX/requirements.txt"
fi

for plist in "$ROOT/deploy/mac-studio-128g/launchd/"*.plist; do
  name="$(basename "$plist")"
  sudo cp "$plist" "$LAUNCH_DIR/$name"
  sudo launchctl bootout "system/${name%.plist}" >/dev/null 2>&1 || true
  sudo launchctl bootstrap system "$LAUNCH_DIR/$name"
  sudo launchctl enable "system/${name%.plist}"
  sudo launchctl kickstart -k "system/${name%.plist}"
done

echo "Installed launchd services. Gateway: http://127.0.0.1:8765  Grafana: http://127.0.0.1:3000"
