#!/bin/bash
# Fresh reserved cloud host only: dependencies and stock Sunbeam snap.
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive
sudo -n true
cloud_init_status=0
sudo cloud-init status --wait --format json > /tmp/nexojumbo-cloud-init.json || cloud_init_status=$?
test "$cloud_init_status" -eq 0 -o "$cloud_init_status" -eq 2
python3 -c 'import json; d=json.load(open("/tmp/nexojumbo-cloud-init.json")); assert d["status"] == "done" and not d["errors"], d'
sudo apt-get update -qq
sudo -E apt-get install -y python3-yaml netplan.io iproute2 iputils-ping iperf3 ethtool jq tcpdump arping
sudo snap set system experimental.parallel-instances=true
sudo snap install openstack --channel=2024.1/stable
sudo snap refresh --hold openstack
snap list openstack
