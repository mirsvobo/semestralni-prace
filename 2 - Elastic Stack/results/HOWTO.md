# Tvorba vizualizací

Tento dokument popisuje postup přípravy datových pohledů (*Data Views*), tvorby všech 8 vizualizací a propojeného dashboardu v Kibaně `9.5.9`, důvod použití editoru **Maps** u prostorové vrstvy, nastavení uloženého časového okna a exportu/automatického importu do souboru [dashboard.ndjson](dashboard.ndjson).

## 1. Příprava dat a úpravy před vizualizací

Všechny tři kolekce byly do Elasticsearch `9.5.9` načteny přes Logstash `9.5.9` z čistých UTF-8 CSV souborů ve složce `../data/` na základě composable šablon (`../elk/logstash/template/`):

- **`cz_accidents`** (`34 737` dokumentů, vzorek 1:5 nehod Policie ČR za roky 2024–2025) – standardní index (`1` primary / `1` replica), hlavní časové pole `accident_datetime`, denní datum `accident_date`, prostorové pole `location` (`geo_point`) složené z WGS84 souřadnic.
  - *Dodatečná úprava v Logstashi:* u `5 511` záznamů s příznakem `hour_known: false` (původní kód PČR `24`) bylo před přetypováním na `integer` odstraněno pole `accident_hour`, aby prázdná hodnota nevystupovala jako půlnoc (`0`).
- **`cz_weather_daily`** (`10 234` dokumentů, `731` dní × `14` krajů z ČHMÚ) – index s `index.mode: "lookup"` (`1` primary / `0` replica) pro přímé propojení přes ES|QL `LOOKUP JOIN` klíčem `region_date`.
- **`cz_districts_stats`** (`154` dokumentů, `77` okresů × `2` roky z ČSÚ `KRI05` + `OBY01B` a RÚIAN) – index s `index.mode: "lookup"` (`1` primary / `0` replica) propojitelný klíčem `district_year`.

Všechna časová pole (`accident_datetime`, `accident_date`, `weather_date`) byla v Logstashi parsována s explicitním `timezone => "UTC"`, aby nedocházelo k posunu denních dat o den zpět.

## 2. Vytvoření Data Views v Kibaně

V sekci **Stack Management → Data Views** byly založeny 3 pohledy nad našimi indexy s pevnými ID (aby na ně mohly bezpečně odkazovat reference v exportovaném NDJSON):

| ID Data View | Název v Kibaně | Index pattern | Časové pole |
|---|---|---|---|
| `dv-cz-accidents` | Nehody ČR (Policie ČR) | `cz_accidents` | `accident_datetime` |
| `dv-cz-weather-daily` | Denní počasí ČR (ČHMÚ) | `cz_weather_daily` | `weather_date` |
| `dv-cz-districts-stats` | Okresní statistiky ČR (ČSÚ) | `cz_districts_stats` | `@timestamp` |

Poznámka: u `cz_districts_stats` nese `@timestamp` roční referenční datum (doplněné Logstashem při importu), zatímco `cz_accidents` a `cz_weather_daily` používají skutečné datum události/měření.

## 3. Postup tvorby 8 vizualizací

Pro splnění požadavku na rozmanitost bylo vytvořeno **8 vizualizací různých typů** – 7 v editoru **Lens** a 1 v editoru **Kibana Maps**.

1. **Heatmapa (`viz-01-heatmapa`, Lens – Heatmap):**
   - Data View: `dv-cz-accidents`, filtr panelu (KQL): `hour_known: true` (`29 226` nehod se známou hodinou).
   - Osa X: `time_of_day` (Top 6 hodnot, abecední řazení vzestupně, natočení popisků `-45°`, aby se dlouhé české štítky nepřekrývaly).
   - Osa Y: `cause_group` (Top 6 hodnot, abecední řazení vzestupně).
   - Hodnota buňky (Lens vzorec): `count(kql='total_casualties > 0') / count()`, formát procenta na `1` desetinné místo, zapnuté zobrazení hodnot přímo v buňkách (`isCellLabelVisible: true`).
2. **Čárový graf (`viz-02-carovy`, Lens – Line):**
   - Data View: `dv-cz-accidents`.
   - Osa X: `Date histogram` nad polem **`accident_date`** s intervalem `1M` (`dropPartials: false`, `includeEmptyRows: false`).
   - *Proč `accident_date` místo `accident_datetime`:* v surových datech existuje jedna nehoda s časem `2025-12-31T23:00:00.000Z`. V prohlížeči nastaveném na středoevropský čas (`CET = UTC+1`) by se v `date_histogram` nad `accident_datetime` tento záznam překlopil do `2026-01-01 00:00 CET` a vytvořil by klamný propad čáry na `1` v lednu 2026. Použitím `accident_date` (`YYYY-MM-DDT00:00:00.000Z`) zůstává všech `34 737` nehod v přesně 24 českých kalendářních měsících (`leden 2024 – prosinec 2025`), stejně jako v dotazu č. 4 a v Python notebooku. Globální časový filtr dashboardu přitom zůstává navázán na `accident_datetime`.
   - Řady Y: `count()` (*Celkem nehod*) a Lens vzorec `count(kql='total_casualties > 0')` (*Nehody se zraněním / úmrtím*), prokládání chybějících hodnot `None`.
3. **Vodorovný sloupcový graf (`viz-03-sloupcovy-esql`, Lens – Horizontal Bar, režim ES|QL):**
   - Přímo v editoru Lens byl zvolen zdroj **ES|QL** (místo standardního Data View), takže graf živě spojuje kolekci nehod s denním počasím ČHMÚ přes `lookup` index:
     ```esql
     FROM cz_accidents
     | KEEP region_date, damage_czk, total_casualties
     | LOOKUP JOIN cz_weather_daily ON region_date
     | STATS pocet_nehod = COUNT(*), prum_skoda_tis_kc = ROUND(AVG(damage_czk) / 1000.0, 1) BY weather_regime
     | SORT prum_skoda_tis_kc DESC
     ```
   - Orientace `bar_horizontal` byla zvolena záměrně, aby všech 7 dlouhých českých názvů povětrnostních režimů zůstalo čitelných bez přeskočení popisků. Dvě samostatné osy zobrazují průměrnou škodu (spodní osa, tis. Kč) i objem nehod (horní osa, počet).
4. **Skládaný plošný graf (`viz-04-plosny`, Lens – Stacked Area):**
   - Data View: `dv-cz-weather-daily`, osa X: `Date histogram` nad `weather_date` (`1M`), osa Y: `count()` (*Počet krajských dnů*), rozdělení (`Breakdown by`): `weather_regime` (`size: 7`, bez *Other* a *Missing*).
   - *Úprava vykreslování:* `fittingFunction` nastaveno na **`Zero`**, aby sezónní zimní režimy (`Suchý mráz`, `Mráz a sníh`) v letních měsících čistě klesly na `0` místo šikmé interpolace mezi jarem a podzimem. Legenda byla umístěna vpravo (`shouldTruncate: false`), aby se celý název `Mráz a srážky (riziko náledí)` nezkracoval a nevznikal posuvník.
5. **Treemap (`viz-05-treemap`, Lens – Treemap):**
   - Data View: `dv-cz-accidents`, metrika: `count()` zobrazená v procentech (`numberDisplay: "percent"`).
   - Hierarchie seskupení: `region_name` (`size: 14`, všechny kraje ČR) → `cause_group` (`size: 6`, všech 6 skupin příčin) s vypnutými vědry *Other* a *Missing*. Díky limitu `14 × 6` vstupuje do podílů celých `100 %` (`34 737`) záznamů, takže součet prvních tří krajů přesně odpovídá `40,53 %`.
6. **Datová tabulka (`viz-06-tabulka`, Lens – Data Table):**
   - Data View: `dv-cz-districts-stats`.
   - Řádky: `district_name` (Top 20, řazeno sestupně podle průměrné roční nehodovosti na 10 tis. obyv.) a `region_name` (`size: 1`).
   - Sloupce metrik: průměr `accidents_per_10k_inhabitants` (1 des. místo), průměr `alcohol_share_pct` (2 des. místa), součet `official_accidents_total`, součet `official_fatalities` a průměr `official_damage_thousand_czk`.
7. **Metrika (`viz-07-metrika`, Lens – Metric):**
   - Data View: `dv-cz-accidents`, maximálně 2 sloupce karet (`maxCols: 2`).
   - Rozdělení (`Breakdown by → Filters`): `*` (*Všechny nehody*) a `total_casualties > 0` (*Se zraněním / úmrtím*).
   - Hlavní hodnota: `count()` (*Počet nehod*). Vedlejší hodnota (Lens vzorec): `sum(damage_czk) / 1000000000` (*Škoda (mld. Kč)*, 2 des. místa) – převod na miliardy zabránil oříznutí štítku vedle dlouhého devítimístného čísla v Kč.
8. **Mapa ČR (`viz-08-mapa`, Kibana Maps):**
   - Vytvořena mimo Lens (zdůvodnění níže).
   - Vrstva 0 (`base-ems-tiles`): vektorový podklad **`EMS_VECTOR_TILE`** se zdrojem `EMS_TMS` (`isAutoSelect: true`, styl `road_map_desaturated_v9`, v tmavém motivu Kibany vykreslí tmavou silniční mapu ČR z *Elastic Maps Service / OpenMapTiles / OpenStreetMap*).
   - Vrstva 1 (`cz-accidents-grid`): agregační vrstva **`GEOJSON_VECTOR`** se zdrojem `ES_GEO_GRID` (`resolution: "FINE"`, pole `location`, `requestType: "point"`, `applyGlobalQuery: true`, `applyGlobalTime: true`), metriky `count` (*Počet nehod*) a `avg(damage_czk)` (*Průměrná škoda (Kč)*). Dynamická velikost (`7–28 px`), barva (`Yellow to Red`, `ORDINAL`) a číselný popisek bodů podle `doc_count`.
   - Počáteční pohled vycentrován na ČR (`lon: 15.47, lat: 49.82`, `zoom: 6.6`).

## 4. Proč byla pro mapu použita aplikace Maps místo Lens

Editor **Lens** v Kibaně `9.5.9` podporuje tabulkové, kartézské, hierarchické, relační a metrické grafy, ale **nenabízí vrstvovou geografickou mapu** nad polem typu `geo_point` s mapovým podkladem a dynamickou prostorovou agregací (*geotile_grid*). Proto byla vizualizace č. 8 vytvořena v dedikovaném editoru **Kibana Maps** a následně vložena jako panel do stejného dashboardu. Panel podporuje globální KQL dotaz i časový rozsah dashboardu (`applyGlobalQuery: true`, `applyGlobalTime: true`).

## 5. Sestavení dashboardu a uložený časový rozsah

Všechny 8 panely byly poskládány do propojeného dashboardu **`cz-traffic-dashboard`** (*Dopravní nehody v ČR (2024–2025) – přehled nehodovosti, počasí a okresů*) na 48sloupcové mřížce:

- Řádek 1 (`y=0`, `h=10`): `viz-07-metrika` (`w=16`) + `viz-02-carovy` (`w=32`)
- Řádek 2 (`y=10`, `h=15`): `viz-01-heatmapa` (`w=24`) + `viz-03-sloupcovy-esql` (`w=24`)
- Řádek 3 (`y=25`, `h=14`): `viz-04-plosny` (`w=24`) + `viz-05-treemap` (`w=24`)
- Řádek 4 (`y=39`, `h=17`): `viz-08-mapa` (`w=24`) + `viz-06-tabulka` (`w=24`)

Byla zapnuta volba **Store time with dashboard** (`timeRestore: true`) s pevným oknem **`2024-01-01T00:00:00.000Z`** až **`2025-12-31T23:59:59.999Z`**, aby byl dashboard po každém otevření okamžitě naplněn daty bez nutnosti ručního přepínání intervalu. Aktivní je rovněž synchronizace kurzoru napříč časovými grafy (`syncCursor: true`).

## 6. Export a automatický import NDJSON

Dashboard včetně všech závislých objektů (3 Data Views, 7 Lens vizualizací a 1 mapa = celkem **12 objektů**) byl vyexportován ve formátu NDJSON (UTF-8, konce řádků LF) do [dashboard.ndjson](dashboard.ndjson) (`23 758 B`, `13` řádků vč. souhrnného řádku exportu):

- V UI Kibany: **Stack Management → Saved Objects → Export** (vybrat dashboard + zapnout *Include related objects*).
- Přes API: `POST /api/saved_objects/_export` s tělem `{"objects":[{"type":"dashboard","id":"cz-traffic-dashboard"}],"includeReferencesDeep":true}`.

Automatický idempotentní import při spuštění stacku zajišťuje služba `kibana-init` skriptem [kibana-init.sh](../elk/setup/kibana-init.sh), který načte heslo z proměnné prostředí `ELASTIC_PASSWORD` (žádné heslo natvrdo) a volá:

```bash
POST /api/saved_objects/_import?overwrite=true
Header: kbn-xsrf: true
```

Při ověření dvěma po sobě jdoucími běhy `docker compose run --rm kibana-init` skončily oba s návratovým kódem `0` a odpovědí `{"successCount":12,"success":true,"warnings":[]}`.

## 7. Technické poznatky z programové tvorby objektů v Kibaně 9.5.9

Při sestavování objektů přes interní `LensConfigBuilder` a Saved Objects API bylo nutné ošetřit několik specifických vlastností verze `9.5.9`:

- `LensConfigBuilder.fromAPIFormat()` tiše zahazoval parametry `size` u `terms` (vracel výchozích `5`), `interval` u `date_histogram` (vracel `7d`), filtr u rozdělení `filters` v metrice a u heatmapy nastavil `orderBy` na sloupec vzorce (`Invalid aggregation order path [-1]`) → všechny tyto parametry bylo nutné explicitně nastavit na výsledném `state`.
- Výraz `ifelse(...)` není ve vzorcích Lens `9.5.9` podporován → měsíční zlom na hranici půlnoci byl vyřešen agregací nad polem `accident_date` místo `accident_datetime`.
- Schéma **Kibana Maps 8.1+ / 9.5.9** vyžaduje přejmenované typy vrstev `EMS_VECTOR_TILE` a `GEOJSON_VECTOR` (nikoli zastaralé `VECTOR_TILE`/`VECTOR`), aktuální identifikátor podkladové mapy `road_map_desaturated_v9` a název barevné škály `Yellow to Red` (nikoli `YlOrRd`).
- Screenshoty byly pořízeny v headless Microsoft Edge přes CDP po standardním přihlášení formulářem `/login` (protože endpoint `POST /internal/security/login` je ve výchozí konfiguraci Kibany `9.5.9` zakázán s HTTP `400`).
