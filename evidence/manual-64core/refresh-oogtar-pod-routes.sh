#!/bin/bash
# Refresh only the two measured stale namespaces after stock device selection.
set -euo pipefail
sudo k8s kubectl -n kube-system get ciliumnodeconfig cilium-devices-oogtar.maas -o json | python3 -c 'import json,sys; d=json.load(sys.stdin); assert d["spec"]["defaults"]["devices"]=="lfbf03f9d064"'
sudo k8s kubectl -n kube-system delete pod coredns-84767cff7d-n67gn --wait=true
sudo k8s kubectl -n kube-system rollout status deployment/coredns --timeout=180s
sudo k8s kubectl -n kube-system delete pod ck-storage-rawfile-csi-node-rxxhc --wait=true
sudo k8s kubectl -n kube-system rollout status daemonset/ck-storage-rawfile-csi-node --timeout=180s
