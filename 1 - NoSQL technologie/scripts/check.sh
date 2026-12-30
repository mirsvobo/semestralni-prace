#!/bin/sh
set -eu

: "${MONGO_ADMIN_USER:?MONGO_ADMIN_USER must be set}"
: "${MONGO_ADMIN_PASSWORD:?MONGO_ADMIN_PASSWORD must be set}"
: "${MONGO_DB:?MONGO_DB must be set}"

exec mongosh --nodb --quiet /scripts/check.js
