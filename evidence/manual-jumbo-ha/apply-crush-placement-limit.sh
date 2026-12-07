#!/bin/bash
# The offline-tested map differs only in choose_total_tries: 50 -> 500.
set -euo pipefail
sudo microceph.ceph osd getcrushmap -o /var/snap/microceph/common/nexojumbo-crush-current.bin
sudo cmp /var/snap/microceph/common/nexojumbo-crush-before.bin /var/snap/microceph/common/nexojumbo-crush-current.bin
sudo install -m 0644 "$HOME/nexojumbo/crush-tries500.bin" /var/snap/microceph/common/nexojumbo-crush-tries500.bin
sudo microceph.ceph osd setcrushmap -i /var/snap/microceph/common/nexojumbo-crush-tries500.bin
sudo microceph.ceph osd crush show-tunables
sudo microceph.ceph status --format=json
