set -euo pipefail
sudo k8s kubectl get pod -n kube-system cilium-qnnjq -o json | python3 -c 'import json,sys; p=json.load(sys.stdin); assert p["spec"]["nodeName"]=="rebbi"; assert any(o["kind"]=="DaemonSet" and o["name"]=="cilium" for o in p["metadata"]["ownerReferences"])'
sudo k8s kubectl apply -f - <<'CONFIG'
{"apiVersion": "cilium.io/v2", "kind": "CiliumNodeConfig", "metadata": {"name": "nexojumbo-rebbi-join", "namespace": "kube-system"}, "spec": {"defaults": {"devices": "lfb2f4069903"}, "nodeSelector": {"matchLabels": {"kubernetes.io/hostname": "rebbi"}}}}
CONFIG
sudo k8s kubectl delete pod -n kube-system cilium-qnnjq --wait=true
