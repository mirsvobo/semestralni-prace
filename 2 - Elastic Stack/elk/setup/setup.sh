#!/usr/bin/env bash
set -euo pipefail

ES_URL="http://es01:9200"

: "${ELASTIC_PASSWORD:?ELASTIC_PASSWORD is required}"
: "${KIBANA_SYSTEM_PASSWORD:?KIBANA_SYSTEM_PASSWORD is required}"
: "${LOGSTASH_USER:?LOGSTASH_USER is required}"
: "${LOGSTASH_PASSWORD:?LOGSTASH_PASSWORD is required}"

echo "[setup] Čekám na připravenost Elasticsearch (${ES_URL})..."
ready=0
for i in $(seq 1 30); do
  if curl -fsS -u "elastic:${ELASTIC_PASSWORD}" "${ES_URL}/_cluster/health" >/dev/null 2>&1; then
    ready=1
    break
  fi
  sleep 2
done
if [ "${ready}" -ne 1 ]; then
  echo "[setup] CHYBA: Elasticsearch nebyl připraven ani po 60 s." >&2
  exit 1
fi
echo "[setup] Elasticsearch je dostupný."

# 1. Nastavení hesla pro vestavěného uživatele kibana_system (idempotentní)
echo "[setup] Nastavuji heslo pro kibana_system..."
curl -fsS -X POST -u "elastic:${ELASTIC_PASSWORD}" \
  -H "Content-Type: application/json" \
  -d "{\"password\":\"${KIBANA_SYSTEM_PASSWORD}\"}" \
  "${ES_URL}/_security/user/kibana_system/_password" >/dev/null

# 2. Vytvoření/aktualizace role logstash_accidents_writer s minimálními právy
echo "[setup] Vytvářím/aktualizuji roli logstash_accidents_writer..."
curl -fsS -X PUT -u "elastic:${ELASTIC_PASSWORD}" \
  -H "Content-Type: application/json" \
  -d '{
    "cluster": ["monitor", "manage_index_templates"],
    "indices": [
      {
        "names": ["cz_accidents", "cz_weather_daily", "cz_districts_stats"],
        "privileges": ["create_index", "create", "index", "write", "read", "view_index_metadata"]
      }
    ]
  }' \
  "${ES_URL}/_security/role/logstash_accidents_writer" >/dev/null

# 3. Vytvoření/aktualizace uživatele pro Logstash (nikdy elastic)
echo "[setup] Vytvářím/aktualizuji uživatele ${LOGSTASH_USER}..."
curl -fsS -X PUT -u "elastic:${ELASTIC_PASSWORD}" \
  -H "Content-Type: application/json" \
  -d "{\"password\":\"${LOGSTASH_PASSWORD}\",\"roles\":[\"logstash_accidents_writer\"],\"full_name\":\"Logstash CSV ingestion writer\"}" \
  "${ES_URL}/_security/user/${LOGSTASH_USER}" >/dev/null

# 4. Idempotentní nahrání composable index šablon před prvním zápisem z Logstashe
for tpl in cz_accidents cz_weather_daily cz_districts_stats; do
  echo "[setup] Nahrávám composable šablonu _index_template/${tpl}..."
  curl -fsS -X PUT -u "elastic:${ELASTIC_PASSWORD}" \
    -H "Content-Type: application/json" \
    --data-binary "@/templates/${tpl}.json" \
    "${ES_URL}/_index_template/${tpl}" >/dev/null
done

echo "[setup] Inicializace Elasticsearch dokončena úspěšně."
