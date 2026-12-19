#!/usr/bin/env bash
# Serve the static portal on loopback. Usage: ./run_portal.sh   (PORT=9000 ./run_portal.sh to change the port)
set -eu
here="$(cd "$(dirname "$0")" && pwd)"
echo "http://127.0.0.1:${PORT:-8556}"
exec python3 -m http.server "${PORT:-8556}" --bind 127.0.0.1 --directory "$here/portal"
