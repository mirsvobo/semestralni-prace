#!/bin/sh
set -eu

: "${MONGO_DB:?MONGO_DB must be set}"
: "${MONGO_ADMIN_USER:?MONGO_ADMIN_USER must be set}"
: "${MONGO_ADMIN_PASSWORD:?MONGO_ADMIN_PASSWORD must be set}"
: "${MONGO_WRITER_USER:?MONGO_WRITER_USER must be set}"
: "${MONGO_WRITER_PASSWORD:?MONGO_WRITER_PASSWORD must be set}"
: "${MONGO_READER_USER:?MONGO_READER_USER must be set}"
: "${MONGO_READER_PASSWORD:?MONGO_READER_PASSWORD must be set}"

exec mongosh --nodb --quiet /scripts/init-db.js
