#!/bin/bash
# tun_capture.sh [user@host] [seconds] - what reaches the Basilisk guest on tun0 (odroid-c2), 2026-11-20.
# Needs sudo THERE (asks for the password, so the remote part runs with a terminal: ssh -t).
# Prints the multicast filter's drop counters, the tun0 counters, then the top senders/destinations
# and EtherTypes of the frames headed for the guest.
T=${1:-pit@192.168.3.4}; SECS=${2:-15}
REMOTE=/tmp/tun_capture_remote.sh
ssh "$T" "cat > $REMOTE" <<'EOF'
SECS=$1
echo "== nft bridge filter (drop counters)"
sudo nft list table bridge basilisk_tun_filter | grep counter
echo "== tun0 counters"
ip -s link show tun0 | sed -n 3,6p
echo "== frames on tun0 for ${SECS}s (count  src-MAC  dst-MAC)"
sudo timeout "$SECS" tcpdump -i tun0 -e -n -c 300 2>/dev/null \
  | awk '{print $2, $4}' | sort | uniq -c | sort -rn | head -15
echo "== by EtherType"
sudo timeout "$SECS" tcpdump -i tun0 -e -n -c 300 2>/dev/null \
  | awk '{for(i=1;i<=NF;i++) if($i=="ethertype"){print $(i+1); break}}' | sort | uniq -c | sort -rn
EOF
ssh -t "$T" "bash $REMOTE $SECS; rm -f $REMOTE"
