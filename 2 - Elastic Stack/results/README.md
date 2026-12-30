# Vizualizace

Tato složka obsahuje exportovaný propojený dashboard ([dashboard.ndjson](dashboard.ndjson)), postup jeho vytvoření ([HOWTO.md](HOWTO.md)) a screenshoty všech vizualizací v adresáři `img/`. Dashboard spojuje **všechny 3 datové kolekce** tématu *Dopravní nehody v ČR (2024–2025)*: deterministický 1:5 vzorek nehod **Policie ČR** (`cz_accidents`, `34 737` záznamů), denní krajské počasí **ČHMÚ** (`cz_weather_daily`, `10 234` záznamů) a roční okresní statistiky **ČSÚ** (`cz_districts_stats`, `154` záznamů).

![Přehled propojeného dashboardu Dopravní nehody v ČR (2024–2025)](img/dashboard_overview.png)

*Obrázek 0: Kompletní propojený dashboard v Kibaně 9.5.9 s uloženým časovým oknem `2024-01-01 – 2025-12-31` (v lokálním čase prohlížeče CET zobrazeno jako `Jan 1, 2024, 01:00 → Jan 1, 2026, 00:59`). Všechny panely jsou bez chyb a s vyplněnými daty.*

Dashboard využívá křížové filtrování: kliknutím na kraj v treemapě, režim počasí ve sloupcovém/plošném grafu nebo časový interval v čárovém grafu lze okamžitě omezit související pohledy napříč společnými poli (`region_name`, `district_name`, `weather_regime` a časový rozsah).

| Č. | Název | Typ vizualizace (Lens / Maps) | Index | Obrázek |
|---|---|---|---|---|
| 1 | Nedání přednosti odpoledne a večer vede k nejvyššímu podílu zranění (54 %) | Heatmap (Lens) | `cz_accidents` | [img/viz_01_heatmapa.png](img/viz_01_heatmapa.png) |
| 2 | Meziroční pokles počtu nehod v roce 2025 se sezónními minimy v únoru a maximy v září | Line (Lens) | `cz_accidents` | [img/viz_02_carovy.png](img/viz_02_carovy.png) |
| 3 | Mráz a sníh přináší nejvyšší průměrnou škodu (109,7 tis. Kč), nejvíce nehod připadá na suché dny | Horizontal Bar – ES\|QL `LOOKUP JOIN` (Lens) | `cz_accidents` + `cz_weather_daily` | [img/viz_03_sloupcovy_esql.png](img/viz_03_sloupcovy_esql.png) |
| 4 | Sezónní střídání povětrnostních režimů ČHMÚ ve 14 krajích ČR (2024–2025) | Stacked Area (Lens) | `cz_weather_daily` | [img/viz_04_plosny.png](img/viz_04_plosny.png) |
| 5 | Středočeský kraj, Praha a Moravskoslezský kraj soustředí 40,5 % nehod, dominuje nesprávný způsob jízdy | Treemap (Lens) | `cz_accidents` | [img/viz_05_treemap.png](img/viz_05_treemap.png) |
| 6 | Tranzitní okresy (Benešov, Česká Lípa) vedou v nehodovosti, jižní Morava v podílu alkoholu | Data Table (Lens) | `cz_districts_stats` | [img/viz_06_tabulka.png](img/viz_06_tabulka.png) |
| 7 | Celkem 34 737 nehod (24,0 % se zraněním/úmrtím) a celková škoda 3,28 mld. Kč | Metric (Lens) | `cz_accidents` | [img/viz_07_metrika.png](img/viz_07_metrika.png) |
| 8 | Hustota nehod v ČR kopíruje aglomerace (Praha, Brno, Ostrava, Ústí) a hlavní dálniční tahy | Mapa – `ES_GEO_GRID` (Kibana Maps) | `cz_accidents` | [img/viz_08_mapa.png](img/viz_08_mapa.png) |

---

## 1. Heatmapa – podíl nehod se zraněním podle příčiny a denní doby

![Heatmapa podílu zranění podle skupiny příčin a denní doby](img/viz_01_heatmapa.png)

- **Použitá data a nastavení:** index `cz_accidents` filtrovaný na `hour_known: true` (`29 226` nehod), kategorická osa X `time_of_day` (`5` bloků denní doby), kategorická osa Y `cause_group` (`6` skupin příčin), metrika vypočítaná Lens vzorcem `count(kql='total_casualties > 0') / count()`. Nejde o časovou osu, nýbrž o čistou kategorickou matici `kategorie × kategorie × metrika`.
- **Co znázorňuje:** intenzita barvy (modrá → bílá → červená) vyjadřuje podíl nehod se zraněním nebo úmrtím v každé kombinaci příčiny a denní doby, přesná procenta jsou vykreslena přímo uvnitř buněk.
- **Interpretace:** nejzávažnější jsou nehody z důvodu **nedání přednosti v jízdě** – bez ohledu na denní dobu končí zraněním či úmrtím téměř polovina z nich, s maximem **54,1 %** v odpolední špičce (`14–17 hod.`, `770` z `1 422` nehod dle dotazu č. 3) a **51,7 %** večer (`18–23 hod.`). Druhou nejrizikovější skupinou je **nepřiměřená rychlost jízdy** (maximum **47,9 %** odpoledne) a **nesprávné předjíždění** (`28,8–38,7 %`). Naopak nejčetnější *nesprávný způsob jízdy* má nižší relativní zraněnost (`18,8–24,4 %`, typicky drobné městské kolize), a *nezaviněné nehody* v noci a večer klesají až na **4,6 %** resp. **5,1 %** (často střety se zvěří bez zranění osob). U *technické závady vozidla* je celkový vzorek malý (`122` nehod se známou hodinou), proto dílčí noční buňka `25,0 %` vychází z malého počtu případů.

## 2. Čárový graf – měsíční vývoj počtu nehod (2024–2025)

![Čárový graf měsíčního vývoje počtu nehod v letech 2024–2025](img/viz_02_carovy.png)

- **Použitá data a nastavení:** index `cz_accidents`, měsíční `Date histogram` (`1M`) nad `accident_date`, dvě řady: celkový počet nehod (`count()`) a počet nehod se zraněním/úmrtím (`count(kql='total_casualties > 0')`). Použití `accident_date` zajistilo přesných 24 úplných měsíců (`leden 2024 – prosinec 2025`) bez falešného přelivu jedné silvestrovské nehody (`2025-12-31T23:00Z`) do ledna 2026 v pásmu CET.
- **Co znázorňuje:** souběžný vývoj celkové nehodovosti (tyrkysová křivka) a závažných nehod se zraněním či úmrtím (modrá křivka) napříč dvěma lety.
- **Interpretace:** v obou letech se jasně opakuje sezónní křivka: **minima v únoru** (`1 165` v únoru 2024, `1 133` v únoru 2025 – kratší měsíc a opatrnější jízda) a **vrcholy na přelomu léta a začátku školního roku** (`1 651` v září 2024, `1 537` v září 2025). Meziročně celkový počet nehod ve vzorku klesl ze `17 923` (2024) na `16 814` (2025), tedy o **6,2 %**. Počet nehod se zraněním má ještě výraznější teplou sezónu (zřetelný nárůst od dubna do srpna/září, kdy je vyšší provoz cyklistů, motocyklistů a chodců).

## 3. Vodorovný sloupcový graf – škoda a četnost podle počasí (ES|QL `LOOKUP JOIN`)

![Sloupcový graf průměrné škody a počtu nehod podle režimu počasí přes ES|QL LOOKUP JOIN](img/viz_03_sloupcovy_esql.png)

- **Použitá data a nastavení:** Lens v režimu **ES|QL** živě spojuje `cz_accidents` s `lookup` indexem `cz_weather_daily` přes společný klíč `region_date`:
  ```esql
  FROM cz_accidents
  | KEEP region_date, damage_czk, total_casualties
  | LOOKUP JOIN cz_weather_daily ON region_date
  | STATS pocet_nehod = COUNT(*), prum_skoda_tis_kc = ROUND(AVG(damage_czk) / 1000.0, 1) BY weather_regime
  | SORT prum_skoda_tis_kc DESC
  ```
  Spodní osa (sytější pruh) zobrazuje průměrnou škodu v tisících Kč, horní osa (světlejší pruh) počet nehod ve vzorku 1:5.
- **Co znázorňuje:** přímý kontrast mezi absolutním množstvím nehod a finanční závažností jedné nehody za různých povětrnostních režimů ČHMÚ.
- **Interpretace:** **Mráz a sníh** vykazuje nejvyšší průměrnou škodu (**`109,7 tis. Kč`** na nehodu, `1 426` nehod), následuje **déšť** (`100,3 tis. Kč`, `6 463` nehod) a **silný déšť** (`96,9 tis. Kč`, `1 459` nehod) spolu s režimem **mráz a srážky / riziko náledí** (`96,5 tis. Kč`, `1 029` nehod). Naopak **sucho a příznivo** tvoří nadpoloviční většinu všech nehod (**`18 893`**, tj. `54,4 %`), ale průměrná škoda je nižší (`92,0 tis. Kč`). Z doplňující kontroly ES|QL přitom vyplývá, že za sucha je vyšší podíl zranění (`26,1 %` oproti `15,8 %` při mrazu a sněhu), protože při dobrém počasí jezdí řidiči rychleji a na silnicích je více zranitelných účastníků provozu; v zimních podmínkách naopak přibývá dražších smyků a řetězových plechových škod při nižších rychlostech.

## 4. Skládaný plošný graf – sezónnost povětrnostních režimů ČHMÚ

![Plošný graf měsíční struktury povětrnostních režimů ČHMÚ ve 14 krajích ČR](img/viz_04_plosny.png)

- **Použitá data a nastavení:** index `cz_weather_daily` (`10 234` krajských dnů = `731` dní × `14` krajů), měsíční `Date histogram` nad `weather_date`, rozdělení podle `weather_regime` (`7` režimů), `fittingFunction: "Zero"`.
- **Co znázorňuje:** složení každého kalendářního měsíce z pohledu krajských meteorologických dnů (horní hrana se drží přesně na `14 × počet dní v měsíci`, tj. `392` až `434`).
- **Interpretace:** graf slouží jako **expoziční kontext** ke grafům č. 2 a 3. Suché a příznivé dny (`5 338`, tj. `52,2 %`) a běžný déšť (`1 861`, `18,2 %`) tvoří přes `70 %` všech krajských dnů. Zimní režimy (*suchý mráz* `1 672`, *mráz a sníh* `395`, *mráz a srážky / riziko náledí* `308`) jsou ostře ohraničené obdobím listopad–březen (v květnu až září klesají přesně na `0`). Díky tomu je vidět, že vysoká průměrná škoda při režimu *Mráz a sníh* z grafu č. 3 nevzniká zanedbatelnou anomálií, ale soustřeďuje se do opakovaného zimního okna s maximem v únoru 2025 (`316` krajských dnů se suchým mrazem či sněhem, z toho `88` se sněhem; v lednu 2025 celkem `264`, z toho `98` se sněhem).

## 5. Treemap – podíl nehod podle kraje a hlavní příčiny

![Treemap podílu nehod podle krajů ČR a skupin příčin](img/viz_05_treemap.png)

- **Použitá data a nastavení:** index `cz_accidents` (`34 737` nehod), hierarchie `region_name` (`14` krajů) → `cause_group` (`6` příčin), zobrazení procentuálního podílu z celku.
- **Co znázorňuje:** plošně poměrové rozložení celorepublikové nehodovosti napříč všemi 14 kraji a strukturu jejich hlavních příčin.
- **Interpretace:** **tři kraje** soustředí **`40,5 %`** všech nehod v ČR – **Středočeský kraj** (`16,78 %`, `5 829` nehod), **Hlavní město Praha** (`12,7 %`, `4 413` nehod) a **Moravskoslezský kraj** (`11,05 %`, `3 837` nehod). Následuje Ústecký kraj (`9,77 %`), Olomoucký (`6,87 %`) a Jihomoravský kraj (`6,3 %`). Uvnitř každého kraje bez výjimky dominuje **nesprávný způsob jízdy** (celostátně `65,10 %`, `22 615` nehod), přičemž v Praze je výrazně silnější *nedání přednosti* (`2,9 %` všech českých nehod oproti `1,82 %` ve Středočeském kraji, což odpovídá husté síti křižovatek). Naopak ve Středočeském kraji je vyšší podíl *nepřiměřené rychlosti* (`3,19 %`) a *nezaviněných nehod* (`2,27 %`, střety se zvěří mimo město).

## 6. Datová tabulka – rizikovost okresů podle ČSÚ

![Datová tabulka top 20 okresů podle nehodovosti na 10 tisíc obyvatel](img/viz_06_tabulka.png)

- **Použitá data a nastavení:** index `cz_districts_stats` (`154` záznamů = `77` okresů × roky 2024–2025), zobrazeno Top `20` okresů řazených sestupně podle průměrné roční nehodovosti na `10 000` obyvatel (v okně screenshotu viditelných prvních `10`, zbytek dostupný posuvníkem).
- **Co znázorňuje:** oficiální celoroční ukazatele ČSÚ (`KRI05` + `OBY01B`) přepočítané na velikost populace – nehodovost na `10 tis.` obyvatel, podíl alkoholu, celkový počet nehod a usmrcených za 2 roky a průměrnou roční škodu v tisících Kč.
- **Interpretace:** žebříček relativní nehodovosti vedou **tranzitní a příměstské okresy kolem Prahy a severních Čech**: **Benešov** (`168,3` nehod / 10 tis. obyv., `3 506` nehod, `19` usmrcených, `193 332 tis. Kč/rok` – tah D1/I/3), **Česká Lípa** (`134,5`), **Ústí nad Labem** (`131,5`, tah D8), **Mladá Boleslav** (`128,7`, tah D10), **Rakovník** (`128,0`) a **Liberec** (`121,6`, `4 402` nehod). Překvapivým kontrastem (potvrzeným dotazem č. 5) je, že **podíl alkoholu** je v těchto nejzatíženějších okresech relativně nízký (`2,89–4,94 %`), zatímco absolutní špičku v alkoholu tvoří okresy s mnohem nižší celkovou nehodovostí na obyvatele na jižní Moravě a západě Čech: **Břeclav** (dvouletý průměr **`12,25 %`** alkoholu, jen `42,7` nehod / 10 tis. obyv., `18` usmrcených), **Blansko** (`10,60 %`), **Znojmo** (`9,63 %`), **Vyškov** (`9,59 %`) a **Plzeň-sever** (`9,39 %`).

## 7. Metrika – souhrnné ukazatele vzorku nehod

![Karty souhrnných metrik celkového počtu nehod, zranění a škod](img/viz_07_metrika.png)

- **Použitá data a nastavení:** index `cz_accidents`, rozdělení přes `Filters` na všechny nehody (`*`) a nehody se zraněním či úmrtím (`total_casualties > 0`), primární metrika `count()`, sekundární metrika Lens vzorec `sum(damage_czk) / 1000000000`.
- **Co znázorňuje:** dva okamžitě čitelné KPI ukazatele celého dashboardu – celkový objem analyzovaných nehod a částku přímé hmotné škody v miliardách Kč.
- **Interpretace:** ve vzorku 1:5 za roky 2024–2025 bylo zaznamenáno **`34 737` nehod** s celkovou hmotnou škodou **`3,28 mld. Kč`** (`3 278 737 600 Kč`, průměrně `94,4 tis. Kč` na nehodu). Z toho **`8 342` nehod (`24,0 %`)** mělo následek na zdraví nebo životě a způsobilo škodu **`1,11 mld. Kč`** (`1 106 924 700 Kč`, tj. `33,8 %` celkové škody při průměru **`132,7 tis. Kč`** na nehodu). Průměrná materiální škoda je tedy u nehod se zraněním přibližně o polovinu vyšší než u nehod bez zranění (`82,3 tis. Kč`).

## 8. Mapa ČR – prostorová hustota nehod (`Kibana Maps`)

![Mapa hustoty dopravních nehod v České republice v Kibana Maps](img/viz_08_mapa.png)

- **Použitá data a nastavení:** aplikace **Kibana Maps** (`EMS_VECTOR_TILE` podklad `road_map_desaturated_v9` + vrstva `GEOJSON_VECTOR` se zdrojem `ES_GEO_GRID`, `resolution: "FINE"`, pole `location` typu `geo_point`, `zoom: 6.6`). Velikost i odstín kruhů odpovídá počtu nehod (`doc_count`), v popisku je uveden přesný počet v každé buňce mřížky; uložena je i metrika průměrné škody (`avg(damage_czk)`).
- **Co znázorňuje:** geografickou hustotu všech `34 737` nehod (vzorek 1:5) po území celé České republiky nad reálnou silniční sítí.
- **Interpretace:** prostorové rozložení přesně kopíruje hlavní populační aglomerace a páteřní dálniční síť: nejmasivnější shluk tvoří **Praha a bezprostřední okolí** (buňky `2 684`, `1 499` a `902` nehod), následuje **Ostravsko** (`1 028`, `865`, `477`), **Ústí nad Labem** (`1 058`), **Brno** (`885`), **Olomouc** (`800`), **Plzeň** (`670`, `318`), **Liberec** (`675`), **Karlovy Vary** (`671`) a koridor **D1 / D2 / D8 / D10**. Mapa současně vizuálně potvrzuje zjištění z tabulky č. 6: hustota nehod v okolí hlavních tahů (Středočeský kraj, Ústecko) je disproporčně vyšší než v méně tranzitních pohraničních a venkovských oblastech.

---

## Celková interpretace propojeného dashboardu

Spojení tří nezávislých zdrojů (Policie ČR, ČHMÚ, ČSÚ) v jediném dashboardu odhaluje tři hlavní vzorce dopravní bezpečnosti v ČR v letech 2024–2025:

1. **Kvantita vs. závažnost nehod:** Nejvíce nehod vzniká za příznivého suchého počasí (`54,4 %`), ve velkých aglomeracích (`40,5 %` ve 3 krajích) a z důvodu nesprávného způsobu jízdy (`65,1 %`). Nejtěžší následky na zdraví však plynou z *nedání přednosti v jízdě* (`54,1 %` zranění odpoledne) a *nepřiměřené rychlosti* (`47,9 %`), zatímco nejvyšší průměrnou hmotnou škodu přináší *mráz a sníh* (`109,7 tis. Kč` na nehodu).
2. **Dlouhodobý a sezónní trend:** Celkový počet nehod meziročně klesl o `6,2 %` (z `17 923` na `16 814`), se stabilním sezónním minimem v únoru a maximem na konci léta a v září. Zimní měsíce (listopad–březen) vykazují nižší absolutní počet nehod, ale při sněhu a mrazu roste jejich finanční závažnost.
3. **Regionální paradox alkoholu:** Přepočet ČSÚ na `10 000` obyvatel ukazuje, že nejvyšší celkovou nehodovostí trpí tranzitní okresy kolem Prahy a severních Čech (Benešov `168,3`, Česká Lípa `134,5`, Ústí nad Labem `131,5`), kde je ale podíl alkoholu nejnižší. Naopak jižní Morava (Břeclav `12,25 %`, Blansko `10,60 %`, Znojmo `9,63 %`) vykazuje výrazně nižší celkovou hustotu nehod, ale nejvyšší relativní podíl alkoholu – což znamená odlišné cílení preventivních a dopravně-bezpečnostních opatření.
