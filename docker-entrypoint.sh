#!/bin/sh
set -eu
umask 077
if [ -n "${RAILWAY_ENVIRONMENT_ID:-}" ] && [ "${RAILWAY_VOLUME_MOUNT_PATH:-}" != /data ]; then
    echo "Attach a Railway volume at /data before starting the demo." >&2
    exit 1
fi
data="${RAG_STORAGE_DIR:-/data/rag}"
export RAG_STORAGE_DIR="$data"
if [ "$(id -u)" = 0 ]; then
    install -d -m 700 -o rag -g rag "$data"
    exec gosu rag "$@"
fi
exec "$@"
