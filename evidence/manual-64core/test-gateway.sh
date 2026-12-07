#!/bin/bash
# Ephemeral VM Internet egress for this reservation's external subnet.
# No physical addresses, routes, or interface offload settings are changed.
set -euo pipefail
sudo iptables-save > "$HOME/nexo64-iptables-before.txt"
sysctl net.ipv4.ip_forward > "$HOME/nexo64-forwarding-before.txt"
sudo sysctl -w net.ipv4.ip_forward=1
sudo iptables -t nat -C POSTROUTING -s 10.233.106.0/24 -o eno5 -m comment --comment nexo64-egress -j MASQUERADE 2>/dev/null || sudo iptables -t nat -A POSTROUTING -s 10.233.106.0/24 -o eno5 -m comment --comment nexo64-egress -j MASQUERADE
sudo iptables -C FORWARD -i lfvb4be7c89e -o eno5 -s 10.233.106.0/24 -m comment --comment nexo64-egress -j ACCEPT 2>/dev/null || sudo iptables -A FORWARD -i lfvb4be7c89e -o eno5 -s 10.233.106.0/24 -m comment --comment nexo64-egress -j ACCEPT
sudo iptables -C FORWARD -i eno5 -o lfvb4be7c89e -d 10.233.106.0/24 -m conntrack --ctstate ESTABLISHED,RELATED -m comment --comment nexo64-egress -j ACCEPT 2>/dev/null || sudo iptables -A FORWARD -i eno5 -o lfvb4be7c89e -d 10.233.106.0/24 -m conntrack --ctstate ESTABLISHED,RELATED -m comment --comment nexo64-egress -j ACCEPT
sudo iptables-save
