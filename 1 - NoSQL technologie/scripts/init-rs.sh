#!/bin/sh
set -eu

: "${RS_NAME:?RS_NAME must be set}"
: "${RS_MEMBERS:?RS_MEMBERS must be set}"
: "${MONGO_ADMIN_USER:?MONGO_ADMIN_USER must be set}"
: "${MONGO_ADMIN_PASSWORD:?MONGO_ADMIN_PASSWORD must be set}"

exec mongosh --nodb --quiet /scripts/init-rs.js
