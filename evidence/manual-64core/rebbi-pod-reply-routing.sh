#!/bin/bash
# Route replies from Rebbi's selected native Ceph address to this cluster's
# three pod subnets through Cilium's existing main-table routes. The pre-existing
# source policy otherwise sends these replies to the physical default gateway.
# No physical addresses, links, routing tables, or default routes are edited.
# This reservation-scoped workaround is not reboot-persistent.
# Removal: sudo ip rule del pref 900 from 10.241.56.11/32 to 10.1.0.0/24 lookup main
#          sudo ip rule del pref 901 from 10.241.56.11/32 to 10.1.1.0/24 lookup main
#          sudo ip rule del pref 902 from 10.241.56.11/32 to 10.1.2.0/24 lookup main
set -euo pipefail
python3 - <<'PY'
import json
import subprocess
rules = json.loads(subprocess.check_output(['ip', '-j', 'rule']))
assert not any(r['priority'] in (900, 901, 902) for r in rules), 'Priority already occupied'
routes = json.loads(subprocess.check_output(['ip', '-j', '-4', 'route', 'show', 'table', 'main']))
for subnet in ('10.1.0.0/24', '10.1.1.0/24', '10.1.2.0/24'):
    assert any(r.get('dst') == subnet and r.get('dev') == 'cilium_host' for r in routes), subnet
PY
sudo ip rule add pref 900 from 10.241.56.11/32 to 10.1.0.0/24 lookup main
sudo ip rule add pref 901 from 10.241.56.11/32 to 10.1.1.0/24 lookup main
sudo ip rule add pref 902 from 10.241.56.11/32 to 10.1.2.0/24 lookup main
ip route get 10.1.1.42 from 10.241.56.11
