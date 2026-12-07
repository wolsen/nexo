#!/bin/bash
# Persist only this run's source/destination exceptions on the virtual bridge.
set -euo pipefail
python3 - <<'CHECK'
import ipaddress,json,subprocess
rules=json.loads(subprocess.check_output(['ip','-j','rule'],text=True))
wanted={850:('10.241.5.38/32','1'),851:('10.241.5.30/32','1'),852:('10.241.6.12/32','1'),900:('10.1.0.0/24','main'),901:('10.1.1.0/24','main'),902:('10.1.2.0/24','main')}
for priority,(destination,table) in wanted.items():
 matches=[r for r in rules if r.get('priority')==priority]
 assert len(matches)<=1
 for r in matches:
  src=str(ipaddress.ip_network(r['src']+'/'+str(r.get('srclen',32)) if '/' not in r['src'] else r['src']))
  dst=str(ipaddress.ip_network(r['dst']+'/'+str(r.get('dstlen',32)) if '/' not in r['dst'] else r['dst']))
  assert src=='10.241.56.11/32' and dst==destination and str(r.get('table'))==table and not any(k in r for k in ('fwmark','iif','oif','not')),(priority,'unowned rule')
CHECK
networkctl status lfb2f4069903 --no-pager | grep -F '/run/systemd/network/10-netplan-lfb2f4069903.network'
test ! -e /etc/systemd/network/10-netplan-lfb2f4069903.network.d/80-nexojumbo-policy.conf
sudo cmp "$HOME/nexojumbo/nexojumbo-pod-replies.service" /etc/systemd/system/nexojumbo-pod-replies.service
sudo cmp "$HOME/nexojumbo/pod-reply-routing.py" /usr/local/lib/nexojumbo-pod-reply-routing.py
sudo systemctl disable --now nexojumbo-pod-replies.service
sudo rm -- /etc/systemd/system/nexojumbo-pod-replies.service /usr/local/lib/nexojumbo-pod-reply-routing.py
sudo systemctl daemon-reload
sudo install -d -m 0755 /etc/systemd/network/10-netplan-lfb2f4069903.network.d
sudo install -m 0644 "$HOME/nexojumbo/80-nexojumbo-policy.conf" /etc/systemd/network/10-netplan-lfb2f4069903.network.d/80-nexojumbo-policy.conf
sudo networkctl reload
sudo networkctl reconfigure lfb2f4069903
sleep 3
ip -j rule
ip route get 10.241.5.38 from 10.241.56.11
ip route get 10.241.5.30 from 10.241.56.11
ip route get 10.241.6.12 from 10.241.56.11
ip route get 10.1.2.159 from 10.241.56.11
