# 1. část – NoSQL databáze

## Úvod

Tato první část semestrální práce se věnuje návrhu, kontejnerovému nasazení a provoznímu ověření **distribuovaného MongoDB `8.0.40` sharded clusteru** pro **monitoring kvality ovzduší ve střední Evropě** (Česko, Slovensko, Polsko, Německo a Rakousko). Řešení ukládá metadata monitorovacích stanic s geografickou polohou, hodinová měření polutantů a počasí a odvozené epizody překročení imisních limitů EU/WHO.

**Co vše se čtenář v této části dozví:**
- návrh víceuzlové architektury se 3 shardy (každý jako tříuzlová replikační sada), config server replica setem, směrovačem `mongos` a webovým rozhraním `compass-web`;
- konkrétní volby v oblasti shardingu, replikace, perzistence (WiredTiger), zabezpečení (`SCRAM-SHA-256`, keyfile, RBAC, `$jsonSchema`) a distribuce dat;
- úplný popis [docker-compose.yml](docker-compose.yml), síťování, healthchecků, idempotentních inicializačních skriptů a omezení prostředků;
- zařazení architektury podle teorémů **CAP** a **PACELC** podložené živými měřeními;
- exploratorní analýzu reálných otevřených dat z Open-Meteo (podrobně v [data/analyza_dat.ipynb](data/analyza_dat.ipynb));
- sadu **15 netriviálních dotazů** (shodných se souborem [queries.txt](queries.txt)) včetně analýzy plánů přes `explain`, `analyzeShardKey`, měření konzistence/latence a živé simulace výpadku primárního uzlu.

**Co není součástí práce a proč:**
- **Šifrování síťového provozu (TLS/mTLS) mezi uzly a klienty** – v lokální izolované Docker bridge síti na jednom hostiteli by vyžadovalo správu interní CA a certifikátů nad rámec hlavního cíle úlohy (v produkci je TLS povinné);
- **Rozložení napříč více datovými centry / availability zónami** – projekt je dimenzován pro reprodukovatelné spuštění na jediném počítači se 16 GB RAM;
- **Redundantní instance směrovače `mongos`** – pro lokální ukázku postačuje jediný směrovač na portu `27017` (v produkci běží minimálně 2–3 `mongos` za load balancerem nebo přímo u aplikačních serverů);
- **Externí monitoring a alerting (Prometheus/Grafana)** – v této části jej nahrazuje kontrolní skript [scripts/check.sh](scripts/check.sh); pokročilá vizualizace a dashboarding jsou předmětem 2. části práce (Elastic Stack);
- **Automatizované zálohování a Point-in-Time Recovery (PITR)** – data lze kdykoliv reprodukovatelně znovu načíst z přiložených JSON souborů nebo pomocí [data/fetch_data.py](data/fetch_data.py).

**Zvolené obrazy z Docker Hub a zdůvodnění verzí:**
- **`mongo:8.0.40`** (oficiální obraz, LTS řada `8.0`, multi-arch `linux/amd64` a `linux/arm64`, aktualizován `2026-12-16`) – spadá přímo do požadovaného rozsahu `8.0–8.3` a jde o stabilní dlouhodobě podporovanou řadu. Tag `8.1.x` na Docker Hubu neexistuje; novější rapid-release řady `8.2.12` / `8.3.18` nepřinášejí pro tento scénář zásadní výhody nad prověřenou LTS verzí. Použit je přesný patch tag (nikoli `latest` ani Bitnami).
- **`haohanyang/compass-web:0.5.2`** (multi-arch `linux/amd64` a `linux/arm64`, aktualizován `2026-11-03`) – aktuální stabilní pevný tag webového portu MongoDB Compass se stejným digestem jako `latest` (řada `0.5.x` přidává vestavěný Mongo Shell).

## Architektura

### Schéma a popis architektury

![Schéma architektury MongoDB 8.0.40 sharded clusteru](architektura.png)

*Vektorová verze schématu: [architektura.svg](architektura.svg). Na hostiteli jsou zveřejněny pouze dva porty (`27017` a `8085`); všech 12 databázových uzlů `mongod` komunikuje výhradně uvnitř privátní sítě `mongo-net`.*

Cluster tvoří **14 běhových kontejnerů** a **6 jednorázových inicializačních služeb**:
1. **Směrovací vrstva:** jediný směrovač **`mongos`** přijímá dotazy od klientů (`mongosh`, aplikační klienti) i z webového rozhraní **`compass-web`** (připojeného interně přes `CW_MONGO_URI=mongodb://...@mongos:27017/?authSource=admin`).
2. **Konfigurační vrstva (`cfgRS`):** 3 uzly **`cfg-1`**, **`cfg-2`**, **`cfg-3`** (`--configsvr`) uložené jako replikační sada s perzistencí v pojmenovaných volumes `cfg1_data`–`cfg3_data` připojených do **`/data/configdb`**. Ukládají metadata clusteru, chunk mapu, konfiguraci balanceru a uživatelské účty vrstvy clusteru.
3. **Datová vrstva (3 shardy):** **`shard1rs`** (`shard1-a/b/c`), **`shard2rs`** (`shard2-a/b/c`) a **`shard3rs`** (`shard3-a/b/c`), každý se třemi uzly (`--shardsvr`, `RF = 3`) a vlastními volumes `shard1a_data`–`shard3c_data` připojenými do `/data/db`. Shard `shard1rs` je zároveň primárním shardem databáze `air_quality` (hostí neshardované kolekce `stations`, `alerts` a pomocnou `daily_country_summary`).
4. **Inicializační a bezpečnostní vrstva:** sdílený volume `mongo_keyfile` je generován jednorázovou službou `mongo-keyfile` a připojen read-only (`:ro`) do všech `mongod` i `mongos`. Služby `init-cfg`, `init-shard1`–`init-shard3` sdílejí síťový jmenný prostor prvního uzlu své replikační sady (`network_mode: "service:*"`), aby mohly bezpečně použít *localhost exception* při prvotním `rs.initiate()` a založení lokálního root admin účtu i při zapnutém `--keyFile`.

**Odlišnosti od doporučeného produkčního nasazení:** všechny uzly sdílejí jeden fyzický hostitel a jednu Docker bridge síť (vypnutí hostitele vyřadí celý cluster), běží jediná instance `mongos`, chybí TLS šifrování mezi uzly a kvůli limitu 16 GB RAM jsou zmenšeny WiredTiger cache (`0,25 GB` místo ~50 % RAM) i `chunkSize` (`1 MB` místo výchozích `128 MB`), aby bylo chování shardingu názorně pozorovatelné i na menším datasetu.

### Specifika konfigurace

#### Cluster (minimálně 1)

Řešení provozuje **1 plnohodnotný sharded cluster** v databázi `air_quality` složený ze 3 shardů, 1 config server replikační sady a 1 směrovače `mongos`. Sharded cluster byl zvolen proto, aby demonstroval horizontální škálování časově-prostorových měření, automatické směrování dotazů (`targeted` vs. `scatter-gather`) i vysokou dostupnost každého shardu zvlášť.

#### Uzly (minimálně 3)

Celkem běží **14 trvalých kontejnerů** (`12× mongod`, `1× mongos`, `1× compass-web`) a **6 jednorázových init kontejnerů** (`mongo-keyfile`, `init-cfg`, `init-shard1`, `init-shard2`, `init-shard3`, `init-cluster`). Architektura `3 shardy × 3 uzly + 3 config uzly` zajišťuje, že žádná jednotlivá databázová vrstva netrpí single point of failure při výpadku jednoho uzlu.

#### Sharding (minimálně 3)

- **Shardovaná kolekce:** `air_quality.measurements` (`15 120` dokumentů, nejrychleji rostoucí časová řada) je nashardována **ještě před importem dat** pomocí klíče **`{ station_code: "hashed" }`** s `numInitialChunks: 6`. Hashovaný prefix rovnoměrně rozdělí 45 stanic napříč 3 shardy a zabrání vzniku *hot shardu* při hromadném souběžném zápisu z mnoha stanic ve stejnou hodinu.
- **Neshardované kolekce:** `stations` (`45` dokumentů, ~`48 KB`) a `alerts` (`512` dokumentů, ~`301 KB`) zůstávají na primárním shardu databáze (`shard1rs`). Jejich sharding by zbytečně zatěžoval metadata a komplikoval `$lookup` bez přínosu pro výkon. Totéž platí pro pomocnou materializovanou kolekci `daily_country_summary` (`70` dokumentů) vytvořenou v Dotazu 11.
- **Velikost chunku:** pomocí `db.adminCommand({ configureCollectionBalancing: "air_quality.measurements", chunkSize: 1 })` je limit nastaven na **`1 MB`** (`maxChunkSizeBytes: 1048576` v `config.collections`), což je minimum povolené v MongoDB 8.0 (oproti výchozím `128 MB`). Na rozdíl od prázdného defaultu tak při velikosti kolekce `5,79 MiB` dochází k reálnému rozprostření na všechny 3 shardy. Po prvotním rozdělení do 6 počátečních chunků (2 na shard) sloučil auto-merger sousední chunky v rámci téhož shardu na **1 souvislý chunk na shard** (`3` chunky celkem).
- **Zdůvodnění volby shard key (`analyzeShardKey`, viz Dotaz 13):**
  - `{ station_code: "hashed" }`: `numDistinctValues = 45`, zcela rovnoměrná frekvence (`336` dokumentů na stanici), `recordIdCorrelationCoefficient = 0` (`not monotonic`). Slabší stránkou je omezená kardinalita `45` (při rozšíření sítě na desítky shardů by byl vhodnější složený klíč `{ station_code: "hashed", measured_at: 1 }`).
  - `{ measured_at: 1 }`: `numDistinctValues = 336`, v dávkovém importu seřazeném po stanicích vykázal `0,0487`, ale v reálném streamu by byl striktně monotónní a způsoboval by *hot shard* na posledním chunku.
  - `{ _id: 1 }` (`ObjectId`): `numDistinctValues = 15 120`, `recordIdCorrelationCoefficient = 0,4843` (kvůli časovému prefixu `ObjectId` směřuje k monotonii).

**Sekundární indexy (vytváří idempotentně [scripts/init-db.js](scripts/init-db.js)):**

| Kolekce | Index | Typ / vlastnost | Zdůvodnění |
|---|---|---|---|
| `stations` | `{ location: "2dsphere" }` | Geoprostorový | Umožňuje `$geoNear` vyhledávání v poloměru kolem souřadnic (Dotaz 7) |
| `stations` | `{ station_code: 1 }` | `unique: true` | Unikátnost kódu stanice a rychlý `$lookup` z `measurements` a `alerts` |
| `stations` | `{ country: 1, station_type: 1 }` | Složený | Filtrování a segmentace stanic podle země a typu |
| `measurements` | `{ station_code: "hashed" }` | Hashed (shard key) | Povinný index pro hashovaný sharding a targeted směrování |
| `measurements` | `{ station_code: 1, measured_at: -1 }` | Složený | Klíčový pro časové řezy jedné stanice i korelovaný `$lookup` (Dotazy 5, 9, 12) |
| `measurements` | `{ aqi_category: 1, measured_at: -1 }` | Složený | Dotazy na nejnovější epizody dle kategorie AQI (`Poor`/`Very Poor`) |
| `measurements` | `{ quality_flags: 1 }` | Multikey | Indexování prvků pole příznaků (`low_wind_inversion`, `pm25_exceeded`) |
| `measurements` | `{ measured_at: -1 }` | Jednopolový | Globální časové řazení a časové rozsahy napříč všemi stanicemi |
| `alerts` | `{ alert_id: 1 }` | `unique: true` | Integrita identifikátoru epizody (`ALT-0001`…) a rychlé mazání/údržba |
| `alerts` | `{ station_code: 1, started_at: -1 }` | Složený | Historie alertů stanice a `$lookup` ze `stations` (Dotazy 7, 10) |
| `alerts` | `{ pollutant: 1, severity: 1, started_at: -1 }` | Složený | Filtrování kritických/vysokých alertů podle polutantu a času |

#### Replikace (minimálně 3)

Každá ze čtyř replikačních sad (`cfgRS`, `shard1rs`, `shard2rs`, `shard3rs`) má **replikační faktor `RF = 3`** – přesně **1 `PRIMARY`** (přijímá zápisy) a **2 `SECONDARY`** (replikují změny přes oplog a mohou obsluhovat čtení při vhodném `readPreference`).

Lichý počet **3 hlasujících uzlů** je klíčový pro dosažení jednoznačného kvóra (`⌊3/2⌋ + 1 = 2`):
- **Výpadek 1 uzlu** (viz živý test v Dotazu 15) nechá `2` zdravé uzly, které stále tvoří většinu → proběhne automatická volba nového `PRIMARY` a zápisy s `w: "majority"` pokračují bez výpadku.
- **2uzlová RS** by naopak tolerovala `0` výpadků (zbývající 1 uzel nemá většinu z 2), proto je 3 minimum pro reálnou vysokou dostupnost.
- Při prvotním `rs.initiate()` má první uzel nastavenou `priority: 2` (ostatní `1`), aby se během iniciace deterministicky stal primárem pro vytvoření admin účtu přes *localhost exception*. Po následném výpadku a návratu (Dotaz 15) však zůstává `SECONDARY` (zabránění zbytečnému přepínání).

#### Perzistence dat (minimálně 3)

Všechny databázové uzly používají výchozí úložný engine **WiredTiger** s následujícím chováním:
- **RAM cache (`--wiredTigerCacheSizeGB 0.25`):** každý uzel drží aktivní B-tree stránky a indexy v operační paměti do limitu `256 MiB` (zbytek z `mem_limit: 512m` pokrývá OS page cache, spojení a proces `mongod`).
- **Sekundární paměť a odolnost (durability):** veškeré zápisy jsou sekvenčně zapisovány do **žurnálu (journal / WAL)** na disk (při `j: true` jsou synchronizovány okamžitě přes `fsync` před vrácením potvrzení klientovi) a každých ~60 s se vytváří konzistentní **checkpoint** datových souborů a indexů se Snappy kompresí.
- **Pojmenované Docker volumes (13 ks):** `cfg1_data`–`cfg3_data` jsou připojeny na **`/data/configdb`** (skutečný `dbPath` režimu `--configsvr`), `shard1a_data`–`shard3c_data` na **`/data/db`** a `mongo_keyfile` na `/etc/mongo` (`:ro`). Příkaz `docker compose down` (bez `-v`) odstraní pouze kontejnery a všechna data, konfigurace shardů i keyfile přežijí v pojmenovaných volumes (ověřeno perzistentním restartem za `24,12 s`). Pouze `docker compose down -v` smaže i volumes a vyvolá čistou inicializaci.
- **Import dat a BSON typy:** [scripts/init-db.js](scripts/init-db.js) čte JSON pole z bind mountu `./data:/seed-data:ro` (nikoli `/data`, aby nekolidoval s deklarovanými `VOLUME` obrazu `mongo:8.0.40`), převádí ISO řetězce (`measured_at`, `started_at`, `ended_at`, `sensors[].calibration_date`) na nativní BSON `Date` a vkládá dokumenty po dávkách `1 000` kusů **pouze tehdy, když je cílová kolekce prázdná**.

#### Distribuce dat

Klient se vždy připojuje na `mongos`. Ten na základě kešované chunk mapy z `cfgRS` rozhoduje o směrování:
- **Targeted dotaz** (obsahuje rovnost nebo přesný rozsah na shard key `station_code`, např. Dotaz 5 a Dotaz 12a) jde přímo na **1 shard** (`shard3rs`, `72` přečtených / `72` vrácených dokumentů).
- **Scatter-gather dotaz** (bez `station_code`, např. Dotaz 12b) se rozesílá na **všechny 3 shardy** současně a výsledky se slučují v `mongos` (`15 120` přečtených / `47` vrácených dokumentů).

**Skutečné rozložení `air_quality.measurements` (`$shardedDataDistribution` / `getShardDistribution()`, `check.sh`):**

| Shard | Hash rozsah (`station_code`) | Počet stanic | Dokumentů | Podíl docs | Velikost dat | Chunků | Orphans |
|---|---|---:|---:|---:|---:|---:|---:|
| `shard1rs` | `[-3074457345618258602, 3074457345618258602)` | `15` | **`5 040`** | `33,33 %` | `1,92 MiB` (`2 021 040 B`) | `1` | `0` |
| `shard2rs` | `[3074457345618258602, MaxKey)` | `13` | **`4 368`** | `28,88 %` | `1,67 MiB` (`1 755 936 B`) | `1` | `0` |
| `shard3rs` | `[MinKey, -3074457345618258602)` | `17` | **`5 712`** | `37,77 %` | `2,19 MiB` (`2 296 224 B`) | `1` | `0` |
| **Celkem** | celý 64bit hash prostor | **`45`** | **`15 120`** | **`100 %`** | **`5,79 MiB`** | **`3`** | **`0`** |

Průměrná velikost jednoho BSON dokumentu v `measurements` je `401–402 B`. **Replication lag** kontroluje [scripts/check.sh](scripts/check.sh) (rozdíl `optimeDate` mezi `PRIMARY` a `SECONDARY` napříč všemi 4 RS; při běžné zátěži i bezprostředně po zotavení uzlu `0,000 s`, v úplné nečinnosti se může krátkodobě projevit posun noop heartbeatu ~`1–12 s`).

#### Zabezpečení

- **Interní autentizace uzlů:** všechny `mongod` i `mongos` vyžadují `--keyFile /etc/mongo/mongodb-keyfile`. Soubor generuje idempotentně [scripts/init-keyfile.sh](scripts/init-keyfile.sh) (`openssl rand -base64 756`, práva `chmod 400`, vlastník `999:999` = uživatel `mongodb`).
- **Klientská autentizace a RBAC (`SCRAM-SHA-256`):** hesla nejsou nikde v kódu ani skriptech natvrdo – vše se načítá z `.env` (v repozitáři je pouze [.env.example](.env.example)):
  1. `MONGO_ADMIN_USER` (`aq_admin`, `authSource=admin`) – role `root` na `admin` DB (vytvořen jak v `cfgRS`/clusteru, tak lokálně na každém shardu pro čtení `rs.status()` a replication lagu z `check.sh`);
  2. `MONGO_WRITER_USER` (`aq_writer`, `authSource=air_quality`) – role `readWrite` pouze nad databází `air_quality`;
  3. `MONGO_READER_USER` (`aq_reader`, `authSource=air_quality`) – role `read` pouze nad databází `air_quality`.

**Ověřený test zamítnutí zápisu u `aq_reader` (`code: 13 Unauthorized`):**

```text
stations.countDocuments() = 45
db.alerts.insertOne({ alert_id: "ALT-UNAUTHORIZED" })
→ {
  code: 13,
  codeName: 'Unauthorized',
  message: 'not authorized on air_quality to execute command { insert: "alerts", ... }'
}
```

*(Zápis a smazání validního dokumentu pod `aq_writer` zároveň prošly: `acknowledged: true`, `deletedCount: 1`.)*

- **Validace schématu (`$jsonSchema`):** všechny 3 hlavní kolekce (`stations`, `measurements`, `alerts`) mají v [scripts/init-db.js](scripts/init-db.js) nastavenu přísnou validaci **`validationLevel: "strict"`**, **`validationAction: "error"`** a **`additionalProperties: false`**:
  - číselná pole povolují `bsonType: ["double", "int"]` (aby procházely celé hodnoty jako `20.0` i desetinné), včetně rozsahů (`elevation_m` `-100..5000`, `aqi_european` `0..500`, koncentrace `>= 0`, `temperature_c` `-60..60`, `relative_humidity_pct` `0..100`, `surface_pressure_hpa` `500..1100`);
  - časová pole (`measured_at`, `started_at`, `ended_at`, `sensors[].calibration_date`) vynucují nativní `bsonType: "date"`;
  - kategoriální pole (`country`, `station_type`, `aqi_category`, `pollutant`, `severity`) vynucují přesné `enum` hodnoty a povinná pole (`quality_flags`, `sensors`, `affected_groups`, `recommended_actions`) mají `minItems: 1`.

**Ověřený test odmítnutí neplatného dokumentu do `measurements` (`code: 121`):**

```text
db.measurements.insertOne({
  station_code: "CZ-PRG-01",
  measured_at: "2026-12-20T00:00:00Z",          // string místo BSON Date
  aqi_european: 25,
  aqi_category: "InvalidCategory",              // mimo enum
  pollutants: { pm2_5: -5, ... },               // záporná hodnota (< minimum 0)
  ...
})
→ {
  code: 121,
  message: 'Document failed validation',
  errInfo: {
    details: {
      operatorName: '$jsonSchema',
      schemaRulesNotSatisfied: [ ... measured_at (bsonType date), aqi_category (enum), pollutants.pm2_5 (minimum 0) ... ]
    }
  }
}
```

### Popis docker-compose.yml

Soubor [docker-compose.yml](docker-compose.yml) využívá moderní **Compose Specification** bez zastaralého atributu `version` a zkracuje opakující se konfiguraci pomocí YAML kotev (`x-mongod-common`, `x-init-rs-common`).

#### Služby

| Služba | Obraz a verze | Typ | Účel v architektuře |
|---|---|---|---|
| `mongo-keyfile` | `mongo:8.0.40` | init (`restart: "no"`) | Idempotentně vygeneruje 756B base64 keyfile (`400`, `999:999`) |
| `cfg-1`, `cfg-2`, `cfg-3` | `mongo:8.0.40` | běhová | Config Server Replica Set `cfgRS` (`--configsvr`, metadata clusteru) |
| `shard1-a`, `shard1-b`, `shard1-c` | `mongo:8.0.40` | běhová | Shard 1 Replica Set `shard1rs` (`--shardsvr`, primární shard DB) |
| `shard2-a`, `shard2-b`, `shard2-c` | `mongo:8.0.40` | běhová | Shard 2 Replica Set `shard2rs` (`--shardsvr`) |
| `shard3-a`, `shard3-b`, `shard3-c` | `mongo:8.0.40` | běhová | Shard 3 Replica Set `shard3rs` (`--shardsvr`) |
| `init-cfg` | `mongo:8.0.40` | init (`restart: "no"`) | Inicializuje `cfgRS` a lokálního admin uživatele (`network_mode: service:cfg-1`) |
| `init-shard1` | `mongo:8.0.40` | init (`restart: "no"`) | Inicializuje `shard1rs` a lokálního admin uživatele (`network_mode: service:shard1-a`) |
| `init-shard2` | `mongo:8.0.40` | init (`restart: "no"`) | Inicializuje `shard2rs` a lokálního admin uživatele (`network_mode: service:shard2-a`) |
| `init-shard3` | `mongo:8.0.40` | init (`restart: "no"`) | Inicializuje `shard3rs` a lokálního admin uživatele (`network_mode: service:shard3-a`) |
| `mongos` | `mongo:8.0.40` | běhová | Jediný směrovač dotazů mezi klienty, `cfgRS` a shardy |
| `init-cluster` | `mongo:8.0.40` | init (`restart: "no"`) | Registruje shardy, zakládá uživatele, `$jsonSchema`, sharding, indexy a importuje data |
| `compass-web` | `haohanyang/compass-web:0.5.2` | běhová | Webové GUI + vestavěný Mongo Shell připojené na `mongos:27017` |

#### Porty

| Služba | Port hostitele | Port v kontejneru | Účel |
|---|---:|---:|---|
| `mongos` | `${MONGOS_PORT}` (`27017`) | `27017` | Vstupní bod pro `mongosh`, aplikace a testy |
| `compass-web` | `${COMPASS_PORT}` (`8085`) | `8080` | Webové rozhraní MongoDB Compass Web a endpoint `/healthz` |

Všech 12 interních uzlů (`cfg-1..3`, `shard1-a..c`, `shard2-a..c`, `shard3-a..c`) **nemá publikované žádné porty na hostiteli** – jsou dostupné pouze uvnitř sítě `mongo-net`, což minimalizuje útočnou plochu.

#### Volumes

- **Pojmenované volumes (13 ks, přežijí `docker compose down`, smažou se až s `-v`):**
  - `mongo_keyfile` – sdílený interní keyfile (RW pro `mongo-keyfile`, `:ro` jako `/etc/mongo` pro všechny `mongod` a `mongos`);
  - `cfg1_data`, `cfg2_data`, `cfg3_data` – metadata a oplog config serverů (`:/data/configdb`);
  - `shard1a_data`–`shard1c_data`, `shard2a_data`–`shard2c_data`, `shard3a_data`–`shard3c_data` – datové soubory WiredTiger, indexy, žurnál a oplog shardů (`:/data/db`).
- **Bind mounts (pouze čtení `:ro`):**
  - `./scripts/init-keyfile.sh:/init-keyfile.sh:ro` (v `mongo-keyfile`);
  - `./scripts:/scripts:ro` (v `init-cfg`, `init-shard1..3`, `mongos`, `init-cluster`);
  - `./data:/seed-data:ro` (v `init-cluster` – záměrně mimo `/data`, aby nedošlo ke kolizi s obrazovým `VOLUME /data/configdb`).

#### Proměnné prostředí

Všechny hodnoty jsou definovány v souboru `.env` vytvořeném z [.env.example](.env.example) (hodnoty hesel se zde neuvádějí):

| Proměnná | Význam | Použito ve službách |
|---|---|---|
| `MONGO_VERSION` | Přesná verze oficiálního obrazu `mongo` (`8.0.40`) | všechny `mongo` služby |
| `COMPASS_VERSION` | Přesná verze obrazu `haohanyang/compass-web` (`0.5.2`) | `compass-web` |
| `MONGOS_PORT` | Hostitelský port směrovače `mongos` (`27017`) | `mongos` |
| `COMPASS_PORT` | Hostitelský port webového rozhraní (`8085`) | `compass-web` |
| `MONGO_DB` | Název aplikační databáze (`air_quality`) | `mongos`, `init-cluster` |
| `MONGO_ADMIN_USER` / `MONGO_ADMIN_PASSWORD` | Přihlašovací údaje root správce clusteru a RS (`authSource=admin`) | `init-cfg`, `init-shard1..3`, `mongos`, `init-cluster`, `compass-web` |
| `MONGO_WRITER_USER` / `MONGO_WRITER_PASSWORD` | Přihlašovací údaje aplikačního uživatele (`readWrite` na `air_quality`) | `init-cluster` |
| `MONGO_READER_USER` / `MONGO_READER_PASSWORD` | Přihlašovací údaje čtecího uživatele (`read` na `air_quality`) | `init-cluster` |
| `NODE_MEM_LIMIT` | Paměťový limit jednoho `mongod` uzlu (`512m`) | `cfg-*`, `shard*-*` |
| `MONGOS_MEM_LIMIT` | Paměťový limit směrovače `mongos` (`384m`) | `mongos` |
| `COMPASS_MEM_LIMIT` | Paměťový limit webového rozhraní (`512m`) | `compass-web` |
| `WT_CACHE_SIZE_GB` | Limit interní cache WiredTiger na uzel (`0.25`) | `cfg-*`, `shard*-*` |

Kromě proměnných z `.env` předává `docker-compose.yml` kontejnerům `init-cfg`/`init-shard1..3` pevné parametry `RS_NAME`, `IS_CONFIGSVR` a `RS_MEMBERS`, a kontejneru `compass-web` nastavení `CW_MONGO_URI`, `CW_ENABLE_SHELL="true"` a `CW_ENABLE_EDIT_CONNECTIONS="true"`.

#### Sítě

Celé řešení používá jedinou privátní uživatelskou bridge síť **`mongo-net`**, která poskytuje vestavěné Docker DNS rozlišování podle názvů služeb a `hostname` (`cfg-1:27017`, `shard1-a:27017`, `mongos:27017`). Služby `init-cfg` a `init-shard1..3` nemají vlastní záznam `networks:` – používají `network_mode: "service:<první uzel>"`, takže přistupují na `127.0.0.1:27017` přes loopback daného uzlu a zároveň vidí ostatní členy přes DNS.

#### Závislosti a pořadí startu

Žádný skript ani Compose nepoužívá fixní `sleep` pro čekání mezi službami – synchronizace je řízena čistě přes `depends_on` s podmínkami `service_completed_successfully` a `service_healthy`:

1. `mongo-keyfile` → po dokončení (`service_completed_successfully`) startuje paralelně všech 12 uzlů `mongod`.
2. `cfg-1..3` (`service_healthy`) → `init-cfg`; `shard1-a..c` (`service_healthy`) → `init-shard1`; `shard2-a..c` (`service_healthy`) → `init-shard2`; `shard3-a..c` (`service_healthy`) → `init-shard3`.
3. `mongo-keyfile` + `init-cfg` (`service_completed_successfully`) → `mongos`.
4. `mongos` (`service_healthy`) + `init-shard1..3` (`service_completed_successfully`) → `init-cluster`.
5. `mongos` (`service_healthy`) + `init-cluster` (`service_completed_successfully`) → `compass-web`.

**Definice `healthcheck`:**
- **Všech 12 `mongod` uzlů a `mongos`:** `mongosh --quiet --eval "quit(db.adminCommand({ ping: 1 }).ok ? 0 : 1)"` — `interval: 20s`, `timeout: 5s`, `retries: 10`, `start_period: 15s`, `start_interval: 3s`.
- **`compass-web`:** `curl -fsS http://127.0.0.1:8080/healthz` — `interval: 20s`, `timeout: 5s`, `retries: 10`, `start_period: 15s`, `start_interval: 3s`.

#### Inicializační skripty

Všechny skripty ve složce `scripts/` mají konce řádků LF (`*.sh text eol=lf` v [.gitattributes](../.gitattributes)) a jsou 100 % idempotentní:
1. **[scripts/init-keyfile.sh](scripts/init-keyfile.sh)** – vygeneruje `mongodb-keyfile` pouze pokud ještě neexistuje, vždy ověří `chmod 400` a `chown 999:999`.
2. **[scripts/init-rs.sh](scripts/init-rs.sh)** + **[scripts/init-rs.js](scripts/init-rs.js)** – zkontroluje `hello.setName`, při prvním startu zavolá `replSetInitiate` (s `priority: 2` pro lokální uzel), počká na volbu primáru; pokud autentizace admin účtu ještě nefunguje, vytvoří root admina přes *localhost exception* (ignoruje chyby `already exists`). Na závěr počká, až jsou všichni 3 členové zdraví (`PRIMARY` + `2× SECONDARY`).
3. **[scripts/init-cluster.sh](scripts/init-cluster.sh)** + **[scripts/init-db.js](scripts/init-db.js)** – zkontroluje `listShards` a přidá chybějící shardy, přes `upsertUser` vytvoří/aktualizuje `aq_writer` a `aq_reader`, zapne sharding na `air_quality`, vytvoří kolekce (nebo je aktualizuje přes `collMod`) se striktním `$jsonSchema`, nasharduje `measurements` před importem (pokud ještě není v `config.collections`), nastaví `chunkSize: 1 MB`, zajistí sekundární indexy a importuje JSON data pouze do prázdných kolekcí s kontrolou přesných počtů (`45 / 15 120 / 512`).
4. **[scripts/check.sh](scripts/check.sh)** + **[scripts/check.js](scripts/check.js)** – diagnostický skript spouštěný přes `docker compose exec mongos sh /scripts/check.sh`; vypisuje `sh.status()`, stav a lag všech 4 RS, počty dokumentů a `$shardedDataDistribution` / `getShardDistribution()`.

#### Omezení prostředků

MongoDB ani `compass-web` nepoužívají JVM (nenastavuje se tedy Java heap `-Xmx`); paměť je omezena přímo limity kontejnerů a velikostí WiredTiger cache:
- `cfg-1..3` a `shard1..3-a/b/c`: `mem_limit: 512m` a `--wiredTigerCacheSizeGB 0.25` (celkem `6 144 MiB` limit);
- `mongos`: `mem_limit: 384m`;
- `compass-web`: `mem_limit: 512m`;
- init služby: `mongo-keyfile` `128m`, `init-cfg`/`init-shard1..3` `256m`, `init-cluster` `384m` (po dokončení neuvolňují žádnou trvalou RAM).

Reálná ustálená spotřeba všech 14 běhových kontejnerů po restartu je **`3 009,15 MiB` (`2,94 GiB`)** (detailní tabulka v [HOWTO.md](HOWTO.md)).

## Případ užití

Monitoring kvality ovzduší kombinuje několik typů dotazů nad polostrukturovanými dokumenty:
- vnořené objekty (`pollutants`, `weather`, GeoJSON `location`) a pole objektů (`sensors`) či příznaků (`quality_flags`);
- složité analytické agregace (`$lookup` přes 3 kolekce, `$setWindowFields`, `$bucket`, `$facet`, `$percentile`, `$dateTrunc` + `$merge`);
- geoprostorové dotazy v okruhu od bodu (`$geoNear` s `2dsphere` indexem);
- flexibilní kombinace filtrů (podle země, typu stanice, polutantu, času i meteorologických příznaků).

**Proč ne Redis:** Redis je především in-memory key-value/strukturová databáze určená pro cache, fronty a nízkou latenci nad malými daty. Postrádá nativní bohaté agregační pipeline, korelovaný join přes 3 kolekce, `$jsonSchema` validaci a cenově efektivní dlouhodobé ukládání velkých časových řad na disku.

**Proč ne Apache Cassandra:** Cassandra exceluje v masivním zápisu (`AP`/`PA/EL`) s předem napevno navrženými tabulkami pro konkrétní dotazy (query-first denormalizace). Neumožňuje však ad-hoc agregace, `$lookup` mezi entitami, nativní `$geoNear`, `$setWindowFields` ani flexibilní sekundární dotazy bez duplikace dat do desítek tabulek. Pro náš analytický i provozní scénář s bohatými dotazy je dokumentová MongoDB výrazně vhodnější.

## Výhody a nevýhody

**Výhody našeho nasazení:**
- plně automatizované, idempotentní nasazení jedním příkazem (`cp .env.example .env && docker compose up -d --wait`) bez fixních `sleep` čekání;
- reálná tolerance výpadku 1 uzlu v každé replikační sadě (ověřeno v Dotazu 15 bez ztráty dat i se zápisy `w: "majority"`);
- rovnoměrné hashované rozložení `measurements` na všechny 3 shardy (`28,88 % / 33,33 % / 37,77 %`, `0` orphans) a zřetelný rozdíl mezi targeted a scatter-gather dotazem;
- silná kontrola datové kvality (`$jsonSchema` `strict`/`error` s nativními `Date` typy), interní keyfile autentizace a oddělené RBAC role (`root`, `readWrite`, `read`);
- nízká reálná spotřeba RAM (`~2,94 GiB`), pohodlně provozovatelná na běžném notebooku s 16 GB RAM;
- vestavěné prohlížečové GUI `compass-web` vč. Mongo Shellu bez nutnosti instalovat desktopového klienta.

**Nevýhody a omezení:**
- všechny kontejnery běží na jednom hostiteli (výpadek fyzického stroje zastaví celý cluster);
- chybí TLS/mTLS šifrování mezi uzly a klientem (vhodné jen do izolované vývojové sítě);
- jediná instance `mongos` představuje single point of failure přístupové vrstvy;
- zvolený shard key `{ station_code: "hashed" }` má kardinalitu `45`, což by při rozšíření na desítky až stovky shardů omezovalo další dělení;
- správa 20 služeb (14 běhových + 6 init) zvyšuje složitost konfigurace oproti jedinouzlovému či 3uzlovému RS nasazení a vyžaduje důslednou kontrolu cest volumes (`/data/configdb` vs. `/data/db`).

## CAP teorém a PACELC

**Zařazení MongoDB sharded clusteru:** **`CP`** (v teorému CAP) a **`PC/EC`** (v teorému PACELC, dle Abadiho 2012) při výchozí a námi preferované konzistentní konfiguraci.

- **Při rozpadu sítě / výpadku (`P` → `C`):** každý shard vyžaduje pro zápis většinové kvórum (`2` ze `3` uzlů). Pokud uzel ztratí kontakt s většinou (např. výpadek `2` ze `3` uzlů téhož shardu), odmítne se stát `PRIMARY` a zůstane *read-only* `SECONDARY` – upřednostní konzistenci (`C`) a zabrání *split-brain* stavu před dostupností zápisů (`A`). Při výpadku pouze `1` uzlu (`2` zbývající tvoří kvórum, viz Dotaz 15) zůstaly čtení i zápisy s `w: "majority"` plně dostupné.
- **Za normálního provozu (`E` → `C` vs. `L`):** MongoDB umožňuje plynule posouvat rovnováhu mezi konzistencí (`C`) a latencí (`L`) pro jednotlivé operace:
  - *maximální konzistence/odolnost:* `writeConcern: { w: "majority", j: true }`, `readConcern: "majority"`, `readPreference: "primary"` (nulové riziko rollbacku i stale read);
  - *nižší latence / vyšší čtecí propustnost:* `writeConcern: { w: 1, j: false }`, `readConcern: "local"`, `readPreference: "secondary"` (rychlejší návrat zápisu i odlehčení `PRIMARY`, ale hrozí ztráta nepotvrzených zápisů při pádu `PRIMARY` a čtení mírně zastaralých dat).

**Ověření naměřenými hodnotami (Dotaz 14):**

| Operace | Konzistentní nastavení | Rychlejší (slabší) nastavení | Rozdíl |
|---|---|---|---|
| `50` sekvenčních zápisů (`alerts`) | `{ w: "majority", j: true }`: **`133 ms`** (`2,66 ms/op`) | `{ w: 1, j: false }`: **`77 ms`** (`1,54 ms/op`) | Majority je **`1,73×` pomalejší (+73 %)** |
| `20` čtení (`336` docs `CZ-PRG-01`) | `primary` / `majority` (`shard3-a`): **`109 ms`** (`5,45 ms/op`) | `secondary` / `local` (`shard3-c`): **`112 ms`** (`5,60 ms/op`) | V lokální bridge síti minimální rozdíl |

## Další specifika

Níže jsou shrnuty pouze konkrétní vědomé odchylky našeho řešení od produkčního doporučení MongoDB:
- **Jeden hostitel a jedna síť `mongo-net`:** produkce vyžaduje distribuci členů replikačních sad do minimálně 3 oddělených zón/uzlů.
- **Jediný směrovač `mongos`:** v produkci se nasazuje více instancí `mongos` pro redundanci.
- **Bez TLS šifrování:** zabezpečení je postaveno na privátní Docker síti, `--keyFile` a `SCRAM-SHA-256`.
- **`chunkSize: 1 MB` a `numInitialChunks: 6`:** zmenšeno oproti výchozím `128 MB`, aby se dataset `5,79 MiB` reálně distribuoval na všechny 3 shardy.
- **`--wiredTigerCacheSizeGB 0.25` a `mem_limit: 512m`:** sníženo oproti produkčnímu doporučení (cca 50 % dostupné RAM − 1 GB), aby se celých 14 služeb pohodlně vešlo do `16 GB RAM`.
- **Otevřený účet správce v `CW_MONGO_URI`:** `compass-web` používá pro pohodlí hodnocení admin účet z `.env` (bez zapnuté HTTP Basic Auth); v produkci by měl používat omezenou roli a být za reverzní proxy s autentizací a HTTPS.

## Dataset

Data pocházejí z reálných otevřených zdrojů **Open-Meteo Air Quality API** a **Historical Weather Archive API** (licence **CC BY 4.0**) za 14 po sobě jdoucích dní v zimním období **`2026-12-15T00:00:00Z` až `2026-12-28T23:00:00Z`** (`336` hodin na stanici). Reprodukovatelný stažecí skript (pouze standardní knihovna Pythonu, dávkování a ošetření HTTP `429`/`5xx`) je v [data/fetch_data.py](data/fetch_data.py). Podrobná exploratorní analýza vč. 3 grafů a tabulek je v [data/analyza_dat.ipynb](data/analyza_dat.ipynb) (závislosti v [data/requirements.txt](data/requirements.txt)).

| Soubor | Záznamů | Velikost | Klíčová struktura a BSON typy (po importu) |
|---|---:|---:|---|
| [data/stations.json](data/stations.json) | `45` | `47,9 KB` | `_id` / `station_code` (`string`), metadata (`country`, `station_type`, `elevation_m`), GeoJSON `location` (`Point [lon, lat]`), pole `sensors[]` (`270` senzorů, `calibration_date` → BSON `Date`) |
| [data/measurements.json](data/measurements.json) | `15 120` | `7,61 MB` | `station_code` (`string`), `measured_at` (BSON `Date`), `aqi_european` (`int`), `aqi_category` (`string`), vnořené objekty `pollutants` (6 veličin) a `weather` (4 veličiny), pole `quality_flags[]` |
| [data/alerts.json](data/alerts.json) | `512` | `300,8 KB` | `alert_id` (`string`), `station_code`, `started_at` / `ended_at` (BSON `Date`), `duration_hours` (`int`), `pollutant`, `severity`, `peak_value`, `limit_value`, pole `affected_groups[]` a `recommended_actions[]` |

**Hlavní zjištění z [data/analyza_dat.ipynb](data/analyza_dat.ipynb):**
- **Kvalita a integrita:** `0` hodnot `null`/`NaN`, `0` nekonečných hodnot, `0` prázdných polí, `0` duplicitních přirozených klíčů; `100 %` záznamů v `measurements` (`15 120 / 15 120`) i `alerts` (`512 / 512`) má platný `station_code` (`0` sirotků). Celkový objem dat je pouze `7,95 MB` (hluboko pod limitem `100 MB` na soubor).
- **Rozložení kvality ovzduší:** průměrný `aqi_european` = `36,63` (max `121`); převažují `Fair` (`44,82 %`) a `Moderate` (`39,97 %`), `Poor` + `Very Poor` tvoří `3,89 %`. Nejzatíženější zemí je Polsko (průměr PM2.5 `26,28 µg/m³`, max `192,4`, `184` alertů včetně `29` kritických), následuje ČR (`18,09 µg/m³`, `180` alertů, `8` kritických), SK (`14,31`), AT (`13,81`) a DE (`11,11`).
- **Typ stanice a inverze:** výrazný gradient `traffic` (`21,22 µg/m³`) > `urban` (`18,68`) > `suburban` (`13,22`) > `background` (`7,34`). Při bezvětrné inverzi (`low_wind_inversion`, `n = 2 987`) byl limit PM2.5 překročen ve **`38,0 %`** hodin oproti **`16,9 %`** bez inverze (`n = 12 133`).
- **Alerty:** `512` souvislých epizod (≥ 2 h) = `4 511` alert-hodin (průměr `8,81 h`, medián `6,00 h`, max `64 h` na `AT-LNZ-01`). Dominuje `pm2_5` (`57,81 %`). Bez jediného alertu zůstaly pouze 4 čisté horské/pozaďové stanice (`AT-SBK-01`, `DE-BJR-01`, `PL-ZAK-01`, `SK-POP-01`).

**Zdůvodnění datového modelu:** Oddělení `stations` od `measurements` (normalizovaná vazba přes `station_code`) zabraňuje opakování neměnných metadat a pole 6 senzorů 336× pro každou stanici (šetří místo a usnadňuje aktualizaci kalibrace). Naopak `pollutants` a `weather` jsou vnořeny přímo v dokumentu měření, protože vznikají a čtou se společně. Čistá MongoDB *time-series* kolekce nebyla použita záměrně, aby bylo možné přímo demonstrovat hashovaný sharding přes `station_code`, striktní `$jsonSchema` validaci a práci se sekundárními/multikey indexy.

## Dotazy

Následujících **15 dotazů** pochází beze změny ze souboru [queries.txt](queries.txt) (stejné číslování, zadání, spustitelné příkazy, skutečné výstupy z živého clusteru, vysvětlení i interpretace). Připojení do `mongosh` uvnitř kontejneru `mongos` bez hesel natvrdo:

```bash
docker compose exec mongos sh -c 'mongosh "mongodb://$MONGO_ADMIN_USER:$MONGO_ADMIN_PASSWORD@127.0.0.1:27017/$MONGO_DB?authSource=admin"'
```

### Dotaz 1

**Zadání:**

Porovnej kvalitu ovzduší podle zemí (CZ, SK, PL, DE, AT): počet stanic, počet hodinových měření,
průměrnou a maximální koncentraci PM2.5, přibližný 95. percentil PM2.5, průměrný European AQI
a procento hodin nad imisním limitem EU (25 µg/m³ PM2.5), seřazeno sestupně podle průměrného PM2.5.

**Příkaz:**

```javascript
db.measurements.aggregate([
  { $lookup: { from: "stations", localField: "station_code", foreignField: "station_code", as: "st" } },
  { $unwind: "$st" },
  {
    $group: {
      _id: "$st.country",
      stations_set: { $addToSet: "$station_code" },
      measurements: { $sum: 1 },
      avg_pm25: { $avg: "$pollutants.pm2_5" },
      p95_pm25_arr: { $percentile: { input: "$pollutants.pm2_5", p: [0.95], method: "approximate" } },
      max_pm25: { $max: "$pollutants.pm2_5" },
      avg_aqi: { $avg: "$aqi_european" },
      hours_over_25: { $sum: { $cond: [{ $gt: ["$pollutants.pm2_5", 25] }, 1, 0] } }
    }
  },
  {
    $project: {
      _id: 0,
      country: "$_id",
      stations: { $size: "$stations_set" },
      measurements: 1,
      avg_pm25: { $round: ["$avg_pm25", 2] },
      p95_pm25: { $round: [{ $arrayElemAt: ["$p95_pm25_arr", 0] }, 2] },
      max_pm25: { $round: ["$max_pm25", 1] },
      avg_aqi: { $round: ["$avg_aqi", 2] },
      pct_hours_over_25: { $round: [{ $multiply: [{ $divide: ["$hours_over_25", "$measurements"] }, 100] }, 2] }
    }
  },
  { $sort: { avg_pm25: -1 } }
])
```

**Výstup:**

```text
[
  {
    measurements: 3024,
    country: 'PL',
    stations: 9,
    avg_pm25: 26.28,
    p95_pm25: 80.7,
    max_pm25: 192.4,
    avg_aqi: 43.01,
    pct_hours_over_25: 37.3
  },
  {
    measurements: 5376,
    country: 'CZ',
    stations: 16,
    avg_pm25: 18.09,
    p95_pm25: 46.3,
    max_pm25: 127,
    avg_aqi: 36.74,
    pct_hours_over_25: 23.83
  },
  {
    measurements: 2352,
    country: 'SK',
    stations: 7,
    avg_pm25: 14.31,
    p95_pm25: 31.4,
    max_pm25: 67.6,
    avg_aqi: 34.15,
    pct_hours_over_25: 12.84
  },
  {
    measurements: 2016,
    country: 'AT',
    stations: 6,
    avg_pm25: 13.81,
    p95_pm25: 42.2,
    max_pm25: 76,
    avg_aqi: 34.06,
    pct_hours_over_25: 18.55
  },
  {
    measurements: 2352,
    country: 'DE',
    stations: 7,
    avg_pm25: 11.11,
    p95_pm25: 24.5,
    max_pm25: 58.4,
    avg_aqi: 32.85,
    pct_hours_over_25: 4.38
  }
]
```

**Vysvětlení:**

$lookup spojí každé hodinové měření s metadaty stanice z kolekce stations podle station_code,
$unwind rozbalí jednoelementové pole. $group seskupí data podle st.country a spočítá průměry,
maxima, unikátní stanice ($addToSet + $size), počet překročení přes podmíněný součet ($cond)
a 95. percentil přes akumulátor $percentile (MongoDB 7.0+). $project naformátuje výstup a
zaokrouhlí čísla, $sort řadí od nejvíce zatížené země.

**Interpretace:**

Ve sledovaném zimním okně (15.–28. 12. 2026) bylo ovzduší nejhorší v Polsku (průměr PM2.5
26,28 µg/m³ dokonce přesáhl hranici 25 µg/m³, limit byl překročen ve 37,3 % hodin, P95 dosáhl
80,7 µg/m³). Druhá nejzatíženější je ČR (18,09 µg/m³, 23,83 % hodin nad limitem). Nejlépe
dopadlo Německo (11,11 µg/m³, pouze 4,38 % hodin nad limitem). Rakousko má nižší průměr než
Slovensko, ale vyšší P95 (42,2 vs. 31,4 µg/m³) i podíl překročení – alpská údolí (Graz, Linz)
vykazují výrazné špičky, které v průměru vyvažuje vysokohorská stanice Sonnblick.

### Dotaz 2

**Zadání:**

Zjisti vliv typu stanice a pásma nadmořské výšky (0–199, 200–399, 400–799, 800+ m n. m.) na
koncentraci PM2.5, PM10, podíl jemné frakce (PM2.5 / PM10 v %) a průměrný NO2.

**Příkaz:**

```javascript
db.measurements.aggregate([
  { $lookup: { from: "stations", localField: "station_code", foreignField: "station_code", as: "st" } },
  { $unwind: "$st" },
  {
    $addFields: {
      elevation_band: {
        $switch: {
          branches: [
            { case: { $lt: ["$st.elevation_m", 200] }, then: "0-199 m" },
            { case: { $lt: ["$st.elevation_m", 400] }, then: "200-399 m" },
            { case: { $lt: ["$st.elevation_m", 800] }, then: "400-799 m" }
          ],
          default: "800+ m"
        }
      },
      pm_fine_ratio: {
        $cond: [{ $gt: ["$pollutants.pm10", 0] }, { $divide: ["$pollutants.pm2_5", "$pollutants.pm10"] }, null]
      }
    }
  },
  {
    $group: {
      _id: { station_type: "$st.station_type", elevation_band: "$elevation_band" },
      stations_set: { $addToSet: "$station_code" },
      measurements: { $sum: 1 },
      avg_pm25: { $avg: "$pollutants.pm2_5" },
      avg_pm10: { $avg: "$pollutants.pm10" },
      avg_fine_ratio: { $avg: "$pm_fine_ratio" },
      avg_no2: { $avg: "$pollutants.nitrogen_dioxide" }
    }
  },
  {
    $project: {
      _id: 0,
      station_type: "$_id.station_type",
      elevation_band: "$_id.elevation_band",
      stations: { $size: "$stations_set" },
      measurements: 1,
      avg_pm25: { $round: ["$avg_pm25", 2] },
      avg_pm10: { $round: ["$avg_pm10", 2] },
      avg_fine_ratio_pct: { $round: [{ $multiply: ["$avg_fine_ratio", 100] }, 1] },
      avg_no2: { $round: ["$avg_no2", 2] }
    }
  },
  { $sort: { avg_pm25: -1 } }
])
```

**Výstup:**

```text
(celkem 11 řádků)
[
  { measurements: 2016, station_type: 'traffic',    elevation_band: '200-399 m', stations: 6,  avg_pm25: 24.05, avg_pm10: 27.84, avg_fine_ratio_pct: 85.5, avg_no2: 17.76 },
  { measurements: 2016, station_type: 'traffic',    elevation_band: '0-199 m',   stations: 6,  avg_pm25: 21.52, avg_pm10: 25.52, avg_fine_ratio_pct: 81.1, avg_no2: 18.74 },
  { measurements: 4368, station_type: 'urban',      elevation_band: '200-399 m', stations: 13, avg_pm25: 19.39, avg_pm10: 22.81, avg_fine_ratio_pct: 83.2, avg_no2: 15.12 },
  { measurements: 2352, station_type: 'urban',      elevation_band: '0-199 m',   stations: 7,  avg_pm25: 17.38, avg_pm10: 21.27, avg_fine_ratio_pct: 78.7, avg_no2: 18.57 },
  { measurements: 1008, station_type: 'suburban',   elevation_band: '200-399 m', stations: 3,  avg_pm25: 15.45, avg_pm10: 17.64, avg_fine_ratio_pct: 84.5, avg_no2: 10.47 },
  { measurements: 672,  station_type: 'suburban',   elevation_band: '0-199 m',   stations: 2,  avg_pm25: 13.57, avg_pm10: 15.65, avg_fine_ratio_pct: 85.1, avg_no2: 10.23 },
  { measurements: 672,  station_type: 'traffic',    elevation_band: '400-799 m', stations: 2,  avg_pm25: 11.81, avg_pm10: 14.22, avg_fine_ratio_pct: 81.4, avg_no2: 21.72 },
  { measurements: 336,  station_type: 'background', elevation_band: '0-199 m',   stations: 1,  avg_pm25: 11.09, avg_pm10: 12.9,  avg_fine_ratio_pct: 82,   avg_no2: 7.75 },
  { measurements: 336,  station_type: 'background', elevation_band: '400-799 m', stations: 1,  avg_pm25: 10.42, avg_pm10: 12,    avg_fine_ratio_pct: 84.8, avg_no2: 5.66 },
  { measurements: 336,  station_type: 'suburban',   elevation_band: '800+ m',    stations: 1,  avg_pm25: 5.82,  avg_pm10: 7.12,  avg_fine_ratio_pct: 82.4, avg_no2: 3.75 },
  { measurements: 1008, station_type: 'background', elevation_band: '800+ m',    stations: 3,  avg_pm25: 5.07,  avg_pm10: 6.03,  avg_fine_ratio_pct: 84.1, avg_no2: 4.69 }
]
```

**Vysvětlení:**

$addFields vytvoří pomocí $switch textové výškové pásmo a bezpečný poměr PM2.5/PM10 ($cond
brání dělení nulou). Složené seskupení _id: { station_type, elevation_band } agreguje hodnoty
za kombinaci obou dimenzí a $project převádí poměr na procenta.

**Interpretace:**

Dopravní (traffic) stanice v kotlinách 200–399 m vykazují nejvyšší zátěž PM2.5 (24,05 µg/m³)
i nejvyšší podíl jemné frakce (85,5 % – typický podpis spalovacích procesů v zimě: doprava +
lokální topeniště). Horské pozaďové stanice (800+ m) mají téměř 5× nižší PM2.5 (5,07 µg/m³)
i NO2 (4,69 µg/m³). Zajímavou výjimkou jsou dopravní stanice ve výšce 400–799 m (Salzburg,
Mnichov), kde je PM2.5 relativně nízké (11,81), ale NO2 nejvyšší ze všech skupin (21,72 µg/m³).

### Dotaz 3

**Zadání:**

Analyzuj výskyt všech příznaků kvality v poli quality_flags (3a) a kvantifikuj dopad
bezvětrné inverze (low_wind_inversion) na koncentrace PM2.5, NO2 a míru překročení limitu
PM2.5 (3b).

**Příkaz:**

```javascript
// 3a) Rozbor všech příznaků (multikey pole quality_flags)
db.measurements.aggregate([
  { $unwind: "$quality_flags" },
  {
    $group: {
      _id: "$quality_flags",
      count: { $sum: 1 },
      avg_pm25: { $avg: "$pollutants.pm2_5" },
      avg_no2: { $avg: "$pollutants.nitrogen_dioxide" },
      avg_wind_kmh: { $avg: "$weather.wind_speed_kmh" }
    }
  },
  {
    $project: {
      _id: 0,
      flag: "$_id",
      count: 1,
      pct_of_all: { $round: [{ $multiply: [{ $divide: ["$count", 15120] }, 100] }, 2] },
      avg_pm25: { $round: ["$avg_pm25", 2] },
      avg_no2: { $round: ["$avg_no2", 2] },
      avg_wind_kmh: { $round: ["$avg_wind_kmh", 2] }
    }
  },
  { $sort: { count: -1 } }
])

// 3b) Srovnání měření s příznakem low_wind_inversion vs. bez něj
db.measurements.aggregate([
  {
    $group: {
      _id: { $in: ["low_wind_inversion", "$quality_flags"] },
      count: { $sum: 1 },
      avg_pm25: { $avg: "$pollutants.pm2_5" },
      avg_no2: { $avg: "$pollutants.nitrogen_dioxide" },
      avg_wind_kmh: { $avg: "$weather.wind_speed_kmh" },
      exceeded_pm25: { $sum: { $cond: [{ $in: ["pm25_exceeded", "$quality_flags"] }, 1, 0] } }
    }
  },
  {
    $project: {
      _id: 0,
      low_wind_inversion: "$_id",
      count: 1,
      avg_pm25: { $round: ["$avg_pm25", 2] },
      avg_no2: { $round: ["$avg_no2", 2] },
      avg_wind_kmh: { $round: ["$avg_wind_kmh", 2] },
      pct_pm25_exceeded: { $round: [{ $multiply: [{ $divide: ["$exceeded_pm25", "$count"] }, 100] }, 2] }
    }
  },
  { $sort: { low_wind_inversion: -1 } }
])
```

**Výstup:**

```text
-- 3a --
[
  { count: 15120, flag: 'valid',              pct_of_all: 100,   avg_pm25: 17.48,  avg_no2: 14.93, avg_wind_kmh: 9.42 },
  { count: 3188,  flag: 'pm25_exceeded',      pct_of_all: 21.08, avg_pm25: 41.13,  avg_no2: 25.93, avg_wind_kmh: 6.28 },
  { count: 2987,  flag: 'low_wind_inversion', pct_of_all: 19.76, avg_pm25: 25.35,  avg_no2: 19.25, avg_wind_kmh: 2.94 },
  { count: 871,   flag: 'pm10_exceeded',      pct_of_all: 5.76,  avg_pm25: 65.47,  avg_no2: 34.38, avg_wind_kmh: 5.26 },
  { count: 460,   flag: 'no2_exceeded',       pct_of_all: 3.04,  avg_pm25: 53.9,   avg_no2: 46.23, avg_wind_kmh: 4.99 },
  { count: 47,    flag: 'so2_exceeded',       pct_of_all: 0.31,  avg_pm25: 101.77, avg_no2: 46.42, avg_wind_kmh: 3.86 }
]

-- 3b --
[
  { count: 2987,  low_wind_inversion: true,  avg_pm25: 25.35, avg_no2: 19.25, avg_wind_kmh: 2.94,  pct_pm25_exceeded: 38 },
  { count: 12133, low_wind_inversion: false, avg_pm25: 15.55, avg_no2: 13.87, avg_wind_kmh: 11.02, pct_pm25_exceeded: 16.92 }
]
```

**Vysvětlení:**

Část 3a rozbalí pole quality_flags přes $unwind a pro každý příznak spočítá četnost, podíl
na všech 15 120 měřeních a průměrné znečištění i vítr. Část 3b nepoužívá $unwind, ale
vyhodnocuje přítomnost prvku v poli operátorem $in přímo uvnitř _id fáze $group a porovnává
míru současného překročení PM2.5.

**Interpretace:**

Všech 100 % měření má příznak valid. Překročení limitu PM2.5 nastává u 21,08 % hodin, zatímco
vzácný příznak so2_exceeded (47 hodin, 0,31 %) koreluje s extrémními epizodami (průměrný PM2.5
101,77 µg/m³). Bezvětrná inverze zvyšuje průměr PM2.5 z 15,55 na 25,35 µg/m³ (+63 %) a více
než zdvojnásobuje pravděpodobnost překročení limitu PM2.5 (38,0 % oproti 16,92 %).

### Dotaz 4

**Zadání:**

Porovnej denní (diurnální) cyklus NO2 a PM2.5 v pracovních dnech oproti víkendu po
4hodinových blocích (00–03, 04–07, 08–11, 12–15, 16–19, 20–23 UTC).

**Příkaz:**

```javascript
db.measurements.aggregate([
  {
    $project: {
      hour: { $hour: { date: "$measured_at", timezone: "UTC" } },
      iso_dow: { $isoDayOfWeek: { date: "$measured_at", timezone: "UTC" } },
      pm2_5: "$pollutants.pm2_5",
      no2: "$pollutants.nitrogen_dioxide"
    }
  },
  {
    $project: {
      day_type: { $cond: [{ $gte: ["$iso_dow", 6] }, "weekend", "workday"] },
      block: {
        $switch: {
          branches: [
            { case: { $lt: ["$hour", 4] }, then: "00-03" },
            { case: { $lt: ["$hour", 8] }, then: "04-07" },
            { case: { $lt: ["$hour", 12] }, then: "08-11" },
            { case: { $lt: ["$hour", 16] }, then: "12-15" },
            { case: { $lt: ["$hour", 20] }, then: "16-19" }
          ],
          default: "20-23"
        }
      },
      pm2_5: 1,
      no2: 1
    }
  },
  {
    $group: {
      _id: { day_type: "$day_type", block: "$block" },
      measurements: { $sum: 1 },
      avg_no2: { $avg: "$no2" },
      avg_pm25: { $avg: "$pm2_5" }
    }
  },
  {
    $project: {
      _id: 0,
      day_type: "$_id.day_type",
      block_utc: "$_id.block",
      measurements: 1,
      avg_no2: { $round: ["$avg_no2", 2] },
      avg_pm25: { $round: ["$avg_pm25", 2] }
    }
  },
  { $sort: { day_type: -1, block_utc: 1 } }
])
```

**Výstup:**

```text
(celkem 12 řádků)
[
  { measurements: 1800, day_type: 'workday', block_utc: '00-03', avg_no2: 12.56, avg_pm25: 17.2 },
  { measurements: 1800, day_type: 'workday', block_utc: '04-07', avg_no2: 13.43, avg_pm25: 14.56 },
  { measurements: 1800, day_type: 'workday', block_utc: '08-11', avg_no2: 15.77, avg_pm25: 13.58 },
  { measurements: 1800, day_type: 'workday', block_utc: '12-15', avg_no2: 14.88, avg_pm25: 12.66 },
  { measurements: 1800, day_type: 'workday', block_utc: '16-19', avg_no2: 22.2,  avg_pm25: 23.27 },
  { measurements: 1800, day_type: 'workday', block_utc: '20-23', avg_no2: 18.87, avg_pm25: 25.87 },
  { measurements: 720,  day_type: 'weekend', block_utc: '00-03', avg_no2: 11.16, avg_pm25: 17.81 },
  { measurements: 720,  day_type: 'weekend', block_utc: '04-07', avg_no2: 10.06, avg_pm25: 14.15 },
  { measurements: 720,  day_type: 'weekend', block_utc: '08-11', avg_no2: 9.87,  avg_pm25: 12.06 },
  { measurements: 720,  day_type: 'weekend', block_utc: '12-15', avg_no2: 9.66,  avg_pm25: 10.92 },
  { measurements: 720,  day_type: 'weekend', block_utc: '16-19', avg_no2: 14.89, avg_pm25: 21.31 },
  { measurements: 720,  day_type: 'weekend', block_utc: '20-23', avg_no2: 13.71, avg_pm25: 23.06 }
]
```

**Vysvětlení:**

Operátory $hour a $isoDayOfWeek (pondělí = 1 … neděle = 7) vytahují složky přímo z BSON Date
pole measured_at v časové zóně UTC. $cond rozdělí dny na workday/weekend, $switch namapuje
hodinu na 4hodinové bloky a $group agreguje průměrné NO2 a PM2.5.

**Interpretace:**

Pracovní dny vykazují výrazně vyšší NO2 (silniční doprava) – v odpolední špičce 16–19 UTC
(17–20 SEČ) dosahuje 22,20 µg/m³ oproti 14,89 µg/m³ o víkendu (+49 %). PM2.5 naopak kulminuje
pozdě večer mezi 20–23 UTC (25,87 v prac. dni, 23,06 o víkendu), což odpovídá večernímu topení
a radiačnímu ochlazování přízemní vrstvy.

### Dotaz 5

**Zadání:**

Pro nejzatíženější stanici PL-KRK-01 vypočítej 24hodinový klouzavý průměr PM2.5 a zobraz 10
okamžiků s nejprudším mezihodinovým nárůstem koncentrace PM2.5.

**Příkaz:**

```javascript
db.measurements.aggregate([
  { $match: { station_code: "PL-KRK-01" } },
  {
    $setWindowFields: {
      partitionBy: "$station_code",
      sortBy: { measured_at: 1 },
      output: {
        rolling_24h_pm25: {
          $avg: "$pollutants.pm2_5",
          window: { range: [-23, 0], unit: "hour" }
        },
        prev_pm25: {
          $shift: { output: "$pollutants.pm2_5", by: -1 }
        }
      }
    }
  },
  {
    $project: {
      _id: 0,
      station_code: 1,
      measured_at: 1,
      pm2_5: "$pollutants.pm2_5",
      prev_pm25: 1,
      hourly_delta_pm25: {
        $cond: [
          { $ne: ["$prev_pm25", null] },
          { $round: [{ $subtract: ["$pollutants.pm2_5", "$prev_pm25"] }, 1] },
          null
        ]
      },
      rolling_24h_pm25: { $round: ["$rolling_24h_pm25", 2] },
      wind_speed_kmh: "$weather.wind_speed_kmh"
    }
  },
  { $match: { hourly_delta_pm25: { $ne: null } } },
  { $sort: { hourly_delta_pm25: -1 } },
  { $limit: 10 }
])
```

**Výstup:**

```text
[
  { station_code: 'PL-KRK-01', measured_at: ISODate('2026-12-26T17:00:00.000Z'), prev_pm25: 63.4,  pm2_5: 116.4, hourly_delta_pm25: 53,   rolling_24h_pm25: 47.63,  wind_speed_kmh: 5.8 },
  { station_code: 'PL-KRK-01', measured_at: ISODate('2026-12-26T18:00:00.000Z'), prev_pm25: 116.4, pm2_5: 151.6, hourly_delta_pm25: 35.2, rolling_24h_pm25: 51.49,  wind_speed_kmh: 6.3 },
  { station_code: 'PL-KRK-01', measured_at: ISODate('2026-12-17T18:00:00.000Z'), prev_pm25: 154.6, pm2_5: 183.4, hourly_delta_pm25: 28.8, rolling_24h_pm25: 103.81, wind_speed_kmh: 5.1 },
  { station_code: 'PL-KRK-01', measured_at: ISODate('2026-12-17T17:00:00.000Z'), prev_pm25: 126.3, pm2_5: 154.6, hourly_delta_pm25: 28.3, rolling_24h_pm25: 100.47, wind_speed_kmh: 2.3 },
  { station_code: 'PL-KRK-01', measured_at: ISODate('2026-12-26T16:00:00.000Z'), prev_pm25: 35.7,  pm2_5: 63.4,  hourly_delta_pm25: 27.7, rolling_24h_pm25: 44.71,  wind_speed_kmh: 6.6 },
  { station_code: 'PL-KRK-01', measured_at: ISODate('2026-12-21T19:00:00.000Z'), prev_pm25: 120.7, pm2_5: 146.1, hourly_delta_pm25: 25.4, rolling_24h_pm25: 48.11,  wind_speed_kmh: 9.8 },
  { station_code: 'PL-KRK-01', measured_at: ISODate('2026-12-17T15:00:00.000Z'), prev_pm25: 86,    pm2_5: 108.2, hourly_delta_pm25: 22.2, rolling_24h_pm25: 95.02,  wind_speed_kmh: 2.3 },
  { station_code: 'PL-KRK-01', measured_at: ISODate('2026-12-18T17:00:00.000Z'), prev_pm25: 90.9,  pm2_5: 112.6, hourly_delta_pm25: 21.7, rolling_24h_pm25: 104.83, wind_speed_kmh: 4.9 },
  { station_code: 'PL-KRK-01', measured_at: ISODate('2026-12-16T17:00:00.000Z'), prev_pm25: 64.3,  pm2_5: 86,    hourly_delta_pm25: 21.7, rolling_24h_pm25: 30.87,  wind_speed_kmh: 5.4 },
  { station_code: 'PL-KRK-01', measured_at: ISODate('2026-12-21T17:00:00.000Z'), prev_pm25: 81.9,  pm2_5: 102.9, hourly_delta_pm25: 21,   rolling_24h_pm25: 41.32,  wind_speed_kmh: 2.6 }
]
```

**Vysvětlení:**

$match na station_code směruje dotaz pouze na jediný shard (shard3rs – targeted query díky
shard key station_code: "hashed"). Fáze $setWindowFields počítá jak časový klouzavý průměr
range: [-23, 0] hour, tak předchozí hodnotu pomocí $shift. Rozdíl definuje mezihodinový skok.

**Interpretace:**

Všech 10 nejprudších hodinových skoků na stanici PL-KRK-01 (Krakov) nastalo mezi 15:00 a 19:00
UTC (16:00–20:00 SEČ), tedy přesně v době nástupu večerního vytápění. Nejprudší nárůst byl
26. 12. 2026 v 17:00 UTC (+53,0 µg/m³ za jedinou hodinu, z 63,4 na 116,4 µg/m³) a o hodinu
později koncentrace vyskočila na 151,6 µg/m³. Během smogové epizody 17.–18. 12. přesahoval
24hodinový klouzavý průměr hodnotu 100 µg/m³ (4× nad limitem EU).

### Dotaz 6

**Zadání:**

Rozděl hodinová měření do pásem rychlosti větru (0–5, 5–12, 12–20, 20–35, 35+ km/h) a zjisti
průměrný AQI, průměrný a maximální PM2.5 a podíl kategorií Poor a Very Poor v každém pásmu.

**Příkaz:**

```javascript
db.measurements.aggregate([
  {
    $bucket: {
      groupBy: "$weather.wind_speed_kmh",
      boundaries: [0, 5, 12, 20, 35],
      default: "35+",
      output: {
        measurements: { $sum: 1 },
        avg_aqi: { $avg: "$aqi_european" },
        avg_pm25: { $avg: "$pollutants.pm2_5" },
        max_pm25: { $max: "$pollutants.pm2_5" },
        poor_or_very_poor: {
          $sum: { $cond: [{ $in: ["$aqi_category", ["Poor", "Very Poor"]] }, 1, 0] }
        }
      }
    }
  },
  {
    $project: {
      _id: 0,
      wind_band_kmh: "$_id",
      measurements: 1,
      avg_aqi: { $round: ["$avg_aqi", 2] },
      avg_pm25: { $round: ["$avg_pm25", 2] },
      max_pm25: { $round: ["$max_pm25", 1] },
      pct_poor_or_very_poor: {
        $round: [{ $multiply: [{ $divide: ["$poor_or_very_poor", "$measurements"] }, 100] }, 2]
      }
    }
  }
])
```

**Výstup:**

```text
[
  { measurements: 3941, wind_band_kmh: 0,     avg_aqi: 42.06, avg_pm25: 23.41, max_pm25: 187.5, pct_poor_or_very_poor: 8.22 },
  { measurements: 6485, wind_band_kmh: 5,     avg_aqi: 39.28, avg_pm25: 19.49, max_pm25: 192.4, pct_poor_or_very_poor: 3.89 },
  { measurements: 3858, wind_band_kmh: 12,    avg_aqi: 29.47, avg_pm25: 10.49, max_pm25: 103.3, pct_poor_or_very_poor: 0.31 },
  { measurements: 834,  wind_band_kmh: 20,    avg_aqi: 23.5,  avg_pm25: 6.25,  max_pm25: 63.2,  pct_poor_or_very_poor: 0.12 },
  { measurements: 2,    wind_band_kmh: '35+', avg_aqi: 21,    avg_pm25: 5.6,   max_pm25: 5.6,   pct_poor_or_very_poor: 0 }
]
```

**Vysvětlení:**

Fáze $bucket rozřadí numerické hodnoty wind_speed_kmh do polouzavřených intervalů [0, 5),
[5, 12), [12, 20), [20, 35) a zbytkové kategorie "35+". V output počítá agregace včetně
podmíněného součtu záznamů s kategorií Poor nebo Very Poor.

**Interpretace:**

Rozptylové podmínky dramaticky rozhodují o kvalitě vzduchu: při větru 0–5 km/h dosahuje podíl
kategorií Poor/Very Poor 8,22 % (avg PM2.5 = 23,41 µg/m³), zatímco při 20–35 km/h klesá na
0,12 % (avg PM2.5 = 6,25 µg/m³) – tedy 68× nižší výskyt špatného ovzduší.

### Dotaz 7

**Zadání:**

Vyhledej všechny monitorovací stanice do 200 km od centra Prahy [14.4208, 50.0880], připoj k nim
jejich alerty a seřaď je podle celkového počtu alert-hodin (sestupně) a vzdálenosti (vzestupně).

**Příkaz:**

```javascript
db.stations.aggregate([
  {
    $geoNear: {
      near: { type: "Point", coordinates: [14.4208, 50.0880] },
      distanceField: "distance_m",
      maxDistance: 200000,
      spherical: true
    }
  },
  { $lookup: { from: "alerts", localField: "station_code", foreignField: "station_code", as: "alerts" } },
  {
    $project: {
      _id: 0,
      station_code: 1,
      city: 1,
      country: 1,
      station_type: 1,
      distance_km: { $round: [{ $divide: ["$distance_m", 1000] }, 1] },
      alerts_count: { $size: "$alerts" },
      total_alert_hours: { $sum: "$alerts.duration_hours" },
      critical_alerts: {
        $size: {
          $filter: { input: "$alerts", as: "a", cond: { $eq: ["$$a.severity", "critical"] } }
        }
      }
    }
  },
  { $sort: { total_alert_hours: -1, distance_km: 1 } }
])
```

**Výstup:**

```text
(celkem 13 řádků)
[
  { station_code: 'CZ-PRG-01', city: 'Praha',            country: 'CZ', station_type: 'traffic',    distance_km: 2.1,   alerts_count: 20, total_alert_hours: 246, critical_alerts: 4 },
  { station_code: 'CZ-UST-01', city: 'Ústí nad Labem',   country: 'CZ', station_type: 'traffic',    distance_km: 69.5,  alerts_count: 19, total_alert_hours: 179, critical_alerts: 0 },
  { station_code: 'CZ-PLZ-01', city: 'Plzeň',            country: 'CZ', station_type: 'urban',      distance_km: 83.8,  alerts_count: 16, total_alert_hours: 156, critical_alerts: 2 },
  { station_code: 'CZ-KLD-01', city: 'Kladno',           country: 'CZ', station_type: 'suburban',   distance_km: 23.4,  alerts_count: 12, total_alert_hours: 127, critical_alerts: 1 },
  { station_code: 'CZ-CBU-01', city: 'České Budějovice', country: 'CZ', station_type: 'urban',      distance_km: 123,   alerts_count: 16, total_alert_hours: 125, critical_alerts: 0 },
  { station_code: 'CZ-PCE-01', city: 'Pardubice',        country: 'CZ', station_type: 'urban',      distance_km: 96.3,  alerts_count: 13, total_alert_hours: 123, critical_alerts: 0 },
  { station_code: 'CZ-HKR-01', city: 'Hradec Králové',   country: 'CZ', station_type: 'traffic',    distance_km: 102.5, alerts_count: 10, total_alert_hours: 84,  critical_alerts: 0 },
  { station_code: 'CZ-KVA-01', city: 'Karlovy Vary',     country: 'CZ', station_type: 'suburban',   distance_km: 111.7, alerts_count: 11, total_alert_hours: 76,  critical_alerts: 0 },
  { station_code: 'CZ-LIB-01', city: 'Liberec',          country: 'CZ', station_type: 'urban',      distance_km: 87.2,  alerts_count: 12, total_alert_hours: 66,  critical_alerts: 0 },
  { station_code: 'CZ-BRN-01', city: 'Brno',             country: 'CZ', station_type: 'traffic',    distance_km: 187.5, alerts_count: 8,  total_alert_hours: 61,  critical_alerts: 0 },
  { station_code: 'DE-DRS-01', city: 'Dresden',          country: 'DE', station_type: 'urban',      distance_km: 116.3, alerts_count: 7,  total_alert_hours: 28,  critical_alerts: 0 },
  { station_code: 'CZ-KOS-01', city: 'Košetice',         country: 'CZ', station_type: 'background', distance_km: 74.3,  alerts_count: 2,  total_alert_hours: 8,   critical_alerts: 0 },
  { station_code: 'DE-BJR-01', city: 'Schöfweg',         country: 'DE', station_type: 'background', distance_km: 165.9, alerts_count: 0,  total_alert_hours: 0,   critical_alerts: 0 }
]
```

**Vysvětlení:**

$geoNear musí být první fází pipeline a přímo využívá geoprostorový index 2dsphere na
stations.location (GeoJSON Point v pořadí [lon, lat]). Následující $lookup připojí všechny
alerty každé nalezené stanice; v $project se agregují počty a délka epizod bez nutnosti
použít $unwind ($sum nad polem a $filter pro kritické alerty).

**Interpretace:**

V okruhu 200 km od Prahy leží 13 stanic (11 v ČR a 2 v Německu). Nejzatíženější je samotná
Praha – Smíchov (246 alert-hodin, 4 kritické epizody), následovaná Ústím nad Labem (179 h)
a Plzní (156 h, 2 kritické). Přestože jsou Košetice jen 74,3 km od Prahy, jako pozaďová
stanice vykázaly pouze 8 alert-hodin; šumavský Brotjacklriegel (DE-BJR-01) byl zcela bez alertu.

### Dotaz 8

**Zadání:**

V jediném průchodu kolekcí alerts vytvoř vícepohledový rozbor: (a) počty a celkové hodiny
epizod podle polutantu a závažnosti, (b) top 5 nejdelších alertů, (c) žebříček nejčastěji
zasažených skupin obyvatel.

**Příkaz:**

```javascript
db.alerts.aggregate([
  {
    $facet: {
      by_pollutant_severity: [
        { $group: { _id: { pollutant: "$pollutant", severity: "$severity" }, count: { $sum: 1 }, total_hours: { $sum: "$duration_hours" } } },
        { $project: { _id: 0, pollutant: "$_id.pollutant", severity: "$_id.severity", count: 1, total_hours: 1 } },
        { $sort: { pollutant: 1, count: -1 } }
      ],
      top_5_longest: [
        { $sort: { duration_hours: -1, peak_value: -1 } },
        { $limit: 5 },
        { $project: { _id: 0, alert_id: 1, station_code: 1, pollutant: 1, severity: 1, duration_hours: 1, peak_value: 1, started_at: 1 } }
      ],
      affected_groups_ranking: [
        { $unwind: "$affected_groups" },
        { $sortByCount: "$affected_groups" },
        { $project: { _id: 0, group: "$_id", alert_mentions: "$count" } }
      ]
    }
  }
])
```

**Výstup:**

```text
[
  {
    by_pollutant_severity: [
      { count: 80,  total_hours: 407,  pollutant: 'nitrogen_dioxide', severity: 'warning' },
      { count: 3,   total_hours: 42,   pollutant: 'nitrogen_dioxide', severity: 'high' },
      { count: 98,  total_hours: 550,  pollutant: 'pm10',             severity: 'warning' },
      { count: 17,  total_hours: 156,  pollutant: 'pm10',             severity: 'high' },
      { count: 6,   total_hours: 155,  pollutant: 'pm10',             severity: 'critical' },
      { count: 209, total_hours: 1609, pollutant: 'pm2_5',            severity: 'warning' },
      { count: 55,  total_hours: 789,  pollutant: 'pm2_5',            severity: 'high' },
      { count: 32,  total_hours: 760,  pollutant: 'pm2_5',            severity: 'critical' },
      { count: 12,  total_hours: 43,   pollutant: 'sulphur_dioxide',  severity: 'warning' }
    ],
    top_5_longest: [
      { alert_id: 'ALT-0043', station_code: 'AT-LNZ-01', started_at: ISODate('2026-12-15T19:00:00.000Z'), duration_hours: 64, pollutant: 'pm2_5', severity: 'high',     peak_value: 60 },
      { alert_id: 'ALT-0117', station_code: 'CZ-PRG-01', started_at: ISODate('2026-12-17T14:00:00.000Z'), duration_hours: 62, pollutant: 'pm2_5', severity: 'critical', peak_value: 127 },
      { alert_id: 'ALT-0133', station_code: 'CZ-KLD-01', started_at: ISODate('2026-12-17T16:00:00.000Z'), duration_hours: 62, pollutant: 'pm2_5', severity: 'critical', peak_value: 81.9 },
      { alert_id: 'ALT-0054', station_code: 'PL-KRK-01', started_at: ISODate('2026-12-16T12:00:00.000Z'), duration_hours: 60, pollutant: 'pm2_5', severity: 'critical', peak_value: 192.4 },
      { alert_id: 'ALT-0062', station_code: 'PL-KRK-01', started_at: ISODate('2026-12-16T15:00:00.000Z'), duration_hours: 56, pollutant: 'pm10',  severity: 'critical', peak_value: 279.4 }
    ],
    affected_groups_ranking: [
      { group: 'elderly',                               alert_mentions: 512 },
      { group: 'people_with_respiratory_conditions',    alert_mentions: 512 },
      { group: 'children',                              alert_mentions: 512 },
      { group: 'people_with_cardiovascular_conditions', alert_mentions: 113 },
      { group: 'outdoor_workers',                       alert_mentions: 113 },
      { group: 'general_public',                        alert_mentions: 38 }
    ]
  }
]
```

**Vysvětlení:**

$facet vykoná tři nezávislé pod-pipeline nad stejným vstupním proudem dokumentů z kolekce
alerts. Třetí větev využívá zkrácenou fázi $sortByCount (ekvivalent $group + $sort sestupně)
nad rozbaleným polem affected_groups.

**Interpretace:**

Dominantním zdrojem alertů je PM2.5 (3 158 ze 4 511 celkových alert-hodin, tedy 70 % času
překročení). Všech 5 nejdelších epizod (56–64 hodin v kuse) proběhlo v jediném synoptickém
období 15.–20. 12. 2026 napříč AT, CZ i PL. Citlivé skupiny (děti, senioři, respiračně
nemocní) jsou zmíněny u všech 512 alertů, kardiaci a venkovní pracovníci u 113 (high + critical)
a obecná populace u 38 kritických epizod.

### Dotaz 9

**Zadání:**

Propoj všechny 3 kolekce (alerts → stations → measurements v přesném časovém intervalu
[started_at, ended_at) každého high/critical alertu) a zjisti průměrné meteorologické podmínky
(teplota, vítr, vlhkost, tlak) a průměrný AQI podle země a polutantu.

**Příkaz:**

```javascript
db.alerts.aggregate([
  { $match: { severity: { $in: ["high", "critical"] } } },
  { $lookup: { from: "stations", localField: "station_code", foreignField: "station_code", as: "st" } },
  { $unwind: "$st" },
  {
    $lookup: {
      from: "measurements",
      let: { sc: "$station_code", sAt: "$started_at", eAt: "$ended_at" },
      pipeline: [
        {
          $match: {
            $expr: {
              $and: [
                { $eq: ["$station_code", "$$sc"] },
                { $gte: ["$measured_at", "$$sAt"] },
                { $lt: ["$measured_at", "$$eAt"] }
              ]
            }
          }
        },
        { $project: { _id: 0, weather: 1, aqi_european: 1 } }
      ],
      as: "meas"
    }
  },
  { $unwind: "$meas" },
  {
    $group: {
      _id: { country: "$st.country", pollutant: "$pollutant" },
      episodes_set: { $addToSet: "$alert_id" },
      matched_hours: { $sum: 1 },
      avg_temp_c: { $avg: "$meas.weather.temperature_c" },
      avg_wind_kmh: { $avg: "$meas.weather.wind_speed_kmh" },
      avg_humidity_pct: { $avg: "$meas.weather.relative_humidity_pct" },
      avg_pressure_hpa: { $avg: "$meas.weather.surface_pressure_hpa" },
      avg_aqi: { $avg: "$meas.aqi_european" }
    }
  },
  {
    $project: {
      _id: 0,
      country: "$_id.country",
      pollutant: "$_id.pollutant",
      episodes: { $size: "$episodes_set" },
      matched_hours: 1,
      avg_temp_c: { $round: ["$avg_temp_c", 2] },
      avg_wind_kmh: { $round: ["$avg_wind_kmh", 2] },
      avg_humidity_pct: { $round: ["$avg_humidity_pct", 1] },
      avg_pressure_hpa: { $round: ["$avg_pressure_hpa", 1] },
      avg_aqi: { $round: ["$avg_aqi", 1] }
    }
  },
  { $sort: { matched_hours: -1 } }
])
```

**Výstup:**

```text
(celkem 10 řádků)
[
  { matched_hours: 739, country: 'PL', pollutant: 'pm2_5',            episodes: 44, avg_temp_c: 2.92,  avg_wind_kmh: 7.16, avg_humidity_pct: 94.4, avg_pressure_hpa: 996.9, avg_aqi: 62.9 },
  { matched_hours: 559, country: 'CZ', pollutant: 'pm2_5',            episodes: 31, avg_temp_c: 2.21,  avg_wind_kmh: 4.67, avg_humidity_pct: 96.8, avg_pressure_hpa: 980.1, avg_aqi: 57.5 },
  { matched_hours: 253, country: 'PL', pollutant: 'pm10',             episodes: 19, avg_temp_c: 3.01,  avg_wind_kmh: 5.18, avg_humidity_pct: 94.7, avg_pressure_hpa: 996.7, avg_aqi: 78.3 },
  { matched_hours: 211, country: 'AT', pollutant: 'pm2_5',            episodes: 8,  avg_temp_c: 1.57,  avg_wind_kmh: 3.96, avg_humidity_pct: 95.5, avg_pressure_hpa: 986.4, avg_aqi: 55.5 },
  { matched_hours: 58,  country: 'CZ', pollutant: 'pm10',             episodes: 4,  avg_temp_c: 1.24,  avg_wind_kmh: 3.49, avg_humidity_pct: 97.4, avg_pressure_hpa: 981.6, avg_aqi: 73.4 },
  { matched_hours: 31,  country: 'SK', pollutant: 'pm2_5',            episodes: 3,  avg_temp_c: -0.08, avg_wind_kmh: 2.5,  avg_humidity_pct: 94.8, avg_pressure_hpa: 979.1, avg_aqi: 56 },
  { matched_hours: 22,  country: 'PL', pollutant: 'nitrogen_dioxide', episodes: 1,  avg_temp_c: 0.71,  avg_wind_kmh: 3.38, avg_humidity_pct: 94.5, avg_pressure_hpa: 993.6, avg_aqi: 91.5 },
  { matched_hours: 12,  country: 'DE', pollutant: 'nitrogen_dioxide', episodes: 1,  avg_temp_c: 2.02,  avg_wind_kmh: 4.65, avg_humidity_pct: 93.8, avg_pressure_hpa: 964.6, avg_aqi: 57.4 },
  { matched_hours: 9,   country: 'DE', pollutant: 'pm2_5',            episodes: 1,  avg_temp_c: 1.2,   avg_wind_kmh: 5.24, avg_humidity_pct: 98.7, avg_pressure_hpa: 1010,  avg_aqi: 57.9 },
  { matched_hours: 8,   country: 'CZ', pollutant: 'nitrogen_dioxide', episodes: 1,  avg_temp_c: 2.42,  avg_wind_kmh: 3.2,  avg_humidity_pct: 94.4, avg_pressure_hpa: 988.9, avg_aqi: 71.1 }
]
```

**Vysvětlení:**

Dotaz kombinuje standardní $lookup (alerts → stations) s korelovaným $lookup (let + pipeline
+ $expr), který spáruje každý alert přesně s těmi hodinovými měřeními v kolekci measurements,
která spadají do jeho intervalu [started_at, ended_at). Díky složenému indexu
{ station_code: 1, measured_at: -1 } je každé podvyhledávání efektivní i přes shardy.

**Interpretace:**

Všech 113 high/critical alertů sdílí stejný meteorologický profil: nízké zimní teploty
(−0,08 až 3,01 °C), extrémně vysokou vlhkost (93,8–98,7 % – typická mlha/low stratus) a slabý
vítr (2,50–7,16 km/h). Nejtěžší epizoda z hlediska indexu AQI byla NO2 v Polsku (průměrný AQI
91,5 po dobu 22 hodin).

### Dotaz 10

**Zadání:**

Najdi všechny stanice, které nezaznamenaly ani jeden alert, a proveď audit stáří kalibrace
jejich senzorů k datu 2026-12-28 (ve dnech).

**Příkaz:**

```javascript
db.stations.aggregate([
  { $lookup: { from: "alerts", localField: "station_code", foreignField: "station_code", as: "alerts" } },
  { $match: { alerts: { $size: 0 } } },
  { $unwind: "$sensors" },
  {
    $project: {
      _id: 0,
      station_code: 1,
      name: 1,
      country: 1,
      station_type: 1,
      elevation_m: 1,
      pollutant: "$sensors.pollutant",
      calibration_date: "$sensors.calibration_date",
      days_since_calibration: {
        $dateDiff: {
          startDate: "$sensors.calibration_date",
          endDate: ISODate("2026-12-28T00:00:00Z"),
          unit: "day"
        }
      }
    }
  },
  { $sort: { days_since_calibration: -1, station_code: 1 } }
])
```

**Výstup:**

```text
(celkem 24 řádků – 4 stanice × 6 senzorů; ukázka prvních 8 s nejstarší kalibrací + souhrn)
[
  { station_code: 'DE-BJR-01', name: 'Brotjacklriegel – UBA',     country: 'DE', station_type: 'background', elevation_m: 1016, pollutant: 'ozone',            calibration_date: ISODate('2026-06-02T00:00:00.000Z'), days_since_calibration: Long('209') },
  { station_code: 'PL-ZAK-01', name: 'Zakopane – Sienkiewicza',   country: 'PL', station_type: 'suburban',   elevation_m: 847,  pollutant: 'pm10',             calibration_date: ISODate('2026-06-08T00:00:00.000Z'), days_since_calibration: Long('203') },
  { station_code: 'SK-POP-01', name: 'Stará Lesná – EMEP',        country: 'SK', station_type: 'background', elevation_m: 808,  pollutant: 'pm2_5',            calibration_date: ISODate('2026-06-09T00:00:00.000Z'), days_since_calibration: Long('202') },
  { station_code: 'AT-SBK-01', name: 'Sonnblick – Observatorium', country: 'AT', station_type: 'background', elevation_m: 3106, pollutant: 'pm2_5',            calibration_date: ISODate('2026-06-17T00:00:00.000Z'), days_since_calibration: Long('194') },
  { station_code: 'DE-BJR-01', name: 'Brotjacklriegel – UBA',     country: 'DE', station_type: 'background', elevation_m: 1016, pollutant: 'sulphur_dioxide',  calibration_date: ISODate('2026-07-01T00:00:00.000Z'), days_since_calibration: Long('180') },
  { station_code: 'PL-ZAK-01', name: 'Zakopane – Sienkiewicza',   country: 'PL', station_type: 'suburban',   elevation_m: 847,  pollutant: 'nitrogen_dioxide', calibration_date: ISODate('2026-07-07T00:00:00.000Z'), days_since_calibration: Long('174') },
  { station_code: 'SK-POP-01', name: 'Stará Lesná – EMEP',        country: 'SK', station_type: 'background', elevation_m: 808,  pollutant: 'pm10',             calibration_date: ISODate('2026-07-08T00:00:00.000Z'), days_since_calibration: Long('173') },
  { station_code: 'AT-SBK-01', name: 'Sonnblick – Observatorium', country: 'AT', station_type: 'background', elevation_m: 3106, pollutant: 'pm10',             calibration_date: ISODate('2026-07-16T00:00:00.000Z'), days_since_calibration: Long('165') }
]

(souhrn za stanici: max. stáří kalibrace)
[
  { _id: 'AT-SBK-01', country: 'AT', elevation_m: 3106, station_type: 'background', sensors: 6, max_days_since_cal: Long('194') },
  { _id: 'DE-BJR-01', country: 'DE', elevation_m: 1016, station_type: 'background', sensors: 6, max_days_since_cal: Long('209') },
  { _id: 'PL-ZAK-01', country: 'PL', elevation_m: 847,  station_type: 'suburban',   sensors: 6, max_days_since_cal: Long('203') },
  { _id: 'SK-POP-01', country: 'SK', elevation_m: 808,  station_type: 'background', sensors: 6, max_days_since_cal: Long('202') }
]
```

**Vysvětlení:**

Anti-join přes $lookup + $match: { alerts: { $size: 0 } } odfiltruje stanice bez jakéhokoliv
záznamu v alerts. $unwind rozbalí vnořené pole sensors a operátor $dateDiff počítá přesný
rozdíl ve dnech přímo nad nativními BSON Date hodnotami calibration_date.

**Interpretace:**

Přesně 4 ze 45 stanic byly celé dva týdny bez jediného alertu – všechny leží nad 800 m n. m.
(Šumava, Tatry, Alpy). Při plánování údržby mají nejstarší kalibraci senzory ozone na
DE-BJR-01 (209 dní), pm10 na PL-ZAK-01 (203 dní), pm2_5 na SK-POP-01 (202 dní) a pm2_5 na
AT-SBK-01 (194 dní) – přes půl roku, takže u nich dává smysl zařadit rekalibraci.

### Dotaz 11

**Zadání:**

Materializuj denní přehled kvality ovzduší po zemích do pomocné kolekce daily_country_summary
pomocí $dateTrunc a $merge, a poté nad touto kolekcí pomocí $setWindowFields ($shift) najdi
10 dnů s největším mezidenním skokovým zhoršením průměrného PM2.5.

**Příkaz:**

```javascript
// 11a) Materializace denního souhrnu (idempotentně přes $merge)
db.measurements.aggregate([
  { $lookup: { from: "stations", localField: "station_code", foreignField: "station_code", as: "st" } },
  { $unwind: "$st" },
  {
    $group: {
      _id: {
        country: "$st.country",
        day: { $dateTrunc: { date: "$measured_at", unit: "day", timezone: "UTC" } }
      },
      measurements: { $sum: 1 },
      avg_pm25: { $avg: "$pollutants.pm2_5" },
      max_pm25: { $max: "$pollutants.pm2_5" },
      avg_aqi: { $avg: "$aqi_european" }
    }
  },
  {
    $project: {
      _id: { $concat: ["$_id.country", "_", { $dateToString: { format: "%Y-%m-%d", date: "$_id.day" } }] },
      country: "$_id.country",
      day: "$_id.day",
      measurements: 1,
      avg_pm25: { $round: ["$avg_pm25", 2] },
      max_pm25: { $round: ["$max_pm25", 1] },
      avg_aqi: { $round: ["$avg_aqi", 2] }
    }
  },
  {
    $merge: {
      into: "daily_country_summary",
      on: "_id",
      whenMatched: "replace",
      whenNotMatched: "insert"
    }
  }
]);
db.daily_country_summary.countDocuments();

// 11b) Výpočet mezidenní změny nad materializovanou kolekcí
db.daily_country_summary.aggregate([
  {
    $setWindowFields: {
      partitionBy: "$country",
      sortBy: { day: 1 },
      output: {
        prev_day_pm25: { $shift: { output: "$avg_pm25", by: -1 } }
      }
    }
  },
  {
    $project: {
      _id: 0,
      country: 1,
      day: { $dateToString: { format: "%Y-%m-%d", date: "$day" } },
      avg_pm25: 1,
      prev_day_pm25: 1,
      day_over_day_delta_pm25: {
        $cond: [
          { $ne: ["$prev_day_pm25", null] },
          { $round: [{ $subtract: ["$avg_pm25", "$prev_day_pm25"] }, 2] },
          null
        ]
      },
      avg_aqi: 1
    }
  },
  { $match: { day_over_day_delta_pm25: { $ne: null } } },
  { $sort: { day_over_day_delta_pm25: -1 } },
  { $limit: 10 }
])
```

**Výstup:**

```text
daily_country_summary count = 70

[
  { country: 'PL', avg_pm25: 28.9,  avg_aqi: 42.8,  prev_day_pm25: 13.02, day: '2026-12-25', day_over_day_delta_pm25: 15.88 },
  { country: 'PL', avg_pm25: 37.92, avg_aqi: 50.7,  prev_day_pm25: 22.52, day: '2026-12-17', day_over_day_delta_pm25: 15.4 },
  { country: 'PL', avg_pm25: 36.13, avg_aqi: 48.38, prev_day_pm25: 21.41, day: '2026-12-21', day_over_day_delta_pm25: 14.72 },
  { country: 'AT', avg_pm25: 24.37, avg_aqi: 44.96, prev_day_pm25: 9.88,  day: '2026-12-16', day_over_day_delta_pm25: 14.49 },
  { country: 'CZ', avg_pm25: 28.52, avg_aqi: 47.64, prev_day_pm25: 18.52, day: '2026-12-17', day_over_day_delta_pm25: 10 },
  { country: 'CZ', avg_pm25: 14.85, avg_aqi: 31.88, prev_day_pm25: 5.87,  day: '2026-12-25', day_over_day_delta_pm25: 8.98 },
  { country: 'CZ', avg_pm25: 23.05, avg_aqi: 42,    prev_day_pm25: 14.31, day: '2026-12-21', day_over_day_delta_pm25: 8.74 },
  { country: 'SK', avg_pm25: 15.92, avg_aqi: 35.74, prev_day_pm25: 7.2,   day: '2026-12-26', day_over_day_delta_pm25: 8.72 },
  { country: 'AT', avg_pm25: 14.68, avg_aqi: 35.35, prev_day_pm25: 6.01,  day: '2026-12-26', day_over_day_delta_pm25: 8.67 },
  { country: 'PL', avg_pm25: 37.46, avg_aqi: 50.44, prev_day_pm25: 28.9,  day: '2026-12-26', day_over_day_delta_pm25: 8.56 }
]
```

**Vysvětlení:**

$dateTrunc ořízne časová razítka na půlnoc UTC; $merge zapíše výsledných 70 dokumentů
(5 zemí × 14 dní) do pomocné kolekce daily_country_summary s deterministickým _id, takže
opakované spuštění je idempotentní. Následný dotaz pracuje již jen nad 70 řádky a pomocí
$setWindowFields + $shift porovnává každý den s předchozím dnem v rámci téže země.

**Interpretace:**

Největší mezidenní skoky PM2.5 vykazuje Polsko (25. 12. z 13,02 na 28,90 µg/m³, tj. +15,88;
17. 12. +15,40; 21. 12. +14,72) a stejné tři dny (17. 12., 21. 12., 25.–26. 12.) se opakují
napříč ČR, SK i AT – potvrzuje to, že zhoršení kvality ovzduší má nadnárodní synoptickou příčinu.

### Dotaz 12 (Cluster / indexy – směrování a explain)

**Zadání:**

Porovnej přes explain("executionStats") plán provedení (a) cíleného (targeted) dotazu se shard
key station_code a časovým rozsahem vůči (b) plošnému (scatter-gather) dotazu bez shard key.

**Příkaz:**

```javascript
// 12a) Targeted dotaz (využije shard key station_code + index { station_code: 1, measured_at: -1 })
const expTargeted = db.measurements.find({
  station_code: "PL-KRK-01",
  measured_at: { $gte: ISODate("2026-12-20T00:00:00Z"), $lt: ISODate("2026-12-23T00:00:00Z") }
}).sort({ measured_at: -1 }).explain("executionStats");
printjson({
  shardsHit: expTargeted.queryPlanner.winningPlan.shards.length,
  shards: expTargeted.queryPlanner.winningPlan.shards.map((s) => ({
    shard: s.shardName,
    stage: s.winningPlan.stage,
    inputStage: s.winningPlan.inputStage?.stage,
    indexName: s.winningPlan.inputStage?.indexName
  })),
  nReturned: expTargeted.executionStats.nReturned,
  totalKeysExamined: expTargeted.executionStats.totalKeysExamined,
  totalDocsExamined: expTargeted.executionStats.totalDocsExamined,
  executionTimeMillis: expTargeted.executionStats.executionTimeMillis
});

// 12b) Scatter-gather dotaz (bez shard key a bez vhodného indexu)
const expScatter = db.measurements.find({
  "pollutants.pm2_5": { $gte: 100 },
  "weather.wind_speed_kmh": { $lt: 5 }
}).explain("executionStats");
printjson({
  shardsHit: expScatter.queryPlanner.winningPlan.shards.length,
  shards: expScatter.queryPlanner.winningPlan.shards.map((s) => ({
    shard: s.shardName,
    stage: s.winningPlan.stage,
    indexName: s.winningPlan.inputStage?.indexName
  })),
  nReturned: expScatter.executionStats.nReturned,
  totalKeysExamined: expScatter.executionStats.totalKeysExamined,
  totalDocsExamined: expScatter.executionStats.totalDocsExamined,
  executionTimeMillis: expScatter.executionStats.executionTimeMillis
});
```

**Výstup:**

```text
-- 12a TARGETED --
{
  shardsHit: 1,
  shards: [
    {
      shard: 'shard3rs',
      stage: 'FETCH',
      inputStage: 'IXSCAN',
      indexName: 'station_code_1_measured_at_-1'
    }
  ],
  nReturned: 72,
  totalKeysExamined: 72,
  totalDocsExamined: 72,
  executionTimeMillis: 1
}

-- 12b SCATTER-GATHER --
{
  shardsHit: 3,
  shards: [
    { shard: 'shard2rs', stage: 'SHARDING_FILTER', indexName: undefined },
    { shard: 'shard1rs', stage: 'SHARDING_FILTER', indexName: undefined },
    { shard: 'shard3rs', stage: 'SHARDING_FILTER', indexName: undefined }
  ],
  nReturned: 47,
  totalKeysExamined: 0,
  totalDocsExamined: 15120,
  executionTimeMillis: 2
}
```

**Vysvětlení:**

mongos vyhodnotí filtr proti chunk mapě v config serverech: v případě 12a obsahuje dotaz rovnost
na shard key station_code, takže jej pošle pouze na jediný shard (shard3rs) a ten provede
optimální IXSCAN nad složeným indexem station_code_1_measured_at_-1 (žádné řazení v paměti).
V případě 12b chybí shard key i index nad polutanty/větrem, takže mongos osloví všechny 3 shardy
současně (scatter-gather) a každý projde celý svůj podíl dokumentů (COLLSCAN + SHARDING_FILTER).

**Interpretace:**

Targeted dotaz je 100 % selektivní (72 klíčů / 72 přečtených / 72 vrácených dokumentů, 1 shard).
Scatter-gather musel pro vrácení pouhých 47 záznamů přečíst všech 15 120 dokumentů napříč všemi
3 shardy (poměr přečtených k vráceným 321 : 1). Při milionech dokumentů by šlo o řádový rozdíl
v latenci i vytížení I/O.

### Dotaz 13 (Cluster – distribuce dat a analyzeShardKey, POVINNÝ)

**Zadání:**

Zhodnoť zvolený shard key { station_code: "hashed" } pomocí db.adminCommand({ analyzeShardKey: ... })
ve srovnání s alternativním klíčem { measured_at: 1 } (a orientačně { _id: 1 }) a dolož aktuální
rozložení kolekce air_quality.measurements přes $shardedDataDistribution a getShardDistribution().

**Příkaz:**

```javascript
// 13a) Analýza zvoleného shard key (keyCharacteristics pouze – viz vysvětlení níže)
db.adminCommand({
  analyzeShardKey: "air_quality.measurements",
  key: { station_code: "hashed" },
  keyCharacteristics: true,
  readWriteDistribution: false
}).keyCharacteristics

// 13b) Srovnání s { measured_at: 1 } (dočasná výměna { measured_at: -1 } za { measured_at: 1 })
db.measurements.dropIndex({ measured_at: -1 });
db.measurements.createIndex({ measured_at: 1 });
db.adminCommand({
  analyzeShardKey: "air_quality.measurements",
  key: { measured_at: 1 },
  keyCharacteristics: true,
  readWriteDistribution: false
}).keyCharacteristics
db.measurements.dropIndex({ measured_at: 1 });
db.measurements.createIndex({ measured_at: -1 });

// Orientační porovnání s { _id: 1 } (ObjectId)
db.adminCommand({
  analyzeShardKey: "air_quality.measurements",
  key: { _id: 1 },
  keyCharacteristics: true,
  readWriteDistribution: false
}).keyCharacteristics

// 13c) Aktuální distribuce dat napříč shardy
db.getSiblingDB("admin").aggregate([
  { $shardedDataDistribution: {} },
  { $match: { ns: "air_quality.measurements" } }
]);
db.measurements.getShardDistribution();
```

**Výstup:**

```text
-- 13a analyzeShardKey { station_code: "hashed" } --
{
  numDocsTotal: Long('15120'),
  numOrphanDocs: Long('0'),
  avgDocSizeBytes: Long('402'),
  numDocsSampled: Long('15120'),
  isUnique: false,
  numDistinctValues: Long('45'),
  mostCommonValues: [
    { value: { station_code: 'CZ-OLO-01' }, frequency: Long('336') },
    { value: { station_code: 'CZ-PLZ-01' }, frequency: Long('336') },
    { value: { station_code: 'PL-SZC-01' }, frequency: Long('336') },
    { value: { station_code: 'CZ-UST-01' }, frequency: Long('336') },
    { value: { station_code: 'SK-ZIL-01' }, frequency: Long('336') }
  ],
  monotonicity: { recordIdCorrelationCoefficient: 0, type: 'not monotonic' }
}

-- 13b analyzeShardKey { measured_at: 1 } (po dočasné výměně indexu) --
{
  numDocsTotal: Long('15120'),
  numOrphanDocs: Long('0'),
  avgDocSizeBytes: Long('402'),
  numDocsSampled: Long('15120'),
  isUnique: false,
  numDistinctValues: Long('336'),
  mostCommonValues: [
    { value: { measured_at: ISODate('2026-12-15T12:00:00.000Z') }, frequency: Long('45') },
    { value: { measured_at: ISODate('2026-12-18T14:00:00.000Z') }, frequency: Long('45') },
    { value: { measured_at: ISODate('2026-12-25T16:00:00.000Z') }, frequency: Long('45') },
    { value: { measured_at: ISODate('2026-12-19T20:00:00.000Z') }, frequency: Long('45') },
    { value: { measured_at: ISODate('2026-12-26T16:00:00.000Z') }, frequency: Long('45') }
  ],
  monotonicity: { recordIdCorrelationCoefficient: 0.0486953328, type: 'not monotonic' }
}

-- Orientační srovnání { _id: 1 } --
{
  numDistinctValues: Long('15120'),
  isUnique: true,
  monotonicity: { recordIdCorrelationCoefficient: 0.4843306409, type: 'not monotonic' }
}

-- 13c $shardedDataDistribution & getShardDistribution() --
[
  {
    ns: 'air_quality.measurements',
    shards: [
      { shardName: 'shard1rs', numOrphanedDocs: 0, numOwnedDocuments: 5040, ownedSizeBytes: 2021040, orphanedSizeBytes: 0 },
      { shardName: 'shard2rs', numOrphanedDocs: 0, numOwnedDocuments: 4368, ownedSizeBytes: 1755936, orphanedSizeBytes: 0 },
      { shardName: 'shard3rs', numOrphanedDocs: 0, numOwnedDocuments: 5712, ownedSizeBytes: 2296224, orphanedSizeBytes: 0 }
    ]
  }
]

Shard shard2rs: data '1.67MiB', docs 4368 (28.88 % docs, 28.89 % data, 1 chunk, 402B avg)
Shard shard3rs: data '2.19MiB', docs 5712 (37.77 % docs, 37.84 % data, 1 chunk, 402B avg)
Shard shard1rs: data '1.92MiB', docs 5040 (33.33 % docs, 33.26 % data, 1 chunk, 401B avg)
Totals: data '5.79MiB', docs 15120, chunks 3
```

**Vysvětlení:**

Příkaz analyzeShardKey byl spuštěn s readWriteDistribution: false, protože výchozí parametr
MongoDB 8.0 analyzeShardKeyNumRanges=100 vyžaduje alespoň 100 unikátních hodnot (station_code
jich má 45, což při defaultním volání vrací Location4952606). Pro { measured_at: 1 } bylo
navíc nutné dočasně nahradit sestupný index { measured_at: -1 } vzestupným (jinak analyzeShardKey
vrací BadValue, že numerické pole shard key musí být 1). $shardedDataDistribution musí být
voláno nad databází admin.

**Interpretace:**

{ station_code: "hashed" } má perfektně rovnoměrnou frekvenci (každá ze 45 stanic má přesně
336 záznamů), nulovou monotonii (koeficient 0) a rozprostřel data na všechny 3 shardy bez
sirotčích dokumentů (28,88 % / 33,33 % / 37,77 %). U { measured_at: 1 } vyšel v testovacím
dávkovém importu nízký koeficient (0,049) jen proto, že JSON byl seřazen podle stanic (45 cyklů
po 336 hodinách). V reálném produkčním provozu, kde měření přicházejí průběžně v čase, by
{ measured_at: 1 } byl striktně monotónní (hot shard na nejnovějším chunku). Kdyby se síť
rozšířila na desítky shardů a stovky tisíc měření na stanici, omezovala by nízká kardinalita (45)
další dělení a lepším řešením by byl složený klíč { station_code: "hashed", measured_at: 1 }.

### Dotaz 14 (Cluster – replikace, konzistence a PACELC měření)

**Zadání:**

Zkontroluj replication lag všech replikačních sad a proveď praktické měření kompromisu latence
vs. konzistence (PACELC): porovnej dobu 50 sekvenčních zápisů s writeConcern { w: 1, j: false }
oproti { w: "majority", j: true } a porovnej 20 čtení s readPreference "primary" / readConcern
"majority" oproti readPreference "secondary" / readConcern "local". Na konci testovací zápisy
ukliď.

**Příkaz:**

```javascript
// Spouštěno v kontejneru mongos přes mongosh --nodb (env proměnné bez hesel natvrdo)
const dbName = process.env.MONGO_DB;
const u = encodeURIComponent(process.env.MONGO_ADMIN_USER);
const p = encodeURIComponent(process.env.MONGO_ADMIN_PASSWORD);

// 14a) Replication lag napříč všemi 4 RS
for (const rsInfo of [
  { name: "cfgRS",    hosts: "cfg-1:27017,cfg-2:27017,cfg-3:27017" },
  { name: "shard1rs", hosts: "shard1-a:27017,shard1-b:27017,shard1-c:27017" },
  { name: "shard2rs", hosts: "shard2-a:27017,shard2-b:27017,shard2-c:27017" },
  { name: "shard3rs", hosts: "shard3-a:27017,shard3-b:27017,shard3-c:27017" }
]) {
  const rsConn = new Mongo(`mongodb://${u}:${p}@${rsInfo.hosts}/admin?replicaSet=${rsInfo.name}&authSource=admin`);
  const st = rsConn.getDB("admin").runCommand({ replSetGetStatus: 1 });
  const pMs = st.members.find((m) => m.stateStr === "PRIMARY").optimeDate.getTime();
  print(`[${rsInfo.name}] ` + st.members.map((m) => `${m.name}=${m.stateStr}(lag:${((pMs - m.optimeDate.getTime()) / 1000).toFixed(3)}s)`).join(", "));
}

// 14b) Benchmark 50 zápisů: w:1/j:false vs w:"majority"/j:true
const conn = new Mongo(`mongodb://${u}:${p}@127.0.0.1:27017/${dbName}?authSource=admin`);
const appDb = conn.getDB(dbName);
function makeBenchAlert(i, tag) {
  return {
    alert_id: `ALT-BENCH-${tag}-${String(i).padStart(3, "0")}`,
    station_code: "CZ-PRG-01",
    started_at: new Date("2026-12-20T00:00:00Z"),
    ended_at: new Date("2026-12-20T02:00:00Z"),
    duration_hours: 2, pollutant: "pm2_5", severity: "warning",
    peak_value: 30.0, limit_value: 25.0,
    affected_groups: ["children"], recommended_actions: ["monitor_air_quality_updates"]
  };
}
appDb.alerts.insertOne(makeBenchAlert(999, "WARM"), { writeConcern: { w: "majority", j: true } });
appDb.alerts.deleteOne({ alert_id: "ALT-BENCH-WARM-999" }, { writeConcern: { w: "majority", j: true } });

const t0w1 = Date.now();
for (let i = 0; i < 50; i++) appDb.alerts.insertOne(makeBenchAlert(i, "W1"), { writeConcern: { w: 1, j: false } });
const dtW1 = Date.now() - t0w1;

const t0wm = Date.now();
for (let i = 0; i < 50; i++) appDb.alerts.insertOne(makeBenchAlert(i, "WM"), { writeConcern: { w: "majority", j: true } });
const dtWm = Date.now() - t0wm;

const cleanupRes = appDb.alerts.deleteMany({ alert_id: /^ALT-BENCH-/ }, { writeConcern: { w: "majority", j: true } });
printjson({
  write_50_w1_jfalse: { total_ms: dtW1, avg_ms_per_op: Number((dtW1 / 50).toFixed(2)) },
  write_50_wmajority_jtrue: { total_ms: dtWm, avg_ms_per_op: Number((dtWm / 50).toFixed(2)) },
  ratio_majority_vs_w1: Number((dtWm / Math.max(dtW1, 1)).toFixed(2)),
  cleaned_up_docs: cleanupRes.deletedCount,
  alerts_count_after: appDb.alerts.countDocuments()
});

// 14c) Porovnání čtení: primary/majority vs secondary/local
const rPrimDb = new Mongo(`mongodb://${u}:${p}@127.0.0.1:27017/${dbName}?authSource=admin&readPreference=primary`).getDB(dbName);
const rSecDb  = new Mongo(`mongodb://${u}:${p}@127.0.0.1:27017/${dbName}?authSource=admin&readPreference=secondary`).getDB(dbName);

const t0rp = Date.now();
let cntP = 0;
for (let i = 0; i < 20; i++) cntP = rPrimDb.measurements.find({ station_code: "CZ-PRG-01" }).readConcern("majority").toArray().length;
const dtRp = Date.now() - t0rp;
const expP = rPrimDb.measurements.find({ station_code: "CZ-PRG-01" }).readConcern("majority").explain("executionStats");

const t0rs = Date.now();
let cntS = 0;
for (let i = 0; i < 20; i++) cntS = rSecDb.measurements.find({ station_code: "CZ-PRG-01" }).readConcern("local").toArray().length;
const dtRs = Date.now() - t0rs;
const expS = rSecDb.measurements.find({ station_code: "CZ-PRG-01" }).readConcern("local").explain("executionStats");

printjson({
  read_20x_primary_majority: { docs: cntP, total_ms: dtRp, avg_ms: Number((dtRp / 20).toFixed(2)), serverInfo: expP.queryPlanner.winningPlan.shards[0].serverInfo },
  read_20x_secondary_local:  { docs: cntS, total_ms: dtRs, avg_ms: Number((dtRs / 20).toFixed(2)), serverInfo: expS.queryPlanner.winningPlan.shards[0].serverInfo }
});
```

**Výstup:**

```text
[cfgRS]    cfg-1:27017=PRIMARY(lag:0.000s), cfg-2:27017=SECONDARY(lag:1.000s), cfg-3:27017=SECONDARY(lag:1.000s)
[shard1rs] shard1-a:27017=PRIMARY(lag:0.000s), shard1-b:27017=SECONDARY(lag:10.000s), shard1-c:27017=SECONDARY(lag:10.000s)
[shard2rs] shard2-a:27017=PRIMARY(lag:0.000s), shard2-b:27017=SECONDARY(lag:10.000s), shard2-c:27017=SECONDARY(lag:10.000s)
[shard3rs] shard3-a:27017=PRIMARY(lag:0.000s), shard3-b:27017=SECONDARY(lag:0.000s), shard3-c:27017=SECONDARY(lag:0.000s)

{
  write_50_w1_jfalse:       { total_ms: 77,  avg_ms_per_op: 1.54 },
  write_50_wmajority_jtrue: { total_ms: 133, avg_ms_per_op: 2.66 },
  ratio_majority_vs_w1: 1.73,
  cleaned_up_docs: 100,
  alerts_count_after: 512
}

{
  read_20x_primary_majority: {
    docs: 336, total_ms: 109, avg_ms: 5.45,
    serverInfo: { host: 'shard3-a', port: 27017, version: '8.0.40', gitVersion: '64a02417d09c0fed482bc8ac72ac57125884961e' }
  },
  read_20x_secondary_local: {
    docs: 336, total_ms: 112, avg_ms: 5.6,
    serverInfo: { host: 'shard3-c', port: 27017, version: '8.0.40', gitVersion: '64a02417d09c0fed482bc8ac72ac57125884961e' }
  }
}
```

**Vysvětlení:**

OptimeDate se na nečinném clusteru posouvá pravidelným noop heartbeatem (proto krátkodobý rozdíl
10 s na shard1rs/shard2rs těsně po ukončení předchozího kroku 13b, kdy PRIMARY vytvořil/smazal
index; při normální zátěži je lag 0,000 s). writeConcern { w: "majority", j: true } čeká na
potvrzení většinou uzlů (2 ze 3) i zápis do žurnálu na disk, zatímco { w: 1, j: false } se vrací
ihned po zápisu do paměti na PRIMARY. readPreference přesměruje dotaz buď na PRIMARY (shard3-a),
nebo na SECONDARY (shard3-c).

**Interpretace:**

Měření potvrzuje teorém PACELC (PC/EC): za normálního provozu bez rozpadu sítě (Else) je nutné
volit mezi latencí (L) a konzistencí/odolností (C). Zápis s w: "majority", j: true byl o 73 %
pomalejší (2,66 ms vs. 1,54 ms na operaci; v geograficky rozptýleném clusteru by rozdíl byl
mnohem vyšší), ale garantuje, že potvrzený záznam přežije výpadek PRIMARY i bez rizika rollbacku.
U čtení 336 záznamů v lokální bridge síti je rozdíl latence minimální (5,45 vs. 5,60 ms),
přičemž čtení ze SECONDARY odlehčuje PRIMARY za cenu potenciálního čtení mírně zastaralých dat.

### Dotaz 15 (Cluster – simulace výpadku primárního uzlu shard1rs, POVINNÝ)

**Zadání:**

Simuluj živý výpadek primárního uzlu shardu shard1rs: (1) ověř stav před výpadkem, (2) zastav
aktuální PRIMARY a ověř automatické zvolení nového PRIMARY, čtení i zápis s w: "majority"
během výpadku, (3) nastartuj uzel zpět a ověř návrat jako SECONDARY s nulovým replication lagem.

**Příkaz (spouštěno postupně z hostitele v adresáři "1 - NoSQL technologie"):**

```bash
# Krok 1: Zjištění PRIMARY v shard1rs, lag a počty před výpadkem
docker compose exec -T mongos mongosh --nodb --quiet <<'EOF'
const u = encodeURIComponent(process.env.MONGO_ADMIN_USER);
const p = encodeURIComponent(process.env.MONGO_ADMIN_PASSWORD);
const dbName = process.env.MONGO_DB;
const c = new Mongo(`mongodb://${u}:${p}@shard1-a:27017,shard1-b:27017,shard1-c:27017/admin?replicaSet=shard1rs&authSource=admin`);
const st = c.getDB("admin").runCommand({ replSetGetStatus: 1 });
const pMs = st.members.find((m) => m.stateStr === "PRIMARY").optimeDate.getTime();
st.members.forEach((m) => print(`${m.name} state=${m.stateStr} health=${m.health} lag=${((pMs - m.optimeDate.getTime()) / 1000).toFixed(3)}s`));
print("shard1rs measurements total = " + c.getDB(dbName).measurements.countDocuments());
const mongos = new Mongo(`mongodb://${u}:${p}@127.0.0.1:27017/${dbName}?authSource=admin`);
print("mongos CZ-BRN-01 count = " + mongos.getDB(dbName).measurements.countDocuments({ station_code: "CZ-BRN-01" }));
EOF

# Krok 2: Zastavení PRIMARY (shard1-a), kontrola rs.status(), čtení i zápis w:"majority" a úklid
docker compose stop shard1-a
docker compose exec -T mongos mongosh --nodb --quiet <<'EOF'
const u = encodeURIComponent(process.env.MONGO_ADMIN_USER);
const p = encodeURIComponent(process.env.MONGO_ADMIN_PASSWORD);
const dbName = process.env.MONGO_DB;
// počkat až shard1-b/shard1-c zvolí nového PRIMARY a označí shard1-a jako nedostupný (health=0)
let st = null;
for (let i = 0; i < 25; i++) {
  try {
    const c = new Mongo(`mongodb://${u}:${p}@shard1-b:27017,shard1-c:27017/admin?replicaSet=shard1rs&authSource=admin&serverSelectionTimeoutMS=5000`);
    st = c.getDB("admin").runCommand({ replSetGetStatus: 1 });
    if (st.members.some((m) => m.stateStr === "PRIMARY" && m.name !== "shard1-a:27017") &&
        st.members.find((m) => m.name === "shard1-a:27017").health === 0) break;
  } catch (e) {}
  sleep(1000);
}
print("term=" + st.term);
st.members.forEach((m) => print(`${m.name} state=${m.stateStr} health=${m.health}` + (m.lastHeartbeatMessage ? ` msg="${m.lastHeartbeatMessage}"` : "")));
const appDb = new Mongo(`mongodb://${u}:${p}@127.0.0.1:27017/${dbName}?authSource=admin`).getDB(dbName);
print("READ during outage (CZ-BRN-01 count) = " + appDb.measurements.countDocuments({ station_code: "CZ-BRN-01" }));
const ins = appDb.measurements.insertOne({
  station_code: "CZ-BRN-01", measured_at: new Date("2026-12-30T00:00:00Z"),
  aqi_european: 25, aqi_category: "Fair",
  pollutants: { pm2_5: 10.0, pm10: 15.0, nitrogen_dioxide: 12.0, ozone: 40.0, sulphur_dioxide: 2.0, carbon_monoxide: 250.0 },
  weather: { temperature_c: 2.0, relative_humidity_pct: 80, wind_speed_kmh: 10.0, surface_pressure_hpa: 1013.0 },
  quality_flags: ["valid"]
}, { writeConcern: { w: "majority", j: true } });
print("WRITE w:majority during outage ack=" + ins.acknowledged + " id=" + ins.insertedId);
print("COUNT right after insert (CZ-BRN-01) = " + appDb.measurements.countDocuments({ station_code: "CZ-BRN-01" }));
const del = appDb.measurements.deleteOne({ _id: ins.insertedId }, { writeConcern: { w: "majority", j: true } });
print("CLEANUP deleteCount=" + del.deletedCount + ", count=" + appDb.measurements.countDocuments({ station_code: "CZ-BRN-01" }));
EOF

# Krok 3: Obnova shard1-a a kontrola návratu jako SECONDARY s lag = 0.000 s
docker compose start shard1-a
docker compose exec -T mongos mongosh --nodb --quiet <<'EOF'
const u = encodeURIComponent(process.env.MONGO_ADMIN_USER);
const p = encodeURIComponent(process.env.MONGO_ADMIN_PASSWORD);
const dbName = process.env.MONGO_DB;
let st = null;
for (let i = 0; i < 45; i++) {
  try {
    const c = new Mongo(`mongodb://${u}:${p}@shard1-a:27017,shard1-b:27017,shard1-c:27017/admin?replicaSet=shard1rs&authSource=admin&serverSelectionTimeoutMS=5000`);
    st = c.getDB("admin").runCommand({ replSetGetStatus: 1 });
    const prim = st.members.find((m) => m.stateStr === "PRIMARY" && m.health === 1);
    const oldNode = st.members.find((m) => m.name === "shard1-a:27017");
    if (prim && oldNode && oldNode.health === 1 && oldNode.stateStr === "SECONDARY" &&
        prim.optimeDate.getTime() === oldNode.optimeDate.getTime()) break;
  } catch (e) {}
  sleep(1000);
}
const pMs = st.members.find((m) => m.stateStr === "PRIMARY").optimeDate.getTime();
print("term=" + st.term);
st.members.forEach((m) => print(`${m.name} state=${m.stateStr} health=${m.health} lag=${((pMs - m.optimeDate.getTime()) / 1000).toFixed(3)}s`));
print("Final measurements count via mongos = " + new Mongo(`mongodb://${u}:${p}@127.0.0.1:27017/${dbName}?authSource=admin`).getDB(dbName).measurements.countDocuments());
EOF
```

**Výstup:**

```text
=== KROK 1: PŘED VÝPADKEM ===
PRIMARY_NODE=shard1-a:27017 term=5
  shard1-a:27017   state=PRIMARY    health=1 lag=0.000s
  shard1-b:27017   state=SECONDARY  health=1 lag=0.000s
  shard1-c:27017   state=SECONDARY  health=1 lag=0.000s
shard1rs measurements total = 5040
mongos CZ-BRN-01 count = 336

=== KROK 2: VÝPADEK shard1-a ===
Container 1-nosqltechnologie-shard1-a-1 Stopped (3.39 s; celkový krok vč. heartbeat timeoutu 18.48 s)
NEW_PRIMARY=shard1-b:27017 term=6 old_node_unreachable_seen=true
  shard1-a:27017   state=(not reachable/healthy)  health=0 msg="Couldn't get a connection within the time limit"
  shard1-b:27017   state=PRIMARY                  health=1
  shard1-c:27017   state=SECONDARY                health=1
READ during outage (CZ-BRN-01 count) = 336
WRITE w:majority during outage ack=true id=6b3528c46a518b5a23c4cd09
COUNT right after insert (CZ-BRN-01) = 337
CLEANUP deleteCount=1, count=336

=== KROK 3: OBNOVA shard1-a ===
Container 1-nosqltechnologie-shard1-a-1 Started (zotavení na lag 0.000 s za 4.66 s)
RECOVERED_ZERO_LAG=true term=6
  shard1-a:27017   state=SECONDARY  health=1 lag=0.000s
  shard1-b:27017   state=PRIMARY    health=1 lag=0.000s
  shard1-c:27017   state=SECONDARY  health=1 lag=0.000s
Final measurements count via mongos = 15120
```

**Vysvětlení:**

Příkaz docker compose stop simuluje náhlý výpadek původního PRIMARY (shard1-a, term 5). Zbylé
dva uzly (shard1-b a shard1-c) tvoří většinu (2 z 3 = kvórum), takže automaticky zvolily
shard1-b jako nového PRIMARY (term 6) a pokračovaly v obsluze čtení i většinových zápisů.
Po znovuspuštění se shard1-a připojil jako SECONDARY, synchronizoval oplog (včetně vloženého
a smazaného testovacího dokumentu) a dorovnal lag na 0,000 s. (Původní uzel nepřevzal roli
PRIMARY okamžitě zpět – zůstává SECONDARY, aby se předešlo zbytečným re-elekcím.)

**Interpretace:**

Tříuzlová replikační sada splňuje vysokou dostupnost (HA) při výpadku 1 uzlu na shard – aplikace
připojená přes mongos nezaznamenala ztrátu dat ani přerušení zápisů s w: "majority".
Co by se stalo při výpadku 2 ze 3 uzlů téhož shardu? Zbývající jediný uzel by ztratil většinu
(kvórum vyžaduje 2 z 3 hlasů), proto by se musel přepnout do stavu read-only SECONDARY: zápisy
do shardu shard1rs by selhávaly (nelze zaručit CP konzistenci a hrozil by split-brain), zatímco
čtení by zůstalo dostupné pouze s readPreference "secondary"/"secondaryPreferred" a readConcern
"local" (zbytek dat na zdravých shard2rs a shard3rs by však zůstal normálně dostupný). Možnosti
řešení takové havárie: (1) obnova alespoň jednoho z vypadlých uzlů, (2) v krajní nouzi ruční
rs.reconfig(cfg, { force: true }) nad přeživším uzlem (s rizikem ztráty nepotvrzených dat),
nebo (3) preventivní rozšíření kritického shardu na 5uzlovou replikační sadu (tolerance výpadku
2 uzlů).

## Závěr

Cíl 1. části semestrální práce se podařilo splnit v plné hloubce: byl vybudován a naživo otestován plnohodnotný 14uzlový (20 služeb včetně init) **MongoDB `8.0.40` sharded cluster** nad reálnými otevřenými daty o kvalitě ovzduší ve střední Evropě. Nasazení funguje jedním příkazem, je plně idempotentní jak při opakovaném spuštění, tak při perzistentním restartu, a při celkové ustálené spotřebě **`2,94 GiB` RAM** běží bez problémů na běžném hostiteli s 16 GB RAM.

**Hlavní poznatky:**
- **Z dat:** prosincová smogová epizoda (15.–20. 12. 2026) a bezvětrné inverze prokazatelně zdvojnásobily pravděpodobnost překročení limitu PM2.5 (`38,0 %` vs. `16,9 %`); největší zátěž vykázaly dopravní a městské stanice v Polsku (`PL-KRK-01`: `39` alertů, max PM2.5 `192,4 µg/m³`).
- **Z provozu clusteru:** hashovaný shard key `{ station_code: "hashed" }` přinesl rovnoměrné rozdělení `measurements` na všechny 3 shardy (`28,88 % / 33,33 % / 37,77 %`) a plně selektivní targeted dotazy (`72 / 72` dokumentů na 1 shardu vs. `15 120 / 47` u scatter-gather); simulace výpadku `shard1-a` potvrdila automatickou volbu nového `PRIMARY` a bezvýpadkový zápis s `w: "majority"`, zatímco benchmark Dotazu 14 ukázal cenu silnější konzistence (`+73 %` latence zápisu).

**Kritické zhodnocení a možnosti dalšího rozvoje:**
- Hlavním limitem lokální podoby je běh na jediném hostiteli, absence TLS mezi uzly, jediný směrovač `mongos` a použití admin účtu v `compass-web`.
- V produkci by mělo smysl: (1) přidat TLS/mTLS certifikáty a druhou instanci `mongos`, (2) pro dlouhodobý sběr v řádu let přejít na složený shard key `{ station_code: "hashed", measured_at: 1 }` nebo nativní time-series kolekci s TTL archivací, (3) doplnit externí monitoring (`mongodb_exporter` + Prometheus/Grafana) a (4) automatizovat průběžné stahování z Open-Meteo API jako streamovací pipeline (což přirozeně navazuje na 2. část s Elastic Stackem).

## Prohlášení o použití AI

- **Použité nástroje (název a verze/model):** **Claude Code** (asistent pro návrh architektury, tvorbu skriptů, live testování a dokumentace) a **Google Gemini** (konzultace a návrh konceptu/formulací).
- **K čemu konkrétně byly použity:** návrh struktury `fetch_data.py`, `docker-compose.yml` a inicializačních/kontrolních skriptů (`scripts/`), příprava a spuštění analytického notebooku `data/analyza_dat.ipynb`, návrh a živé ověření 15 dotazů v `queries.txt`, tvorba SVG/PNG schématu architektury a stylizace/sestavení `HOWTO.md` a `README.md`. Veškeré výstupy dotazů, časy startů, spotřeba RAM a testy RBAC/validace/failoveru byly reálně spuštěny nad lokálním běžícím clusterem.
- **Co bylo nutné na výstupu opravit (kde se model mýlil):**
  1. **Volání `$shardedDataDistribution` a názvy polí:** v prvotním návrhu `init-db.js` a `check.js` bylo `$shardedDataDistribution` voláno nad aplikační databází místo `admin` DB a četla se pole `count`/`size` místo `numOwnedDocuments`/`ownedSizeBytes`. Opraveno před prvním startem.
  2. **Kolize read-only bind mountu `./data:/data:ro` v `init-cluster`:** první živý start selhal s `mkdirat .../data/configdb: read-only file system`, protože obraz `mongo:8.0.40` deklaruje `VOLUME /data/db /data/configdb`. Opraveno přesunutím mountu na `./data:/seed-data:ro`.
  3. **Chybné namapování volume u config serverů (`cfg-1..3`):** test perzistence po `docker compose down && up -d` odhalil `Time monotonicity violation` a prázdné `config.shards`. Příčinou bylo připojení `cfg1_data`–`cfg3_data` na `/data/db` místo `/data/configdb`, takže config servery zapisovaly do anonymního volume zahozeného při `down`, zatímco shardy si pamatovaly původní `topologyTime`. Opraveno změnou cílové cesty na `/data/configdb`.
  4. **Potlačený výstup a název atributu velikosti chunku v `check.js`:** při spuštění přes `mongosh --nodb --quiet` vrací `sh.status()` a `getShardDistribution()` objekty, takže bez `printjson(...)` zůstával výstup prázdný; navíc MongoDB 8.0 ukládá per-collection limit chunku do `maxChunkSizeBytes` (`1048576`), nikoli `chunkSize`. Opraveno v `check.js`.
  5. **Omezení `analyzeShardKey` (Dotaz 13):** výchozí volání nad `{ station_code: "hashed" }` skončilo chybou `Location4952606` (defaultní `analyzeShardKeyNumRanges=100` překračuje kardinalitu `45` stanic) – vyřešeno parametrem `readWriteDistribution: false`. U `{ measured_at: 1 }` narážel příkaz na existující sestupný index `{ measured_at: -1 }` (`BadValue`) i po přidání souběžného vzestupného indexu – vyřešeno dočasnou výměnou indexu a jeho obnovením po měření.
  6. **Načasování `rs.status()` při simulaci výpadku (Dotaz 15):** první běh přečetl `rs.status()` příliš brzy po `docker compose stop shard1-a` (před vypršením heartbeat timeoutu původní uzel stále ukazoval `health=1`). Druhý běh počkal na skutečný stav `(not reachable/healthy)` / `health=0` a poté ověřil návrat na `lag=0.000s`.
  7. **Escapování uvozovek v PowerShellu:** inline předávání kódu přes `mongosh --eval '...'` v PowerShellu 5.1 odstraňovalo vnitřní uvozovky (`SyntaxError`), proto byly testy předávány přes here-string na `stdin`.

## Zdroje

1. Abadi, D. J. (2012). *Consistency Tradeoffs in Modern Distributed Database System Design: CAP is Only Part of the Story*. Computer, 45(2), 37–42. https://doi.org/10.1109/MC.2012.33
2. Anthropic. *Claude Code* (AI vývojový nástroj). https://www.anthropic.com/claude-code
3. Docker Inc. *Docker Compose Specification a referenční dokumentace*. https://docs.docker.com/compose/
4. Google. *Gemini* (AI asistent pro návrh a konzultace). https://gemini.google.com/
5. Han, H. *MongoDB Compass Web (`haohanyang/compass-web`, verze `0.5.2`)*. GitHub / Docker Hub. https://github.com/haohanyang/compass-web
6. Matplotlib Development Team. *Matplotlib 3.11.2*. https://matplotlib.org/
7. MongoDB Inc. *MongoDB 8.0 Manual (Sharding, Replication, WiredTiger, Security, Schema Validation, `analyzeShardKey`, `configureCollectionBalancing`)*. https://www.mongodb.com/docs/v8.0/
8. MongoDB Inc. *Official Docker Image `mongo:8.0.40`*. Docker Hub. https://hub.docker.com/_/mongo
9. NumPy Developers. *NumPy 2.6.0*. https://numpy.org/
10. Open-Meteo. *Air Quality API a Historical Weather Archive API* (licence CC BY 4.0). https://open-meteo.com/en/docs/air-quality-api a https://open-meteo.com/en/docs/historical-weather-api
11. pandas Development Team. *pandas 3.1.2*. https://pandas.pydata.org/
12. Project Jupyter. *ipykernel 7.4.0, nbconvert 7.18.0, nbformat 5.11.1*. https://jupyter.org/
13. Waskom, M. *seaborn 0.13.2*. https://seaborn.pydata.org/
