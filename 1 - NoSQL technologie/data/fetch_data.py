#!/usr/bin/env python3
"""Fetch real Central European air quality and weather data from Open-Meteo APIs.

Data sources (attribution CC BY 4.0):
- Open-Meteo Air Quality API (https://air-quality-api.open-meteo.com/v1/air-quality)
- Open-Meteo Historical Weather Archive API (https://archive-api.open-meteo.com/v1/archive)

Generates three plain JSON array files (no MongoDB Extended JSON, no NaN/Infinity):
- stations.json      (45 monitoring stations across CZ, SK, PL, DE, AT)
- measurements.json  (hourly air quality + weather readings, 14 consecutive UTC days)
- alerts.json        (contiguous EU/WHO limit exceedance episodes derived from measurements)

Uses Python standard library only.
"""

from __future__ import annotations

import argparse
import json
import math
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

AQ_API_URL = "https://air-quality-api.open-meteo.com/v1/air-quality"
WEATHER_API_URL = "https://archive-api.open-meteo.com/v1/archive"

AQ_HOURLY_VARS = [
    "pm2_5",
    "pm10",
    "nitrogen_dioxide",
    "ozone",
    "sulphur_dioxide",
    "carbon_monoxide",
    "european_aqi",
]

POLLUTANT_KEYS = [
    "pm2_5",
    "pm10",
    "nitrogen_dioxide",
    "ozone",
    "sulphur_dioxide",
    "carbon_monoxide",
]

WEATHER_HOURLY_VARS = [
    "temperature_2m",
    "relative_humidity_2m",
    "wind_speed_10m",
    "surface_pressure",
]

USER_AGENT = "CentralEuropeAQProject/1.0 (Open-Meteo CC-BY-4.0)"
DEFAULT_START_DATE = "2026-12-15"
DEFAULT_END_DATE = "2026-12-28"
BATCH_SIZE = 15
REQUEST_DELAY_S = 1.0
MAX_RETRIES = 5
RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}
MIN_ALERT_DURATION_HOURS = 2

# (limit_value, high_threshold, critical_threshold) in ug/m3
ALERT_RULES: dict[str, tuple[float, float, float]] = {
    "pm2_5": (25.0, 50.0, 75.0),
    "pm10": (50.0, 100.0, 150.0),
    "nitrogen_dioxide": (40.0, 60.0, 100.0),
    "sulphur_dioxide": (40.0, 80.0, 125.0),
    "ozone": (100.0, 120.0, 180.0),
    "carbon_monoxide": (4000.0, 7000.0, 10000.0),
}

# 45 real Central European monitoring stations: CZ (16), SK (7), PL (9), DE (7), AT (6)
# Tuple: (station_code, name, city, country, region, station_type, elevation_m, lat, lon)
STATIONS: list[tuple[str, str, str, str, str, str, int, float, float]] = [
    # CZ (16 — covers all 14 Czech regions)
    ("CZ-PRG-01", "Praha – Smíchov", "Praha", "CZ", "Hlavní město Praha", "traffic", 198, 50.0731, 14.4036),
    ("CZ-KLD-01", "Kladno – Švermov", "Kladno", "CZ", "Středočeský kraj", "suburban", 355, 50.1636, 14.1153),
    ("CZ-BRN-01", "Brno – Svatoplukova", "Brno", "CZ", "Jihomoravský kraj", "traffic", 215, 49.2089, 16.6401),
    ("CZ-KVA-01", "Karlovy Vary – Rybáře", "Karlovy Vary", "CZ", "Karlovarský kraj", "suburban", 380, 50.2325, 12.8712),
    ("CZ-OSR-01", "Ostrava – Přívoz", "Ostrava", "CZ", "Moravskoslezský kraj", "urban", 206, 49.8565, 18.2683),
    ("CZ-KAR-01", "Karviná – ZÚ", "Karviná", "CZ", "Moravskoslezský kraj", "urban", 232, 49.8540, 18.5417),
    ("CZ-OPA-01", "Opava – Kateřinky", "Opava", "CZ", "Moravskoslezský kraj", "suburban", 255, 49.9486, 17.9164),
    ("CZ-PLZ-01", "Plzeň – Slovany", "Plzeň", "CZ", "Plzeňský kraj", "urban", 330, 49.7267, 13.3958),
    ("CZ-LIB-01", "Liberec – Rochlice", "Liberec", "CZ", "Liberecký kraj", "urban", 395, 50.7536, 15.0686),
    ("CZ-OLO-01", "Olomouc – Šmeralova", "Olomouc", "CZ", "Olomoucký kraj", "urban", 215, 49.5917, 17.2625),
    ("CZ-UST-01", "Ústí nad Labem – město", "Ústí nad Labem", "CZ", "Ústecký kraj", "traffic", 145, 50.6607, 14.0323),
    ("CZ-HKR-01", "Hradec Králové – Brněnská", "Hradec Králové", "CZ", "Královéhradecký kraj", "traffic", 242, 50.1972, 15.8475),
    ("CZ-PCE-01", "Pardubice – Dukla", "Pardubice", "CZ", "Pardubický kraj", "urban", 226, 50.0256, 15.7644),
    ("CZ-CBU-01", "České Budějovice – Antala Staška", "České Budějovice", "CZ", "Jihočeský kraj", "urban", 388, 48.9839, 14.4803),
    ("CZ-ZLN-01", "Zlín – Smetanova", "Zlín", "CZ", "Zlínský kraj", "urban", 235, 49.2244, 17.6628),
    ("CZ-KOS-01", "Košetice – Observatoř", "Košetice", "CZ", "Kraj Vysočina", "background", 534, 49.5733, 15.0803),
    # SK (7)
    ("SK-BTS-01", "Bratislava – Trnavské mýto", "Bratislava", "SK", "Bratislavský kraj", "traffic", 139, 48.1583, 17.1286),
    ("SK-TRN-01", "Trnava – Kollárova", "Trnava", "SK", "Trnavský kraj", "suburban", 146, 48.3709, 17.5833),
    ("SK-NTR-01", "Nitra – Janíkovce", "Nitra", "SK", "Nitriansky kraj", "suburban", 149, 48.2856, 18.1319),
    ("SK-ZIL-01", "Žilina – Obežná", "Žilina", "SK", "Žilinský kraj", "urban", 355, 49.2117, 18.7706),
    ("SK-BBY-01", "Banská Bystrica – Štefánikovo nábrežie", "Banská Bystrica", "SK", "Banskobystrický kraj", "traffic", 346, 48.7336, 19.1525),
    ("SK-KSC-01", "Košice – Štefánikova", "Košice", "SK", "Košický kraj", "traffic", 208, 48.7222, 21.2611),
    ("SK-POP-01", "Stará Lesná – EMEP", "Vysoké Tatry", "SK", "Prešovský kraj", "background", 808, 49.1519, 20.2886),
    # PL (9)
    ("PL-WAW-01", "Warszawa – Aleja Niepodległości", "Warszawa", "PL", "Mazowieckie", "traffic", 113, 52.2193, 21.0047),
    ("PL-KRK-01", "Kraków – Aleja Krasińskiego", "Kraków", "PL", "Małopolskie", "traffic", 207, 50.0577, 19.9262),
    ("PL-KTW-01", "Katowice – Kossutha", "Katowice", "PL", "Śląskie", "urban", 290, 50.2646, 18.9750),
    ("PL-WRO-01", "Wrocław – Korzeniowskiego", "Wrocław", "PL", "Dolnośląskie", "urban", 118, 51.1294, 17.0293),
    ("PL-POZ-01", "Poznań – Polanka", "Poznań", "PL", "Wielkopolskie", "urban", 74, 52.3988, 16.9600),
    ("PL-GDA-01", "Gdańsk – Wrzeszcz", "Gdańsk", "PL", "Pomorskie", "urban", 14, 54.3803, 18.6203),
    ("PL-LOD-01", "Łódź – Gdańska", "Łódź", "PL", "Łódzkie", "urban", 215, 51.7754, 19.4509),
    ("PL-SZC-01", "Szczecin – Piłsudskiego", "Szczecin", "PL", "Zachodniopomorskie", "traffic", 25, 53.4322, 14.5539),
    ("PL-ZAK-01", "Zakopane – Sienkiewicza", "Zakopane", "PL", "Małopolskie", "suburban", 847, 49.2936, 19.9601),
    # DE (7)
    ("DE-BER-01", "Berlin – Neukölln", "Berlin", "DE", "Berlin", "urban", 35, 52.4895, 13.4308),
    ("DE-MUC-01", "München – Landshuter Allee", "München", "DE", "Bayern", "traffic", 520, 48.1497, 11.5364),
    ("DE-DRS-01", "Dresden – Winckelmannstraße", "Dresden", "DE", "Sachsen", "urban", 118, 51.0363, 13.7306),
    ("DE-LEJ-01", "Leipzig – Mitte", "Leipzig", "DE", "Sachsen", "traffic", 115, 51.3442, 12.3775),
    ("DE-NUE-01", "Nürnberg – Bahnhof", "Nürnberg", "DE", "Bayern", "urban", 310, 49.4458, 11.0825),
    ("DE-FRA-01", "Frankfurt am Main – Ost", "Frankfurt am Main", "DE", "Hessen", "urban", 102, 50.1253, 8.7463),
    ("DE-BJR-01", "Brotjacklriegel – UBA", "Schöfweg", "DE", "Bayern", "background", 1016, 48.8172, 13.2219),
    # AT (6)
    ("AT-VIE-01", "Wien – Stephansplatz", "Wien", "AT", "Wien", "urban", 172, 48.2085, 16.3731),
    ("AT-ILL-01", "Illmitz – Neusiedler See", "Illmitz", "AT", "Burgenland", "background", 117, 47.7700, 16.7664),
    ("AT-GRZ-01", "Graz – Don Bosco", "Graz", "AT", "Steiermark", "traffic", 353, 47.0569, 15.4167),
    ("AT-LNZ-01", "Linz – Neue Welt", "Linz", "AT", "Oberösterreich", "urban", 265, 48.2731, 14.3114),
    ("AT-SZG-01", "Salzburg – Rudolfsplatz", "Salzburg", "AT", "Salzburg", "traffic", 424, 47.7989, 13.0542),
    ("AT-SBK-01", "Sonnblick – Observatorium", "Rauris", "AT", "Salzburg", "background", 3106, 47.0540, 12.9574),
]


def clean_float(val: Any, digits: int = 1) -> float | None:
    """Return rounded finite float or None (never NaN/Infinity)."""
    if val is None:
        return None
    f = float(val)
    if not math.isfinite(f):
        return None
    return round(f, digits)


def clean_int(val: Any) -> int | None:
    """Return rounded finite int or None (never NaN/Infinity)."""
    if val is None:
        return None
    f = float(val)
    if not math.isfinite(f):
        return None
    return int(round(f))


def aqi_to_category(aqi: int | None) -> str | None:
    """Map European AQI numeric value to 5-tier category label."""
    if aqi is None:
        return None
    if aqi <= 20:
        return "Good"
    if aqi <= 40:
        return "Fair"
    if aqi <= 60:
        return "Moderate"
    if aqi <= 80:
        return "Poor"
    return "Very Poor"


def to_iso_utc(raw_time: str) -> str:
    """Convert Open-Meteo timestamp 'YYYY-MM-DDTHH:MM' to 'YYYY-MM-DDTHH:MM:00Z'."""
    if raw_time.endswith("Z"):
        return raw_time
    if len(raw_time) == 16:
        return f"{raw_time}:00Z"
    dt = datetime.fromisoformat(raw_time)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    else:
        dt = dt.astimezone(timezone.utc)
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_iso_utc(ts: str) -> datetime:
    """Parse 'YYYY-MM-DDTHH:MM:SSZ' into timezone-aware UTC datetime."""
    return datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone(timezone.utc)


def format_iso_utc(dt: datetime) -> str:
    """Format UTC datetime as 'YYYY-MM-DDTHH:MM:SSZ'."""
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def fetch_json_with_retry(base_url: str, params: dict[str, str], timeout: int = 30) -> list[dict[str, Any]]:
    """Fetch Open-Meteo JSON payload with rate-limit handling and exponential backoff."""
    query = urllib.parse.urlencode(params, safe=",")
    url = f"{base_url}?{query}"

    for attempt in range(MAX_RETRIES + 1):
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8")
            payload = json.loads(raw)
            if isinstance(payload, dict):
                if payload.get("error"):
                    raise RuntimeError(f"Open-Meteo API error: {payload.get('reason', payload)}")
                return [payload]
            if isinstance(payload, list):
                return payload
            raise RuntimeError(f"Unexpected API response type: {type(payload).__name__}")
        except urllib.error.HTTPError as exc:
            if exc.code in RETRYABLE_STATUS_CODES and attempt < MAX_RETRIES:
                retry_after = exc.headers.get("Retry-After") if exc.headers else None
                wait_s: float
                if retry_after:
                    try:
                        wait_s = max(float(retry_after), 1.0)
                    except ValueError:
                        wait_s = float(2**attempt)
                else:
                    wait_s = float(2**attempt)
                print(f"  HTTP {exc.code} on attempt {attempt + 1}/{MAX_RETRIES + 1}; retrying in {wait_s:.1f}s...")
                time.sleep(wait_s)
                continue
            body = exc.read().decode("utf-8", errors="replace")[:300]
            raise RuntimeError(f"HTTP {exc.code} from {base_url}: {body}") from exc
        except (urllib.error.URLError, TimeoutError) as exc:
            if attempt < MAX_RETRIES:
                wait_s = float(2**attempt)
                print(f"  Network error ({exc}) on attempt {attempt + 1}/{MAX_RETRIES + 1}; retrying in {wait_s:.1f}s...")
                time.sleep(wait_s)
                continue
            raise RuntimeError(f"Request failed after {MAX_RETRIES + 1} attempts for {base_url}: {exc}") from exc

    raise RuntimeError(f"Exhausted retries for {base_url}")


def build_stations() -> list[dict[str, Any]]:
    """Build station metadata documents with GeoJSON Point coordinates [lon, lat]."""
    base_cal_date = date(2026, 6, 1)
    max_offset_days = (date(2026, 11, 30) - base_cal_date).days  # 182 days across 2026-06..2026-11

    docs: list[dict[str, Any]] = []
    for st_idx, (code, name, city, country, region, st_type, elev, lat, lon) in enumerate(STATIONS):
        sensors = []
        for pol_idx, pol in enumerate(POLLUTANT_KEYS):
            offset = (st_idx * 17 + pol_idx * 29) % (max_offset_days + 1)
            cal_date = (base_cal_date + timedelta(days=offset)).isoformat()
            sensors.append(
                {
                    "pollutant": pol,
                    "unit": "µg/m³",
                    "calibration_date": cal_date,
                }
            )
        docs.append(
            {
                "_id": code,
                "station_code": code,
                "name": name,
                "city": city,
                "country": country,
                "region": region,
                "station_type": st_type,
                "elevation_m": int(elev),
                "location": {
                    "type": "Point",
                    "coordinates": [round(lon, 4), round(lat, 4)],
                },
                "sensors": sensors,
            }
        )
    return docs


def fetch_measurements(start_date: str, end_date: str) -> list[dict[str, Any]]:
    """Fetch and merge hourly air quality and weather readings for all stations."""
    measurements: list[dict[str, Any]] = []
    total = len(STATIONS)

    for start_idx in range(0, total, BATCH_SIZE):
        chunk = STATIONS[start_idx : start_idx + BATCH_SIZE]
        end_idx = start_idx + len(chunk)
        lats = ",".join(f"{item[7]:.4f}" for item in chunk)
        lons = ",".join(f"{item[8]:.4f}" for item in chunk)

        print(f"Fetching batch {start_idx + 1}-{end_idx}/{total}: Air Quality API...")
        aq_results = fetch_json_with_retry(
            AQ_API_URL,
            {
                "latitude": lats,
                "longitude": lons,
                "hourly": ",".join(AQ_HOURLY_VARS),
                "start_date": start_date,
                "end_date": end_date,
                "timezone": "UTC",
            },
        )
        time.sleep(REQUEST_DELAY_S)

        print(f"Fetching batch {start_idx + 1}-{end_idx}/{total}: Weather Archive API...")
        w_results = fetch_json_with_retry(
            WEATHER_API_URL,
            {
                "latitude": lats,
                "longitude": lons,
                "hourly": ",".join(WEATHER_HOURLY_VARS),
                "start_date": start_date,
                "end_date": end_date,
                "timezone": "UTC",
            },
        )
        if end_idx < total:
            time.sleep(REQUEST_DELAY_S)

        if len(aq_results) != len(chunk) or len(w_results) != len(chunk):
            raise RuntimeError(
                f"Batch count mismatch: expected {len(chunk)}, got AQ={len(aq_results)}, Weather={len(w_results)}"
            )

        for station, aq_item, w_item in zip(chunk, aq_results, w_results):
            station_code = station[0]
            aq_h = aq_item["hourly"]
            w_h = w_item["hourly"]

            aq_times = aq_h["time"]
            w_times = w_h["time"]
            if aq_times != w_times:
                raise RuntimeError(f"Timestamp mismatch for station {station_code}")

            for i, raw_ts in enumerate(aq_times):
                pollutants = {
                    "pm2_5": clean_float(aq_h["pm2_5"][i], 1),
                    "pm10": clean_float(aq_h["pm10"][i], 1),
                    "nitrogen_dioxide": clean_float(aq_h["nitrogen_dioxide"][i], 1),
                    "ozone": clean_float(aq_h["ozone"][i], 1),
                    "sulphur_dioxide": clean_float(aq_h["sulphur_dioxide"][i], 1),
                    "carbon_monoxide": clean_float(aq_h["carbon_monoxide"][i], 1),
                }
                aqi_eu = clean_int(aq_h["european_aqi"][i])
                weather = {
                    "temperature_c": clean_float(w_h["temperature_2m"][i], 1),
                    "relative_humidity_pct": clean_int(w_h["relative_humidity_2m"][i]),
                    "wind_speed_kmh": clean_float(w_h["wind_speed_10m"][i], 1),
                    "surface_pressure_hpa": clean_float(w_h["surface_pressure"][i], 1),
                }

                all_present = (
                    aqi_eu is not None
                    and all(v is not None for v in pollutants.values())
                    and all(v is not None for v in weather.values())
                )
                flags = ["valid" if all_present else "incomplete_reading"]
                if pollutants["pm10"] is not None and pollutants["pm10"] > 50.0:
                    flags.append("pm10_exceeded")
                if pollutants["pm2_5"] is not None and pollutants["pm2_5"] > 25.0:
                    flags.append("pm25_exceeded")
                if pollutants["nitrogen_dioxide"] is not None and pollutants["nitrogen_dioxide"] > 40.0:
                    flags.append("no2_exceeded")
                if pollutants["sulphur_dioxide"] is not None and pollutants["sulphur_dioxide"] > 40.0:
                    flags.append("so2_exceeded")
                if pollutants["ozone"] is not None and pollutants["ozone"] > 100.0:
                    flags.append("o3_exceeded")
                if (
                    weather["wind_speed_kmh"] is not None
                    and weather["relative_humidity_pct"] is not None
                    and weather["temperature_c"] is not None
                    and weather["wind_speed_kmh"] < 5.0
                    and weather["relative_humidity_pct"] >= 80
                    and weather["temperature_c"] <= 5.0
                ):
                    flags.append("low_wind_inversion")

                measurements.append(
                    {
                        "station_code": station_code,
                        "measured_at": to_iso_utc(raw_ts),
                        "aqi_european": aqi_eu,
                        "aqi_category": aqi_to_category(aqi_eu),
                        "pollutants": pollutants,
                        "weather": weather,
                        "quality_flags": flags,
                    }
                )

    return measurements


def alert_guidance(pollutant: str, severity: str) -> tuple[list[str], list[str]]:
    """Return affected_groups and recommended_actions tailored to pollutant and severity."""
    if severity == "warning":
        groups = ["children", "elderly", "people_with_respiratory_conditions"]
        actions = [
            "limit_prolonged_outdoor_exertion",
            "monitor_air_quality_updates",
            "keep_medication_accessible_for_sensitive_groups",
        ]
    elif severity == "high":
        groups = [
            "children",
            "elderly",
            "people_with_respiratory_conditions",
            "people_with_cardiovascular_conditions",
            "outdoor_workers",
        ]
        actions = [
            "reduce_outdoor_physical_activity",
            "close_windows_during_peak_hours",
            "prefer_indoor_air_filtration",
            "consider_ffp2_mask_for_sensitive_groups",
        ]
    else:  # critical
        groups = [
            "children",
            "elderly",
            "people_with_respiratory_conditions",
            "people_with_cardiovascular_conditions",
            "outdoor_workers",
            "general_public",
        ]
        actions = [
            "avoid_outdoor_strenuous_activity",
            "stay_indoors_with_windows_closed",
            "use_hepa_air_purifier_indoors",
            "wear_ffp2_mask_outdoors",
        ]

    if pollutant in {"pm2_5", "pm10"} and severity in {"high", "critical"}:
        actions.append("avoid_solid_fuel_heating_if_possible")
    elif pollutant == "nitrogen_dioxide":
        actions.append("avoid_busy_road_corridors")
    elif pollutant == "sulphur_dioxide":
        actions.append("limit_exposure_near_industrial_sources")
    elif pollutant == "ozone":
        actions.append("reschedule_outdoor_activity_to_early_morning")

    return groups, actions


def derive_alerts(measurements: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Derive contiguous exceedance alerts directly from hourly measurements."""
    by_station: dict[str, list[dict[str, Any]]] = {}
    for row in measurements:
        by_station.setdefault(row["station_code"], []).append(row)

    raw_alerts: list[dict[str, Any]] = []
    for station_code, rows in by_station.items():
        rows.sort(key=lambda r: r["measured_at"])
        dts = [parse_iso_utc(r["measured_at"]) for r in rows]

        for pollutant, (limit_val, high_thr, crit_thr) in ALERT_RULES.items():
            ep_dts: list[datetime] = []
            ep_vals: list[float] = []

            def flush_episode() -> None:
                if len(ep_vals) >= MIN_ALERT_DURATION_HOURS:
                    peak = round(max(ep_vals), 1)
                    if peak >= crit_thr:
                        severity = "critical"
                    elif peak >= high_thr:
                        severity = "high"
                    else:
                        severity = "warning"
                    affected_groups, recommended_actions = alert_guidance(pollutant, severity)
                    raw_alerts.append(
                        {
                            "station_code": station_code,
                            "started_at": format_iso_utc(ep_dts[0]),
                            "ended_at": format_iso_utc(ep_dts[-1] + timedelta(hours=1)),
                            "duration_hours": len(ep_vals),
                            "pollutant": pollutant,
                            "severity": severity,
                            "peak_value": peak,
                            "limit_value": float(limit_val),
                            "affected_groups": affected_groups,
                            "recommended_actions": recommended_actions,
                        }
                    )

            for dt, row in zip(dts, rows):
                val = row["pollutants"].get(pollutant)
                exceeded = val is not None and float(val) > limit_val
                if exceeded:
                    if ep_dts and (dt - ep_dts[-1]) != timedelta(hours=1):
                        flush_episode()
                        ep_dts = []
                        ep_vals = []
                    ep_dts.append(dt)
                    ep_vals.append(float(val))
                else:
                    if ep_vals:
                        flush_episode()
                        ep_dts = []
                        ep_vals = []
            if ep_vals:
                flush_episode()

    raw_alerts.sort(key=lambda a: (a["started_at"], a["station_code"], a["pollutant"]))
    alerts: list[dict[str, Any]] = []
    for idx, item in enumerate(raw_alerts, start=1):
        alerts.append({"alert_id": f"ALT-{idx:04d}", **item})
    return alerts


def write_json_array(path: Path, data: list[dict[str, Any]]) -> None:
    """Write standard UTF-8 LF JSON array file with allow_nan=False."""
    with path.open("w", encoding="utf-8", newline="\n") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2, allow_nan=False)
        fh.write("\n")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Download Central European air quality & weather data from Open-Meteo (CC BY 4.0)."
    )
    parser.add_argument("--start-date", default=DEFAULT_START_DATE, help="Start date YYYY-MM-DD (UTC)")
    parser.add_argument("--end-date", default=DEFAULT_END_DATE, help="End date YYYY-MM-DD (UTC)")
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path(__file__).resolve().parent,
        help="Target directory for output JSON files",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    out_dir: Path = args.output_dir
    out_dir.mkdir(parents=True, exist_ok=True)

    start_d = date.fromisoformat(args.start_date)
    end_d = date.fromisoformat(args.end_date)
    if end_d < start_d:
        raise ValueError("end-date must not be earlier than start-date")
    days = (end_d - start_d).days + 1
    print(f"Preparing dataset for {len(STATIONS)} stations, {args.start_date}..{args.end_date} ({days} days UTC)")

    stations = build_stations()
    measurements = fetch_measurements(args.start_date, args.end_date)
    alerts = derive_alerts(measurements)

    stations_path = out_dir / "stations.json"
    measurements_path = out_dir / "measurements.json"
    alerts_path = out_dir / "alerts.json"

    write_json_array(stations_path, stations)
    write_json_array(measurements_path, measurements)
    write_json_array(alerts_path, alerts)

    for p, items in (
        (stations_path, stations),
        (measurements_path, measurements),
        (alerts_path, alerts),
    ):
        size_mb = p.stat().st_size / (1024 * 1024)
        print(f"Saved {p.name}: {len(items)} records, {size_mb:.2f} MB ({p.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
