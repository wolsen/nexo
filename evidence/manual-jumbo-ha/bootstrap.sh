set -euo pipefail
umask 077
sunbeam cluster bootstrap --role compute,storage --accept-defaults --manifest "$HOME/nexojumbo/deployment.yaml"
