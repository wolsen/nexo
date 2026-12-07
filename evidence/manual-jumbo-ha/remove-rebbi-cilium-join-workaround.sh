set -euo pipefail
sudo k8s kubectl -n kube-system get ciliumnodeconfig cilium-devices-rebbi.maas -o json | python3 -c 'import json,sys; d=json.load(sys.stdin); assert d["metadata"]["annotations"]["sunbeam/restart-pending"]=="false"; assert d["spec"]["defaults"]["devices"]=="lfb2f4069903"'
sudo k8s kubectl get node rebbi -o json | python3 -c 'import json,sys; d=json.load(sys.stdin); assert d["metadata"]["labels"]["sunbeam/hostname"]=="rebbi.maas"'
sudo k8s kubectl -n kube-system delete ciliumnodeconfig nexojumbo-rebbi-join
