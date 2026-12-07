#!/bin/bash
# Ephemeral VM Internet egress for this reservation's external subnet.
# No physical addresses, routes, or interface offload settings are changed.
set -euo pipefail
sudo iptables-save > "$HOME/nexojumbo-iptables-before.txt"
sysctl net.ipv4.ip_forward > "$HOME/nexojumbo-forwarding-before.txt"
sudo sysctl -w net.ipv4.ip_forward=1
sudo iptables -t nat -C POSTROUTING -s 10.233.116.0/24 -o eno1 -m comment --comment nexojumbo-egress -j MASQUERADE 2>/dev/null || sudo iptables -t nat -A POSTROUTING -s 10.233.116.0/24 -o eno1 -m comment --comment nexojumbo-egress -j MASQUERADE
sudo iptables -C FORWARD -i lfve26c62c4f -o eno1 -s 10.233.116.0/24 -m comment --comment nexojumbo-egress -j ACCEPT 2>/dev/null || sudo iptables -A FORWARD -i lfve26c62c4f -o eno1 -s 10.233.116.0/24 -m comment --comment nexojumbo-egress -j ACCEPT
sudo iptables -C FORWARD -i eno1 -o lfve26c62c4f -d 10.233.116.0/24 -m conntrack --ctstate ESTABLISHED,RELATED -m comment --comment nexojumbo-egress -j ACCEPT 2>/dev/null || sudo iptables -A FORWARD -i eno1 -o lfve26c62c4f -d 10.233.116.0/24 -m conntrack --ctstate ESTABLISHED,RELATED -m comment --comment nexojumbo-egress -j ACCEPT
sudo iptables-save
