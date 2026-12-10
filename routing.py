"""
External map services (all called from the server, never from the browser):
  * Nominatim (OpenStreetMap) - place search and reverse lookup
  * OSRM                      - road distance, driving time and route geometry
If OSRM cannot be reached, a clearly-labelled straight-line estimate is used so the app
keeps working (non-functional requirement: Reliability).
"""
import math
import threading
import time

import requests

from config import Config

NOMINATIM = "https://nominatim.openstreetmap.org"
OSRM_SOURCE = "OSRM road data"
FALLBACK_SOURCE = "Estimated (straight-line fallback)"

_session = requests.Session()
_session.headers.update({"User-Agent": Config.USER_AGENT, "Accept-Language": "en"})

# Nominatim usage policy: max 1 request / second, cache repeated searches.
_geo_lock = threading.Lock()
_last_geo_call = 0.0
_cache = {}
_CACHE_TTL = 60 * 30


class ServiceError(Exception):
    pass


def _cache_get(key):
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < _CACHE_TTL:
        return hit[1]
    return None


def _cache_set(key, value):
    if len(_cache) > 500:
        _cache.clear()
    _cache[key] = (time.time(), value)


def _nominatim(path, params):
    global _last_geo_call
    with _geo_lock:
        wait = 1.05 - (time.time() - _last_geo_call)
        if wait > 0:
            time.sleep(wait)
        try:
            resp = _session.get(f"{NOMINATIM}{path}", params=params, timeout=12)
            _last_geo_call = time.time()
        except requests.RequestException as exc:
            _last_geo_call = time.time()
            raise ServiceError("Place search is unavailable right now. Check your internet connection.") from exc
    if resp.status_code != 200:
        raise ServiceError("Place search is unavailable right now. Please try again shortly.")
    return resp.json()


def _short_label(item):
    addr = item.get("address") or {}
    name = item.get("name") or ""
    if not name:
        for key in ("amenity", "shop", "tourism", "building", "road", "neighbourhood", "suburb"):
            if addr.get(key):
                name = addr[key]
                break
    if not name:
        name = (item.get("display_name") or "Selected place").split(",")[0]
    return name.strip()


def geocode(query):
    query = (query or "").strip()
    if len(query) < 2:
        return []
    key = ("geo", query.lower(), Config.GEOCODE_COUNTRIES)
    cached = _cache_get(key)
    if cached is not None:
        return cached
    params = {"q": query, "format": "jsonv2", "limit": 6, "addressdetails": 1}
    if Config.GEOCODE_COUNTRIES:
        params["countrycodes"] = Config.GEOCODE_COUNTRIES
    data = _nominatim("/search", params)
    results = []
    for item in data:
        try:
            results.append({
                "label": _short_label(item),
                "address": item.get("display_name", ""),
                "lat": float(item["lat"]),
                "lon": float(item["lon"]),
            })
        except (KeyError, ValueError, TypeError):
            continue
    _cache_set(key, results)
    return results


def reverse_geocode(lat, lon):
    key = ("rev", round(lat, 4), round(lon, 4))
    cached = _cache_get(key)
    if cached is not None:
        return cached
    data = _nominatim("/reverse", {"lat": lat, "lon": lon, "format": "jsonv2", "addressdetails": 1, "zoom": 17})
    if not isinstance(data, dict) or "lat" not in data:
        result = {"label": f"{lat:.5f}, {lon:.5f}", "address": "Dropped pin", "lat": lat, "lon": lon}
    else:
        result = {"label": _short_label(data), "address": data.get("display_name", ""), "lat": lat, "lon": lon}
    _cache_set(key, result)
    return result


# ----------------------------------------------------------------- routing
def haversine_km(a, b):
    r = 6371.0088
    p1, p2 = math.radians(a["lat"]), math.radians(b["lat"])
    dphi = p2 - p1
    dlmb = math.radians(b["lon"] - a["lon"])
    h = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlmb / 2) ** 2
    return 2 * r * math.asin(math.sqrt(h))


def _coords(points):
    return ";".join(f"{p['lon']:.6f},{p['lat']:.6f}" for p in points)


def road_matrix(points):
    """Return (distance_km matrix, duration_min matrix, source label)."""
    n = len(points)
    key = ("matrix", _coords(points))
    cached = _cache_get(key)
    if cached is not None:
        return cached
    try:
        resp = _session.get(
            f"{Config.OSRM_URL}/table/v1/driving/{_coords(points)}",
            params={"annotations": "duration,distance"}, timeout=20)
        data = resp.json()
        if resp.status_code != 200 or data.get("code") != "Ok":
            raise ServiceError(data.get("message", "OSRM error"))
        durations = data.get("durations")
        distances = data.get("distances")
        if not durations or not distances:
            raise ServiceError("OSRM returned no matrix")
        dist, dur = [], []
        for i in range(n):
            if any(v is None for v in durations[i]) or any(v is None for v in distances[i]):
                raise ServiceError("Some stops are not reachable by road")
            dist.append([v / 1000.0 for v in distances[i]])
            dur.append([v / 60.0 for v in durations[i]])
        result = (dist, dur, OSRM_SOURCE)
    except (requests.RequestException, ValueError, ServiceError):
        result = _fallback_matrix(points)
    _cache_set(key, result)
    return result


def _fallback_matrix(points):
    n = len(points)
    dist = [[0.0] * n for _ in range(n)]
    dur = [[0.0] * n for _ in range(n)]
    for i in range(n):
        for j in range(n):
            if i != j:
                km = haversine_km(points[i], points[j]) * 1.35  # typical road detour factor
                dist[i][j] = km
                dur[i][j] = km / 35.0 * 60.0  # ~35 km/h average city speed
    return dist, dur, FALLBACK_SOURCE


def road_route(points):
    """Route through points in the given order. Returns dict with geometry, totals and legs."""
    key = ("route", _coords(points))
    cached = _cache_get(key)
    if cached is not None:
        return cached
    try:
        resp = _session.get(
            f"{Config.OSRM_URL}/route/v1/driving/{_coords(points)}",
            params={"overview": "full", "geometries": "geojson", "steps": "false"}, timeout=20)
        data = resp.json()
        if resp.status_code != 200 or data.get("code") != "Ok" or not data.get("routes"):
            raise ServiceError(data.get("message", "OSRM error"))
        route = data["routes"][0]
        result = {
            "distance_km": route["distance"] / 1000.0,
            "duration_min": route["duration"] / 60.0,
            "geometry": route["geometry"]["coordinates"],  # [[lon, lat], ...]
            "legs": [{"distance_km": leg["distance"] / 1000.0, "duration_min": leg["duration"] / 60.0}
                     for leg in route.get("legs", [])],
            "source": OSRM_SOURCE,
        }
    except (requests.RequestException, ValueError, KeyError, ServiceError):
        legs = []
        geometry = [[p["lon"], p["lat"]] for p in points]
        for a, b in zip(points, points[1:]):
            km = haversine_km(a, b) * 1.35
            legs.append({"distance_km": km, "duration_min": km / 35.0 * 60.0})
        result = {
            "distance_km": sum(l["distance_km"] for l in legs),
            "duration_min": sum(l["duration_min"] for l in legs),
            "geometry": geometry,
            "legs": legs,
            "source": FALLBACK_SOURCE,
        }
    _cache_set(key, result)
    return result
