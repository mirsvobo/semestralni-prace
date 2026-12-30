# Semestrální práce – NoSQL databáze a Elastic Stack

- **Jméno a příjmení:** Bc. Miroslav Svoboda
- **Kód studenta:** I2600694
- **Studijní program:** Aplikovaná informatika
- **Předmět (název a zkratka):** *(doplnit název a zkratku předmětu)*
- **Akademický rok:** 2025/2026
- **Zvolená NoSQL databáze (Redis / MongoDB / Apache Cassandra):** MongoDB (`8.0.40` LTS – sharded cluster)
- **Téma 1. části:** Monitoring kvality ovzduší ve střední Evropě (Open-Meteo Air Quality & Historical Weather Archive API, 45 stanic v CZ/SK/PL/DE/AT, 14 dní)
- **Téma 2. části:** Dopravní nehody v České republice (2024–2025) v kontextu denního počasí ČHMÚ a oficiálních okresních statistik ČSÚ / ČÚZK RÚIAN

**Rychlá navigace:**

- **1. část (MongoDB `8.0.40`):** [README](1%20-%20NoSQL%20technologie/README.md) · [HOWTO](1%20-%20NoSQL%20technologie/HOWTO.md) · [queries.txt](1%20-%20NoSQL%20technologie/queries.txt) · [analyza_dat.ipynb](1%20-%20NoSQL%20technologie/data/analyza_dat.ipynb) · [architektura.svg](1%20-%20NoSQL%20technologie/architektura.svg)
- **2. část (Elastic Stack `9.5.9`):** [README](2%20-%20Elastic%20Stack/README.md) · [HOWTO](2%20-%20Elastic%20Stack/HOWTO.md) · [queries.txt](2%20-%20Elastic%20Stack/elk/queries/queries.txt) · [results/README](2%20-%20Elastic%20Stack/results/README.md) · [results/HOWTO](2%20-%20Elastic%20Stack/results/HOWTO.md) · [analyza_dat.ipynb](2%20-%20Elastic%20Stack/data/analyza_dat.ipynb) · [architektura.svg](2%20-%20Elastic%20Stack/architektura.svg)

## Struktura repozitáře

| Cesta | Obsah | Hotovo |
|---|---|---|
| [`1 - NoSQL technologie/data/`](1%20-%20NoSQL%20technologie/data/) | 3 JSON datasety (`45` stanic, `15 120` měření, `512` alertů), `fetch_data.py`, `analyza_dat.ipynb` a `requirements.txt` | ☑ |
| [`1 - NoSQL technologie/docker-compose.yml`](1%20-%20NoSQL%20technologie/docker-compose.yml) | MongoDB `8.0.40` sharded cluster (3×3 shardy, 3 config, `mongos`, `compass-web:0.5.2`) jedním příkazem | ☑ |
| [`1 - NoSQL technologie/.env.example`](1%20-%20NoSQL%20technologie/.env.example) | vzor konfigurace, verzí, limitů paměti a přihlašovacích údajů | ☑ |
| [`1 - NoSQL technologie/HOWTO.md`](1%20-%20NoSQL%20technologie/HOWTO.md) | postup nasazení, spotřeba RAM, časy startů a kontrolní seznam | ☑ |
| [`1 - NoSQL technologie/queries.txt`](1%20-%20NoSQL%20technologie/queries.txt) | 15 netriviálních ověřených dotazů vč. `analyzeShardKey`, PACELC a failoveru (shodných s `README.md`) | ☑ |
| [`1 - NoSQL technologie/scripts/`](1%20-%20NoSQL%20technologie/scripts/) | idempotentní inicializační skripty (`keyfile`, RS, uživatelé, `$jsonSchema`, sharding, import) a `check.sh` | ☑ |
| [`1 - NoSQL technologie/README.md`](1%20-%20NoSQL%20technologie/README.md) | kompletní popis řešení 1. části, architektura, 15 dotazů, AI prohlášení a zdroje | ☑ |
| [`2 - Elastic Stack/data/`](2%20-%20Elastic%20Stack/data/) | 6 CSV souborů (`45 125` řádků z PČR, ČHMÚ, ČSÚ), `prepare_data.py`, `analyza_dat.ipynb` a `requirements.txt` | ☑ |
| [`2 - Elastic Stack/docker-compose.yml`](2%20-%20Elastic%20Stack/docker-compose.yml) | Elastic Stack `9.5.9` (`es01`, `logstash`, `kibana`, `setup`, `kibana-init`) jedním příkazem | ☑ |
| [`2 - Elastic Stack/.env.example`](2%20-%20Elastic%20Stack/.env.example) | vzor konfigurace, verzí, JVM hald, hesel a šifrovacích klíčů Kibany | ☑ |
| [`2 - Elastic Stack/elk/`](2%20-%20Elastic%20Stack/elk/) | konfigurace ES/Kibana/Logstash, 6 pipeline, 3 composable šablony, init skripty a `queries/queries.txt` (7 dotazů) | ☑ |
| [`2 - Elastic Stack/HOWTO.md`](2%20-%20Elastic%20Stack/HOWTO.md) | postup nasazení, spotřeba RAM, časy startů a kontrolní seznam | ☑ |
| [`2 - Elastic Stack/README.md`](2%20-%20Elastic%20Stack/README.md) | kompletní popis řešení 2. části, architektura, 7 dotazů (Query DSL + ES\|QL), AI prohlášení a zdroje | ☑ |
| [`2 - Elastic Stack/results/`](2%20-%20Elastic%20Stack/results/) | exportovaný `dashboard.ndjson` (`12` objektů) a `9` ověřených screenshotů v `img/` | ☑ |
| [`2 - Elastic Stack/results/HOWTO.md`](2%20-%20Elastic%20Stack/results/HOWTO.md) | postup tvorby Data Views, 8 vizualizací (Lens + Maps), dashboardu a exportu/importu NDJSON | ☑ |
| [`2 - Elastic Stack/results/README.md`](2%20-%20Elastic%20Stack/results/README.md) | přehled a interpretace všech 8 vizualizací a propojeného dashboardu | ☑ |
| [`.gitignore`](.gitignore) | ignoruje `.env`, `*.env` (kromě `!.env.example`), `.venv/`, cache a dočasné soubory | ☑ |

## Spuštění

Každá část se spouští samostatně ze své složky (doporučeno alespoň `16 GB RAM`; před přechodem mezi částmi zastavte předchozí stack přes `docker compose down`, aby se uvolnila paměť):

### 1. část – MongoDB `8.0.40` sharded cluster

```bash
cd "1 - NoSQL technologie"
cp .env.example .env          # Windows PowerShell: Copy-Item .env.example .env
docker compose up -d --wait   # nebo: docker compose up -d
```

- Compass Web: `http://localhost:8085` · `mongos`: `localhost:27017`
- Kontrola: `docker compose exec mongos sh /scripts/check.sh`
- Podrobný postup: [1 - NoSQL technologie/HOWTO.md](1%20-%20NoSQL%20technologie/HOWTO.md)

### 2. část – Elastic Stack `9.5.9`

```bash
cd "2 - Elastic Stack"
cp .env.example .env          # Windows PowerShell: Copy-Item .env.example .env
docker compose up -d
```

- Kibana (vč. automaticky naimportovaného dashboardu a Dev Tools): `http://localhost:5601` · Elasticsearch: `http://localhost:9200`
- Poznámka: V Docker Compose v5 používejte standardní `docker compose up -d` (viz poznámka k `--wait` u jednorázových init služeb v [2 - Elastic Stack/HOWTO.md](2%20-%20Elastic%20Stack/HOWTO.md)).

## Pravidla práce s repozitářem

- Soubor `.env` do repozitáře nepatří, odevzdává se pouze `.env.example` se zkušebními hodnotami.
- Jednotlivý soubor nesmí přesáhnout 100 MB (největší sledovaný soubor v repozitáři má `9,49 MB`).
- Skripty spouštěné v kontejnerech (`*.sh`) mají konce řádků LF (vynuceno v [`.gitattributes`](.gitattributes)).
- Obě části podporují čisté i opakované spuštění (`docker compose down -v && docker compose up -d` i opakované `docker compose up -d`).
