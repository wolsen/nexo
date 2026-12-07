#!/bin/bash
set -euo pipefail
umask 077
sunbeam configure --accept-defaults --manifest "$HOME/nexojumbo/deployment.yaml" --openrc "$HOME/nexojumbo/demo-openrc"
