#!/bin/sh
set -eu

KEYFILE="/keyfile/mongodb-keyfile"

if [ ! -f "$KEYFILE" ]; then
    echo "Generating new MongoDB keyfile at $KEYFILE..."
    if command -v openssl >/dev/null 2>&1; then
        openssl rand -base64 756 > "$KEYFILE"
    else
        head -c 756 /dev/urandom | base64 > "$KEYFILE"
    fi
else
    echo "Keyfile already exists at $KEYFILE, keeping existing file."
fi

chmod 400 "$KEYFILE"
chown 999:999 "$KEYFILE"
echo "Keyfile ready (mode 400, owner 999:999)."
