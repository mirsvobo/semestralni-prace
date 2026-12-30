# HOWTO – nasazení řešení (2. část)

## Postup nasazení

Řešení představuje kompletní **Elastic Stack `9.5.9`** (jednouzlový Elasticsearch, Logstash se 6 nezávislými pipeline, Kibana s automaticky naimportovaným dashboardem a 2 jednorázové inicializační služby `setup` a `kibana-init`), který se spouští jedním příkazem přes Docker Compose.

### 1. Klonování repozitáře a příprava konfigurace

Linux / macOS / Git Bash:

```bash
git clone https://github.com/mirsvobo/semestralni-prace.git
cd "semestralni-prace/2 - Elastic Stack"
cp .env.example .env
```

Windows PowerShell:

```powershell
git clone https://github.com/mirsvobo/semestralni-prace.git
Set-Location "semestralni-prace\2 - Elastic Stack"
Copy-Item .env.example .env
```

Soubor `.env` obsahuje zkušební hodnoty převzaté z [.env.example](.env.example) a je ignorován přes [../.gitignore](../.gitignore). Pro jiné než lokální testování v něm před prvním spuštěním změňte hesla i šifrovací klíče Kibany.

### 2. První spuštění stacku

```bash
docker compose up -d
```

Všechny závislosti a pořadí startu řeší deklarativní podmínky `depends_on` (`service_healthy` a `service_completed_successfully`) bez pevného `sleep`:
`es01 (healthy)` → `setup (exit 0)` → paralelně `logstash` a `kibana (healthy)` → `kibana-init (exit 0, automatický import dashboard.ndjson)`.

> **Poznámka k Docker Compose v5 a přepínači `--wait`:** V Docker Compose `v5.7.1` končí `docker compose up -d --wait` návratovým kódem `1` (`container ... exited (0)`), pokud stack obsahuje jednorázové služby s `restart: "no"` (`setup` a `kibana-init`), i když všechny proběhly úspěšně s kódem `0` a běhové služby jsou `healthy`. Používejte proto standardní `docker compose up -d`, který vrací čistý exit code `0`, a následně stav ověřte podle kontrolního seznamu níže (`docker compose ps -a`).

### 3. Opakovaný start a čistý restart

- **Opakované spuštění nad běžícím nebo zastaveným stackem (zachová data, nic nezdvojí):**
  ```bash
  docker compose up -d
  ```
- **Zastavení a opětovné spuštění se zachováním dat (bez `-v`):**
  ```bash
  docker compose down
  docker compose up -d
  ```
- **Úplný čistý reset (smaže volumes `es01_data` a `logstash_data`, znovu nahraje šablony, všech 6 CSV i dashboard):**
  ```bash
  docker compose down -v
  docker compose up -d
  ```

### 4. Volitelné obnovení datasetů a analýza v Pythonu

Všech 6 čistých CSV souborů ([data/accidents_2024.csv](data/accidents_2024.csv) až [data/districts_stats_2025.csv](data/districts_stats_2025.csv)) je již součástí repozitáře. Pro jejich znovustažení z otevřených zdrojů nebo přegenerování analýzy v [data/analyza_dat.ipynb](data/analyza_dat.ipynb):

```bash
python data/prepare_data.py
python -m venv .venv
# Linux/macOS: source .venv/bin/activate
# Windows PowerShell: .\.venv\Scripts\Activate.ps1
pip install -r data/requirements.txt
jupyter nbconvert --to notebook --execute --inplace data/analyza_dat.ipynb
```

## Požadavky

- **Minimální operační paměť:** **16 GB RAM** (dle zadání; součet `mem_limit` 3 běhových služeb je `4,75 GiB`, reálná ustálená spotřeba po čistém startu je **`~3,53 GiB`** – viz tabulka níže; při aktivních ES\|QL dotazech a vykreslování dashboardu může vystoupat k `~3,79 GiB`).
- **Otestovaná platforma:** **Windows 11 (`x86_64` / `windows/amd64`)**, **Docker Desktop `4.100.1`** (`Docker Engine 29.9.3`, `Docker Compose v5.7.1`, kontejnery `linux/amd64`).
- **Volné porty na hostiteli:** `9200` (`ES_PORT`) a `5601` (`KIBANA_PORT`) – v případě kolize je lze změnit v `.env`.

**Naměřená ustálená spotřeba RAM po čistém startu (`docker stats --no-stream`):**

| Kontejner | Mem Usage / Limit | Využití limitu |
|---|---:|---:|
| `2-elasticstack-es01-1` | `1,66 GiB / 2 GiB` | `83,0 %` |
| `2-elasticstack-kibana-1` | `1,212 GiB / 1,5 GiB` | `80,8 %` |
| `2-elasticstack-logstash-1` | `673,4 MiB / 1,25 GiB` | `52,6 %` |
| **Celkem (3 běhové služby)** | **`~3,53 GiB`** | — |

*(Pozn.: Při následných dotazech, ES\|QL join operacích a vykreslování dashboardu v Kibaně vzrostla celková spotřeba na `~3,79 GiB` – `es01` `1,789 GiB`, `logstash` `1,008 GiB`, `kibana` `1 015 MiB`.)*

## Orientační čas nastartování

- **První spuštění (včetně stažení obrazů `9.5.9`):** **~105 s**
- **Čistý start z lokální cache (`down -v && up -d`):** **~39 s** (náběh služeb vč. `setup` a `kibana-init`) + **~9 s** dokončení importu všech 6 CSV v Logstashi
- **Perzistentní restart (`down && up -d`):** **~42 s**
- **Opakované spuštění nad běžícím stackem (`up -d`):** **~1,2 s**

## Kontrolní seznam

Konkrétní příkazy a očekávané výstupy pro ověření správného běhu řešení (všechna hesla se čtou z `.env`, nic není zapsáno natvrdo):

| Kontrola | Příkaz | Očekávaný výstup |
|---|---|---|
| Stav všech služeb (vč. init kontejnerů) | `docker compose ps -a` | 3 běhové služby (`es01`, `logstash`, `kibana`) ve stavu `running (healthy)`; 2 init služby (`setup`, `kibana-init`) ve stavu `exited (0)` |
| Stav clusteru Elasticsearch | Bash: `set -a && source .env && set +a && curl -fsS -u "elastic:${ELASTIC_PASSWORD}" "http://localhost:${ES_PORT}/_cluster/health?pretty"` | `"status" : "yellow"`, `"number_of_nodes" : 1`, `"unassigned_shards" : 1` (1 replika `cz_accidents` čeká na 2. uzel) |
| Indexy a přesné počty dokumentů | `curl -fsS -u "elastic:${ELASTIC_PASSWORD}" "http://localhost:${ES_PORT}/_cat/indices/cz_*?v&s=index"` *(ekvivalent `GET _cat/indices?v` v Dev Tools)* | `cz_accidents`: `yellow`, `1/1`, **`34737`** dok. (`16.9mb`); `cz_districts_stats`: `green`, `1/0`, **`154`** dok. (`128.6kb`); `cz_weather_daily`: `green`, `1/0`, **`10234`** dok. (`3.7mb`) |
| Rozložení shardů a alokace | `curl -fsS -u "elastic:${ELASTIC_PASSWORD}" "http://localhost:${ES_PORT}/_cat/shards/cz_*?v&s=index,shard,prirep"` a `GET /_cat/allocation?v` | `cz_accidents` `0 p STARTED` + `0 r UNASSIGNED`; lookup indexy `cz_weather_daily` a `cz_districts_stats` `0 p STARTED` bez replik |
| Automatický import dashboardu (`kibana-init`) | `docker compose logs kibana-init` | `"successCount":12,"success":true,"warnings":[]` a řádek `Import do Kibany dokončen úspěšně.` |
| Přihlášení do Kibany a dostupnost dashboardu | Otevřít `http://localhost:5601` (uživatel `elastic`, heslo z `ELASTIC_PASSWORD` v `.env`) → **Dashboards** | Otevře se dashboard *Dopravní nehody v ČR (2024–2025) – přehled nehodovosti, počasí a okresů* s uloženým oknem `2024-01-01 – 2025-12-31` a všech **8 panelů** bez chyb; v **Management → Dev Tools** lze spouštět dotazy z [elk/queries/queries.txt](elk/queries/queries.txt) |
| Ověření RBAC (`logstash_writer` vs. neautentizovaný) | `curl -s -o /dev/null -w "%{http_code}\n" -u "${LOGSTASH_USER}:${LOGSTASH_PASSWORD}" -X POST -H "Content-Type: application/json" -d '{"x":1}' "http://localhost:${ES_PORT}/forbidden_test/_doc"` (a stejný požadavek bez `-u`) | Pod `logstash_writer`: HTTP **`403`** (`security_exception`); bez autentizace: HTTP **`401`** |
| Ověření composable šablon (nulové legacy) | `curl -s -o /dev/null -w "%{http_code}\n" -u "elastic:${ELASTIC_PASSWORD}" "http://localhost:${ES_PORT}/_template/cz_*"` a `GET /_index_template/cz_*` | Legacy `_template/cz_*` vrací HTTP **`404`**; `_index_template/cz_*` obsahuje všechny 3 composable šablony |

*(Ve Windows PowerShell lze proměnné z `.env` načíst před voláním `curl.exe` např. takto: `Get-Content .env | Where-Object { $_ -match '=' -and $_ -notmatch '^#' } | ForEach-Object { $k,$v = $_ -split '=',2; Set-Item "Env:$k" $v }`.)*
