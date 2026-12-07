#!/bin/bash
# Refresh four measured stale pod routes through normal workload lifecycle.
# No pod IPs, interface MTUs, Cilium settings or product code are patched.
set -euo pipefail
sudo k8s kubectl -n kube-system rollout restart deployment/metrics-server
sudo k8s kubectl -n kube-system rollout status deployment/metrics-server --timeout=180s
sudo k8s kubectl -n metallb-system rollout restart deployment/metallb-controller
sudo k8s kubectl -n metallb-system rollout status deployment/metallb-controller --timeout=180s
sudo k8s kubectl -n kube-system rollout restart statefulset/ck-storage-rawfile-csi-controller
sudo k8s kubectl -n kube-system rollout status statefulset/ck-storage-rawfile-csi-controller --timeout=180s
sudo k8s kubectl -n kube-system delete pod ck-storage-rawfile-csi-node-kvxnt --wait=true
sudo k8s kubectl -n kube-system rollout status daemonset/ck-storage-rawfile-csi-node --timeout=180s
