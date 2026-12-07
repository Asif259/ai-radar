#!/bin/zsh
# Daily collection on this Mac via launchd.
#   scripts/schedule.sh install [HH:MM]   default 08:00 local time
#   scripts/schedule.sh remove
#   scripts/schedule.sh status
set -euo pipefail
LABEL="local.intel-dashboard.collect"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
SCRIPT="${0:A:h}/collect.sh"

case "${1:-}" in
  install)
    time="${2:-08:00}"
    hour=$((10#${time%%:*})) minute=$((10#${time##*:}))
    mkdir -p "$HOME/Library/LaunchAgents"
    cat > "$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key><array><string>/bin/zsh</string><string>$SCRIPT</string></array>
  <key>StartCalendarInterval</key><dict>
    <key>Hour</key><integer>$hour</integer><key>Minute</key><integer>$minute</integer>
  </dict>
</dict>
</plist>
EOF
    launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
    launchctl bootstrap "gui/$(id -u)" "$PLIST"
    echo "Scheduled daily at $(printf '%02d:%02d' $hour $minute). Log: data/collect.log"
    ;;
  remove)
    launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
    rm -f "$PLIST"
    echo "Schedule removed."
    ;;
  status)
    launchctl print "gui/$(id -u)/$LABEL" 2>/dev/null | grep -E "state|last exit" || echo "Not scheduled."
    ;;
  *)
    echo "usage: $0 install [HH:MM] | remove | status"; exit 2
    ;;
esac
