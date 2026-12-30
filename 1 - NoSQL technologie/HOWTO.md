# HOWTO – nasazení řešení (1. část)

## Postup nasazení

Řešení představuje kompletní **MongoDB `8.0.40` sharded cluster** (3 shardy × 3 uzly, config server replica set ze 3 uzlů, směrovač `mongos` a webové rozhraní `haohanyang/compass-web:0.5.2`), který se spouští jedním příkazem přes Docker Compose.

### 1. Klonování repozitáře a příprava konfigurace

Linux / macOS / Git Bash:

```bash
git clone https://github.com/mirsvobo/semestralni-prace.git
cd "semestralni-prace/1 - NoSQL technologie"
cp .env.example .env
```

Windows PowerShell:

```powershell
git clone https://github.com/mirsvobo/semestralni-prace.git
Set-Location "semestralni-prace\1 - NoSQL technologie"
Copy-Item .env.example .env
```

Soubor `.env` obsahuje zkušební hodnoty převzaté z [.env.example](.env.example) a je ignorován přes [.gitignore](../.gitignore). Pro jiné než lokální testování v něm před prvním spuštěním změňte hesla uživatelů.

### 2. První spuštění clusteru

```bash
docker compose up -d --wait
```

*(Příkaz bez `--wait`, tedy `docker compose up -d`, funguje stejně – kontejnery se spustí na pozadí a závislosti `depends_on` zajistí správné pořadí inicializace. Přepínač `--wait` navíc počká, dokud všechny jednorázové init služby neskončí kódem `0` a všechny běhové služby nejsou ve stavu `healthy`.)*

### 3. Opakovaný start a čistý restart

- **Opakovaný start nad běžícím nebo zastaveným clusterem (zachová data):**
  ```bash
  docker compose up -d --wait
  ```
- **Zastavení a opětovné spuštění se zachováním dat (bez `-v`):**
  ```bash
  docker compose down
  docker compose up -d --wait
  ```
- **Úplný čistý reset (smaže pojmenované volumes vč. dat a keyfile a provede novou inicializaci i import):**
  ```bash
  docker compose down -v
  docker compose up -d --wait
  ```

### 4. Volitelné obnovení dat a spuštění analýzy v Pythonu

Předstažené datasety ([data/stations.json](data/stations.json), [data/measurements.json](data/measurements.json), [data/alerts.json](data/alerts.json)) jsou součástí repozitáře. Pro jejich znovustažení z Open-Meteo API nebo reprodukování analýzy v [data/analyza_dat.ipynb](data/analyza_dat.ipynb):

```bash
python data/fetch_data.py
python -m venv .venv
# Linux/macOS: source .venv/bin/activate
# Windows PowerShell: .\.venv\Scripts\Activate.ps1
pip install -r data/requirements.txt
jupyter nbconvert --to notebook --execute --inplace data/analyza_dat.ipynb
```

## Požadavky

- **Minimální operační paměť:** **16 GB RAM** (dle zadání; součet `mem_limit` všech 14 běhových kontejnerů je `7 040 MiB` ≈ `6,88 GiB`, reálná ustálená spotřeba naměřená příkazem `docker stats --no-stream` po perzistentním restartu je **`3 009,15 MiB` (`2,94 GiB`)**; po čistém startu se studenou cache cca `1,80 GiB`).
- **Otestovaná platforma:** **Windows 11 (`x86_64` / `windows/amd64`)**, **Docker Desktop `4.100.1`** (`Docker Engine 29.9.3`, `Docker Compose v5.7.1`, kontejnery `linux/amd64`). Oba použité obrazy (`mongo:8.0.40`, `haohanyang/compass-web:0.5.2`) jsou multi-arch (`linux/amd64`, `linux/arm64`).
- **Volné porty na hostiteli:** `27017` (`MONGOS_PORT`) a `8085` (`COMPASS_PORT`) – v případě kolize je lze změnit v `.env`.

**Naměřená ustálená spotřeba RAM (`docker stats --no-stream`):**

| Kontejner | Mem Usage / Limit | Využití limitu |
|---|---:|---:|
| `compass-web` | `44,95 MiB / 512 MiB` | `8,78 %` |
| `mongos` | `25,12 MiB / 384 MiB` | `6,54 %` |
| `cfg-1` / `cfg-2` / `cfg-3` | `241,9` / `238,0` / `241,3 MiB / 512 MiB` | `46,48–47,25 %` |
| `shard1-a` / `shard1-b` / `shard1-c` | `251,8` / `249,1` / `247,4 MiB / 512 MiB` | `48,32–49,19 %` |
| `shard2-a` / `shard2-b` / `shard2-c` | `246,8` / `243,5` / `242,5 MiB / 512 MiB` | `47,37–48,20 %` |
| `shard3-a` / `shard3-b` / `shard3-c` | `245,7` / `243,7` / `244,8 MiB / 512 MiB` | `47,60–47,99 %` |
| **Celkem (14 běhových služeb)** | **`3 009,15 MiB` (`2,94 GiB`)** | — |

*(Pozn.: Při spouštění interního `mongosh` healthchecku může jednotlivý `mongod` kontejner krátkodobě vyskočit na `~388–408 MiB` z limitu `512 MiB`.)*

## Orientační čas nastartování

- **První spuštění (včetně stažení obrazů):** **~66 s** *(naměřeno `65,89 s` při stažení `mongo:8.0.40` a `haohanyang/compass-web:0.5.2`)*
- **Čistý start s obrazy v lokální cache (`down -v && up -d --wait`):** **~30 s** *(naměřeno `29,91 s`)*
- **Perzistentní restart po `docker compose down` (bez `-v`):** **~24 s** *(naměřeno `24,12 s`)*
- **Opakované spuštění nad běžícím clusterem (`up -d --wait`):** **~3,5 s** *(naměřeno `3,45 s`)*

## Kontrolní seznam

Konkrétní příkazy a očekávané výstupy pro ověření zdravého běhu celého řešení:

| Kontrola | Příkaz | Očekávaný výstup |
|---|---|---|
| Stav všech služeb (vč. init kontejnerů) | `docker compose ps -a` | 14 běhových služeb (`cfg-*`, `shard*-*`, `mongos`, `compass-web`) ve stavu `running (healthy)`; 6 init služeb (`mongo-keyfile`, `init-cfg`, `init-shard1`, `init-shard2`, `init-shard3`, `init-cluster`) ve stavu `exited (0)` |
| Stav clusteru, replikace a počty záznamů | `docker compose exec mongos sh /scripts/check.sh` | Aktivní 3 shardy (`shard1rs`, `shard2rs`, `shard3rs`), 4 zdravé RS (`1 PRIMARY + 2 SECONDARY`), počty `stations = 45`, `measurements = 15120`, `alerts = 512`, distribuce `5040 / 4368 / 5712` (`0` orphans), konec `CHECK RESULT: PASSED` |
| Webové rozhraní Compass Web (healthcheck) | `curl -fsS http://localhost:8085/healthz` *(PowerShell: `Invoke-WebRequest http://localhost:8085/healthz -UseBasicParsing`)* | HTTP `200`, tělo `{"status":"ok"}` |
| Přihlášení do Compass Web | Otevřít v prohlížeči `http://localhost:8085` | Předkonfigurované připojení přes `CW_MONGO_URI` na `mongos:27017` (databáze `air_quality`, kolekce `stations`, `measurements`, `alerts`) + dostupný vestavěný Mongo Shell |
| Připojení do `mongosh` (bez hesla natvrdo) | `docker compose exec mongos sh -c 'mongosh "mongodb://$MONGO_ADMIN_USER:$MONGO_ADMIN_PASSWORD@127.0.0.1:27017/$MONGO_DB?authSource=admin"'` | Prompt `[direct: mongos] air_quality>` připravený ke spouštění dotazů z [queries.txt](queries.txt) |
| Ověření RBAC (`aq_reader` nesmí zapisovat) | V `mongosh` připojeném pod `MONGO_READER_USER` / `MONGO_READER_PASSWORD` spustit `db.alerts.insertOne({ alert_id: "ALT-UNAUTHORIZED" })` | Chyba `code: 13`, `codeName: 'Unauthorized'` (`not authorized on air_quality to execute command`) |
| Ověření `$jsonSchema` validace | V `mongosh` připojeném pod `MONGO_WRITER_USER` / `MONGO_WRITER_PASSWORD` vložit do `measurements` dokument se stringovým `measured_at` nebo záporným `pm2_5` | Chyba `code: 121`, `Document failed validation` (`operatorName: '$jsonSchema'`) |
