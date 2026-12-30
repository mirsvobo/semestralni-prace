#!/usr/bin/env bash
set -euo pipefail

KIBANA_URL="http://kibana:5601"
RESULTS_DIR="/results"

: "${ELASTIC_PASSWORD:?ELASTIC_PASSWORD is required}"

shopt -s nullglob
ndjson_files=("${RESULTS_DIR}"/*.ndjson)

if [ ${#ndjson_files[@]} -eq 0 ]; then
  echo "[kibana-init] Ve složce ${RESULTS_DIR} zatím není žádný soubor *.ndjson – import saved objects přeskočen."
  exit 0
fi

for f in "${ndjson_files[@]}"; do
  echo "[kibana-init] Importuji saved objects z $(basename "${f}")..."
  resp="$(curl -fsS -X POST -u "elastic:${ELASTIC_PASSWORD}" \
    -H "kbn-xsrf: true" \
    --form "file=@${f}" \
    "${KIBANA_URL}/api/saved_objects/_import?overwrite=true")"
  echo "[kibana-init] Odpověď: ${resp}"
  if ! echo "${resp}" | grep -q '"success":true'; then
    echo "[kibana-init] CHYBA: Import $(basename "${f}") neskončil success=true." >&2
    exit 1
  fi
done

echo "[kibana-init] Import do Kibany dokončen úspěšně."
