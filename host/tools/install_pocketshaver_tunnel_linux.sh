#!/bin/sh
# Install pocketshaver_tunnel_linux.py on a Debian machine with ifupdown (Odroid U3+, 2026-12-20):
#   - eth0 becomes a port of the bridge br0; IP address, gateway and DNS move to br0 (br0 keeps
#     eth0's MAC, so ARP and AppleTalk caches elsewhere stay valid),
#   - atalkd.conf: eth0 -> br0,
#   - systemd service pocketshaver-tunnel (root, UDP 9200, TAP pstun0 in br0),
#   - then a REBOOT.
# Safety net: a guard service restores the old network and atalkd files and reboots again
# 5 minutes after boot, unless /home/odroid/tunnel-net-ok exists by then (touch it as the
# odroid user once the machine answers on the network). The guard then disables itself.
#
#     sudo sh install_pocketshaver_tunnel_linux.sh            install + reboot
#     sudo sh install_pocketshaver_tunnel_linux.sh --remove   back to plain eth0 + reboot
set -e
[ "$(id -u)" = 0 ] || { echo "run with sudo" >&2; exit 1; }

HERE=$(cd "$(dirname "$0")" && pwd)
DEST=/usr/local/libexec/applebridge
BACKUP=/etc/applebridge/tunnel-backup
OK=/home/odroid/tunnel-net-ok
UNIT=/etc/systemd/system/pocketshaver-tunnel.service
GUARD=/etc/systemd/system/pocketshaver-tunnel-guard.service

restore() {
    cp "$BACKUP/interfaces" /etc/network/interfaces
    cp "$BACKUP/atalkd.conf" /etc/netatalk/atalkd.conf
    systemctl disable pocketshaver-tunnel.service 2>/dev/null || true
}

if [ "$1" = "--remove" ]; then
    [ -f "$BACKUP/interfaces" ] || { echo "no backup in $BACKUP" >&2; exit 1; }
    restore
    systemctl disable pocketshaver-tunnel-guard.service 2>/dev/null || true
    rm -f "$UNIT" "$GUARD" "$DEST/pocketshaver_tunnel_linux.py" "$DEST/tunnel_guard.sh"
    systemctl daemon-reload
    echo "removed; rebooting into plain eth0"
    reboot
    exit 0
fi

grep -q "^iface br0" /etc/network/interfaces && { echo "br0 already configured; --remove first" >&2; exit 1; }

# 1. Backups (kept on a second install attempt: they are the original files)
mkdir -p "$BACKUP"
[ -f "$BACKUP/interfaces" ] || cp /etc/network/interfaces "$BACKUP/interfaces"
[ -f "$BACKUP/atalkd.conf" ] || cp /etc/netatalk/atalkd.conf "$BACKUP/atalkd.conf"

# 2. Programs
mkdir -p "$DEST"
install -m 755 "$HERE/pocketshaver_tunnel_linux.py" "$DEST/pocketshaver_tunnel_linux.py"
cat > "$DEST/tunnel_guard.sh" <<EOF
#!/bin/sh
# Rollback for install_pocketshaver_tunnel_linux.sh: no $OK 5 minutes after boot -> old network.
sleep 300
systemctl disable pocketshaver-tunnel-guard.service
if [ -f "$OK" ]; then
    echo "network confirmed, guard off"
    exit 0
fi
echo "no confirmation: restoring the old network and rebooting"
cp "$BACKUP/interfaces" /etc/network/interfaces
cp "$BACKUP/atalkd.conf" /etc/netatalk/atalkd.conf
systemctl disable pocketshaver-tunnel.service
reboot
EOF
chmod 755 "$DEST/tunnel_guard.sh"

# 3. Network: eth0 -> br0 (static address taken from the current eth0 stanza)
ADDR=$(awk '/^iface eth0/{f=1;next} /^iface|^auto/{f=0} f && $1=="address"{print $2}' /etc/network/interfaces)
GW=$(awk '/^iface eth0/{f=1;next} /^iface|^auto/{f=0} f && $1=="gateway"{print $2}' /etc/network/interfaces)
DNS=$(awk '/^iface eth0/{f=1;next} /^iface|^auto/{f=0} f && $1=="dns-nameservers"{$1="";print}' /etc/network/interfaces)
[ -n "$ADDR" ] || { echo "no static address for eth0 found" >&2; exit 1; }
cat > /etc/network/interfaces <<EOF
# interfaces(5) file used by ifup(8) and ifdown(8)
# 2026-12-20: eth0 is a port of br0 (PocketShaver LAN tunnel, install_pocketshaver_tunnel_linux.sh);
# the original file is in $BACKUP/interfaces.

auto lo
iface lo inet loopback

auto eth0
iface eth0 inet manual
    up ip link set eth0 up

auto br0
iface br0 inet static
    pre-up ip link add br0 type bridge stp_state 0 forward_delay 0 || true
    pre-up ip link set br0 address \$(cat /sys/class/net/eth0/address)
    pre-up ip link set eth0 master br0
    address $ADDR
    gateway $GW
    dns-nameservers$DNS
    post-down ip link del br0
EOF
sed -i 's/^eth0 /br0 /' /etc/netatalk/atalkd.conf

# 4. Services
cat > "$UNIT" <<EOF
[Unit]
Description=PocketShaver LAN tunnel (iPad guest <-> br0, UDP 9200)
After=network-online.target
Wants=network-online.target

[Service]
ExecStart=/usr/bin/python3 $DEST/pocketshaver_tunnel_linux.py --bridge br0 --tap pstun0 --port 9200
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF
cat > "$GUARD" <<EOF
[Unit]
Description=Rollback guard for the PocketShaver tunnel network change
After=network-online.target

[Service]
Type=simple
ExecStart=$DEST/tunnel_guard.sh

[Install]
WantedBy=multi-user.target
EOF
rm -f "$OK"
systemctl daemon-reload
systemctl enable pocketshaver-tunnel.service pocketshaver-tunnel-guard.service

echo "installed. Rebooting; confirm within 5 minutes after boot with:  touch $OK"
reboot
