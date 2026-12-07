#!/bin/bash
# Recreate only the measured initial workloads after stock Cilium device selection.
# New pods already demonstrate the expected nested-path route MTU of 8900 bytes.
set -euo pipefail
for resource in deployment/coredns deployment/metrics-server statefulset/ck-storage-rawfile-csi-controller daemonset/ck-storage-rawfile-csi-node; do
    sudo k8s kubectl -n kube-system rollout restart "$resource"
    sudo k8s kubectl -n kube-system rollout status "$resource" --timeout=180s
done
sudo k8s kubectl -n metallb-system rollout restart deployment/metallb-controller
sudo k8s kubectl -n metallb-system rollout status deployment/metallb-controller --timeout=180s
