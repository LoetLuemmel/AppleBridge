#!/bin/bash
# tun_filter_vlan.sh [user@host] - extend the Basilisk tun filter on odroid-c2 (2026-11-20).
# After the router hardening the guest also gets 802.1Q-tagged frames (1518 bytes for a full frame) and IPv6;
# the emulator stops draining tun0 a few frames after boot. New rules, FIRST in both chains:
#   oifname "tun*" ether type 8021q counter drop   (VLAN-tagged frames)
#   oifname "tun*" ether type ip6   counter drop   (IPv6 - a 68K Mac has no use for it)
# Keeps a backup of the rule file, reloads the table, restarts the emulator container.
T=${1:-pit@192.168.3.4}
REMOTE=/tmp/tun_filter_vlan_remote.sh
ssh "$T" "cat > $REMOTE" <<'EOF'
set -e
F=/etc/nftables.d/basilisk-tun-filter.nft
if grep -q 8021q "$F"; then echo "rules already present"; else
  sudo cp "$F" "$F.bak-20261120"
  sudo sed -i 's/^\(\t\ttype filter hook \(forward\|output\) priority 0; policy accept;\)$/\1\n\t\toifname "tun*" ether type 8021q counter drop\n\t\toifname "tun*" ether type ip6 counter drop/' "$F"
fi
echo "== $F"; sudo cat "$F"
sudo nft -c -f "$F" 2>/dev/null || true   # syntax check (table may already exist; restart below reloads it)
sudo systemctl restart basilisk-tun-filter
echo "== loaded"; sudo nft list table bridge basilisk_tun_filter | grep -E "8021q|ip6|counter"
docker restart -t 5 basilisk-odroid-c2 >/dev/null && echo "== emulator restarted"
EOF
ssh -t "$T" "bash $REMOTE; rm -f $REMOTE"
