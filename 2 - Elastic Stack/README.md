# 2. část – Elastic Stack

## Úvod

- **Téma semestrální práce:** Analýza **dopravních nehod v České republice (roky 2024–2025)** v kontextu denních meteorologických podmínek z **ČHMÚ** a oficiálních ročních okresních statistik z **ČSÚ** a **ČÚZK RÚIAN** (zcela jiné téma i datové zdroje než v 1. části s Open-Meteo).
- **Co se čtenář dozví:** Jak připravit a propojit tři heterogenní otevřené datové zdroje s 100% integritou referenčních klíčů, jak provést explorační analýzu v Pythonu, jak nasadit **Elastic Stack `9.5.9`** jedním příkazem přes Docker Compose (vč. 6 samostatných Logstash pipeline, 3 composable šablon s analyzérem `czech`, `geo_point` a `index.mode: "lookup"`), jak nastavit RBAC zabezpečení, interpretovat replikaci na jednom uzlu (`yellow`/`UNASSIGNED`), spouštět 7 pokročilých dotazů v **Query DSL** a **ES|QL** (včetně přímého 1:1 srovnání a zřetězeného 2× `LOOKUP JOIN`) a jak vytvořit i automaticky naimportovat propojený dashboard v Kibaně s 8 rozdílnými typy vizualizací.
- **Co není součástí práce a proč:**
  - **Víceuzlový Elasticsearch cluster a meziuzlové TLS (`transport.ssl`):** S ohledem na zadání (hostitel s `16 GB RAM`) běží jeden uzel `es01` (`discovery.type: single-node`). Chování replik je přesto názorně předvedeno přes `number_of_replicas: 1` u `cz_accidents` (stav `yellow` / `1 UNASSIGNED`).
  - **HTTPS na HTTP rozhraní jednoho uzlu:** Komunikace probíhá uvnitř lokální izolované sítě Docker (`elk-net`) s povinnou autentizací (`xpack.security.enabled: true`); nasazení certifikační autority by bez produkční domény pouze komplikovalo reprodukovatelný start.
  - **ILM (Index Lifecycle Management) a Data Streams:** Analyzovaný dataset představuje statický dvouletý snímek (`2024–2025`), nikoliv nepřetržitý tok provozních logů s rotací `hot/warm/cold/delete`.
  - **Snapshot/Restore do externího úložiště (např. S3/NFS):** Perzistenci mezi restarty zajišťují pojmenované Docker volumes `es01_data` a `logstash_data`; vzdálené zálohování je mimo rozsah cvičného prostředí.
  - **Elastic Agent / Fleet:** Pro deterministickou kontrolu nad parsováním 6 CSV souborů, ošetřením chybějících hodin i composable šablonami je použit klasický Logstash.
- **Verze Elastic Stacku:** Všechny tři komponenty (**Elasticsearch**, **Logstash**, **Kibana**) používají sjednocený explicitní tag **`9.5.9`** (spadá do povoleného rozsahu `9.2–9.5`, bez použití `latest`).

## Data

Podrobná explorační analýza všech 6 CSV souborů (3 kolekcí) včetně grafů, distribucí, kontrol zachování úvodních nul a návrhu datových typů je v spustitelném notebooku [data/analyza_dat.ipynb](data/analyza_dat.ipynb) (závislosti v [data/requirements.txt](data/requirements.txt)).

**Hlavní zjištění z analýzy dat:**

- **Rozsah a trend:** Deterministický 1:5 vzorek z Policie ČR obsahuje **`34 737` nehod** (`17 923` v roce 2024, `16 814` v roce 2025 → meziroční pokles o **`6,2 %`**) z celkových `173 679` nehod za oba roky.
- **Závažnost a škody:** **`24,01 %`** nehod (`8 342`) mělo následek na zdraví nebo životě (`165` usmrcených, `595` těžce a `9 605` lehce zraněných ve vzorku 1:5), celková hmotná škoda dosáhla **`3 278 737 600 Kč`** (průměr `94 387 Kč`, medián `40 000 Kč`, `Q95 = 330 000 Kč`, extrém `80 000 000 Kč`).
- **Chybějící hodnoty:** Pouze sloupec `accident_hour` v `accidents` obsahuje `5 511` prázdných hodnot (`15,86 %`, konkrétně `2 810` v roce 2024 a `2 701` v roce 2025), což přesně odpovídá původnímu kódu Policie ČR `24` (neznámá hodina, `hour_known = false`, typicky u nehod typu střet se zvěří či zaparkovaným vozidlem bez svědků). Kolekce `weather_daily` a `districts_stats` mají **`0` chybějících hodnot**.
- **Propojitelnost 100,00 %:** `accidents → weather_daily` přes `region_date` (`34 737 / 34 737`, reverzní pokrytí `9 432 / 10 234` krajských dnů = `92,16 %`), `accidents → districts_stats` přes `district_year` (`34 737 / 34 737`, reverzní pokrytí `154 / 154` = `100,00 %`), průnik `region_code` napříč všemi 3 kolekcemi **`14 / 14`**.
- **Věcné vzorce:** Hlavní příčinou je *Nesprávný způsob jízdy* (`65,10 %`), ale nejvyšší podíl zranění nastává při *Nedání přednosti v jízdě* (`54,15 %` odpoledne) a *Nepřiměřené rychlosti*. Zimní režim *Mráz a sníh* nese nejvyšší průměrnou škodu (`109,7 tis. Kč` na nehodu). U okresních statistik existuje výrazný kontrast mezi tranzitními okresy kolem Prahy a severních Čech (Benešov `168,3` nehod / 10 tis. obyv., nízký alkohol `3,12 %`) a jižní Moravou (Břeclav `12,25 %` alkoholu za 2 roky při `42,7` nehod / 10 tis. obyv.).

### Zdroje dat

Všechny zdroje jsou volně dostupné bez přihlašování a nemají žádný překryv s 1. částí projektu (Open-Meteo):

| Kolekce / Číselník | Poskytovatel | Přesná URL zdroje | Licence |
|---|---|---|---|
| `accidents_2024/2025.csv` | Policie ČR – Mapa dopravních nehod | `https://nehody.policie.gov.cz/api/v1/data/{YYYYMM}.pbf` *(měsíční Geobuf/PBF 2024-01 až 2025-12)* | Otevřená data ČR (Policie ČR) |
| `weather_daily_2024/2025.csv` | Český hydrometeorologický ústav (ČHMÚ) | `https://opendata.chmi.cz/meteorology/climate/historical/metadata/meta1.json` a `https://opendata.chmi.cz/meteorology/climate/historical_csv/data/daily/...` *(14 stanic = 1 za kraj)* | CC BY 4.0 |
| `districts_stats_2024/2025.csv` | Český statistický úřad (ČSÚ) – `KRI05`, `OBY01B` | `https://data.csu.gov.cz/opendata/sady/KRI05/distribuce/csv` a `https://data.csu.gov.cz/opendata/sady/OBY01B/distribuce/csv` | Otevřená data ČSÚ (neobsahuje autorská díla / CC) |
| Číselník názvů obcí ČR | ČSÚ – `UZ35H/polozky` | `https://data.csu.gov.cz/api/katalog/v1/dimenze/UZ35H/polozky` *(6 258 obcí, 0 fallbacků)* | Otevřená data ČSÚ |
| Číselník okresů ČR (`UI_OKRES.zip`) | ČÚZK – RÚIAN | `https://services.cuzk.gov.cz/sestavy/cis/UI_OKRES.zip` *(převod kódů `3100–3811` ↔ `CZ0100–CZ0806`)* | Otevřená data ČÚZK |

> **Poznámka k dostupnosti PČR:** Hlavní doména `policie.gov.cz` vracela v době sběru dat dočasný HTTP `503` (výpadek po kybernetickém útoku), proto byla oficiální data Policie ČR stažena z oficiálního funkčního portálu **Mapa dopravních nehod** (`nehody.policie.gov.cz`). Protože tento endpoint poskytuje měsíční soubory nehod bez samostatných tabulek chodců/vozidel, byly 2. a 3. kolekcí zvolena komplementární otevřená data ČHMÚ a ČSÚ.

### Formát dat

Výstupem jsou **6 čistých UTF-8 CSV souborů** (bez BOM, konce řádků LF, s hlavičkou), rozdělených do 3 logických kolekcí po 2 ročních souborech (celkem **`45 125` záznamů**):

| Soubor | Kolekce | Počet řádků | Sloupce | Velikost | Období |
|---|---|---:|---:|---:|---|
| `accidents_2024.csv` | `accidents` | `17 923` | `33` | `9,49 MB` (`9 955 272 B`) | `2024-01-01 – 2024-12-31` |
| `accidents_2025.csv` | `accidents` | `16 814` | `33` | `8,98 MB` (`9 421 001 B`) | `2025-01-01 – 2025-12-31` |
| `weather_daily_2024.csv` | `weather_daily` | `5 124` | `22` | `1,74 MB` (`1 821 976 B`) | `2024-01-01 – 2024-12-31` *(366 × 14)* |
| `weather_daily_2025.csv` | `weather_daily` | `5 110` | `22` | `1,73 MB` (`1 812 936 B`) | `2025-01-01 – 2025-12-31` *(365 × 14)* |
| `districts_stats_2024.csv` | `districts_stats` | `77` | `20` | `25,8 KB` (`26 408 B`) | `2024` |
| `districts_stats_2025.csv` | `districts_stats` | `77` | `20` | `25,8 KB` (`26 409 B`) | `2025` |

**Klíčová pole a integritní omezení:**

- Všechna ID a kódy jsou ukládány jako řetězce (`keyword`) kvůli zachování úvodních nul a pevné délky: `accident_id` (`14` znaků, `ACC-2024-00001`), `region_code` (`5` znaků, `CZ010`–`CZ080`), `district_code` (`6` znaků, `CZ0100`–`CZ0806`), `district_cis_code` (`4` znaky, `3100`–`3811`), `municipality_code` (`6` znaků), `cause_code` (`3` znaky), `accident_type_code` a `severity_code` (`1` znak).
- Unikátní primární a propojovací klíče: `accidents.accident_id` (`34 737` unikátních), `weather_daily.region_date` (`10 234` unikátních, formát `CZ010_2024-01-01`), `districts_stats.district_year` (`154` unikátních, formát `CZ0644_2025`).
- Souřadnice jsou v geografickém systému WGS84 (`latitude` `48,57–51,02`, `longitude` `12,17–18,86`).

### Provedené úpravy dat

Veškeré transformace jsou plně reprodukovatelné skriptem [data/prepare_data.py](data/prepare_data.py) (čistá standardní knihovna Pythonu 3.12, surové archivy nejsou ukládány do Gitu):

1. **Deterministické vzorkování 1:5:** Z `173 679` stažených nehod seřazených podle data a původního identifikátoru byl vybrán každý 5. záznam (`SAMPLE_STEP = 5` → `34 737` řádků), aby CSV zůstaly pod `10 MB` a import v Logstashi proběhl v řádu sekund na hostiteli s `16 GB RAM`.
2. **Překlad oficiálních číselníků do češtiny:** Přeloženy všechny 4 stupně závažnosti, 10 druhů nehody, 6 skupin příčin a **všech 66 oficiálních položek příčiny PČR (`p12`)** do polí `severity_category`, `accident_type`, `cause_group`, `cause_detail` a fulltextového shrnutí `accident_summary`.
3. **Prostorové a časové obohacení:** Přidány WGS84 souřadnice pro nehody, 14 krajských stanic ČHMÚ i centroidy 77 okresů (pro složení `geo_point` v Logstashi). Původní kód PČR `24` (neznámá hodina) byl převeden na prázdnou hodnotu `accident_hour` a příznak `hour_known = false`, aby se nevytvářel falešný špičkový bod o půlnoci.
4. **Odvozené kategorie a propojovací klíče:** Vytvořena pole `time_of_day` (`5` časových bloků), `season`, `weather_regime` (`7` režimů z teploty, srážek, sněhu a větru), `accidents_per_10k_inhabitants`, `alcohol_share_pct`, `risk_tier` a složené propojovací klíče `region_date` a `district_year` s ověřenou **100,00% propojitelností**.

## Konfigurace

Architekturu, datový tok i pořadí spouštění všech služeb zachycuje diagram níže (vektorová verze: [architektura.svg](architektura.svg)):

![Schéma architektury Elastic Stack 9.5.9](architektura.png)

- **Počet uzlů a verze:** Celý stack běží na sjednocené verzi **`9.5.9`** s **jedním uzlem Elasticsearch** (`es01`, `discovery.type: single-node`, název clusteru `cz-traffic-accidents`). Jeden uzel plně postačuje objemu `45 125` dokumentů (`~20,7 MB` indexů) a šetří paměť na hostiteli s `16 GB RAM`. V produkci by bylo nutné nasadit minimálně 3 master-eligible/datové uzly na oddělených hostitelích se zapnutým meziuzlovým TLS (`xpack.security.transport.ssl.enabled: true`) a HTTPS na port `9200`.

### Pipeline Logstashe

V [elk/logstash/config/pipelines.yml](elk/logstash/config/pipelines.yml) je registrováno **6 nezávislých pipeline** (každý CSV soubor má vlastní `.conf` soubor v `elk/logstash/pipeline/` a `pipeline.workers: 1`):

- `accidents_2024.conf`, `accidents_2025.conf` → index `cz_accidents` (`document_id => "%{accident_id}"`)
- `weather_daily_2024.conf`, `weather_daily_2025.conf` → index `cz_weather_daily` (`document_id => "%{region_date}"`)
- `districts_stats_2024.conf`, `districts_stats_2025.conf` → index `cz_districts_stats` (`document_id => "%{district_year}"`)

Klíčové vlastnosti zpracování:

- **Bezpečné čtení bez modifikace dat:** Složka `./data` je připojena jako read-only bind mount `./data:/usr/share/logstash/input_data:ro`. Vstup `file` používá `mode => "read"`, `file_completed_action => "log"` a ukládá `completed_*.log` i `sincedb_*` do pojmenovaného volume `logstash_data`.
- **Idempotence při restartu:** Kombinace `sincedb` ve volume a deterministického `document_id` zaručuje, že ani při opakovaném spuštění či smazání `sincedb` nevzniknou žádné duplicity.
- **Parsování a transformace:** Filtr `csv` (`separator => ","`, `skip_header => true`) vyjmenovává přesný seznam sloupců shodný s hlavičkou CSV. U `accidents` podmínka `if [hour_known] == "false" or ![accident_hour] or [accident_hour] == ""` odstraní prázdné pole `accident_hour` ještě před `mutate.convert` na `integer`. Všechny `date` filtry mají explicitní `timezone => "UTC"` (`@timestamp`, `accident_date`, `weather_date`). Ze souřadnic jsou složeny objekty `[location]`, `[station_location]` a `[district_centroid]` pro `geo_point` a nepotřebná metadata (`message`, `host`, `log`, `event`, `@version`, `path`) jsou odstraněna.
- **Output do Elasticsearch a šablony:** Každá pipeline připojuje plugin `elasticsearch` s vlastním uživatelem `${LOGSTASH_USER}` (nikdy `elastic`), `data_stream => false` a všemi povinnými volbami pro composable šablony:
  - `manage_template => true` – Logstash spravuje nahrání šablony před prvním zápisem dokumentů.
  - `template_api => "composable"` – vynutí moderní endpoint `/_index_template` (nikoli zastaralé legacy `/_template`).
  - `template => "/usr/share/logstash/template/<nazev>.json"` – cesta k JSON definici připojené `:ro`.
  - `template_name => "<nazev>"` – název composable šablony (`cz_accidents`, `cz_weather_daily`, `cz_districts_stats`).
  - `template_overwrite => true` – zajišťuje idempotentní aktualizaci definice při případné úpravě mapování.
- **Monitorovací API:** V [elk/logstash/config/logstash.yml](elk/logstash/config/logstash.yml) je nastaveno `api.http.host: "0.0.0.0"` (v Logstashi `9.5.9` náhrada za odstraněné `http.host`), díky čemuž healthcheck kontroluje port `9600`.

### Composable šablony a mapování indexů

Všechny 3 index šablony ve složce `elk/logstash/template/` jsou výhradně **composable index templates** (`_index_template`, `priority: 500`, bez legacy `_template` – `GET /_template/cz_*` vrací HTTP `404`):

| Šablona / Index | Režim a shardy/repliky | Klíčová mapování typů |
|---|---|---|
| [cz_accidents.json](elk/logstash/template/cz_accidents.json) → `cz_accidents` | standardní, `1P / 1R` (`yellow`) | `keyword` (ID, kódy, kategorie, `region_date`, `district_year`), `text` s `analyzer: "czech"` + `.keyword` (`municipality_name`, `cause_detail`, `accident_summary`), `date` (`@timestamp`, `accident_datetime`, `accident_date`), `geo_point` (`location`), `long` (`damage_czk`), `integer` (počty osob, `year`, `month`, `accident_hour`), `float` (souřadnice), `boolean` (`is_weekend`, `hour_known`) |
| [cz_weather_daily.json](elk/logstash/template/cz_weather_daily.json) → `cz_weather_daily` | **`index.mode: "lookup"`**, `1P / 0R` (`green`) | `keyword` (`region_date`, `season`, `region_code`, `station_wsi`, `weather_regime`), `text` + `.keyword` (`czech`: `station_name`, `weather_summary`), `date` (`@timestamp`, `weather_date`), `geo_point` (`station_location`), `float` (teploty, srážky, sníh, vítr, nadmořská výška), `boolean` (`is_frost_day`, `has_snow_cover`) |
| [cz_districts_stats.json](elk/logstash/template/cz_districts_stats.json) → `cz_districts_stats` | **`index.mode: "lookup"`**, `1P / 0R` (`green`) | `keyword` (`district_year`, kódy, názvy, `risk_tier`), `text` + `.keyword` (`czech`: `district_profile`), `date` (`@timestamp`), `geo_point` (`district_centroid`), `integer` (populace, oficiální počty nehod a zraněných), `float` (škoda v tis. Kč, `accidents_per_10k_inhabitants`, `alcohol_share_pct`) |

Režim `index.mode: "lookup"` je nutný pro přímé použití indexů na pravé straně operátoru **`LOOKUP JOIN`** v **ES|QL** (Dotaz 7 i vizualizace č. 3 v Kibaně Lens). Živým testem v Elasticsearch `9.5.9` bylo ověřeno, že nad lookup indexy zároveň bez problémů fungují i klasické Query DSL dotazy (Dotaz 5) a Kibana Data Views.

### Zabezpečení

- V [elk/elasticsearch/config/elasticsearch.yml](elk/elasticsearch/config/elasticsearch.yml) je povinně zapnuto **`xpack.security.enabled: true`**.
- Skript [elk/setup/setup.sh](elk/setup/setup.sh) po náběhu `es01` idempotentně nastaví heslo vestavěného účtu `kibana_system` (z `.env`), vytvoří roli **`logstash_accidents_writer`** s minimálními právy (cluster: `monitor`, `manage_index_templates`; indexy výhradně `cz_accidents`, `cz_weather_daily`, `cz_districts_stats` s právy `create_index`, `create`, `index`, `write`, `read`, `view_index_metadata`) a založí uživatele `${LOGSTASH_USER}` (`logstash_writer`).
- V [elk/kibana/config/kibana.yml](elk/kibana/config/kibana.yml) se Kibana připojuje přes `kibana_system` a všechny 3 šifrovací klíče (`XPACK_*_ENCRYPTIONKEY`) načítá z `.env`.
- **Ověření oprávnění (live testy):**
  - Pokus o zápis uživatelem `logstash_writer` do cizího indexu (`POST /forbidden_test/_doc`) → HTTP **`403`** (`security_exception`).
  - Požadavek bez přihlašovacích údajů → HTTP **`401`** (`Unauthorized`).
- V celém repozitáři nejsou žádná hesla ani klíče natvrdo; `.env` je vyloučen v [../.gitignore](../.gitignore).

### Kontrola rozložení dat

U všech 3 indexů je nastaveno **`number_of_shards: 1`**, protože největší index (`cz_accidents`) má pouze `16,9 MB` – rozdělování na více primárních shardů by na jednom uzlu nepřineslo žádný výkonnostní přínos, pouze režii paměti a agregací. U `cz_accidents` je záměrně ponecháno **`number_of_replicas: 1`** pro demonstraci alokace replik na jednom uzlu; lookup indexy mají `number_of_replicas: 0` (na jednom uzlu jsou tak `green`).

**Skutečný výstup `GET /_cat/indices/cz_*?v&s=index`:**

```text
health status index              uuid                   pri rep docs.count docs.deleted store.size pri.store.size dataset.size
yellow open   cz_accidents       Fh5Ggh5TTSSquX7Nfq5YYQ   1   1      34737            0     16.9mb         16.9mb       16.9mb
green  open   cz_districts_stats u2FyMnoURgeFoMZv87VoWw   1   0        154            0    128.6kb        128.6kb      128.6kb
green  open   cz_weather_daily   -_VdgCVLT2a8IzvG4u4uoQ   1   0      10234            0      3.7mb          3.7mb        3.7mb
```

**Skutečný výstup `GET /_cat/shards/cz_*?v&s=index,shard,prirep`:**

```text
index              shard prirep state       docs   store dataset ip         node
cz_accidents       0     p      STARTED    34737  16.9mb  16.9mb 172.19.0.2 es01
cz_accidents       0     r      UNASSIGNED                                  
cz_districts_stats 0     p      STARTED      154 128.6kb 128.6kb 172.19.0.2 es01
cz_weather_daily   0     p      STARTED    10234   3.7mb   3.7mb 172.19.0.2 es01
```

**Skutečný výstup `GET /_cat/allocation?v`:**

```text
shards shards.undesired write_load.forecast disk.indices.forecast disk.indices disk.used disk.avail disk.total disk.percent host       ip         node       node.role
    56                0                 0.0                25.9mb       25.9mb   106.6gb    900.2gb   1006.8gb           10 172.19.0.2 172.19.0.2 es01       cdfhilmrstw
     1                                                                                                                                            UNASSIGNED 
```

**Interpretace stavu `yellow`:** Všech `56` aktivních primárních shardů (3 naše indexy + interní systémové indexy Kibany/Security) je `STARTED` na `es01` (všechna data jsou plně dostupná pro čtení i zápis). Jediný nepřidělený shard (`UNASSIGNED`) je replika `cz_accidents` (`0 r`), protože Elasticsearch **nikdy neumístí primární shard a jeho repliku na tentýž uzel** (replikou na stejném uzlu by nedosáhl odolnosti proti výpadku). Pro změnu stavu clusteru na **`green`** existují přesně dvě cesty:

1. **Produkční varianta:** přidat alespoň **druhý datový uzel Elasticsearch** se zapnutým meziuzlovým TLS (`xpack.security.transport.ssl.enabled: true`) – Elasticsearch repliku automaticky přidělí na druhý uzel.
2. **Jednouzlová varianta:** snížit počet replik u `cz_accidents` na `0` příkazem `PUT /cz_accidents/_settings { "index": { "number_of_replicas": 0 } }` (a stejně upravit composable šablonu).

### Popis docker-compose.yml

Soubor [docker-compose.yml](docker-compose.yml) používá moderní Compose Specification (bez zastaralého atributu `version`).

#### Služby

| Služba | Obraz a verze | Účel v architektuře |
|---|---|---|
| `es01` | `docker.elastic.co/elasticsearch/elasticsearch:9.5.9` | Jednouzlový Elasticsearch (`cluster.name: cz-traffic-accidents`), úložiště indexů, REST API a ES\|QL engine |
| `setup` | `docker.elastic.co/elasticsearch/elasticsearch:9.5.9` | Jednorázová init služba (`restart: "no"`): nastaví heslo `kibana_system`, roli/uživatele Logstashe a nahraje 3 composable šablony |
| `logstash` | `docker.elastic.co/logstash/logstash:9.5.9` | ETL procesor spouštějící 6 paralelních CSV pipeline (PČR, ČHMÚ, ČSÚ) pod vlastním RBAC účtem |
| `kibana` | `docker.elastic.co/kibana/kibana:9.5.9` | Webové rozhraní (Dashboards, Lens, Maps, Dev Tools) připojené jako `kibana_system` |
| `kibana-init` | `docker.elastic.co/elasticsearch/elasticsearch:9.5.9` | Jednorázová init služba (`restart: "no"`): automaticky a idempotentně naimportuje `results/dashboard.ndjson` do Kibany |

#### Porty

- **Zveřejněné na hostitele:** `${ES_PORT:-9200}:9200` (REST API Elasticsearch) a `${KIBANA_PORT:-5601}:5601` (webové rozhraní Kibana).
- **Pouze uvnitř sítě `elk-net`:** monitorovací API Logstashe (`9600`), případný Beats vstup (`5044`) a meziuzlová komunikace Elasticsearch (`9300`, u jednoho uzlu nevyužita).

#### Volumes

- **Pojmenované volumes (přežijí `docker compose down`, smažou se až při `down -v`):**
  - `es01_data` → `/usr/share/elasticsearch/data` (všechny indexy, Lucene segmenty, metadata šablon i bezpečnostní konfigurace/uživatelé).
  - `logstash_data` → `/usr/share/logstash/data` (`sincedb_*` a `completed_*.log` pro každé z 6 CSV).
- **Read-only bind mounty (`:ro`):**
  - `./elk/elasticsearch/config/elasticsearch.yml` → konfigurace `es01`
  - `./elk/kibana/config/kibana.yml` → konfigurace Kibany
  - `./elk/logstash/config/logstash.yml`, `pipelines.yml`, `./elk/logstash/pipeline`, `./elk/logstash/template` → konfigurace, pipeline a šablony Logstashe
  - `./data` → `/usr/share/logstash/input_data:ro` (6 zdrojových CSV chráněných před zápisem)
  - `./elk/setup` → inicializační skripty pro `setup` a `kibana-init`
  - `./results` → `/results:ro` (zdroj `dashboard.ndjson` pro `kibana-init`)

#### Proměnné prostředí

Konfigurace je řízena ze souboru `.env` (šablona [.env.example](.env.example)), žádné heslo ani šifrovací klíč nejsou v `docker-compose.yml` ani ve skriptech natvrdo:

- **Verze a porty:** `ELASTIC_VERSION` (`9.5.9`), `ES_PORT` (`9200`), `KIBANA_PORT` (`5601`).
- **Autentizace (hodnoty pouze v `.env`):** `ELASTIC_PASSWORD`, `KIBANA_SYSTEM_PASSWORD` (předána Kibaně jako `ELASTICSEARCH_PASSWORD`), `LOGSTASH_USER` (`logstash_writer`), `LOGSTASH_PASSWORD`.
- **Šifrovací klíče Kibany (≥ 32 znaků, hodnoty pouze v `.env`):** `KIBANA_ENCRYPTION_KEY`, `KIBANA_SECURITY_ENCRYPTION_KEY`, `KIBANA_REPORTING_ENCRYPTION_KEY`.
- **Paměť a JVM haldy:** `ES_JAVA_OPTS`, `LS_JAVA_OPTS`, `ES_MEM_LIMIT`, `LS_MEM_LIMIT`, `KIBANA_MEM_LIMIT`.

#### Sítě

Všechny služby sdílejí jedinou uživatelskou bridge síť **`elk-net`**, ve které se navzájem adresují přes vestavěný Docker DNS podle názvů služeb (`http://es01:9200`, `http://kibana:5601`).

#### Závislosti a pořadí startu

Žádná služba nepoužívá pevné `sleep` mezi kontejnery; start je řízen přes `depends_on` a healthchecky:

- `setup` čeká na `es01: service_healthy`
- `logstash` a `kibana` čekají na `es01: service_healthy` **a zároveň** `setup: service_completed_successfully`
- `kibana-init` čeká na `kibana: service_healthy`

| Služba | Příkaz healthchecku | `interval` | `timeout` | `retries` | `start_period` |
|---|---|---:|---:|---:|---:|
| `es01` | `curl -fsS -u "elastic:${ELASTIC_PASSWORD}" http://localhost:9200/_cluster/health \| grep -Eq '"status":"(green\|yellow)"'` | `10s` | `5s` | `18` | `30s` |
| `logstash` | `curl -fsS http://localhost:9600/_node/stats/pipelines >/dev/null \|\| exit 1` | `15s` | `5s` | `12` | `40s` |
| `kibana` | `curl -fsS http://localhost:5601/api/status \| grep -q '"level":"available"' \|\| exit 1` | `15s` | `5s` | `16` | `45s` |

#### Inicializační skripty

1. **[elk/setup/setup.sh](elk/setup/setup.sh)** (služba `setup`, LF konce řádků): idempotentně ověří dostupnost ES, přes `POST /_security/user/kibana_system/_password` nastaví heslo `kibana_system`, přes `PUT /_security/role/logstash_accidents_writer` založí/aktualizuje omezenou roli, přes `PUT /_security/user/${LOGSTASH_USER}` založí/aktualizuje uživatele Logstashe a přes `PUT /_index_template/<nazev>` nahraje všechny 3 composable šablony ještě před spuštěním Logstashe. Opakované spuštění vše bezpečně přepíše stejnými hodnotami bez poškození indexů.
2. **[elk/setup/kibana-init.sh](elk/setup/kibana-init.sh)** (služba `kibana-init`, LF konce řádků): projde soubory `*.ndjson` v `/results` a přes `POST /api/saved_objects/_import?overwrite=true` s hlavičkou `kbn-xsrf: true` naimportuje všech `12` uložených objektů ([results/dashboard.ndjson](results/dashboard.ndjson)). Pokud by žádný NDJSON neexistoval, korektně skončí s kódem `0`. Opakovaný běh objekty pouze idempotentně přepíše (`"successCount":12,"success":true,"warnings":[]`).

#### Omezení prostředků

Paměťové limity a JVM haldy jsou navrženy tak, aby celý stack pohodlně běžel na hostiteli s `16 GB RAM` (součet `mem_limit` běhových kontejnerů = **`4,75 GiB`**, reálná ustálená spotřeba po čistém startu **`~3,53 GiB`**):

- `es01`: `ES_JAVA_OPTS=-Xms1g -Xmx1g`, `mem_limit: 2g` (polovina ponechána pro Lucene OS filesystem cache a off-heap)
- `logstash`: `LS_JAVA_OPTS=-Xms512m -Xmx512m`, `mem_limit: 1280m`
- `kibana`: `mem_limit: 1536m` (Node.js proces bez JVM)
- `setup` a `kibana-init`: `mem_limit: 128m` (krátkodobé `bash` + `curl` kontejnery)

## Dotazy

Kompletní spustitelná sada 7 dotazů ve formátu konzole Dev Tools (Query DSL i ES|QL) je uložena v souboru [elk/queries/queries.txt](elk/queries/queries.txt). Níže je uveden jejich přesný přepis včetně skutečných výstupů z živého Elasticsearch `9.5.9` (Dotaz 6 srovnává 1:1 stejný výpočet v ES|QL a Query DSL, Dotaz 7 demonstruje zřetězený 2× `LOOKUP JOIN` napříč všemi 3 indexy).

### Dotaz 1 (Query DSL – bool/filter, must_not, range, geo_distance, sort + agregace)

```text
# ==================================================================
# Dotaz 1 (Query DSL – bool/filter, must_not, range, geo_distance, sort + agregace)
# ==================================================================
# Zadání:
#   Najdi těžké a smrtelné nehody (nebo nehody se škodou alespoň 200 000 Kč
#   a zároveň se zraněním) v roce 2025 v okruhu 50 km od centra Prahy
#   [50.0880, 14.4208], ale mimo samotné Hlavní město Praha (region_code CZ010).
#   Vrať top 5 nehod seřazených podle damage_czk a total_casualties sestupně
#   (jen vybraná pole _source) a spočítej agregaci počtu nehod, celkové
#   a průměrné škody a počtu zraněných/usmrcených podle okresu.
#
# Vysvětlení:
#   Celý dotaz běží ve filter kontextu (bool.filter a bool.must_not), takže
#   Elasticsearch nepočítá zbytečné BM25 skóre a může cachovat bitsety filtrů.
#   Prostorové omezení geo_distance využívá mapované geo_point pole location
#   složené v Logstashi z latitude/longitude. Vnořený bool.should s
#   minimum_should_match: 1 realizuje logické OR mezi závažnými nehodami
#   (severity_code 1 nebo 2) a drahými nehodami se zraněním. Pole _source
#   omezuje velikost vrácených dokumentů a sort používá číselná pole damage_czk
#   (long) a total_casualties (integer). Přidružená terms agregace nad
#   district_name (keyword) s podagregacemi sum a avg běží nad všemi 156
#   nalezenými nehodami (nikoliv jen nad top 5 vrácenými dokumenty).
#
# Interpretace:
#   V prstenci do 50 km kolem Prahy (mimo CZ010) došlo v roce 2025 ve vzorku
#   1:5 k přesně 156 nehodám splňujícím přísná kritéria (odpovídá cca 780
#   reálným událostem). Největší jednotlivá škoda dosáhla 6 750 000 Kč u obce
#   Rudná (Praha-západ, nepřiměřená rychlost, 2 zranění, 10. 8. 2025), následovaná
#   nehodami v Nové Vsi (Mělník, 2 780 000 Kč, 4 zranění) a Skorkově (Mladá
#   Boleslav, 2 070 000 Kč). Podle celkového počtu závažných/drahých událostí
#   dominuje Praha-východ (37 nehod, škoda 13,78 mil. Kč, 56 zraněných/usmrcených)
#   před Kladnem (24) a Prahou-západ (17, ovšem s vysokou průměrnou škodou
#   687 tis. Kč vlivem nehod na dálničních tazích D5/D6/D0).

GET /cz_accidents/_search
{
  "track_total_hits": true,
  "size": 5,
  "_source": [
    "accident_id",
    "accident_date",
    "district_name",
    "municipality_name",
    "severity_category",
    "total_casualties",
    "damage_czk",
    "cause_group",
    "cause_detail",
    "location"
  ],
  "query": {
    "bool": {
      "filter": [
        {
          "term": {
            "year": 2025
          }
        },
        {
          "geo_distance": {
            "distance": "50km",
            "location": {
              "lat": 50.088,
              "lon": 14.4208
            }
          }
        },
        {
          "bool": {
            "should": [
              {
                "terms": {
                  "severity_code": [
                    "1",
                    "2"
                  ]
                }
              },
              {
                "bool": {
                  "filter": [
                    {
                      "range": {
                        "damage_czk": {
                          "gte": 200000
                        }
                      }
                    },
                    {
                      "range": {
                        "total_casualties": {
                          "gte": 1
                        }
                      }
                    }
                  ]
                }
              }
            ],
            "minimum_should_match": 1
          }
        }
      ],
      "must_not": [
        {
          "term": {
            "region_code": "CZ010"
          }
        }
      ]
    }
  },
  "sort": [
    {
      "damage_czk": "desc"
    },
    {
      "total_casualties": "desc"
    }
  ],
  "aggs": {
    "by_district": {
      "terms": {
        "field": "district_name",
        "size": 15
      },
      "aggs": {
        "total_damage_czk": {
          "sum": {
            "field": "damage_czk"
          }
        },
        "avg_damage_czk": {
          "avg": {
            "field": "damage_czk"
          }
        },
        "total_casualties": {
          "sum": {
            "field": "total_casualties"
          }
        }
      }
    }
  }
}

# Výstup (zkrácen pouze seznam okresů na prvních 10 z 13, took=19 ms):
# {
#   "took": 19,
#   "hits": {
#     "total": {
#       "value": 156,
#       "relation": "eq"
#     },
#     "hits": [
#       {
#         "_index": "cz_accidents",
#         "_id": "ACC-2025-09853",
#         "_score": null,
#         "_source": {
#           "accident_id": "ACC-2025-09853",
#           "damage_czk": 6750000,
#           "cause_detail": "nepřizpůsobení rychlosti dopravně technickému stavu vozovky (zatáčka, klesání, stoupání, šířka vozovky apod.)",
#           "total_casualties": 2,
#           "severity_category": "Těžké zranění",
#           "cause_group": "Nepřiměřená rychlost jízdy",
#           "location": {
#             "lon": 14.223276,
#             "lat": 50.042941
#           },
#           "municipality_name": "Rudná",
#           "accident_date": "2025-08-10T00:00:00.000Z",
#           "district_name": "Praha-západ"
#         },
#         "sort": [
#           6750000,
#           2
#         ]
#       },
#       {
#         "_index": "cz_accidents",
#         "_id": "ACC-2025-08065",
#         "_score": null,
#         "_source": {
#           "accident_id": "ACC-2025-08065",
#           "damage_czk": 2780000,
#           "cause_detail": "řidič se plně nevěnoval řízení vozidla",
#           "total_casualties": 4,
#           "severity_category": "Těžké zranění",
#           "cause_group": "Nesprávný způsob jízdy",
#           "location": {
#             "lon": 14.306036,
#             "lat": 50.306468
#           },
#           "municipality_name": "Nová Ves",
#           "accident_date": "2025-07-01T00:00:00.000Z",
#           "district_name": "Mělník"
#         },
#         "sort": [
#           2780000,
#           4
#         ]
#       },
#       {
#         "_index": "cz_accidents",
#         "_id": "ACC-2025-15778",
#         "_score": null,
#         "_source": {
#           "accident_id": "ACC-2025-15778",
#           "damage_czk": 2070000,
#           "cause_detail": "řidič se plně nevěnoval řízení vozidla",
#           "total_casualties": 1,
#           "severity_category": "Lehké zranění",
#           "cause_group": "Nesprávný způsob jízdy",
#           "location": {
#             "lon": 14.701012,
#             "lat": 50.212021
#           },
#           "municipality_name": "Skorkov",
#           "accident_date": "2025-12-08T00:00:00.000Z",
#           "district_name": "Mladá Boleslav"
#         },
#         "sort": [
#           2070000,
#           1
#         ]
#       },
#       {
#         "_index": "cz_accidents",
#         "_id": "ACC-2025-00148",
#         "_score": null,
#         "_source": {
#           "accident_id": "ACC-2025-00148",
#           "damage_czk": 2000000,
#           "cause_detail": "nepřizpůsobení rychlosti stavu vozovky (náledí, výtluky, bláto, mokrý povrch apod.)",
#           "total_casualties": 5,
#           "severity_category": "Těžké zranění",
#           "cause_group": "Nepřiměřená rychlost jízdy",
#           "location": {
#             "lon": 15.070024,
#             "lat": 50.183091
#           },
#           "municipality_name": "Nymburk",
#           "accident_date": "2025-01-04T00:00:00.000Z",
#           "district_name": "Nymburk"
#         },
#         "sort": [
#           2000000,
#           5
#         ]
#       },
#       {
#         "_index": "cz_accidents",
#         "_id": "ACC-2025-10410",
#         "_score": null,
#         "_source": {
#           "accident_id": "ACC-2025-10410",
#           "damage_czk": 2000000,
#           "cause_detail": "nepřizpůsobení rychlosti intenzitě (hustotě) provozu",
#           "total_casualties": 1,
#           "severity_category": "Lehké zranění",
#           "cause_group": "Nepřiměřená rychlost jízdy",
#           "location": {
#             "lon": 14.26327,
#             "lat": 50.048599
#           },
#           "municipality_name": "Chrášťany",
#           "accident_date": "2025-08-20T00:00:00.000Z",
#           "district_name": "Praha-západ"
#         },
#         "sort": [
#           2000000,
#           1
#         ]
#       }
#     ]
#   },
#   "aggregations": {
#     "by_district": {
#       "buckets": [
#         {
#           "key": "Praha-východ",
#           "doc_count": 37,
#           "total_damage_czk": {
#             "value": 13784000.0
#           },
#           "avg_damage_czk": {
#             "value": 372540.54054054053
#           },
#           "total_casualties": {
#             "value": 56.0
#           }
#         },
#         {
#           "key": "Kladno",
#           "doc_count": 24,
#           "total_damage_czk": {
#             "value": 8198000.0
#           },
#           "avg_damage_czk": {
#             "value": 341583.3333333333
#           },
#           "total_casualties": {
#             "value": 35.0
#           }
#         },
#         {
#           "key": "Praha-západ",
#           "doc_count": 17,
#           "total_damage_czk": {
#             "value": 11686000.0
#           },
#           "avg_damage_czk": {
#             "value": 687411.7647058824
#           },
#           "total_casualties": {
#             "value": 27.0
#           }
#         },
#         {
#           "key": "Benešov",
#           "doc_count": 16,
#           "total_damage_czk": {
#             "value": 4024000.0
#           },
#           "avg_damage_czk": {
#             "value": 251500.0
#           },
#           "total_casualties": {
#             "value": 21.0
#           }
#         },
#         {
#           "key": "Mělník",
#           "doc_count": 14,
#           "total_damage_czk": {
#             "value": 8404000.0
#           },
#           "avg_damage_czk": {
#             "value": 600285.7142857143
#           },
#           "total_casualties": {
#             "value": 30.0
#           }
#         },
#         {
#           "key": "Mladá Boleslav",
#           "doc_count": 10,
#           "total_damage_czk": {
#             "value": 4470000.0
#           },
#           "avg_damage_czk": {
#             "value": 447000.0
#           },
#           "total_casualties": {
#             "value": 14.0
#           }
#         },
#         {
#           "key": "Nymburk",
#           "doc_count": 9,
#           "total_damage_czk": {
#             "value": 6280000.0
#           },
#           "avg_damage_czk": {
#             "value": 697777.7777777778
#           },
#           "total_casualties": {
#             "value": 18.0
#           }
#         },
#         {
#           "key": "Beroun",
#           "doc_count": 7,
#           "total_damage_czk": {
#             "value": 2152000.0
#           },
#           "avg_damage_czk": {
#             "value": 307428.5714285714
#           },
#           "total_casualties": {
#             "value": 8.0
#           }
#         },
#         {
#           "key": "Příbram",
#           "doc_count": 7,
#           "total_damage_czk": {
#             "value": 3696000.0
#           },
#           "avg_damage_czk": {
#             "value": 528000.0
#           },
#           "total_casualties": {
#             "value": 10.0
#           }
#         },
#         {
#           "key": "Litoměřice",
#           "doc_count": 6,
#           "total_damage_czk": {
#             "value": 2610000.0
#           },
#           "avg_damage_czk": {
#             "value": 435000.0
#           },
#           "total_casualties": {
#             "value": 8.0
#           }
#         }
#       ],
#       "_note": "zobrazeno 10 z 13 okresů (úplný součet je nad všemi 156 nehodami)"
#     }
#   }
# }
```

### Dotaz 2 (Query DSL – fulltext match s fuzziness: "AUTO", wildcard + agregace)

```text
# ==================================================================
# Dotaz 2 (Query DSL – fulltext match s fuzziness: "AUTO", wildcard + agregace)
# ==================================================================
# Zadání:
#   Vyhledej nehody podle příčiny s překlepem v českém textu – hledané slovo
#   "rychlsoť" (překlep ze slova "rychlost") nad polem cause_detail s českým
#   analyzérem – a omez výsledek přes wildcard na obce obsahující " nad "
#   (např. Ústí nad Labem, Jablonec nad Nisou). Vrať celkový počet, 3 ukázkové
#   dokumenty a agregaci top 10 obcí s průměrnou škodou, počtem zraněných
#   a usmrcených.
#
# Vysvětlení:
#   Pole cause_detail je mapováno jako text s vestavěným analyzérem czech
#   (lowercase + český stemmer), díky němuž Elasticsearch indexuje různé tvary
#   ("rychlost", "rychlosti") pod společný kořen "rychlost". Volba
#   fuzziness: "AUTO" povoluje pro slova delší než 5 znaků Levenshteinovu
#   vzdálenost až 2 (zde prohození dvou sousedních písmen a háček navíc:
#   "rychlsoť" -> "rychlost"). Kombinace přes bool.filter s wildcard nad
#   nemodifikovaným multifieldem municipality_name.keyword najde přesně všechny
#   názvy obcí se vzorem "* nad *" (bez tokenizace na jednotlivá slova).
#   Živé ověření potvrdilo, že jak přesné "rychlost", tak "rychlosti" i překlepy
#   "rychlsoť" a "ryclost" vracejí shodných 327 dokumentů.
#
# Interpretace:
#   Ve všech obcích se vzorem "* nad *" bylo za roky 2024–2025 zaznamenáno
#   327 nehod souvisejících s nepřiměřenou rychlostí (ve vzorku 1:5). Jasně
#   vede Ústí nad Labem (48 nehod, průměrná škoda 87,8 tis. Kč, 15 zraněných),
#   následované Jabloncem nad Nisou (12 nehod, 57,7 tis. Kč) a Hodkovicemi nad
#   Mohelkou (11 nehod). Zajímavý je vysoký průměr škod u tranzitních tahů:
#   Benátky nad Jizerou (D10, průměr 266,7 tis. Kč) a Brandýs nad Labem-Stará
#   Boleslav (260,6 tis. Kč). V celém výběru top 10 obcí nedošlo ve vzorku k
#   žádnému úmrtí (fatalities = 0).

GET /cz_accidents/_search
{
  "track_total_hits": true,
  "size": 3,
  "_source": [
    "accident_id",
    "accident_date",
    "municipality_name",
    "district_name",
    "cause_group",
    "cause_detail",
    "damage_czk",
    "total_casualties"
  ],
  "query": {
    "bool": {
      "must": [
        {
          "match": {
            "cause_detail": {
              "query": "rychlsoť",
              "fuzziness": "AUTO"
            }
          }
        }
      ],
      "filter": [
        {
          "wildcard": {
            "municipality_name.keyword": {
              "value": "* nad *"
            }
          }
        }
      ]
    }
  },
  "aggs": {
    "by_municipality": {
      "terms": {
        "field": "municipality_name.keyword",
        "size": 10
      },
      "aggs": {
        "avg_damage_czk": {
          "avg": {
            "field": "damage_czk"
          }
        },
        "total_casualties": {
          "sum": {
            "field": "total_casualties"
          }
        },
        "fatalities": {
          "sum": {
            "field": "fatalities"
          }
        }
      }
    }
  }
}

# Výstup (úplný odpovídající výstup z ES, took=10 ms):
# {
#   "took": 10,
#   "hits": {
#     "total": {
#       "value": 327,
#       "relation": "eq"
#     },
#     "hits": [
#       {
#         "_index": "cz_accidents",
#         "_id": "ACC-2025-16433",
#         "_score": 1.5957874,
#         "_source": {
#           "accident_id": "ACC-2025-16433",
#           "damage_czk": 370000,
#           "cause_detail": "jiný druh nepřiměřené rychlosti",
#           "total_casualties": 0,
#           "cause_group": "Nepřiměřená rychlost jízdy",
#           "municipality_name": "Bílý Kostel nad Nisou",
#           "accident_date": "2025-12-21T00:00:00.000Z",
#           "district_name": "Liberec"
#         }
#       },
#       {
#         "_index": "cz_accidents",
#         "_id": "ACC-2025-13874",
#         "_score": 1.5957874,
#         "_source": {
#           "accident_id": "ACC-2025-13874",
#           "damage_czk": 51000,
#           "cause_detail": "jiný druh nepřiměřené rychlosti",
#           "total_casualties": 0,
#           "cause_group": "Nepřiměřená rychlost jízdy",
#           "municipality_name": "Cerekvice nad Loučnou",
#           "accident_date": "2025-10-29T00:00:00.000Z",
#           "district_name": "Svitavy"
#         }
#       },
#       {
#         "_index": "cz_accidents",
#         "_id": "ACC-2025-14928",
#         "_score": 1.5957874,
#         "_source": {
#           "accident_id": "ACC-2025-14928",
#           "damage_czk": 80000,
#           "cause_detail": "jiný druh nepřiměřené rychlosti",
#           "total_casualties": 0,
#           "cause_group": "Nepřiměřená rychlost jízdy",
#           "municipality_name": "Ústí nad Labem",
#           "accident_date": "2025-11-20T00:00:00.000Z",
#           "district_name": "Ústí nad Labem"
#         }
#       }
#     ]
#   },
#   "aggregations": {
#     "by_municipality": {
#       "doc_count_error_upper_bound": 0,
#       "sum_other_doc_count": 200,
#       "buckets": [
#         {
#           "key": "Ústí nad Labem",
#           "doc_count": 48,
#           "avg_damage_czk": {
#             "value": 87791.66666666667
#           },
#           "total_casualties": {
#             "value": 15.0
#           },
#           "fatalities": {
#             "value": 0.0
#           }
#         },
#         {
#           "key": "Jablonec nad Nisou",
#           "doc_count": 12,
#           "avg_damage_czk": {
#             "value": 57666.666666666664
#           },
#           "total_casualties": {
#             "value": 8.0
#           },
#           "fatalities": {
#             "value": 0.0
#           }
#         },
#         {
#           "key": "Hodkovice nad Mohelkou",
#           "doc_count": 11,
#           "avg_damage_czk": {
#             "value": 99636.36363636363
#           },
#           "total_casualties": {
#             "value": 3.0
#           },
#           "fatalities": {
#             "value": 0.0
#           }
#         },
#         {
#           "key": "Klášterec nad Ohří",
#           "doc_count": 10,
#           "avg_damage_czk": {
#             "value": 170700.0
#           },
#           "total_casualties": {
#             "value": 6.0
#           },
#           "fatalities": {
#             "value": 0.0
#           }
#         },
#         {
#           "key": "Brandýs nad Labem-Stará Boleslav",
#           "doc_count": 9,
#           "avg_damage_czk": {
#             "value": 260555.55555555556
#           },
#           "total_casualties": {
#             "value": 5.0
#           },
#           "fatalities": {
#             "value": 0.0
#           }
#         },
#         {
#           "key": "Bílý Kostel nad Nisou",
#           "doc_count": 8,
#           "avg_damage_czk": {
#             "value": 133375.0
#           },
#           "total_casualties": {
#             "value": 4.0
#           },
#           "fatalities": {
#             "value": 0.0
#           }
#         },
#         {
#           "key": "Lysá nad Labem",
#           "doc_count": 8,
#           "avg_damage_czk": {
#             "value": 132625.0
#           },
#           "total_casualties": {
#             "value": 3.0
#           },
#           "fatalities": {
#             "value": 0.0
#           }
#         },
#         {
#           "key": "Benátky nad Jizerou",
#           "doc_count": 7,
#           "avg_damage_czk": {
#             "value": 266714.28571428574
#           },
#           "total_casualties": {
#             "value": 5.0
#           },
#           "fatalities": {
#             "value": 0.0
#           }
#         },
#         {
#           "key": "Hrádek nad Nisou",
#           "doc_count": 7,
#           "avg_damage_czk": {
#             "value": 150714.2857142857
#           },
#           "total_casualties": {
#             "value": 5.0
#           },
#           "fatalities": {
#             "value": 0.0
#           }
#         },
#         {
#           "key": "Opatovice nad Labem",
#           "doc_count": 7,
#           "avg_damage_czk": {
#             "value": 43571.42857142857
#           },
#           "total_casualties": {
#             "value": 1.0
#           },
#           "fatalities": {
#             "value": 0.0
#           }
#         }
#       ]
#     }
#   }
# }
```

### Dotaz 3 (Query DSL – vnořené bucket agregace, percentiles, pipeline agregace)

```text
# ==================================================================
# Dotaz 3 (Query DSL – vnořené bucket agregace, percentiles, pipeline agregace)
# ==================================================================
# Zadání:
#   Pro nehody se známým časem (hour_known: true) zjisti, které kombinace
#   hlavní skupiny příčiny (cause_group) a denní doby (time_of_day) mají
#   nejvyšší podíl nehod se zraněním nebo úmrtím. V každé skupině vypočítej
#   50. a 95. percentil škody (damage_czk), podíl zranění/úmrtí přes
#   bucket_script, odfiltruj malé skupiny (< 100 nehod) přes bucket_selector
#   a seřaď výsledek uvnitř každé příčiny sestupně přes bucket_sort.
#
# Vysvětlení:
#   Dotaz používá dvouúrovňovou terms agregaci (cause_group -> time_of_day)
#   s velikostí size: 0 (vrací jen statistiky, ne dokumenty). Na úrovni každého
#   vnitřního bucketu běží metrická agregace percentiles (TDigest odhad p50 a p95,
#   vhodný pro silně pravostranně zešikmené škody) a sub-bucket filter počítající
#   nehody s total_casualties > 0. Nad výsledky poté pracují tři pipeline
#   agregace: bucket_script (výpočet procenta zranění v Painless skriptu),
#   bucket_selector (odstranění skupin s méně než 100 dokumenty) a bucket_sort
#   (seřazení vnořených bucketů podle vypočteného podílu sestupně).
#
# Interpretace:
#   Z 29 226 nehod se známou hodinou prošlo filtrem >= 100 dokumentů celkem
#   23 kombinací (příčina × denní doba). Absolutně nejrizikovější kombinací z
#   pohledu zranění je "Nedání přednosti v jízdě" v odpolední špičce (14–17 h):
#   54,15 % nehod končí zraněním nebo úmrtím (770 z 1 422), medián škody je
#   100 000 Kč a Q95 400 000 Kč. Těsně následuje stejná příčina večer (18–23 h:
#   51,72 %, Q95 až 535 000 Kč) a dopoledne (48,55 %). Na druhém místě mezi
#   skupinami stojí "Nepřiměřená rychlost jízdy" odpoledne (47,92 %, Q95
#   467 000 Kč; v ranní špičce Q95 až 550 000 Kč). Naopak u "Nesprávného
#   způsobu jízdy" je podíl zranění nejnižší (kolem 18–24 %), ale v noci (0–5 h)
#   roste medián škody ze ~34–39 tis. Kč na 60 000 Kč (Q95 na 400 000 Kč).

GET /cz_accidents/_search
{
  "track_total_hits": true,
  "size": 0,
  "query": {
    "bool": {
      "filter": [
        {
          "term": {
            "hour_known": true
          }
        }
      ]
    }
  },
  "aggs": {
    "by_cause_group": {
      "terms": {
        "field": "cause_group",
        "size": 10
      },
      "aggs": {
        "by_time_of_day": {
          "terms": {
            "field": "time_of_day",
            "size": 10
          },
          "aggs": {
            "with_injury": {
              "filter": {
                "range": {
                  "total_casualties": {
                    "gt": 0
                  }
                }
              }
            },
            "damage_percentiles": {
              "percentiles": {
                "field": "damage_czk",
                "percents": [
                  50,
                  95
                ]
              }
            },
            "injury_share_pct": {
              "bucket_script": {
                "buckets_path": {
                  "inj": "with_injury._count",
                  "tot": "_count"
                },
                "script": "Math.round((params.inj * 10000.0) / params.tot) / 100.0"
              }
            },
            "min_sample_filter": {
              "bucket_selector": {
                "buckets_path": {
                  "cnt": "_count"
                },
                "script": "params.cnt >= 100"
              }
            },
            "sort_by_injury_share": {
              "bucket_sort": {
                "sort": [
                  {
                    "injury_share_pct": {
                      "order": "desc"
                    }
                  }
                ]
              }
            }
          }
        }
      }
    }
  }
}

# Výstup (všech 23 kvalifikovaných bucketů s n >= 100, took=45 ms):
# {
#   "took": 45,
#   "hits": {
#     "total": {
#       "value": 29226,
#       "relation": "eq"
#     }
#   },
#   "aggregations": {
#     "by_cause_group": {
#       "buckets": [
#         {
#           "key": "Nesprávný způsob jízdy",
#           "doc_count": 17238,
#           "by_time_of_day": {
#             "buckets": [
#               {
#                 "key": "Odpolední špička (14–17)",
#                 "doc_count": 4929,
#                 "with_injury": {
#                   "doc_count": 1201
#                 },
#                 "injury_share_pct": {
#                   "value": 24.37
#                 },
#                 "damage_percentiles": {
#                   "values": {
#                     "50.0": 38624.44993712246,
#                     "95.0": 314016.54788615974
#                   }
#                 }
#               },
#               {
#                 "key": "Večer (18–23)",
#                 "doc_count": 3030,
#                 "with_injury": {
#                   "doc_count": 687
#                 },
#                 "injury_share_pct": {
#                   "value": 22.67
#                 },
#                 "damage_percentiles": {
#                   "values": {
#                     "50.0": 34003.80902715622,
#                     "95.0": 267624.0712412587
#                   }
#                 }
#               },
#               {
#                 "key": "Noc (0–5)",
#                 "doc_count": 1098,
#                 "with_injury": {
#                   "doc_count": 229
#                 },
#                 "injury_share_pct": {
#                   "value": 20.86
#                 },
#                 "damage_percentiles": {
#                   "values": {
#                     "50.0": 60000.0,
#                     "95.0": 400000.0
#                   }
#                 }
#               },
#               {
#                 "key": "Ranní špička (6–9)",
#                 "doc_count": 3416,
#                 "with_injury": {
#                   "doc_count": 674
#                 },
#                 "injury_share_pct": {
#                   "value": 19.73
#                 },
#                 "damage_percentiles": {
#                   "values": {
#                     "50.0": 40259.71080673365,
#                     "95.0": 326342.43552546727
#                   }
#                 }
#               },
#               {
#                 "key": "Dopoledne (10–13)",
#                 "doc_count": 4765,
#                 "with_injury": {
#                   "doc_count": 894
#                 },
#                 "injury_share_pct": {
#                   "value": 18.76
#                 },
#                 "damage_percentiles": {
#                   "values": {
#                     "50.0": 34915.61233018212,
#                     "95.0": 307056.5718485495
#                   }
#                 }
#               }
#             ]
#           }
#         },
#         {
#           "key": "Nepřiměřená rychlost jízdy",
#           "doc_count": 4760,
#           "by_time_of_day": {
#             "buckets": [
#               {
#                 "key": "Odpolední špička (14–17)",
#                 "doc_count": 1154,
#                 "with_injury": {
#                   "doc_count": 553
#                 },
#                 "injury_share_pct": {
#                   "value": 47.92
#                 },
#                 "damage_percentiles": {
#                   "values": {
#                     "50.0": 70000.0,
#                     "95.0": 466999.9999999982
#                   }
#                 }
#               },
#               {
#                 "key": "Dopoledne (10–13)",
#                 "doc_count": 905,
#                 "with_injury": {
#                   "doc_count": 391
#                 },
#                 "injury_share_pct": {
#                   "value": 43.2
#                 },
#                 "damage_percentiles": {
#                   "values": {
#                     "50.0": 80000.0,
#                     "95.0": 500000.0
#                   }
#                 }
#               },
#               {
#                 "key": "Večer (18–23)",
#                 "doc_count": 1207,
#                 "with_injury": {
#                   "doc_count": 473
#                 },
#                 "injury_share_pct": {
#                   "value": 39.19
#                 },
#                 "damage_percentiles": {
#                   "values": {
#                     "50.0": 75000.0,
#                     "95.0": 437000.00000000047
#                   }
#                 }
#               },
#               {
#                 "key": "Ranní špička (6–9)",
#                 "doc_count": 928,
#                 "with_injury": {
#                   "doc_count": 355
#                 },
#                 "injury_share_pct": {
#                   "value": 38.25
#                 },
#                 "damage_percentiles": {
#                   "values": {
#                     "50.0": 80000.0,
#                     "95.0": 550000.0
#                   }
#                 }
#               },
#               {
#                 "key": "Noc (0–5)",
#                 "doc_count": 566,
#                 "with_injury": {
#                   "doc_count": 186
#                 },
#                 "injury_share_pct": {
#                   "value": 32.86
#                 },
#                 "damage_percentiles": {
#                   "values": {
#                     "50.0": 70000.0,
#                     "95.0": 500000.0
#                   }
#                 }
#               }
#             ]
#           }
#         },
#         {
#           "key": "Nedání přednosti v jízdě",
#           "doc_count": 4342,
#           "by_time_of_day": {
#             "buckets": [
#               {
#                 "key": "Odpolední špička (14–17)",
#                 "doc_count": 1422,
#                 "with_injury": {
#                   "doc_count": 770
#                 },
#                 "injury_share_pct": {
#                   "value": 54.15
#                 },
#                 "damage_percentiles": {
#                   "values": {
#                     "50.0": 100000.0,
#                     "95.0": 400000.0
#                   }
#                 }
#               },
#               {
#                 "key": "Večer (18–23)",
#                 "doc_count": 611,
#                 "with_injury": {
#                   "doc_count": 316
#                 },
#                 "injury_share_pct": {
#                   "value": 51.72
#                 },
#                 "damage_percentiles": {
#                   "values": {
#                     "50.0": 110000.0,
#                     "95.0": 535000.0
#                   }
#                 }
#               },
#               {
#                 "key": "Dopoledne (10–13)",
#                 "doc_count": 1135,
#                 "with_injury": {
#                   "doc_count": 551
#                 },
#                 "injury_share_pct": {
#                   "value": 48.55
#                 },
#                 "damage_percentiles": {
#                   "values": {
#                     "50.0": 110000.0,
#                     "95.0": 496499.99999999977
#                   }
#                 }
#               },
#               {
#                 "key": "Ranní špička (6–9)",
#                 "doc_count": 1006,
#                 "with_injury": {
#                   "doc_count": 487
#                 },
#                 "injury_share_pct": {
#                   "value": 48.41
#                 },
#                 "damage_percentiles": {
#                   "values": {
#                     "50.0": 100000.0,
#                     "95.0": 427500.0
#                   }
#                 }
#               },
#               {
#                 "key": "Noc (0–5)",
#                 "doc_count": 168,
#                 "with_injury": {
#                   "doc_count": 80
#                 },
#                 "injury_share_pct": {
#                   "value": 47.62
#                 },
#                 "damage_percentiles": {
#                   "values": {
#                     "50.0": 80000.0,
#                     "95.0": 450000.0
#                   }
#                 }
#               }
#             ]
#           }
#         },
#         {
#           "key": "Nezaviněná řidičem",
#           "doc_count": 2278,
#           "by_time_of_day": {
#             "buckets": [
#               {
#                 "key": "Dopoledne (10–13)",
#                 "doc_count": 243,
#                 "with_injury": {
#                   "doc_count": 66
#                 },
#                 "injury_share_pct": {
#                   "value": 27.16
#                 },
#                 "damage_percentiles": {
#                   "values": {
#                     "50.0": 25000.0,
#                     "95.0": 139499.99999999988
#                   }
#                 }
#               },
#               {
#                 "key": "Odpolední špička (14–17)",
#                 "doc_count": 378,
#                 "with_injury": {
#                   "doc_count": 70
#                 },
#                 "injury_share_pct": {
#                   "value": 18.52
#                 },
#                 "damage_percentiles": {
#                   "values": {
#                     "50.0": 30000.0,
#                     "95.0": 110000.0
#                   }
#                 }
#               },
#               {
#                 "key": "Ranní špička (6–9)",
#                 "doc_count": 389,
#                 "with_injury": {
#                   "doc_count": 39
#                 },
#                 "injury_share_pct": {
#                   "value": 10.03
#                 },
#                 "damage_percentiles": {
#                   "values": {
#                     "50.0": 35000.0,
#                     "95.0": 120000.0
#                   }
#                 }
#               },
#               {
#                 "key": "Večer (18–23)",
#                 "doc_count": 855,
#                 "with_injury": {
#                   "doc_count": 44
#                 },
#                 "injury_share_pct": {
#                   "value": 5.15
#                 },
#                 "damage_percentiles": {
#                   "values": {
#                     "50.0": 40000.0,
#                     "95.0": 150000.0
#                   }
#                 }
#               },
#               {
#                 "key": "Noc (0–5)",
#                 "doc_count": 413,
#                 "with_injury": {
#                   "doc_count": 19
#                 },
#                 "injury_share_pct": {
#                   "value": 4.6
#                 },
#                 "damage_percentiles": {
#                   "values": {
#                     "50.0": 35000.0,
#                     "95.0": 121999.99999999988
#                   }
#                 }
#               }
#             ]
#           }
#         },
#         {
#           "key": "Nesprávné předjíždění",
#           "doc_count": 486,
#           "by_time_of_day": {
#             "buckets": [
#               {
#                 "key": "Odpolední špička (14–17)",
#                 "doc_count": 173,
#                 "with_injury": {
#                   "doc_count": 67
#                 },
#                 "injury_share_pct": {
#                   "value": 38.73
#                 },
#                 "damage_percentiles": {
#                   "values": {
#                     "50.0": 70000.0,
#                     "95.0": 416000.0000000008
#                   }
#                 }
#               },
#               {
#                 "key": "Dopoledne (10–13)",
#                 "doc_count": 120,
#                 "with_injury": {
#                   "doc_count": 46
#                 },
#                 "injury_share_pct": {
#                   "value": 38.33
#                 },
#                 "damage_percentiles": {
#                   "values": {
#                     "50.0": 75500.0,
#                     "95.0": 320050.0
#                   }
#                 }
#               },
#               {
#                 "key": "Ranní špička (6–9)",
#                 "doc_count": 111,
#                 "with_injury": {
#                   "doc_count": 32
#                 },
#                 "injury_share_pct": {
#                   "value": 28.83
#                 },
#                 "damage_percentiles": {
#                   "values": {
#                     "50.0": 65000.0,
#                     "95.0": 315000.0
#                   }
#                 }
#               }
#             ]
#           }
#         },
#         {
#           "key": "Technická závada vozidla",
#           "doc_count": 122,
#           "by_time_of_day": {
#             "buckets": []
#           }
#         }
#       ]
#     }
#   }
# }
```

### Dotaz 4 (Query DSL – date_histogram + derivative, cumulative_sum, moving_fn)

```text
# ==================================================================
# Dotaz 4 (Query DSL – date_histogram + derivative, cumulative_sum, moving_fn)
# ==================================================================
# Zadání:
#   Vytvoř měsíční časovou řadu počtu nehod a celkové i průměrné hmotné škody
#   za celé období 2024–2025 (UTC). Doplň ji o meziměsíční změnu počtu nehod
#   (derivative), kumulativní součet nehod (cumulative_sum) a 3měsíční
#   klouzavý průměr (moving_fn).
#
# Vysvětlení:
#   Agregace date_histogram s calendar_interval: "month" a time_zone: "UTC"
#   rozdělí všech 34 737 dokumentů do 24 přesných kalendářních měsíců bez posunu
#   letního/zimního času. Nad tímto histogramem pracují tři pipeline agregace:
#   derivative vrací absolutní rozdíl oproti předchozímu měsíci (v prvním
#   bucketu proto není přítomna), cumulative_sum průběžně sčítá _count až do
#   celkových 34 737 a moving_fn počítá nevážený 3měsíční klouzavý průměr.
#   Parametr shift: 1 posouvá okno tak, aby byl aktuální měsíc zahrnut v průměru
#   (tj. průměr z [t-2, t-1, t]; v prvních dvou měsících z dosavadních 1–2 hodnot).
#
# Interpretace:
#   Časová řada jasně ukazuje sezónnost: minima počtu nehod nastávají v únoru
#   (2024-02: 1 165 nehod, 2025-02: 1 133 nehod – kratší měsíc i méně jízd),
#   maxima v září (2024-09: 1 651, 2025-09: 1 537) a na přelomu léta a podzimu.
#   Meziročně klesl počet nehod v 10 z 12 měsíců (kumulativně 17 923 v roce 2024
#   vs. 16 814 v roce 2025, tj. -6,2 % ve vzorku), ovšem průměrná škoda na
#   nehodu téměř ve všech měsících roku 2025 překonala rok 2024 (v říjnu–prosinci
#   2025 až 101–109 tis. Kč vs. ~90–92 tis. Kč o rok dříve). Výrazný březnový
#   extrém 2024-03 (celkem 195,24 mil. Kč, průměr 146 467 Kč) nezpůsobila sezóna,
#   nýbrž jediná mimořádná nehoda ACC-2024-03269 (16. 3. 2024, Lázně Bělohrad,
#   okres Jičín, škoda 80 000 000 Kč).

GET /cz_accidents/_search
{
  "track_total_hits": true,
  "size": 0,
  "aggs": {
    "by_month": {
      "date_histogram": {
        "field": "accident_datetime",
        "calendar_interval": "month",
        "format": "yyyy-MM",
        "time_zone": "UTC"
      },
      "aggs": {
        "total_damage_czk": {
          "sum": {
            "field": "damage_czk"
          }
        },
        "avg_damage_czk": {
          "avg": {
            "field": "damage_czk"
          }
        },
        "mom_accidents_diff": {
          "derivative": {
            "buckets_path": "_count"
          }
        },
        "cum_accidents": {
          "cumulative_sum": {
            "buckets_path": "_count"
          }
        },
        "ma3_accidents": {
          "moving_fn": {
            "buckets_path": "_count",
            "window": 3,
            "shift": 1,
            "script": "MovingFunctions.unweightedAvg(values)"
          }
        }
      }
    }
  }
}

# Výstup (všech 24 měsíců 2024-01 až 2025-12, took=4 ms):
# {
#   "took": 4,
#   "hits": {
#     "total": {
#       "value": 34737,
#       "relation": "eq"
#     }
#   },
#   "aggregations": {
#     "by_month": {
#       "buckets": [
#         {
#           "key_as_string": "2024-01",
#           "key": 1704067200000,
#           "doc_count": 1464,
#           "avg_damage_czk": {
#             "value": 88758.67486338798
#           },
#           "total_damage_czk": {
#             "value": 129942700.0
#           },
#           "cum_accidents": {
#             "value": 1464.0
#           },
#           "ma3_accidents": {
#             "value": 1464.0
#           }
#         },
#         {
#           "key_as_string": "2024-02",
#           "key": 1706745600000,
#           "doc_count": 1165,
#           "avg_damage_czk": {
#             "value": 84155.96566523606
#           },
#           "total_damage_czk": {
#             "value": 98041700.0
#           },
#           "mom_accidents_diff": {
#             "value": -299.0
#           },
#           "cum_accidents": {
#             "value": 2629.0
#           },
#           "ma3_accidents": {
#             "value": 1314.5
#           }
#         },
#         {
#           "key_as_string": "2024-03",
#           "key": 1709251200000,
#           "doc_count": 1333,
#           "avg_damage_czk": {
#             "value": 146466.61665416355
#           },
#           "total_damage_czk": {
#             "value": 195240000.0
#           },
#           "mom_accidents_diff": {
#             "value": 168.0
#           },
#           "cum_accidents": {
#             "value": 3962.0
#           },
#           "ma3_accidents": {
#             "value": 1320.6666666666667
#           }
#         },
#         {
#           "key_as_string": "2024-04",
#           "key": 1711929600000,
#           "doc_count": 1481,
#           "avg_damage_czk": {
#             "value": 83081.0263335584
#           },
#           "total_damage_czk": {
#             "value": 123043000.0
#           },
#           "mom_accidents_diff": {
#             "value": 148.0
#           },
#           "cum_accidents": {
#             "value": 5443.0
#           },
#           "ma3_accidents": {
#             "value": 1326.3333333333333
#           }
#         },
#         {
#           "key_as_string": "2024-05",
#           "key": 1714521600000,
#           "doc_count": 1627,
#           "avg_damage_czk": {
#             "value": 84630.30116779348
#           },
#           "total_damage_czk": {
#             "value": 137693500.0
#           },
#           "mom_accidents_diff": {
#             "value": 146.0
#           },
#           "cum_accidents": {
#             "value": 7070.0
#           },
#           "ma3_accidents": {
#             "value": 1480.3333333333333
#           }
#         },
#         {
#           "key_as_string": "2024-06",
#           "key": 1717200000000,
#           "doc_count": 1590,
#           "avg_damage_czk": {
#             "value": 88152.32704402515
#           },
#           "total_damage_czk": {
#             "value": 140162200.0
#           },
#           "mom_accidents_diff": {
#             "value": -37.0
#           },
#           "cum_accidents": {
#             "value": 8660.0
#           },
#           "ma3_accidents": {
#             "value": 1566.0
#           }
#         },
#         {
#           "key_as_string": "2024-07",
#           "key": 1719792000000,
#           "doc_count": 1622,
#           "avg_damage_czk": {
#             "value": 91119.85203452528
#           },
#           "total_damage_czk": {
#             "value": 147796400.0
#           },
#           "mom_accidents_diff": {
#             "value": 32.0
#           },
#           "cum_accidents": {
#             "value": 10282.0
#           },
#           "ma3_accidents": {
#             "value": 1613.0
#           }
#         },
#         {
#           "key_as_string": "2024-08",
#           "key": 1722470400000,
#           "doc_count": 1584,
#           "avg_damage_czk": {
#             "value": 86173.48484848485
#           },
#           "total_damage_czk": {
#             "value": 136498800.0
#           },
#           "mom_accidents_diff": {
#             "value": -38.0
#           },
#           "cum_accidents": {
#             "value": 11866.0
#           },
#           "ma3_accidents": {
#             "value": 1598.6666666666667
#           }
#         },
#         {
#           "key_as_string": "2024-09",
#           "key": 1725148800000,
#           "doc_count": 1651,
#           "avg_damage_czk": {
#             "value": 82232.889158086
#           },
#           "total_damage_czk": {
#             "value": 135766500.0
#           },
#           "mom_accidents_diff": {
#             "value": 67.0
#           },
#           "cum_accidents": {
#             "value": 13517.0
#           },
#           "ma3_accidents": {
#             "value": 1619.0
#           }
#         },
#         {
#           "key_as_string": "2024-10",
#           "key": 1727740800000,
#           "doc_count": 1613,
#           "avg_damage_czk": {
#             "value": 92089.5846249225
#           },
#           "total_damage_czk": {
#             "value": 148540500.0
#           },
#           "mom_accidents_diff": {
#             "value": -38.0
#           },
#           "cum_accidents": {
#             "value": 15130.0
#           },
#           "ma3_accidents": {
#             "value": 1616.0
#           }
#         },
#         {
#           "key_as_string": "2024-11",
#           "key": 1730419200000,
#           "doc_count": 1444,
#           "avg_damage_czk": {
#             "value": 90537.11911357341
#           },
#           "total_damage_czk": {
#             "value": 130735600.0
#           },
#           "mom_accidents_diff": {
#             "value": -169.0
#           },
#           "cum_accidents": {
#             "value": 16574.0
#           },
#           "ma3_accidents": {
#             "value": 1569.3333333333333
#           }
#         },
#         {
#           "key_as_string": "2024-12",
#           "key": 1733011200000,
#           "doc_count": 1349,
#           "avg_damage_czk": {
#             "value": 89631.94959229059
#           },
#           "total_damage_czk": {
#             "value": 120913500.0
#           },
#           "mom_accidents_diff": {
#             "value": -95.0
#           },
#           "cum_accidents": {
#             "value": 17923.0
#           },
#           "ma3_accidents": {
#             "value": 1468.6666666666667
#           }
#         },
#         {
#           "key_as_string": "2025-01",
#           "key": 1735689600000,
#           "doc_count": 1349,
#           "avg_damage_czk": {
#             "value": 94414.82579688658
#           },
#           "total_damage_czk": {
#             "value": 127365600.0
#           },
#           "mom_accidents_diff": {
#             "value": 0.0
#           },
#           "cum_accidents": {
#             "value": 19272.0
#           },
#           "ma3_accidents": {
#             "value": 1380.6666666666667
#           }
#         },
#         {
#           "key_as_string": "2025-02",
#           "key": 1738368000000,
#           "doc_count": 1133,
#           "avg_damage_czk": {
#             "value": 92057.81112091792
#           },
#           "total_damage_czk": {
#             "value": 104301500.0
#           },
#           "mom_accidents_diff": {
#             "value": -216.0
#           },
#           "cum_accidents": {
#             "value": 20405.0
#           },
#           "ma3_accidents": {
#             "value": 1277.0
#           }
#         },
#         {
#           "key_as_string": "2025-03",
#           "key": 1740787200000,
#           "doc_count": 1310,
#           "avg_damage_czk": {
#             "value": 89562.74809160305
#           },
#           "total_damage_czk": {
#             "value": 117327200.0
#           },
#           "mom_accidents_diff": {
#             "value": 177.0
#           },
#           "cum_accidents": {
#             "value": 21715.0
#           },
#           "ma3_accidents": {
#             "value": 1264.0
#           }
#         },
#         {
#           "key_as_string": "2025-04",
#           "key": 1743465600000,
#           "doc_count": 1309,
#           "avg_damage_czk": {
#             "value": 86414.89686783805
#           },
#           "total_damage_czk": {
#             "value": 113117100.0
#           },
#           "mom_accidents_diff": {
#             "value": -1.0
#           },
#           "cum_accidents": {
#             "value": 23024.0
#           },
#           "ma3_accidents": {
#             "value": 1250.6666666666667
#           }
#         },
#         {
#           "key_as_string": "2025-05",
#           "key": 1746057600000,
#           "doc_count": 1411,
#           "avg_damage_czk": {
#             "value": 92834.51452870305
#           },
#           "total_damage_czk": {
#             "value": 130989500.0
#           },
#           "mom_accidents_diff": {
#             "value": 102.0
#           },
#           "cum_accidents": {
#             "value": 24435.0
#           },
#           "ma3_accidents": {
#             "value": 1343.3333333333333
#           }
#         },
#         {
#           "key_as_string": "2025-06",
#           "key": 1748736000000,
#           "doc_count": 1527,
#           "avg_damage_czk": {
#             "value": 92605.23903077931
#           },
#           "total_damage_czk": {
#             "value": 141408200.0
#           },
#           "mom_accidents_diff": {
#             "value": 116.0
#           },
#           "cum_accidents": {
#             "value": 25962.0
#           },
#           "ma3_accidents": {
#             "value": 1415.6666666666667
#           }
#         },
#         {
#           "key_as_string": "2025-07",
#           "key": 1751328000000,
#           "doc_count": 1400,
#           "avg_damage_czk": {
#             "value": 98591.07142857143
#           },
#           "total_damage_czk": {
#             "value": 138027500.0
#           },
#           "mom_accidents_diff": {
#             "value": -127.0
#           },
#           "cum_accidents": {
#             "value": 27362.0
#           },
#           "ma3_accidents": {
#             "value": 1446.0
#           }
#         },
#         {
#           "key_as_string": "2025-08",
#           "key": 1754006400000,
#           "doc_count": 1505,
#           "avg_damage_czk": {
#             "value": 103306.11295681063
#           },
#           "total_damage_czk": {
#             "value": 155475700.0
#           },
#           "mom_accidents_diff": {
#             "value": 105.0
#           },
#           "cum_accidents": {
#             "value": 28867.0
#           },
#           "ma3_accidents": {
#             "value": 1477.3333333333333
#           }
#         },
#         {
#           "key_as_string": "2025-09",
#           "key": 1756684800000,
#           "doc_count": 1537,
#           "avg_damage_czk": {
#             "value": 99263.82563435263
#           },
#           "total_damage_czk": {
#             "value": 152568500.0
#           },
#           "mom_accidents_diff": {
#             "value": 32.0
#           },
#           "cum_accidents": {
#             "value": 30404.0
#           },
#           "ma3_accidents": {
#             "value": 1480.6666666666667
#           }
#         },
#         {
#           "key_as_string": "2025-10",
#           "key": 1759276800000,
#           "doc_count": 1522,
#           "avg_damage_czk": {
#             "value": 103424.44152431012
#           },
#           "total_damage_czk": {
#             "value": 157412000.0
#           },
#           "mom_accidents_diff": {
#             "value": -15.0
#           },
#           "cum_accidents": {
#             "value": 31926.0
#           },
#           "ma3_accidents": {
#             "value": 1521.3333333333333
#           }
#         },
#         {
#           "key_as_string": "2025-11",
#           "key": 1761955200000,
#           "doc_count": 1443,
#           "avg_damage_czk": {
#             "value": 109304.2273042273
#           },
#           "total_damage_czk": {
#             "value": 157726000.0
#           },
#           "mom_accidents_diff": {
#             "value": -79.0
#           },
#           "cum_accidents": {
#             "value": 33369.0
#           },
#           "ma3_accidents": {
#             "value": 1500.6666666666667
#           }
#         },
#         {
#           "key_as_string": "2025-12",
#           "key": 1764547200000,
#           "doc_count": 1368,
#           "avg_damage_czk": {
#             "value": 101348.24561403508
#           },
#           "total_damage_czk": {
#             "value": 138644400.0
#           },
#           "mom_accidents_diff": {
#             "value": -75.0
#           },
#           "cum_accidents": {
#             "value": 34737.0
#           },
#           "ma3_accidents": {
#             "value": 1444.3333333333333
#           }
#         }
#       ]
#     }
#   }
# }
```

### Dotaz 5 (Query DSL nad lookup indexem cz_districts_stats – range, stats, terms)

```text
# ==================================================================
# Dotaz 5 (Query DSL nad lookup indexem cz_districts_stats – range, stats, terms)
# ==================================================================
# Zadání:
#   Nad referenčním indexem cz_districts_stats (ČSÚ KRI05 + OBY01B, rok 2025,
#   okresy s alespoň 50 000 obyvateli) rozděl okresy do 4 pásem podle podílu
#   nehod pod vlivem alkoholu (<4 %, 4–7 %, 7–10 %, >=10 %). V každém pásmu
#   spočítej statistiku nehodovosti na 10 tis. obyvatel (stats), celkový počet
#   usmrcených (sum) a rozdělení podle risk_tier (terms). Zároveň vypiš top 5
#   okresů s nejvyšším podílem alkoholu.
#
# Vysvětlení:
#   Dotaz zároveň ověřuje, že index cz_districts_stats nastavený v režimu
#   index.mode: "lookup" plnohodnotně podporuje i standardní Query DSL _search,
#   číselné filtry a agregace. Filtr na population >= 50000 vyřadí pouze nejmenší
#   okres Jeseník (zbývá 76 ze 77 okresů). Agregace range využívá číselné pole
#   alcohol_share_pct (float) s polouzavřenými intervaly [from, to) a vnořená
#   stats agregace vrací v jednom průchodu min, max, avg, count i sum.
#
# Interpretace:
#   V datech se projevuje výrazný inverzní vztah mezi podílem alkoholu a celkovou
#   relativní nehodovostí okresu: okresy v pásmu alkoholu < 4 % (14 okresů) mají
#   průměrně 96,14 nehod / 10 tis. obyvatel (dominantně tranzitní a příměstské
#   okresy s hustým provozem, 82 usmrcených), pásmo 4–7 % (nejpočetnější, 43
#   okresů, 233 usmrcených) má průměr 81,60, pásmo 7–10 % (18 okresů, 100
#   usmrcených) klesá na 60,01 a jediný okres nad 10 % – Břeclav (13,27 % nehod
#   s alkoholem, 71 z 535 nehod, 6 usmrcených) – má jen 45,36 nehod / 10 tis.
#   obyvatel (risk_tier: Nízké riziko). V top 5 s nejvyšším podílem alkoholu jsou
#   3 jihomoravské okresy (Břeclav 13,27 %, Vyškov 9,77 %, Blansko 9,67 %)
#   doplněné o Klatovy (9,81 %) a Cheb (9,55 %).

GET /cz_districts_stats/_search
{
  "track_total_hits": true,
  "size": 5,
  "_source": [
    "district_year",
    "district_name",
    "region_name",
    "population",
    "official_accidents_total",
    "official_alcohol_accidents",
    "alcohol_share_pct",
    "accidents_per_10k_inhabitants",
    "official_fatalities",
    "risk_tier"
  ],
  "query": {
    "bool": {
      "filter": [
        {
          "term": {
            "year": 2025
          }
        },
        {
          "range": {
            "population": {
              "gte": 50000
            }
          }
        }
      ]
    }
  },
  "sort": [
    {
      "alcohol_share_pct": "desc"
    }
  ],
  "aggs": {
    "by_alcohol_band": {
      "range": {
        "field": "alcohol_share_pct",
        "ranges": [
          {
            "key": "< 4 %",
            "to": 4
          },
          {
            "key": "4–7 %",
            "from": 4,
            "to": 7
          },
          {
            "key": "7–10 %",
            "from": 7,
            "to": 10
          },
          {
            "key": ">= 10 %",
            "from": 10
          }
        ]
      },
      "aggs": {
        "rate_10k_stats": {
          "stats": {
            "field": "accidents_per_10k_inhabitants"
          }
        },
        "total_fatalities": {
          "sum": {
            "field": "official_fatalities"
          }
        },
        "by_risk_tier": {
          "terms": {
            "field": "risk_tier",
            "size": 5
          }
        }
      }
    }
  }
}

# Výstup (úplný výstup z ES, took=7 ms):
# {
#   "took": 7,
#   "hits": {
#     "total": {
#       "value": 76,
#       "relation": "eq"
#     },
#     "max_score": null,
#     "hits": [
#       {
#         "_index": "cz_districts_stats",
#         "_id": "CZ0644_2025",
#         "_score": null,
#         "_source": {
#           "official_accidents_total": 535,
#           "alcohol_share_pct": 13.27,
#           "population": 117941,
#           "official_fatalities": 6,
#           "risk_tier": "Nízké riziko (<70/10k)",
#           "accidents_per_10k_inhabitants": 45.36,
#           "district_year": "CZ0644_2025",
#           "official_alcohol_accidents": 71,
#           "district_name": "Břeclav",
#           "region_name": "Jihomoravský kraj"
#         },
#         "sort": [
#           13.27
#         ]
#       },
#       {
#         "_index": "cz_districts_stats",
#         "_id": "CZ0322_2025",
#         "_score": null,
#         "_source": {
#           "official_accidents_total": 591,
#           "alcohol_share_pct": 9.81,
#           "population": 86710,
#           "official_fatalities": 3,
#           "risk_tier": "Nízké riziko (<70/10k)",
#           "accidents_per_10k_inhabitants": 68.16,
#           "district_year": "CZ0322_2025",
#           "official_alcohol_accidents": 58,
#           "district_name": "Klatovy",
#           "region_name": "Plzeňský kraj"
#         },
#         "sort": [
#           9.81
#         ]
#       },
#       {
#         "_index": "cz_districts_stats",
#         "_id": "CZ0646_2025",
#         "_score": null,
#         "_source": {
#           "official_accidents_total": 399,
#           "alcohol_share_pct": 9.77,
#           "population": 95991,
#           "official_fatalities": 5,
#           "risk_tier": "Nízké riziko (<70/10k)",
#           "accidents_per_10k_inhabitants": 41.57,
#           "district_year": "CZ0646_2025",
#           "official_alcohol_accidents": 39,
#           "district_name": "Vyškov",
#           "region_name": "Jihomoravský kraj"
#         },
#         "sort": [
#           9.77
#         ]
#       },
#       {
#         "_index": "cz_districts_stats",
#         "_id": "CZ0641_2025",
#         "_score": null,
#         "_source": {
#           "official_accidents_total": 424,
#           "alcohol_share_pct": 9.67,
#           "population": 111052,
#           "official_fatalities": 4,
#           "risk_tier": "Nízké riziko (<70/10k)",
#           "accidents_per_10k_inhabitants": 38.18,
#           "district_year": "CZ0641_2025",
#           "official_alcohol_accidents": 41,
#           "district_name": "Blansko",
#           "region_name": "Jihomoravský kraj"
#         },
#         "sort": [
#           9.67
#         ]
#       },
#       {
#         "_index": "cz_districts_stats",
#         "_id": "CZ0411_2025",
#         "_score": null,
#         "_source": {
#           "official_accidents_total": 691,
#           "alcohol_share_pct": 9.55,
#           "population": 93534,
#           "official_fatalities": 4,
#           "risk_tier": "Střední riziko (70–90/10k)",
#           "accidents_per_10k_inhabitants": 73.88,
#           "district_year": "CZ0411_2025",
#           "official_alcohol_accidents": 66,
#           "district_name": "Cheb",
#           "region_name": "Karlovarský kraj"
#         },
#         "sort": [
#           9.55
#         ]
#       }
#     ]
#   },
#   "aggregations": {
#     "by_alcohol_band": {
#       "buckets": [
#         {
#           "key": "< 4 %",
#           "to": 4.0,
#           "doc_count": 14,
#           "total_fatalities": {
#             "value": 82.0
#           },
#           "by_risk_tier": {
#             "doc_count_error_upper_bound": 0,
#             "sum_other_doc_count": 0,
#             "buckets": [
#               {
#                 "key": "Zvýšené riziko (90–115/10k)",
#                 "doc_count": 6
#               },
#               {
#                 "key": "Střední riziko (70–90/10k)",
#                 "doc_count": 5
#               },
#               {
#                 "key": "Vysoké riziko (115+/10k)",
#                 "doc_count": 2
#               },
#               {
#                 "key": "Nízké riziko (<70/10k)",
#                 "doc_count": 1
#               }
#             ]
#           },
#           "rate_10k_stats": {
#             "count": 14,
#             "min": 62.400001525878906,
#             "max": 145.5500030517578,
#             "avg": 96.14357212611607,
#             "sum": 1346.010009765625
#           }
#         },
#         {
#           "key": "4–7 %",
#           "from": 4.0,
#           "to": 7.0,
#           "doc_count": 43,
#           "total_fatalities": {
#             "value": 233.0
#           },
#           "by_risk_tier": {
#             "doc_count_error_upper_bound": 0,
#             "sum_other_doc_count": 0,
#             "buckets": [
#               {
#                 "key": "Střední riziko (70–90/10k)",
#                 "doc_count": 19
#               },
#               {
#                 "key": "Nízké riziko (<70/10k)",
#                 "doc_count": 13
#               },
#               {
#                 "key": "Zvýšené riziko (90–115/10k)",
#                 "doc_count": 10
#               },
#               {
#                 "key": "Vysoké riziko (115+/10k)",
#                 "doc_count": 1
#               }
#             ]
#           },
#           "rate_10k_stats": {
#             "count": 43,
#             "min": 45.13999938964844,
#             "max": 118.38999938964844,
#             "avg": 81.60302352905273,
#             "sum": 3508.9300117492676
#           }
#         },
#         {
#           "key": "7–10 %",
#           "from": 7.0,
#           "to": 10.0,
#           "doc_count": 18,
#           "total_fatalities": {
#             "value": 100.0
#           },
#           "by_risk_tier": {
#             "doc_count_error_upper_bound": 0,
#             "sum_other_doc_count": 0,
#             "buckets": [
#               {
#                 "key": "Nízké riziko (<70/10k)",
#                 "doc_count": 13
#               },
#               {
#                 "key": "Střední riziko (70–90/10k)",
#                 "doc_count": 4
#               },
#               {
#                 "key": "Zvýšené riziko (90–115/10k)",
#                 "doc_count": 1
#               }
#             ]
#           },
#           "rate_10k_stats": {
#             "count": 18,
#             "min": 37.11000061035156,
#             "max": 91.26000213623047,
#             "avg": 60.01333342658149,
#             "sum": 1080.2400016784668
#           }
#         },
#         {
#           "key": ">= 10 %",
#           "from": 10.0,
#           "doc_count": 1,
#           "total_fatalities": {
#             "value": 6.0
#           },
#           "by_risk_tier": {
#             "doc_count_error_upper_bound": 0,
#             "sum_other_doc_count": 0,
#             "buckets": [
#               {
#                 "key": "Nízké riziko (<70/10k)",
#                 "doc_count": 1
#               }
#             ]
#           },
#           "rate_10k_stats": {
#             "count": 1,
#             "min": 45.36000061035156,
#             "max": 45.36000061035156,
#             "avg": 45.36000061035156,
#             "sum": 45.36000061035156
#           }
#         }
#       ]
#     }
#   }
# }
```

### Dotaz 6 (ES|QL vs. ekvivalentní Query DSL – přímé 1:1 srovnání)

```text
# ==================================================================
# Dotaz 6 (ES|QL vs. ekvivalentní Query DSL – přímé 1:1 srovnání)
# ==================================================================
# Zadání:
#   Porovnej kraje ČR v roce 2025 (pouze nehody se známým časem hour_known == true):
#   vrať počet nehod, počet nehod se zraněním/úmrtím, procentuální podíl nehod
#   se zraněním/úmrtím a průměrnou hmotnou škodu, seřazeno sestupně podle podílu
#   zranění (a při shodě podle počtu nehod) – top 10 krajů. Zapiš dotaz nejdříve
#   v ES|QL a hned potom plně ekvivalentně v Query DSL a ověř 100% shodu hodnot.
#
# Vysvětlení (včetně srovnání ES|QL vs. Query DSL):
#   - 6A (ES|QL) vyjadřuje celou logiku lineárním řetězcem 7 příkazů (piped
#     syntaxe FROM -> WHERE -> EVAL -> STATS BY -> EVAL -> SORT -> KEEP -> LIMIT).
#     Vypočtený příznak has_injury vznikne přímo přes CASE(...) a procento se
#     počítá čitelným aritmetickým výrazem v EVAL bez nutnosti Painless skriptu.
#   - 6B (Query DSL) musí stejný výsledek skládat ze stromové struktury JSON
#     agregací (terms -> filter + avg + bucket_script + bucket_sort) – zápis má
#     70 řádků oproti 12 řádkům v ES|QL a vyžaduje znalost syntaxe buckets_path.
#   - Přímé ověření shody: obě varianty nad 14 113 vyfiltrovanými dokumenty vrátily
#     do posledního desetinného místa 100% IDENTICKÉ hodnoty pro všech 10 krajů.
#   - Výkon (took): Query DSL = 6 ms, ES|QL = 16 ms.
#     Na jednom uzlu a malém indexu (34 737 dok.) má klasická terms agregace
#     nižší režii plánovače; ES|QL ale nabízí výrazně lepší čitelnost, snadnější
#     přechod z SQL a funkce, které Query DSL vůbec neumí (např. LOOKUP JOIN v
#     Dotazu 7 nebo kombinování více sloupců ve WHERE/EVAL bez skriptů).
#
# Interpretace:
#   V roce 2025 jsou rozdíly mezi kraji propastné: v Jihomoravském kraji končí
#   zraněním nebo úmrtím více než polovina nehod se známou hodinou (56,79 %,
#   477 z 840), následují Jihočeský kraj (43,50 %), Vysočina (42,91 %, zároveň
#   nejvyšší průměrná škoda 127 639 Kč) a Zlínský kraj (40,49 %). Výrazně nižší
#   podíl mají hustě osídlené průmyslové kraje jako Moravskoslezský (28,22 %),
#   Olomoucký (27,89 %) a Liberecký kraj (27,60 %, nejnižší průměrná škoda v top
#   10: 74 206 Kč) – důvodem je odlišná metodika/struktura šetřených lehkých
#   městských škodných událostí a častější výjezdy k lehčím nehodám bez zranění.

# --- 6A: ES|QL ---
POST /_query?format=txt
{
  "query": "FROM cz_accidents\n| WHERE year == 2025 AND hour_known == true\n| EVAL has_injury = CASE(total_casualties > 0, 1, 0)\n| STATS\n    accidents = COUNT(*),\n    injury_accidents = SUM(has_injury),\n    avg_damage_czk = ROUND(AVG(damage_czk), 2)\n  BY region_name\n| EVAL injury_share_pct = ROUND(injury_accidents * 100.0 / accidents, 2)\n| SORT injury_share_pct DESC, accidents DESC\n| KEEP region_name, accidents, injury_accidents, injury_share_pct, avg_damage_czk\n| LIMIT 10"
}

# Výstup 6A (ES|QL, took=16 ms, documents_found=14113):
#     region_name     |   accidents   |injury_accidents|injury_share_pct|avg_damage_czk 
# --------------------+---------------+----------------+----------------+---------------
# Jihomoravský kraj   |840            |477             |56.79           |114960.71      
# Jihočeský kraj      |731            |318             |43.5            |94090.29       
# Kraj Vysočina       |592            |254             |42.91           |127638.51      
# Zlínský kraj        |531            |215             |40.49           |88399.25       
# Plzeňský kraj       |749            |279             |37.25           |111477.3       
# Pardubický kraj     |594            |198             |33.33           |97594.61       
# Karlovarský kraj    |385            |119             |30.91           |95179.22       
# Moravskoslezský kraj|1467           |414             |28.22           |101110.77      
# Olomoucký kraj      |907            |253             |27.89           |105376.07      
# Liberecký kraj      |761            |210             |27.6            |74206.44       

# --- 6B: Ekvivalentní Query DSL ---
GET /cz_accidents/_search
{
  "track_total_hits": true,
  "size": 0,
  "query": {
    "bool": {
      "filter": [
        {
          "term": {
            "year": 2025
          }
        },
        {
          "term": {
            "hour_known": true
          }
        }
      ]
    }
  },
  "aggs": {
    "by_region": {
      "terms": {
        "field": "region_name",
        "size": 20
      },
      "aggs": {
        "with_injury": {
          "filter": {
            "range": {
              "total_casualties": {
                "gt": 0
              }
            }
          }
        },
        "avg_damage_czk": {
          "avg": {
            "field": "damage_czk"
          }
        },
        "injury_share_pct": {
          "bucket_script": {
            "buckets_path": {
              "inj": "with_injury._count",
              "tot": "_count"
            },
            "script": "Math.round((params.inj * 10000.0) / params.tot) / 100.0"
          }
        },
        "top10": {
          "bucket_sort": {
            "sort": [
              {
                "injury_share_pct": {
                  "order": "desc"
                }
              },
              {
                "_count": {
                  "order": "desc"
                }
              }
            ],
            "size": 10
          }
        }
      }
    }
  }
}

# Výstup 6B (Query DSL, took=6 ms, 1:1 shoda s 6A = True):
# {
#   "took": 6,
#   "hits": {
#     "total": {
#       "value": 14113,
#       "relation": "eq"
#     }
#   },
#   "aggregations": {
#     "by_region": {
#       "doc_count_error_upper_bound": 0,
#       "sum_other_doc_count": 0,
#       "buckets": [
#         {
#           "key": "Jihomoravský kraj",
#           "doc_count": 840,
#           "with_injury": {
#             "doc_count": 477
#           },
#           "avg_damage_czk": {
#             "value": 114960.71428571429
#           },
#           "injury_share_pct": {
#             "value": 56.79
#           }
#         },
#         {
#           "key": "Jihočeský kraj",
#           "doc_count": 731,
#           "with_injury": {
#             "doc_count": 318
#           },
#           "avg_damage_czk": {
#             "value": 94090.28727770178
#           },
#           "injury_share_pct": {
#             "value": 43.5
#           }
#         },
#         {
#           "key": "Kraj Vysočina",
#           "doc_count": 592,
#           "with_injury": {
#             "doc_count": 254
#           },
#           "avg_damage_czk": {
#             "value": 127638.51351351352
#           },
#           "injury_share_pct": {
#             "value": 42.91
#           }
#         },
#         {
#           "key": "Zlínský kraj",
#           "doc_count": 531,
#           "with_injury": {
#             "doc_count": 215
#           },
#           "avg_damage_czk": {
#             "value": 88399.24670433145
#           },
#           "injury_share_pct": {
#             "value": 40.49
#           }
#         },
#         {
#           "key": "Plzeňský kraj",
#           "doc_count": 749,
#           "with_injury": {
#             "doc_count": 279
#           },
#           "avg_damage_czk": {
#             "value": 111477.30307076102
#           },
#           "injury_share_pct": {
#             "value": 37.25
#           }
#         },
#         {
#           "key": "Pardubický kraj",
#           "doc_count": 594,
#           "with_injury": {
#             "doc_count": 198
#           },
#           "avg_damage_czk": {
#             "value": 97594.6127946128
#           },
#           "injury_share_pct": {
#             "value": 33.33
#           }
#         },
#         {
#           "key": "Karlovarský kraj",
#           "doc_count": 385,
#           "with_injury": {
#             "doc_count": 119
#           },
#           "avg_damage_czk": {
#             "value": 95179.22077922078
#           },
#           "injury_share_pct": {
#             "value": 30.91
#           }
#         },
#         {
#           "key": "Moravskoslezský kraj",
#           "doc_count": 1467,
#           "with_injury": {
#             "doc_count": 414
#           },
#           "avg_damage_czk": {
#             "value": 101110.77027948193
#           },
#           "injury_share_pct": {
#             "value": 28.22
#           }
#         },
#         {
#           "key": "Olomoucký kraj",
#           "doc_count": 907,
#           "with_injury": {
#             "doc_count": 253
#           },
#           "avg_damage_czk": {
#             "value": 105376.0749724366
#           },
#           "injury_share_pct": {
#             "value": 27.89
#           }
#         },
#         {
#           "key": "Liberecký kraj",
#           "doc_count": 761,
#           "with_injury": {
#             "doc_count": 210
#           },
#           "avg_damage_czk": {
#             "value": 74206.43889618923
#           },
#           "injury_share_pct": {
#             "value": 27.6
#           }
#         }
#       ]
#     }
#   }
# }
```

### Dotaz 7 (ES|QL – zřetězený 2× LOOKUP JOIN přes všechny 3 kolekce)

```text
# ==================================================================
# Dotaz 7 (ES|QL – zřetězený 2× LOOKUP JOIN přes všechny 3 kolekce)
# ==================================================================
# Zadání:
#   Propoj v jediném ES|QL dotazu všechny tři nezávislé datové zdroje:
#   nehody Policie ČR (cz_accidents) s denním počasím ČHMÚ (cz_weather_daily
#   přes region_date) a s ročními okresními statistikami ČSÚ (cz_districts_stats
#   přes district_year). Pro kombinace weather_regime × risk_tier (s alespoň
#   100 nehodami) spočítej počet nehod, průměrnou škodu, podíl zranění/úmrtí,
#   průměrnou denní teplotu, průměrný podíl alkoholu a průměrnou nehodovost
#   na 10 tis. obyvatel, seřazeno sestupně podle průměrné škody (top 15).
#
# Vysvětlení:
#   Oba referenční indexy (cz_weather_daily i cz_districts_stats) jsou vytvořeny
#   v režimu index.mode: "lookup" s jedním primárním shardem, takže je ES|QL
#   v Elasticsearch 9.5.9 dokáže spojovat v reálném čase za běhu dotazu bez
#   jakékoliv denormalizace při importu. Před každým LOOKUP JOIN je explicitně
#   použit příkaz KEEP, aby se odstranily překrývající se sloupce (např. year,
#   region_code, region_name, district_name, @timestamp) a nedošlo ke kolizi
#   názvů nebo přepisování hodnot. Následné STATS agregačně spojí metriky ze
#   všech 3 zdrojů v jednom průchodu a WHERE accidents >= 100 odfiltruje řídké
#   kombinace. Tento typ relačního napojení tří indexů nelze v klasickém Query
#   DSL vůbec zapsat bez předchozího enrich pipeline / denormalizace dat.
#
# Interpretace:
#   Dotaz zpracoval všech 34 737 nehod se 100% napojením počasí i okresů za
#   189 ms a odhalil zajímavé interakce všech tří zdrojů. Nejvyšší průměrná
#   škoda vzniká za deště v okresech s nízkou celkovou nehodovostí (<70/10k:
#   150 647 Kč, 33,63 % zranění, vyšší alkohol 6,76 %) a při mrazu se sněhem
#   ve středně rizikových okresech (70–90/10k: 138 336 Kč, jen 15,29 % zranění
#   při průměrné teplotě -1,72 °C). Podobný zimní vzorec platí i u rizika náledí
#   (Mráz a srážky) ve zvýšeně rizikových okresech (111 095 Kč, pouze 16,18 %
#   zranění). Naopak nízkorizikové okresy vykazují v příznivém či větrném počasí
#   i při silném dešti stabilně vysoký podíl zranění (37,8–39,7 %) i alkoholu
#   (6,4–6,9 %), protože na venkovských tazích mimo velká města se méně hlásí
#   drobné parkovací škody bez zranění.

POST /_query?format=txt
{
  "query": "FROM cz_accidents\n| KEEP accident_id, region_date, district_year, damage_czk, total_casualties\n| LOOKUP JOIN cz_weather_daily ON region_date\n| KEEP accident_id, district_year, damage_czk, total_casualties, weather_regime, temp_avg_c\n| LOOKUP JOIN cz_districts_stats ON district_year\n| EVAL has_injury = CASE(total_casualties > 0, 1.0, 0.0)\n| STATS\n    accidents = COUNT(*),\n    avg_damage_czk = ROUND(AVG(damage_czk), 0),\n    injury_share_pct = ROUND(AVG(has_injury) * 100.0, 2),\n    avg_temp_c = ROUND(AVG(temp_avg_c), 2),\n    avg_alcohol_pct = ROUND(AVG(alcohol_share_pct), 2),\n    avg_rate_10k = ROUND(AVG(accidents_per_10k_inhabitants), 2)\n  BY weather_regime, risk_tier\n| WHERE accidents >= 100\n| SORT avg_damage_czk DESC\n| KEEP weather_regime, risk_tier, accidents, avg_damage_czk, injury_share_pct, avg_temp_c, avg_alcohol_pct, avg_rate_10k\n| LIMIT 15"
}

# Výstup (ES|QL, took=189 ms, documents_found=34737, vráceno 15 řádků):
#        weather_regime        |         risk_tier         |   accidents   |avg_damage_czk |injury_share_pct|  avg_temp_c   |avg_alcohol_pct| avg_rate_10k  
# -----------------------------+---------------------------+---------------+---------------+----------------+---------------+---------------+---------------
# Déšť                         |Nízké riziko (<70/10k)     |1335           |150647.0       |33.63           |13.61          |6.76           |58.27          
# Mráz a sníh                  |Střední riziko (70–90/10k) |641            |138336.0       |15.29           |-1.72          |4.86           |79.99          
# Mráz a srážky (riziko náledí)|Zvýšené riziko (90–115/10k)|241            |111095.0       |16.18           |1.11           |4.47           |101.25         
# Silný déšť                   |Střední riziko (70–90/10k) |556            |103278.0       |21.04           |14.89          |5.13           |80.35          
# Mráz a srážky (riziko náledí)|Střední riziko (70–90/10k) |420            |102395.0       |15.24           |1.28           |5.17           |80.79          
# Silný déšť                   |Nízké riziko (<70/10k)     |325            |101668.0       |38.46           |15.94          |6.73           |58.08          
# Suchý mráz                   |Střední riziko (70–90/10k) |1965           |99794.0        |18.63           |1.4            |4.98           |80.3           
# Sucho a příznivo             |Střední riziko (70–90/10k) |7432           |99281.0        |24.64           |13.85          |4.91           |80.52          
# Déšť                         |Střední riziko (70–90/10k) |2530           |94699.0        |21.62           |12.88          |4.93           |80.38          
# Sucho a příznivo             |Nízké riziko (<70/10k)     |4087           |94548.0        |37.83           |14.71          |6.9            |57.29          
# Větrno (sucho)               |Nízké riziko (<70/10k)     |237            |92861.0        |39.66           |11.31          |6.44           |55.93          
# Silný déšť                   |Zvýšené riziko (90–115/10k)|390            |91878.0        |20.51           |15.86          |4.52           |102.57         
# Mráz a srážky (riziko náledí)|Nízké riziko (<70/10k)     |215            |91019.0        |31.16           |1.61           |6.56           |57.76          
# Mráz a sníh                  |Zvýšené riziko (90–115/10k)|345            |88180.0        |13.91           |-1.21          |4.49           |102.75         
# Suchý mráz                   |Nízké riziko (<70/10k)     |1088           |87513.0        |29.69           |1.45           |6.68           |58.38
```

## Vizualizace

Exportovaný propojený dashboard ([results/dashboard.ndjson](results/dashboard.ndjson)), postup jeho sestavení ([results/HOWTO.md](results/HOWTO.md)) a detailní popis všech 8 vizualizací se samostatnými screenshoty jsou v souboru [results/README.md](results/README.md).

![Přehled propojeného dashboardu Dopravní nehody v ČR (2024–2025)](results/img/dashboard_overview.png)

| Č. | Název | Typ vizualizace (Lens / Maps) | Index | Obrázek |
|---|---|---|---|---|
| 1 | Nedání přednosti odpoledne a večer vede k nejvyššímu podílu zranění (54 %) | Heatmap (Lens) | `cz_accidents` | [results/img/viz_01_heatmapa.png](results/img/viz_01_heatmapa.png) |
| 2 | Meziroční pokles počtu nehod v roce 2025 se sezónními minimy v únoru a maximy v září | Line (Lens) | `cz_accidents` | [results/img/viz_02_carovy.png](results/img/viz_02_carovy.png) |
| 3 | Mráz a sníh přináší nejvyšší průměrnou škodu (109,7 tis. Kč), nejvíce nehod připadá na suché dny | Horizontal Bar – ES\|QL `LOOKUP JOIN` (Lens) | `cz_accidents` + `cz_weather_daily` | [results/img/viz_03_sloupcovy_esql.png](results/img/viz_03_sloupcovy_esql.png) |
| 4 | Sezónní střídání povětrnostních režimů ČHMÚ ve 14 krajích ČR (2024–2025) | Stacked Area (Lens) | `cz_weather_daily` | [results/img/viz_04_plosny.png](results/img/viz_04_plosny.png) |
| 5 | Středočeský kraj, Praha a Moravskoslezský kraj soustředí 40,5 % nehod, dominuje nesprávný způsob jízdy | Treemap (Lens) | `cz_accidents` | [results/img/viz_05_treemap.png](results/img/viz_05_treemap.png) |
| 6 | Tranzitní okresy (Benešov, Česká Lípa) vedou v nehodovosti, jižní Morava v podílu alkoholu | Data Table (Lens) | `cz_districts_stats` | [results/img/viz_06_tabulka.png](results/img/viz_06_tabulka.png) |
| 7 | Celkem 34 737 nehod (24,0 % se zraněním/úmrtím) a celková škoda 3,28 mld. Kč | Metric (Lens) | `cz_accidents` | [results/img/viz_07_metrika.png](results/img/viz_07_metrika.png) |
| 8 | Hustota nehod v ČR kopíruje aglomerace (Praha, Brno, Ostrava, Ústí) a hlavní dálniční tahy | Mapa – `ES_GEO_GRID` (Kibana Maps) | `cz_accidents` | [results/img/viz_08_mapa.png](results/img/viz_08_mapa.png) |

**Klíčové závěry z dashboardu:** Nejvíce nehod vzniká za sucha (`54,4 %`) a z nesprávného způsobu jízdy (`65,1 %`), ale největší podíl zranění nese nedání přednosti (`54,1 %` odpoledne) a nejvyšší průměrnou hmotnou škodu přináší mráz a sníh (`109,7 tis. Kč`). Meziročně počet nehod klesl o `6,2 %` a na okresní úrovni vyniká paradox tranzitních okresů (Benešov `168,3`/10 tis. obyv., nízký alkohol) oproti jižní Moravě (Břeclav `12,25 %` alkoholu při nízké celkové nehodovosti).

## Závěr

Řešení pokrývá celý analytický řetězec od stažení a čištění reálných otevřených dat tří českých institucí (Policie ČR, ČHMÚ, ČSÚ), přes důkladnou statistickou analýzu v Pythonu a plně automatizované idempotentní nasazení **Elastic Stacku `9.5.9`** se 6 Logstash pipeline, RBAC a composable šablonami, až po 7 netriviálních dotazů a propojený dashboard s 8 odlišnými vizualizacemi (včetně živého ES|QL `LOOKUP JOIN` v Lens a prostorové mapy).

- **Silné stránky:** 100,00% propojitelnost napříč 3 kolekcemi, nulové úniky hesel, výhradně composable šablony, korektní ošetření reálných datových anomálií (kód PČR `24`, půlnoc v CET), 1:1 ověřená shoda ES|QL a Query DSL a čisté nasazení jediným příkazem `docker compose up -d` včetně automatického importu dashboardu.
- **Kritické zhodnocení a omezení:** Nasazení běží na jediném uzlu bez meziuzlového TLS a HTTPS (odtud záměrný stav `yellow` u `cz_accidents`) a pracuje s deterministickým vzorkem 1:5 nehod bez detailních záznamů o vozidlech a chodcích, které nebyly v době dočasného výpadku `policie.gov.cz` přes `nehody.policie.gov.cz` dostupné.
- **Možnosti dalšího rozvoje:** Přidání druhého/třetího uzlu s TLS pro dosažení stavu `green` a vysoké dostupnosti, zavedení ILM a snapshot/restore záloh do S3-kompatibilního úložiště a rozšíření datasetu o tabulky chodců, následků a vozidel po plné obnově `policie.gov.cz`.

## Prohlášení o použití AI

- **Použité nástroje:** **Claude Code** (Anthropic) a **Google Gemini** (pro konzultace, návrh architektury a generování kódu/dokumentace).
- **K čemu konkrétně byly použity:** Pomoc s návrhem a implementací ETL skriptu `data/prepare_data.py`, exploračního notebooku `data/analyza_dat.ipynb`, konfigurací Docker Compose, Logstash pipeline, composable šablon a init skriptů (`setup.sh`, `kibana-init.sh`), formulace a živé ověření 7 dotazů v `elk/queries/queries.txt`, programové sestavení a odladění dashboardu v Kibaně `9.5.9`, návrh schématu `architektura.svg`/`png` a sestavení dokumentace `HOWTO.md` a `README.md`. Veškeré výstupy dotazů, časy, testy RBAC, screenshoty i čistý start stacku byly reálně spuštěny a ověřeny nad lokálním běžícím systémem.
- **Co bylo nutné na výstupu opravit (kde se model mýlil):**
  1. **Odstraněná volba `http.host` v Logstashi `9.5.9`:** Prvotní `logstash.yml` selhal s chybou `Setting "http.host" doesn't exist`; opraveno na `api.http.host: "0.0.0.0"`.
  2. **Chování `docker compose up -d --wait` v Docker Compose v5:** U jednorázových služeb s `restart: "no"` (`kibana-init`) vrací `--wait` exit code `1` i po jejich úspěšném skončení `exit 0`; ověřeno a zdokumentováno použití standardního `docker compose up -d`.
  3. **Změna schématu Kibana Maps `8.1+ / 9.5.9` (`viz-08-mapa`):** Obě vrstvy mapy původně skončily s `Unable to create layer` – inspekcí interních zdrojových kódů `@kbn/maps-plugin` a `@kbn/maps-ems-plugin` bylo nutné přejmenovat typy vrstev `VECTOR_TILE`/`VECTOR` na `EMS_VECTOR_TILE`/`GEOJSON_VECTOR`, změnit `lightModeDefault` na `road_map_desaturated_v9`, barevnou škálu z `YlOrRd` na `Yellow to Red` a odstranit zastaralé pole `bounds`.
  4. **Zahazované volby v `LensConfigBuilder.fromAPIFormat()`:** Interní API Kibany `9.5.9` tiše zahazovalo `size` u `terms` (výchozích `5`), `interval` u `date_histogram` (výchozích `7d`), filtry u metriky a u heatmapy nastavovalo `orderBy` na sloupec vzorce (`Invalid aggregation order path [-1]`) → parametry byly explicitně doplněny do `state`.
  5. **Nepodporovaný výraz `ifelse(...)` a CET přeliv půlnoci (`viz-02-carovy`):** Pokus o skrytí prázdných bodů přes `ifelse(count() == 0, null, count())` v Lens skončil chybou (`No results found`); jedna nehoda v `2025-12-31T23:00Z` se v CET překlápěla do ledna 2026 → vyřešeno agregací nad `accident_date` (24 úplných měsíců).
  6. **Ořez legendy, spojnice přes letní nuly a štítek metriky:** U `viz-04-plosny` přidáno `fittingFunction: "Zero"` a legenda přesunuta vpravo bez ořezu; u `viz-07-metrika` převedena škoda na `mld. Kč`, aby se nezkracoval štítek.
  7. **Oprava textového údaje o maximu zimních dnů v `results/README.md`:** Ruční kontrolou agregací v Elasticsearch opraveno maximum suchého mrazu a sněhu z ledna na **únor 2025** (`316` krajských dnů, z toho `88` se sněhem).
  8. **Drobné chyby skriptování a formátování:** Endpoint `POST /internal/security/login` je v Kibaně `9.5.9` zakázán (HTTP `400`), proto screenshotovací skript vyplňuje standardní React formulář `/login`; v komentáři Dotazu 6 byl opraven počet řádků (`34 vs 11` → `70 vs 12`) a u notebooku z `nbconvert` převedeny konce řádků z CRLF na LF.

## Zdroje

1. Anthropic. *Claude Code* (AI vývojový nástroj). https://www.anthropic.com/claude-code
2. Český hydrometeorologický ústav (ČHMÚ). *Otevřená data – denní meteorologická pozorování* (licence CC BY 4.0). https://opendata.chmi.cz/meteorology/climate/historical_csv/data/daily/
3. Český statistický úřad (ČSÚ). *Otevřená data – sady `KRI05`, `OBY01B` a dimenze obcí `UZ35H`*. https://data.csu.gov.cz/
4. Český úřad zeměměřický a katastrální (ČÚZK). *RÚIAN – číselník okresů `UI_OKRES.zip`*. https://services.cuzk.gov.cz/sestavy/cis/UI_OKRES.zip
5. Docker Inc. *Docker Compose Specification a referenční dokumentace*. https://docs.docker.com/compose/
6. Elastic N.V. *Elastic Stack `9.5.9` Documentation (Elasticsearch, Composable Index Templates, `index.mode: lookup`, ES|QL `LOOKUP JOIN`, Logstash, Kibana Lens a Maps)*. https://www.elastic.co/guide/
7. Google. *Gemini* (AI asistent pro návrh a konzultace). https://gemini.google.com/
8. Matplotlib Development Team. *Matplotlib 3.11.2*. https://matplotlib.org/
9. NumPy Developers. *NumPy 2.6.0*. https://numpy.org/
10. pandas Development Team. *pandas 3.1.2*. https://pandas.pydata.org/
11. Policie České republiky. *Mapa dopravních nehod (`nehody.policie.gov.cz` API v1)*. https://nehody.policie.gov.cz/
12. Project Jupyter. *ipykernel 7.4.0, nbconvert 7.18.0, nbformat 5.11.1*. https://jupyter.org/
13. Waskom, M. *seaborn 0.13.2*. https://seaborn.pydata.org/
