#!/bin/bash
set -euo pipefail
ip -j rule | python3 -c 'import json,sys; assert not any(r.get("priority")==850 for r in json.load(sys.stdin))'
ip -j route show table 1 | python3 -c 'import json,sys; r=json.load(sys.stdin); assert any(x.get("dst")=="default" and x.get("dev")=="enp37s0f0" and x.get("gateway")=="10.241.56.1" for x in r)'
sudo ip rule add pref 850 from 10.241.56.11/32 to 10.241.5.38/32 lookup 1
ip route get 10.241.5.38 from 10.241.56.11
