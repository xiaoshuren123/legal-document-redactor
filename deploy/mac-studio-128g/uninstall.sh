#!/usr/bin/env bash
set -euo pipefail
LAUNCH_DIR="${LAUNCH_DIR:-/Library/LaunchDaemons}"
ROOT="$(cd "$(dirname "$0")" && pwd)"

if [[ "$(uname -s)" != "Darwin" ]]; then
  echo "uninstall.sh is for macOS launchd." >&2
  exit 1
fi

for plist in "$ROOT/launchd/"*.plist; do
  name="$(basename "$plist")"
  label="${name%.plist}"
  sudo launchctl bootout "system/${label}" >/dev/null 2>&1 || true
  sudo rm -f "$LAUNCH_DIR/$name"
done

echo "Unloaded launchd services. Data in /var/legal-platform and logs in /var/log/legal-platform were left in place."
