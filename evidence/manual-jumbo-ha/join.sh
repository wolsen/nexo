set -euo pipefail
umask 077
sunbeam cluster join --role control,compute,storage --accept-defaults "$(cat "$HOME/nexojumbo/join.token")"
