#!/bin/bash
# Refresh the single measured stale CSI node pod after Cilium selects the bridge.
set -euo pipefail
sudo k8s kubectl -n kube-system get ciliumnodeconfig cilium-devices-parakarry.maas -o json | python3 -c 'import json,sys; d=json.load(sys.stdin); assert d["metadata"]["annotations"]["sunbeam/restart-pending"] == "false"'
sudo k8s kubectl -n kube-system get pod ck-storage-rawfile-csi-node-zksgv -o json | python3 -c 'import json,sys; d=json.load(sys.stdin); assert d["spec"]["nodeName"] == "parakarry"; assert any(o["kind"] == "DaemonSet" and o["name"] == "ck-storage-rawfile-csi-node" for o in d["metadata"]["ownerReferences"])'
sudo k8s kubectl -n kube-system delete pod ck-storage-rawfile-csi-node-zksgv --wait=true
sudo k8s kubectl -n kube-system rollout status daemonset/ck-storage-rawfile-csi-node --timeout=180s
