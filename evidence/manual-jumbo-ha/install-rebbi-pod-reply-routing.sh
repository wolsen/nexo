#!/bin/bash
# Install only the measured native-Ceph-to-pod reply exception on this reservation.
set -euo pipefail
ip -j -4 route show table main | python3 -c 'import json,sys; r=json.load(sys.stdin); assert all(any(x.get("dst")==s and x.get("dev")=="cilium_host" for x in r) for s in ("10.1.0.0/24","10.1.1.0/24","10.1.2.0/24"))'
test ! -e /etc/systemd/system/nexojumbo-pod-replies.service
test ! -e /usr/local/lib/nexojumbo-pod-reply-routing.py
sudo install -m 0644 "$HOME/nexojumbo/pod-reply-routing.py" /usr/local/lib/nexojumbo-pod-reply-routing.py
sudo install -m 0644 "$HOME/nexojumbo/nexojumbo-pod-replies.service" /etc/systemd/system/nexojumbo-pod-replies.service
sudo systemctl daemon-reload
sudo systemctl enable --now nexojumbo-pod-replies.service
systemctl is-enabled nexojumbo-pod-replies.service
systemctl is-active nexojumbo-pod-replies.service
ip -j rule
