#!/bin/sh
# Install pocketshaver_tunnel.py as a LaunchDaemon: root (raw frames need /dev/bpf), starts
# at boot, restarted when it exits. Run with sudo:
#     sudo host/tools/install_pocketshaver_tunnel.sh [iface] [port]      (default en8 9200)
#     sudo host/tools/install_pocketshaver_tunnel.sh --remove
# The daemon runs a COPY in /usr/local/libexec/applebridge: a root job reading a script out of
# ~/Documents is refused by the privacy protection. Re-run after changing the script.
set -e
LABEL=de.390er.applebridge.pocketshaver-tunnel
PLIST=/Library/LaunchDaemons/$LABEL.plist
DEST=/usr/local/libexec/applebridge
LOG=/tmp/applebridge_pocketshaver_tunnel.log

[ "$(id -u)" = 0 ] || { echo "run with sudo" >&2; exit 1; }

launchctl bootout system/$LABEL 2>/dev/null || true
pkill -f "[p]ocketshaver_tunnel.py" 2>/dev/null || true   # a bridge started by hand

if [ "$1" = "--remove" ]; then
    rm -f "$PLIST" "$DEST/pocketshaver_tunnel.py"
    echo "removed $LABEL"
    exit 0
fi

IFACE=${1:-en8}
PORT=${2:-9200}
mkdir -p "$DEST"
install -m 755 "$(dirname "$0")/pocketshaver_tunnel.py" "$DEST/pocketshaver_tunnel.py"
cat > "$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
	<key>Label</key><string>$LABEL</string>
	<key>ProgramArguments</key>
	<array>
		<string>/usr/bin/python3</string>
		<string>$DEST/pocketshaver_tunnel.py</string>
		<string>--iface</string><string>$IFACE</string>
		<string>--port</string><string>$PORT</string>
	</array>
	<key>RunAtLoad</key><true/>
	<key>KeepAlive</key><true/>
	<key>ThrottleInterval</key><integer>10</integer>
	<key>StandardOutPath</key><string>$LOG</string>
	<key>StandardErrorPath</key><string>$LOG</string>
</dict>
</plist>
EOF
chown root:wheel "$PLIST"
chmod 644 "$PLIST"
launchctl bootstrap system "$PLIST"
sleep 2
tail -3 "$LOG"
