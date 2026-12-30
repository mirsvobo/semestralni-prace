#!/usr/bin/env python3
"""
Reprodukovatelný skript pro stažení a přípravu otevřených dat o dopravních
nehodách v České republice (roky 2024 a 2025) pro 2. část semestrální práce
(Elastic Stack).

Zdroje dat (bez přihlášování, čistá standardní knihovna Pythonu 3.12):
  1. Policie ČR – Mapa dopravních nehod (https://nehody.policie.gov.cz/api/v1/data/{YYYYMM}.pbf)
     – měsíční Geobuf/PBF soubory za 2024-01 až 2025-12 (173 679 nehod celkem),
       deterministicky vzorkováno 1:5 pro rozumnou velikost CSV.
  2. Český hydrometeorologický ústav (ČHMÚ) – Otevřená data, CC BY 4.0
     (https://opendata.chmi.cz/meteorology/climate/historical/metadata/meta1.json
      a https://opendata.chmi.cz/meteorology/climate/historical_csv/data/daily/...)
     – 14 vybraných stanic (1 za každý kraj ČR) za 2024 a 2025 (denní teplota,
       min/max teplota, srážky, sníh, průměrný vítr).
  3. Český statistický úřad (ČSÚ) – Otevřená data (neobsahuje autorská díla / CC)
     – KRI05 (Nehody v silniční dopravě po okresech 2024–2025),
     – OBY01B (Počet obyvatel k 31. 12. po okresech 2024–2025),
     – UZ35H/polozky (číselník názvů obcí ČR).
  4. ČÚZK RÚIAN – Číselník okresů UI_OKRES.zip
     (https://services.cuzk.gov.cz/sestavy/cis/UI_OKRES.zip)
     – převod 4místného kódu okresu (3100–3811) na NUTS/LAU (CZ0100–CZ0806) a název.

Výstup: 6 čistých UTF-8 CSV souborů (bez BOM, konce řádků LF) přímo do složky data/:
  - accidents_2024.csv, accidents_2025.csv
  - weather_daily_2024.csv, weather_daily_2025.csv
  - districts_stats_2024.csv, districts_stats_2025.csv
"""

from __future__ import annotations

import csv
import datetime as dt
import gzip
import io
import json
import re
import sys
import time
import urllib.error
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Dict, List, Optional, Tuple

OUT_DIR = Path(__file__).resolve().parent
YEARS = (2024, 2025)
EXPECTED_DAYS = {2024: 366, 2025: 365}
SAMPLE_STEP = 5

USER_AGENT = "SemestralniPrace-ElasticStack/1.0 (student academic project)"

REGION_NAMES: Dict[str, str] = {
    "CZ010": "Hlavní město Praha",
    "CZ020": "Středočeský kraj",
    "CZ031": "Jihočeský kraj",
    "CZ032": "Plzeňský kraj",
    "CZ041": "Karlovarský kraj",
    "CZ042": "Ústecký kraj",
    "CZ051": "Liberecký kraj",
    "CZ052": "Královéhradecký kraj",
    "CZ053": "Pardubický kraj",
    "CZ063": "Kraj Vysočina",
    "CZ064": "Jihomoravský kraj",
    "CZ071": "Olomoucký kraj",
    "CZ072": "Zlínský kraj",
    "CZ080": "Moravskoslezský kraj",
}

CHMI_STATIONS: Dict[str, str] = {
    "CZ010": "0-20000-0-11518",  # Praha, Ruzyně
    "CZ020": "0-203-0-11563",    # Brandýs nad Labem-St.B
    "CZ031": "0-20000-0-11546",  # České Budějovice, Rožnov
    "CZ032": "0-20000-0-11450",  # Plzeň, Mikulka
    "CZ041": "0-20000-0-11414",  # Karlovy Vary, Olšová Vrata
    "CZ042": "0-20000-0-11502",  # Ústí nad Labem, Kočkov
    "CZ051": "0-20000-0-11603",  # Liberec
    "CZ052": "0-203-0-11649",    # Hradec Králové, Nový Hradec Králové
    "CZ053": "0-20000-0-11652",  # Pardubice, letiště
    "CZ063": "0-20000-0-11659",  # Přibyslav, Hřiště
    "CZ064": "0-20000-0-11723",  # Brno, Tuřany
    "CZ071": "0-203-0-11742",    # Olomouc, Holice
    "CZ072": "0-20000-0-11774",  # Holešov
    "CZ080": "0-20000-0-11782",  # Mošnov
}

WEEKDAYS_CS = ["Pondělí", "Úterý", "Středa", "Čtvrtek", "Pátek", "Sobota", "Neděle"]

SEVERITY_MAP: Dict[str, str] = {
    "1": "Smrtelná",
    "2": "Těžké zranění",
    "3": "Lehké zranění",
    "4": "Pouze hmotná škoda",
}

ACCIDENT_TYPE_MAP: Dict[str, str] = {
    "1": "Srážka s jedoucím nekolejovým vozidlem",
    "2": "Srážka s vozidlem zaparkovaným, odstaveným",
    "3": "Srážka s pevnou překážkou",
    "4": "Srážka s chodcem",
    "5": "Srážka s lesní zvěří",
    "6": "Srážka s domácím zvířetem",
    "7": "Srážka s vlakem",
    "8": "Srážka s tramvají",
    "9": "Nehoda (jiný průběh / havárie)",
    "0": "Jiný druh nehody",
}

CAUSE_GROUP_MAP: Dict[str, str] = {
    "1": "Nezaviněná řidičem",
    "2": "Nepřiměřená rychlost jízdy",
    "3": "Nesprávné předjíždění",
    "4": "Nedání přednosti v jízdě",
    "5": "Nesprávný způsob jízdy",
    "6": "Technická závada vozidla",
}

# Všech 66 oficiálních položek číselníku příčin Policie ČR (p12) z nehody.policie.gov.cz
CAUSE_DETAIL_MAP: Dict[str, str] = {
    "100": "nezaviněná řidičem",
    "201": "nepřizpůsobení rychlosti intenzitě (hustotě) provozu",
    "202": "nepřizpůsobení rychlosti viditelnosti (mlha, soumrak, jízda v noci na tlumená světla apod.)",
    "203": "nepřizpůsobení rychlosti vlastnostem vozidla a nákladu",
    "204": "nepřizpůsobení rychlosti stavu vozovky (náledí, výtluky, bláto, mokrý povrch apod.)",
    "205": "nepřizpůsobení rychlosti dopravně technickému stavu vozovky (zatáčka, klesání, stoupání, šířka vozovky apod.)",
    "206": "překročení předepsané rychlosti stanovené pravidly",
    "207": "překročení rychlosti stanovené dopravní značkou",
    "208": "nepřizpůsobení rychlosti bočnímu, nárazovému větru (i při míjení, předjíždění vozidel)",
    "209": "jiný druh nepřiměřené rychlosti",
    "301": "předjíždění vpravo",
    "302": "předjíždění bez dostatečného bočního odstupu",
    "303": "předjíždění bez dostatečného rozhledu (v nepřehledné zatáčce nebo její blízkosti, před vrcholem stoupání apod.)",
    "304": "při předjíždění došlo k ohrožení protijedoucího řidiče vozidla (špatný odhad vzdálenosti potřebné k předjetí apod.)",
    "305": "při předjíždění došlo k ohrožení předjížděného řidiče vozidla (vynucené zařazení, předjížděný řidič musel prudce brzdit, měnit směr jízdy apod.)",
    "306": "předjíždění vlevo vozidla odbočujícího vlevo",
    "307": "předjíždění v místech, kde je to zakázáno dopravní značkou",
    "308": "při předjíždění byla přejeta podélná čára souvislá",
    "309": "bránění v předjíždění",
    "310": "přehlédnutí již předjíždějícího souběžně jedoucího vozidla",
    "311": "jiný druh nesprávného předjíždění",
    "401": 'jízda na "červenou" 3-barevného semaforu',
    "402": "proti příkazu dopravní značky stůj dej přednost",
    "403": "proti příkazu dopravní značky dej přednost",
    "404": "vozidlu přijíždějícímu zprava",
    "405": "při odbočování vlevo",
    "406": "tramvají, která odbočuje",
    "407": "protijedoucímu vozidlu při objíždění překážky",
    "408": "při zařazování do proudu jedoucích vozidel ze stanice, místa zastavení nebo stání",
    "409": "při vjíždění na silnici",
    "410": "při otáčení nebo couvání",
    "411": "při přejíždění z jednoho jízdního pruhu do druhého",
    "412": "chodci na vyznačeném přechodu",
    "413": "při odbočování vlevo souběžně jedoucímu vozidlu",
    "414": "jiné nedání přednosti",
    "501": "jízda po nesprávné straně vozovky, vjetí do protisměru",
    "502": "vyhýbání bez dostatečného bočního odstupu (vůle)",
    "503": "nedodržení bezpečné vzdálenosti za vozidlem",
    "504": "nesprávné otáčení nebo couvání",
    "505": "chyby při udání směru jízdy",
    "506": "bezohledná, agresivní, neohleduplná jízda",
    "507": "náhlé bezdůvodné snížení rychlosti jízdy, zabrzdění nebo zastavení",
    "508": "řidič se plně nevěnoval řízení vozidla",
    "509": "samovolné rozjetí nezajištěného vozidla",
    "510": "vjetí na nezpevněnou komunikaci",
    "511": "nezvládnutí řízení vozidla",
    "512": "jízda (vjetí) jednosměrnou ulicí, silnicí (v protisměru)",
    "513": "nehoda v důsledku použití (policií) prostředků k násilnému zastavení vozidla (zastavovací pásy, zábrana, vozidlo atp.)",
    "514": "nehoda v důsledku použití služební zbraně (policií)",
    "515": "nehoda při provádění služebního zákroku (pronásledování pachatele atd.)",
    "516": "jiný druh nesprávného způsobu jízdy",
    "601": "závada řízení",
    "602": "závada provozní brzdy",
    "603": "neúčinná nebo nefungující parkovací brzda",
    "604": "opotřebení běhounu pláště pod stanovenou mez",
    "605": "defekt pneumatiky způsobený průrazem nebo náhlým únikem vzduchu",
    "606": "závada osvětlovací soustavy vozidla (neúčinná, chybějící, znečištěná apod.)",
    "607": "nepřipojená nebo poškozená spojovací hadice pro brzdění přípojného vozidla",
    "608": "nesprávné uložení nákladu",
    "609": "upadnutí, ztráta kola vozidla (i rezervního)",
    "610": "zablokování kol v důsledku mechanické závady vozidla (zadřený motor, převodovka, rozvodovka, spadlý řetěz apod.)",
    "611": "lom závěsu kola, pružiny",
    "612": "nezajištěná nebo poškozená bočnice (i u přívěsu)",
    "613": "závada závěsu pro přívěs",
    "614": "utržená spojovací hřídel",
    "615": "jiná technická závada (vztahuje se i na přípojná vozidla)",
}

# ---------------------------------------------------------------------------
# HTTP helper s retry a exponenciálním backoffem
# ---------------------------------------------------------------------------


def fetch_bytes(
    url: str,
    headers: Optional[Dict[str, str]] = None,
    timeout: int = 25,
    retries: int = 4,
    allow_gzip: bool = True,
) -> Tuple[int, bytes]:
    req_headers = {"User-Agent": USER_AGENT}
    if allow_gzip:
        req_headers["Accept-Encoding"] = "gzip"
    if headers:
        req_headers.update(headers)

    last_err: Optional[Exception] = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers=req_headers)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                status = resp.status
                raw = resp.read()
                if resp.headers.get("Content-Encoding", "").lower() == "gzip":
                    raw = gzip.decompress(raw)
                return status, raw
        except urllib.error.HTTPError as exc:
            last_err = exc
            if exc.code in (429, 500, 502, 503, 504) and attempt < retries - 1:
                delay = 2 ** attempt
                time.sleep(delay)
                continue
            raise
        except Exception as exc:
            last_err = exc
            if attempt < retries - 1:
                delay = 2 ** attempt
                time.sleep(delay)
                continue
            raise
    assert last_err is not None
    raise last_err


def write_csv_lf(path: Path, fieldnames: List[str], rows: List[Dict[str, object]]) -> None:
    with open(path, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


# ---------------------------------------------------------------------------
# Číselníky ČÚZK (okresy) a ČSÚ (obce)
# ---------------------------------------------------------------------------


def load_district_lookup() -> Tuple[Dict[str, Tuple[str, str]], Dict[str, Tuple[str, str]]]:
    url = "https://services.cuzk.gov.cz/sestavy/cis/UI_OKRES.zip"
    _, zbytes = fetch_bytes(url, allow_gzip=False)
    cis_to_info: Dict[str, Tuple[str, str]] = {}
    nuts_to_info: Dict[str, Tuple[str, str]] = {}
    with zipfile.ZipFile(io.BytesIO(zbytes)) as zf:
        csv_name = zf.namelist()[0]
        text = zf.read(csv_name).decode("cp1250")
    for row in csv.DictReader(io.StringIO(text), delimiter=";"):
        cis_code = row["KOD"].strip()
        name = row["NAZEV"].strip()
        nuts_lau = row["NUTS_LAU"].strip()
        if not cis_code or not nuts_lau:
            continue
        cis_to_info[cis_code] = (name, nuts_lau)
        nuts_to_info[nuts_lau] = (cis_code, name)
    print(f"[ČÚZK] Načteno {len(cis_to_info)} okresů z UI_OKRES.zip")
    return cis_to_info, nuts_to_info


def load_municipality_lookup() -> Dict[str, str]:
    url = "https://data.csu.gov.cz/api/katalog/v1/dimenze/UZ35H/polozky"
    _, raw = fetch_bytes(url)
    items = json.loads(raw.decode("utf-8"))
    obec_map = {
        str(p["kod"]).strip(): str(p["nazev"]).strip()
        for p in items
        if p.get("kodUrovne") == "OBEC"
    }
    print(f"[ČSÚ]  Načteno {len(obec_map)} obcí z UZ35H/polozky")
    return obec_map


# ---------------------------------------------------------------------------
# Dekodér Geobuf/PBF pro Policie ČR (nehody.policie.gov.cz)
# ---------------------------------------------------------------------------


def _read_varint(buf: bytes, idx: int) -> Tuple[int, int]:
    val = 0
    shift = 0
    while True:
        b = buf[idx]
        idx += 1
        val |= (b & 0x7F) << shift
        if not (b & 0x80):
            return val, idx
        shift += 7


def _decode_geobuf_points(buf: bytes) -> List[Tuple[float, float, str]]:
    idx = 0
    fc_bytes: Optional[bytes] = None
    buf_len = len(buf)
    while idx < buf_len:
        tag, idx = _read_varint(buf, idx)
        field_num, wire_type = tag >> 3, tag & 7
        if wire_type == 0:
            _, idx = _read_varint(buf, idx)
        elif wire_type == 2:
            length, idx = _read_varint(buf, idx)
            if field_num == 4:
                fc_bytes = buf[idx : idx + length]
            idx += length
        else:
            raise ValueError(f"Neočekávaný wire_type={wire_type} v Geobuf hlavičce")

    if fc_bytes is None:
        raise ValueError("Geobuf neobsahuje FeatureCollection (field 4)")

    features: List[Tuple[float, float, str]] = []
    j = 0
    fc_len = len(fc_bytes)
    while j < fc_len:
        tag, j = _read_varint(fc_bytes, j)
        field_num, wire_type = tag >> 3, tag & 7
        if wire_type != 2:
            if wire_type == 0:
                _, j = _read_varint(fc_bytes, j)
            continue
        length, j = _read_varint(fc_bytes, j)
        if field_num == 1:
            fb = fc_bytes[j : j + length]
            k = 0
            fb_len = len(fb)
            lon: Optional[float] = None
            lat: Optional[float] = None
            prop: Optional[str] = None
            while k < fb_len:
                t2, k = _read_varint(fb, k)
                f2, w2 = t2 >> 3, t2 & 7
                if w2 == 0:
                    _, k = _read_varint(fb, k)
                elif w2 == 2:
                    l2, k = _read_varint(fb, k)
                    sub = fb[k : k + l2]
                    k += l2
                    if f2 == 1:  # Geometry
                        m = 0
                        sub_len = len(sub)
                        while m < sub_len:
                            t3, m = _read_varint(sub, m)
                            f3, w3 = t3 >> 3, t3 & 7
                            if w3 == 0:
                                _, m = _read_varint(sub, m)
                            elif w3 == 2:
                                l3, m = _read_varint(sub, m)
                                cb = sub[m : m + l3]
                                m += l3
                                if f3 == 3:  # packed sint64 coords
                                    c = 0
                                    vals: List[int] = []
                                    cb_len = len(cb)
                                    while c < cb_len:
                                        v, c = _read_varint(cb, c)
                                        vals.append((v >> 1) ^ -(v & 1))
                                    if len(vals) >= 2:
                                        lon = vals[0] / 1e6
                                        lat = vals[1] / 1e6
                    elif f2 == 13:  # Value
                        m = 0
                        sub_len = len(sub)
                        while m < sub_len:
                            t3, m = _read_varint(sub, m)
                            f3, w3 = t3 >> 3, t3 & 7
                            if w3 == 0:
                                _, m = _read_varint(sub, m)
                            elif w3 == 2:
                                l3, m = _read_varint(sub, m)
                                if f3 == 1:
                                    prop = sub[m : m + l3].decode("utf-8")
                                m += l3
            if lat is not None and lon is not None and prop is not None:
                features.append((lat, lon, prop))
        j += length
    return features


def _decode_prop(raw_prop: str) -> Dict[str, object]:
    """Odkóduje atributy nehody podle algoritmu třídy bt z nehody.policie.gov.cz."""
    severity_code = raw_prop[0]
    t = raw_prop[1:]
    odd = ord(t[0]) == 4
    if odd:
        t = t[1:]
    parts: List[str] = []
    last_idx = len(t) - 1
    for idx, ch in enumerate(t):
        o = ord(ch) - 5
        if o >= 10 or (odd and idx == last_idx):
            parts.append(str(o))
        else:
            parts.append(f"0{o}")
    digits = "".join(parts)

    return {
        "severity_code": severity_code,
        "fatalities": int(digits[0:2]) - 10,
        "serious_injuries": int(digits[2:4]),
        "light_injuries": int(digits[4:6]),
        "day": int(digits[6:8]),
        "hour_raw": int(digits[8:10]),
        "municipality_code": digits[16:22],
        "okres_cis": digits[22:26],
        "accident_type_code": digits[26:27],
        "cause_code": digits[27:30],
        "damage_czk": int(digits[30:]) * 100,
    }


def _fetch_month_accidents(year: int, month: int) -> Tuple[int, int, List[Tuple[float, float, str]]]:
    url = f"https://nehody.policie.gov.cz/api/v1/data/{year}{month:02d}.pbf"
    _, raw = fetch_bytes(url, allow_gzip=False)
    return year, month, _decode_geobuf_points(raw)


def prepare_accidents(
    cis_to_info: Dict[str, Tuple[str, str]],
    obec_map: Dict[str, str],
) -> Tuple[Dict[int, List[Dict[str, object]]], Dict[Tuple[int, str], Tuple[float, float]]]:
    tasks = [(yr, mo) for yr in YEARS for mo in range(1, 13)]
    print(f"[PČR]  Stahuji {len(tasks)} měsíčních PBF archivů (2024–2025)...")
    with ThreadPoolExecutor(max_workers=4) as ex:
        month_results = list(ex.map(lambda args: _fetch_month_accidents(*args), tasks))

    by_year: Dict[int, List[Tuple]] = {yr: [] for yr in YEARS}
    centroid_acc: Dict[Tuple[int, str], List[float]] = {}
    municipality_fallbacks = 0
    total_raw = 0

    for year, month, feats in month_results:
        total_raw += len(feats)
        for lat, lon, prop in feats:
            d = _decode_prop(prop)
            okres_cis = str(d["okres_cis"])
            if okres_cis not in cis_to_info:
                raise ValueError(f"Neznámý kód okresu z PBF: {okres_cis}")
            district_name, district_code = cis_to_info[okres_cis]
            region_code = district_code[:5]
            if region_code not in REGION_NAMES:
                raise ValueError(f"Neznámý kód kraje: {region_code}")

            sev_code = str(d["severity_code"])
            if sev_code not in SEVERITY_MAP:
                raise ValueError(f"Neznámý kód závažnosti: {sev_code}")

            type_code = str(d["accident_type_code"])
            if type_code not in ACCIDENT_TYPE_MAP:
                raise ValueError(f"Neznámý kód druhu nehody: {type_code}")

            cause_code = str(d["cause_code"])
            if cause_code not in CAUSE_DETAIL_MAP:
                raise ValueError(f"Neznámý kód příčiny nehody: {cause_code}")

            day = int(d["day"])
            hour_raw = int(d["hour_raw"])
            accident_date = f"{year}-{month:02d}-{day:02d}"
            muni_code = str(d["municipality_code"])
            if muni_code in obec_map:
                muni_name = obec_map[muni_code]
            else:
                muni_name = district_name
                municipality_fallbacks += 1

            # Akumulace přesných těžišť okresů ze VŠECH nehod před vzorkováním
            ckey = (year, district_code)
            acc_sum = centroid_acc.get(ckey)
            if acc_sum is None:
                centroid_acc[ckey] = [lat, lon, 1.0]
            else:
                acc_sum[0] += lat
                acc_sum[1] += lon
                acc_sum[2] += 1.0

            rec_key = (
                accident_date,
                hour_raw,
                district_code,
                muni_code,
                round(lat, 6),
                round(lon, 6),
                cause_code,
                int(d["damage_czk"]),
                int(d["fatalities"]),
                int(d["serious_injuries"]),
                int(d["light_injuries"]),
            )
            by_year[year].append(
                (
                    rec_key,
                    year,
                    month,
                    day,
                    hour_raw,
                    accident_date,
                    region_code,
                    district_code,
                    district_name,
                    muni_code,
                    muni_name,
                    lat,
                    lon,
                    sev_code,
                    int(d["fatalities"]),
                    int(d["serious_injuries"]),
                    int(d["light_injuries"]),
                    int(d["damage_czk"]),
                    type_code,
                    cause_code,
                )
            )

    centroids: Dict[Tuple[int, str], Tuple[float, float]] = {
        k: (round(v[0] / v[2], 5), round(v[1] / v[2], 5)) for k, v in centroid_acc.items()
    }
    print(
        f"[PČR]  Dekódováno {total_raw:,} nehod "
        f"(2024: {len(by_year[2024]):,}, 2025: {len(by_year[2025]):,}; "
        f"fallback názvu obce: {municipality_fallbacks})"
    )

    sampled_rows: Dict[int, List[Dict[str, object]]] = {}
    fieldnames = [
        "accident_id",
        "accident_datetime",
        "accident_date",
        "year",
        "month",
        "day_of_week",
        "is_weekend",
        "accident_hour",
        "hour_known",
        "time_of_day",
        "region_code",
        "region_name",
        "district_code",
        "district_name",
        "municipality_code",
        "municipality_name",
        "region_date",
        "district_year",
        "latitude",
        "longitude",
        "severity_code",
        "severity_category",
        "fatalities",
        "serious_injuries",
        "light_injuries",
        "total_casualties",
        "damage_czk",
        "accident_type_code",
        "accident_type",
        "cause_code",
        "cause_group",
        "cause_detail",
        "accident_summary",
    ]

    for year in YEARS:
        records = sorted(by_year[year], key=lambda x: x[0])
        selected = records[::SAMPLE_STEP]
        rows: List[Dict[str, object]] = []
        for seq, rec in enumerate(selected, start=1):
            (
                _,
                yr,
                mo,
                dy,
                hour_raw,
                accident_date,
                region_code,
                district_code,
                district_name,
                muni_code,
                muni_name,
                lat,
                lon,
                sev_code,
                fatalities,
                serious_injuries,
                light_injuries,
                damage_czk,
                type_code,
                cause_code,
            ) = rec

            wd = dt.date(yr, mo, dy).weekday()
            day_of_week = WEEKDAYS_CS[wd]
            is_weekend = "true" if wd >= 5 else "false"

            if hour_raw == 24:
                hour_known = "false"
                accident_hour = ""
                time_of_day = "Neznámý čas"
                accident_datetime = f"{accident_date}T00:00:00Z"
            else:
                if not (0 <= hour_raw <= 23):
                    raise ValueError(f"Neplatná hodina nehody: {hour_raw}")
                hour_known = "true"
                accident_hour = str(hour_raw)
                accident_datetime = f"{accident_date}T{hour_raw:02d}:00:00Z"
                if hour_raw <= 5:
                    time_of_day = "Noc (0–5)"
                elif hour_raw <= 9:
                    time_of_day = "Ranní špička (6–9)"
                elif hour_raw <= 13:
                    time_of_day = "Dopoledne (10–13)"
                elif hour_raw <= 17:
                    time_of_day = "Odpolední špička (14–17)"
                else:
                    time_of_day = "Večer (18–23)"

            region_name = REGION_NAMES[region_code]
            severity_category = SEVERITY_MAP[sev_code]
            accident_type = ACCIDENT_TYPE_MAP[type_code]
            cause_group = CAUSE_GROUP_MAP[cause_code[0]]
            cause_detail = CAUSE_DETAIL_MAP[cause_code]
            total_casualties = fatalities + serious_injuries + light_injuries
            accident_summary = (
                f"{accident_type} – {cause_detail} | obec {muni_name}, okres {district_name}, "
                f"{region_name} | {severity_category}, škoda {damage_czk} Kč"
            )

            rows.append(
                {
                    "accident_id": f"ACC-{yr}-{seq:05d}",
                    "accident_datetime": accident_datetime,
                    "accident_date": accident_date,
                    "year": yr,
                    "month": mo,
                    "day_of_week": day_of_week,
                    "is_weekend": is_weekend,
                    "accident_hour": accident_hour,
                    "hour_known": hour_known,
                    "time_of_day": time_of_day,
                    "region_code": region_code,
                    "region_name": region_name,
                    "district_code": district_code,
                    "district_name": district_name,
                    "municipality_code": muni_code,
                    "municipality_name": muni_name,
                    "region_date": f"{region_code}_{accident_date}",
                    "district_year": f"{district_code}_{yr}",
                    "latitude": f"{lat:.6f}",
                    "longitude": f"{lon:.6f}",
                    "severity_code": sev_code,
                    "severity_category": severity_category,
                    "fatalities": fatalities,
                    "serious_injuries": serious_injuries,
                    "light_injuries": light_injuries,
                    "total_casualties": total_casualties,
                    "damage_czk": damage_czk,
                    "accident_type_code": type_code,
                    "accident_type": accident_type,
                    "cause_code": cause_code,
                    "cause_group": cause_group,
                    "cause_detail": cause_detail,
                    "accident_summary": accident_summary,
                }
            )
        out_path = OUT_DIR / f"accidents_{year}.csv"
        write_csv_lf(out_path, fieldnames, rows)
        sampled_rows[year] = rows
        print(f"[PČR]  Uloženo {out_path.name}: {len(rows):,} řádků")

    return sampled_rows, centroids


# ---------------------------------------------------------------------------
# ČHMÚ denní meteorologická data (2024–2025)
# ---------------------------------------------------------------------------


def _parse_chmi_lines(lines: List[str], required_tf: Optional[str]) -> Dict[str, float]:
    out: Dict[str, float] = {}
    for line in lines:
        parts = line.split(",")
        if len(parts) < 5:
            continue
        dt_str = parts[3]
        if len(dt_str) < 10 or dt_str[:4] not in ("2024", "2025"):
            continue
        if required_tf is not None and parts[2] != required_tf:
            continue
        val_str = parts[4].strip()
        if val_str == "":
            continue
        out[dt_str[:10]] = float(val_str)
    return out


def _fetch_chmi_tail_element(url: str) -> Dict[str, float]:
    """Pro soubory s jediným TIMEFUNC (TMI, TMA, SRA, SCE) stáhne konec souboru přes Range."""
    expected_total = sum(EXPECTED_DAYS.values())
    status, raw = fetch_bytes(url, headers={"Range": "bytes=-200000"}, allow_gzip=False)
    text = raw.decode("utf-8-sig", "replace")
    lines = text.splitlines()
    if status == 206 and lines:
        lines = lines[1:]  # první řádek může být rozříznutý na bajtové hranici
    parsed = _parse_chmi_lines(lines, required_tf=None)
    if len(parsed) >= expected_total:
        return parsed

    # Fallback: stáhnout celý soubor
    _, full_raw = fetch_bytes(url, allow_gzip=True)
    full_lines = full_raw.decode("utf-8-sig", "replace").splitlines()[1:]
    parsed = _parse_chmi_lines(full_lines, required_tf=None)
    return parsed


def _fetch_chmi_avg_stream_element(url: str, retries: int = 4) -> Dict[str, float]:
    """
    Pro T a F je blok TIMEFUNC=AVG na začátku souboru (následují 06:00, 13:00, 20:00).
    Streamujeme bez gzip a ukončíme spojení hned po skončení bloku AVG.
    """
    expected_total = sum(EXPECTED_DAYS.values())
    last_err: Optional[Exception] = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            parsed: Dict[str, float] = {}
            seen_avg = False
            with urllib.request.urlopen(req, timeout=25) as resp:
                # Přeskočit hlavičku
                resp.readline()
                for raw_line in resp:
                    line = raw_line.decode("utf-8", "replace").strip()
                    if not line:
                        continue
                    parts = line.split(",")
                    if len(parts) < 5:
                        continue
                    tf = parts[2]
                    if tf == "AVG":
                        seen_avg = True
                        dt_str = parts[3]
                        if len(dt_str) >= 10 and dt_str[:4] in ("2024", "2025") and parts[4] != "":
                            parsed[dt_str[:10]] = float(parts[4])
                    elif seen_avg:
                        # Blok AVG skončil, není nutné stahovat zbylých ~75 % souboru
                        break
            if len(parsed) >= expected_total:
                return parsed
            break
        except Exception as exc:
            last_err = exc
            if attempt < retries - 1:
                time.sleep(2 ** attempt)
                continue
            raise

    # Fallback: celý soubor s gzip
    if last_err is not None:
        print(f"[ČHMÚ] Varování při streamování {url}: {last_err}, zkouším plné stažení...")
    _, full_raw = fetch_bytes(url, allow_gzip=True)
    full_lines = full_raw.decode("utf-8-sig", "replace").splitlines()[1:]
    return _parse_chmi_lines(full_lines, required_tf="AVG")


def _fetch_station_weather(
    region_code: str,
    wsi: str,
    meta: Dict[str, object],
) -> Tuple[str, Dict[str, object], Dict[str, Dict[str, float]]]:
    base = "https://opendata.chmi.cz/meteorology/climate/historical_csv/data/daily"
    series: Dict[str, Dict[str, float]] = {
        "T": _fetch_chmi_avg_stream_element(f"{base}/temperature/dly-{wsi}-T.csv"),
        "F": _fetch_chmi_avg_stream_element(f"{base}/wind/dly-{wsi}-F.csv"),
        "TMI": _fetch_chmi_tail_element(f"{base}/temperature/dly-{wsi}-TMI.csv"),
        "TMA": _fetch_chmi_tail_element(f"{base}/temperature/dly-{wsi}-TMA.csv"),
        "SRA": _fetch_chmi_tail_element(f"{base}/precipitation/dly-{wsi}-SRA.csv"),
        "SCE": _fetch_chmi_tail_element(f"{base}/snow/dly-{wsi}-SCE.csv"),
    }
    return region_code, meta, series


def _season_for_month(month: int) -> str:
    if month in (12, 1, 2):
        return "Zima"
    if month in (3, 4, 5):
        return "Jaro"
    if month in (6, 7, 8):
        return "Léto"
    return "Podzim"


def _classify_weather(temp_min_c: float, precip_mm: float, snow_cm: float, wind_ms: float) -> str:
    if temp_min_c <= 0.0 and snow_cm >= 1.0:
        return "Mráz a sníh"
    if temp_min_c <= 0.0 and precip_mm >= 0.5:
        return "Mráz a srážky (riziko náledí)"
    if temp_min_c <= 0.0:
        return "Suchý mráz"
    if precip_mm >= 10.0:
        return "Silný déšť"
    if precip_mm >= 1.0:
        return "Déšť"
    if wind_ms >= 6.0:
        return "Větrno (sucho)"
    return "Sucho a příznivo"


def prepare_weather() -> Dict[int, List[Dict[str, object]]]:
    meta_url = "https://opendata.chmi.cz/meteorology/climate/historical/metadata/meta1.json"
    _, meta_raw = fetch_bytes(meta_url)
    meta_json = json.loads(meta_raw.decode("utf-8"))
    target_wsis = set(CHMI_STATIONS.values())
    meta_by_wsi: Dict[str, Dict[str, object]] = {}
    for row in meta_json["data"]["data"]["values"]:
        wsi, _, _, end_date, full_name, lon, lat, elev = row
        if wsi in target_wsis and str(end_date).startswith("3999"):
            meta_by_wsi[wsi] = {
                "wsi": wsi,
                "name": str(full_name).strip(),
                "lon": float(lon),
                "lat": float(lat),
                "elev": float(elev),
            }
    missing_meta = target_wsis - set(meta_by_wsi)
    if missing_meta:
        raise ValueError(f"Chybí metadata ČHMÚ pro stanice: {sorted(missing_meta)}")

    print(f"[ČHMÚ] Stahuji denní řady pro {len(CHMI_STATIONS)} krajských stanic (2024–2025)...")
    items = [(rc, wsi, meta_by_wsi[wsi]) for rc, wsi in sorted(CHMI_STATIONS.items())]
    with ThreadPoolExecutor(max_workers=4) as ex:
        station_data = list(ex.map(lambda args: _fetch_station_weather(*args), items))

    fieldnames = [
        "region_date",
        "weather_date",
        "year",
        "month",
        "season",
        "region_code",
        "region_name",
        "station_wsi",
        "station_name",
        "station_elevation_m",
        "station_lat",
        "station_lon",
        "temp_avg_c",
        "temp_min_c",
        "temp_max_c",
        "precip_mm",
        "snow_cm",
        "wind_speed_ms",
        "is_frost_day",
        "has_snow_cover",
        "weather_regime",
        "weather_summary",
    ]

    rows_by_year: Dict[int, List[Dict[str, object]]] = {yr: [] for yr in YEARS}
    for region_code, meta, series in station_data:
        region_name = REGION_NAMES[region_code]
        wsi = str(meta["wsi"])
        st_name = str(meta["name"])
        st_elev = float(meta["elev"])
        st_lat = float(meta["lat"])
        st_lon = float(meta["lon"])

        for year in YEARS:
            cur = dt.date(year, 1, 1)
            end = dt.date(year, 12, 31)
            while cur <= end:
                dstr = cur.isoformat()
                missing_elems = [el for el in ("T", "TMI", "TMA", "SRA", "SCE", "F") if dstr not in series[el]]
                if missing_elems:
                    raise ValueError(
                        f"Chybí data ČHMÚ pro {region_code} ({wsi}) dne {dstr}: {missing_elems}"
                    )
                t_avg = round(series["T"][dstr], 1)
                t_min = round(series["TMI"][dstr], 1)
                t_max = round(series["TMA"][dstr], 1)
                precip = round(series["SRA"][dstr], 1)
                snow = round(series["SCE"][dstr], 1)
                wind = round(series["F"][dstr], 1)
                regime = _classify_weather(t_min, precip, snow, wind)
                summary = (
                    f"Stanice {st_name} ({region_name}): průměrná teplota {t_avg:.1f} °C "
                    f"(min {t_min:.1f} °C, max {t_max:.1f} °C), srážky {precip:.1f} mm, "
                    f"sníh {snow:.1f} cm, vítr {wind:.1f} m/s – {regime}"
                )
                rows_by_year[year].append(
                    {
                        "region_date": f"{region_code}_{dstr}",
                        "weather_date": dstr,
                        "year": year,
                        "month": cur.month,
                        "season": _season_for_month(cur.month),
                        "region_code": region_code,
                        "region_name": region_name,
                        "station_wsi": wsi,
                        "station_name": st_name,
                        "station_elevation_m": f"{st_elev:.1f}",
                        "station_lat": f"{st_lat:.6f}",
                        "station_lon": f"{st_lon:.6f}",
                        "temp_avg_c": f"{t_avg:.1f}",
                        "temp_min_c": f"{t_min:.1f}",
                        "temp_max_c": f"{t_max:.1f}",
                        "precip_mm": f"{precip:.1f}",
                        "snow_cm": f"{snow:.1f}",
                        "wind_speed_ms": f"{wind:.1f}",
                        "is_frost_day": "true" if t_min <= 0.0 else "false",
                        "has_snow_cover": "true" if snow > 0.0 else "false",
                        "weather_regime": regime,
                        "weather_summary": summary,
                    }
                )
                cur += dt.timedelta(days=1)

    for year in YEARS:
        rows_by_year[year].sort(key=lambda r: (str(r["weather_date"]), str(r["region_code"])))
        out_path = OUT_DIR / f"weather_daily_{year}.csv"
        write_csv_lf(out_path, fieldnames, rows_by_year[year])
        print(f"[ČHMÚ] Uloženo {out_path.name}: {len(rows_by_year[year]):,} řádků")

    return rows_by_year


# ---------------------------------------------------------------------------
# ČSÚ okresní statistiky nehodovosti a obyvatelstva (KRI05 + OBY01B)
# ---------------------------------------------------------------------------


def _risk_tier(per_10k: float) -> str:
    if per_10k < 70.0:
        return "Nízké riziko (<70/10k)"
    if per_10k < 90.0:
        return "Střední riziko (70–90/10k)"
    if per_10k < 115.0:
        return "Zvýšené riziko (90–115/10k)"
    return "Vysoké riziko (115+/10k)"


def prepare_districts_stats(
    nuts_to_info: Dict[str, Tuple[str, str]],
    centroids: Dict[Tuple[int, str], Tuple[float, float]],
) -> Dict[int, List[Dict[str, object]]]:
    print("[ČSÚ]  Stahuji KRI05 a OBY01B...")
    _, kri_raw = fetch_bytes("https://data.csu.gov.cz/opendata/sady/KRI05/distribuce/csv")
    _, oby_raw = fetch_bytes("https://data.csu.gov.cz/opendata/sady/OBY01B/distribuce/csv")

    kri_rows = csv.DictReader(io.StringIO(kri_raw.decode("utf-8-sig")))
    kri_data: Dict[Tuple[int, str], Dict[str, float]] = {}
    for r in kri_rows:
        yr_str = r["CasR"].strip()
        if yr_str not in ("2024", "2025"):
            continue
        okres = r["Uz023h.OKRES"].strip()
        kraj = r["Uz023h.KRAJ"].strip()
        code = okres if okres else ("CZ0100" if kraj == "CZ010" else "")
        if not code:
            continue
        kri_data.setdefault((int(yr_str), code), {})[r["IndicatorType"].strip()] = float(r["Hodnota"])

    oby_rows = csv.DictReader(io.StringIO(oby_raw.decode("utf-8-sig")))
    oby_data: Dict[Tuple[int, str], int] = {}
    for r in oby_rows:
        yr_str = r["CasR"].strip()
        if yr_str not in ("2024", "2025"):
            continue
        if r["POHL2"].strip() != "0" or r["IndicatorType"].strip() != "2406K":
            continue
        u = r["UZ01234B"].strip()
        if u == "CZ010":
            code = "CZ0100"
        elif len(u) == 6 and u.startswith("CZ0"):
            code = u
        else:
            continue
        oby_data[(int(yr_str), code)] = int(round(float(r["Hodnota"])))

    fieldnames = [
        "district_year",
        "year",
        "district_code",
        "district_cis_code",
        "district_name",
        "region_code",
        "region_name",
        "centroid_lat",
        "centroid_lon",
        "population",
        "official_accidents_total",
        "official_alcohol_accidents",
        "official_damage_thousand_czk",
        "official_fatalities",
        "official_serious_injuries",
        "official_light_injuries",
        "accidents_per_10k_inhabitants",
        "alcohol_share_pct",
        "risk_tier",
        "district_profile",
    ]

    result: Dict[int, List[Dict[str, object]]] = {}
    for year in YEARS:
        codes = sorted(c for (y, c) in kri_data if y == year)
        if len(codes) != 77:
            raise ValueError(f"Očekáváno 77 okresů v KRI05 pro {year}, nalezeno {len(codes)}")
        rows: List[Dict[str, object]] = []
        for district_code in codes:
            k = kri_data[(year, district_code)]
            if (year, district_code) not in oby_data:
                raise ValueError(f"Chybí obyvatelstvo OBY01B pro {district_code} ({year})")
            if district_code not in nuts_to_info:
                raise ValueError(f"Chybí okres v UI_OKRES.zip: {district_code}")
            if (year, district_code) not in centroids:
                raise ValueError(f"Chybí těžiště nehod pro {district_code} ({year})")

            required_ind = ("6073N", "6073NA", "6074N", "6076N", "6077NA", "6077NB")
            for ind in required_ind:
                if ind not in k:
                    raise ValueError(f"Chybí ukazatel {ind} pro {district_code} ({year})")

            district_cis_code, district_name = nuts_to_info[district_code]
            region_code = district_code[:5]
            region_name = REGION_NAMES[region_code]
            clat, clon = centroids[(year, district_code)]
            population = oby_data[(year, district_code)]

            acc_total = int(round(k["6073N"]))
            acc_alc = int(round(k["6073NA"]))
            dmg_ths = round(k["6074N"], 1)
            fatal = int(round(k["6076N"]))
            serious = int(round(k["6077NA"]))
            light = int(round(k["6077NB"]))

            per_10k = round(acc_total / population * 10000.0, 2)
            alc_pct = round(acc_alc / acc_total * 100.0, 2)
            tier = _risk_tier(per_10k)
            profile = (
                f"Okres {district_name} ({region_name}), rok {year}: {population} obyvatel, "
                f"{acc_total} dopravních nehod ({per_10k:.2f} na 10 tis. obyv.), "
                f"{acc_alc} pod vlivem alkoholu ({alc_pct:.2f} %), "
                f"usmrceno {fatal}, škoda {dmg_ths:.1f} tis. Kč"
            )

            rows.append(
                {
                    "district_year": f"{district_code}_{year}",
                    "year": year,
                    "district_code": district_code,
                    "district_cis_code": district_cis_code,
                    "district_name": district_name,
                    "region_code": region_code,
                    "region_name": region_name,
                    "centroid_lat": f"{clat:.5f}",
                    "centroid_lon": f"{clon:.5f}",
                    "population": population,
                    "official_accidents_total": acc_total,
                    "official_alcohol_accidents": acc_alc,
                    "official_damage_thousand_czk": f"{dmg_ths:.1f}",
                    "official_fatalities": fatal,
                    "official_serious_injuries": serious,
                    "official_light_injuries": light,
                    "accidents_per_10k_inhabitants": f"{per_10k:.2f}",
                    "alcohol_share_pct": f"{alc_pct:.2f}",
                    "risk_tier": tier,
                    "district_profile": profile,
                }
            )
        out_path = OUT_DIR / f"districts_stats_{year}.csv"
        write_csv_lf(out_path, fieldnames, rows)
        result[year] = rows
        print(f"[ČSÚ]  Uloženo {out_path.name}: {len(rows):,} řádků")

    return result


# ---------------------------------------------------------------------------
# Kontrola konzistence a propojitelnosti mezi všemi 3 kolekcemi
# ---------------------------------------------------------------------------


def verify_all(
    acc_by_year: Dict[int, List[Dict[str, object]]],
    wx_by_year: Dict[int, List[Dict[str, object]]],
    dist_by_year: Dict[int, List[Dict[str, object]]],
) -> None:
    acc_all = acc_by_year[2024] + acc_by_year[2025]
    wx_all = wx_by_year[2024] + wx_by_year[2025]
    dist_all = dist_by_year[2024] + dist_by_year[2025]

    acc_ids = {str(r["accident_id"]) for r in acc_all}
    wx_keys = {str(r["region_date"]) for r in wx_all}
    dist_keys = {str(r["district_year"]) for r in dist_all}

    assert len(acc_ids) == len(acc_all), "Duplicitní accident_id!"
    assert len(wx_keys) == len(wx_all), "Duplicitní region_date v weather_daily!"
    assert len(dist_keys) == len(dist_all), "Duplicitní district_year v districts_stats!"

    acc_rd = {str(r["region_date"]) for r in acc_all}
    acc_dy = {str(r["district_year"]) for r in acc_all}
    hit_wx = sum(1 for r in acc_all if str(r["region_date"]) in wx_keys)
    hit_dy = sum(1 for r in acc_all if str(r["district_year"]) in dist_keys)
    wx_cov = sum(1 for k in wx_keys if k in acc_rd)
    dy_cov = sum(1 for k in dist_keys if k in acc_dy)

    print("\n=== KONTROLA PROPOJITELNOSTI ===")
    print(f"accidents.region_date -> weather_daily.region_date : {hit_wx:,}/{len(acc_all):,} ({hit_wx/len(acc_all)*100:.2f} %)")
    print(f"weather_daily dny s >=1 nehodou                    : {wx_cov:,}/{len(wx_keys):,} ({wx_cov/len(wx_keys)*100:.2f} %)")
    print(f"accidents.district_year -> districts_stats         : {hit_dy:,}/{len(acc_all):,} ({hit_dy/len(acc_all)*100:.2f} %)")
    print(f"districts_stats okresy s >=1 nehodou               : {dy_cov:,}/{len(dist_keys):,} ({dy_cov/len(dist_keys)*100:.2f} %)")

    reg_acc = {str(r["region_code"]) for r in acc_all}
    reg_wx = {str(r["region_code"]) for r in wx_all}
    reg_dist = {str(r["region_code"]) for r in dist_all}
    assert reg_acc == reg_wx == reg_dist == set(REGION_NAMES), "Rozdíl v množině krajů!"
    print(f"Kraje ve všech 3 kolekcích                         : {len(reg_acc)}/14 (100.00 %)")


def main() -> int:
    t0 = time.time()
    cis_to_info, nuts_to_info = load_district_lookup()
    obec_map = load_municipality_lookup()
    acc_by_year, centroids = prepare_accidents(cis_to_info, obec_map)
    wx_by_year = prepare_weather()
    dist_by_year = prepare_districts_stats(nuts_to_info, centroids)
    verify_all(acc_by_year, wx_by_year, dist_by_year)
    print(f"\nHotovo za {time.time() - t0:.1f} s.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
