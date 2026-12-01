"""Real geographic demand (OSM buildings & land-use) and Brownfield tower ingestion.

Replaces uniform random road-intersection weights with population-weighted demand clusters from
`osmnx.features_from_address()`, and ingests existing legacy towers from uploaded CSVs or the
OpenCelliD API so the planner can solve brownfield ISP expansion rather than greenfield-only.
"""
import csv
import io
import json
import math
import random
import time
import urllib.error
import urllib.parse
import urllib.request

import planner as P
from interface import BASE_COST, RADIUS

OSM_DEMAND_TAGS = {
    "building": True,
    "amenity": ["hospital", "clinic", "school", "university", "college", "marketplace"],
    "landuse": ["residential", "commercial", "retail", "industrial"],
}

DEFAULT_EXISTING_CAPACITY = {"mid": 250, "high": 500}


def _clean_tag(val):
    if val is None:
        return ""
    if isinstance(val, float) and math.isnan(val):
        return ""
    s = str(val).strip().lower()
    return "" if s in ("nan", "none", "null") else s


def _parse_levels(val):
    s = _clean_tag(val)
    if not s:
        return None
    try:
        lvl = float(s.split(";")[0].split("-")[0].strip())
        if math.isfinite(lvl) and lvl > 0:
            return min(20, max(1, int(round(lvl))))
    except ValueError:
        pass
    return None


def classify_osm_feature(rec):
    """Map an OSM building/amenity/landuse record to `(weight, category, label)`."""
    building = _clean_tag(rec.get("building"))
    amenity = _clean_tag(rec.get("amenity"))
    landuse = _clean_tag(rec.get("landuse"))
    shop = _clean_tag(rec.get("shop"))
    raw_name = rec.get("name")
    label = "" if (raw_name is None or (isinstance(raw_name, float) and math.isnan(raw_name))) else str(raw_name).strip()

    tags = {building, amenity, landuse, shop} - {""}
    if amenity in ("hospital", "clinic") or building in ("hospital", "clinic"):
        return 18, "hospital", label or "hospital"
    if building in ("apartments", "dormitory"):
        levels = _parse_levels(rec.get("building:levels"))
        w = min(30, 10 + 3 * levels) if levels else 14
        return w, "apartments", label or "apartments"
    if tags & {"commercial", "retail", "office", "supermarket", "mall", "marketplace"} or shop:
        return 12, "commercial", label or "commercial"
    if amenity in ("school", "university", "college") or building in ("school", "university", "college"):
        return 11, "school", label or "school"
    if building in ("industrial", "warehouse") or landuse == "industrial":
        return 7, "industrial", label or "industrial"
    if building in ("residential", "house", "terrace", "detached", "semidetached_house") or landuse == "residential":
        return 6, "residential", label or "residential"
    if building and building != "no":
        return 4, "building", label or f"building:{building}"
    return 3, "landuse", label or "landuse"


def osm_features(place, dist=3000, attempts=3, on_retry=None):
    """Fetch real building footprints and land-use features around `place` via OSMnx."""
    if not place or not place.strip() or not math.isfinite(dist) or dist <= 0:
        raise ValueError("Enter a place and a positive OSM radius.")
    import osmnx as ox

    previous_timeout = ox.settings.requests_timeout
    ox.settings.requests_timeout = min(previous_timeout, 45)
    last = None
    try:
        for attempt in range(1, attempts + 1):
            try:
                gdf = ox.features_from_address(place, tags=OSM_DEMAND_TAGS, dist=dist)
                return gdf
            except Exception as exc:
                if type(exc).__name__ == "InsufficientResponseError":
                    return None
                last = exc
                if attempt == attempts or not P._is_transient(exc):
                    break
                delay = 2.0 ** (attempt - 1) * 3.0
                if on_retry:
                    on_retry(attempt, attempts, delay, exc)
                time.sleep(delay)
    finally:
        ox.settings.requests_timeout = previous_timeout

    raise P.OsmFetchError(
        f"Could not fetch OSM demand buildings for {place!r} after {attempts} attempt(s): "
        f"{type(last).__name__}: {last}."
    ) from last


def snap_latlon_to_graph(G, lat, lon, max_dist_m=1500.0):
    """Snap a GPS coordinate `(lat, lon)` to the nearest node in `G` within `max_dist_m`."""
    if not G.number_of_nodes() or not (math.isfinite(lat) and math.isfinite(lon)):
        return None, math.inf
    cos_lat = math.cos(math.radians(lat))
    best_node, best_d = None, math.inf
    for n, d in G.nodes(data=True):
        dy = (lat - d["lat"]) * 111_320.0
        dx = (lon - d["lon"]) * 111_320.0 * cos_lat
        dist = math.hypot(dx, dy)
        if dist < best_d:
            best_d = dist
            best_node = n
    if best_d > max_dist_m:
        return None, best_d
    return best_node, best_d


def snap_xy_to_graph(G, x, y, max_dist_m=1500.0):
    """Snap projected `(x, y)` metres to the nearest node in `G` within `max_dist_m`."""
    if not G.number_of_nodes() or not (math.isfinite(x) and math.isfinite(y)):
        return None, math.inf
    best_node, best_d = None, math.inf
    for n, d in G.nodes(data=True):
        dist = math.hypot(x - d["x"], y - d["y"])
        if dist < best_d:
            best_d = dist
            best_node = n
    if best_d > max_dist_m:
        return None, best_d
    return best_node, best_d


def _iter_records(features):
    if features is None:
        return
    if hasattr(features, "iterrows"):
        for _, row in features.iterrows():
            yield row.to_dict() if hasattr(row, "to_dict") else dict(row)
    else:
        for item in features:
            yield item


def _feature_latlon(rec):
    if "lat" in rec and "lon" in rec:
        try:
            lat, lon = float(rec["lat"]), float(rec["lon"])
            if math.isfinite(lat) and math.isfinite(lon):
                return lat, lon
        except (TypeError, ValueError):
            pass
    geom = rec.get("geometry")
    if geom is None or getattr(geom, "is_empty", False):
        return None
    if getattr(geom, "geom_type", "") == "Point":
        pt = geom
    else:
        pt = geom.representative_point() if hasattr(geom, "representative_point") else geom.centroid
    lat, lon = float(pt.y), float(pt.x)
    return (lat, lon) if (math.isfinite(lat) and math.isfinite(lon)) else None


def extract_osm_demand(G, features, max_points=60, max_snap_m=1500.0):
    """Aggregate OSM buildings/land-use into at most `max_points` road-snapped demand clusters.

    Returns `(D, stats)` where each item in `D` carries `{"node", "w", "category", "buildings",
    "label", "source"}`.
    """
    buckets = {}
    total_features = snapped_features = 0
    category_counts = {}

    for rec in _iter_records(features):
        total_features += 1
        coords = _feature_latlon(rec)
        if coords is None:
            continue
        node, _ = snap_latlon_to_graph(G, coords[0], coords[1], max_dist_m=max_snap_m)
        if node is None:
            continue
        snapped_features += 1
        w, cat, label = classify_osm_feature(rec)
        category_counts[cat] = category_counts.get(cat, 0) + 1
        entry = buckets.get(node)
        if entry is None:
            buckets[node] = {
                "node": node,
                "w": w,
                "buildings": 1,
                "category": cat,
                "top_w": w,
                "label": label,
            }
        else:
            entry["w"] += w
            entry["buildings"] += 1
            if w > entry["top_w"]:
                entry["top_w"] = w
                entry["category"] = cat
                entry["label"] = label

    if not buckets:
        return [], {
            "features_total": total_features,
            "features_snapped": 0,
            "clusters": 0,
            "category_counts": {},
            "total_weight": 0,
        }

    # Merge occupied nodes down to `max_points` spatial-weighted anchors while conserving weight.
    nodes_list = sorted(buckets.keys())
    if max_points > 0 and len(nodes_list) > max_points:
        anchors = [max(nodes_list, key=lambda n: (buckets[n]["w"], -n))]
        anchor_set = set(anchors)
        remaining = [n for n in nodes_list if n not in anchor_set]
        while len(anchors) < max_points and remaining:
            best_n = max(
                remaining,
                key=lambda n: (
                    min(
                        math.hypot(
                            G.nodes[n]["x"] - G.nodes[a]["x"],
                            G.nodes[n]["y"] - G.nodes[a]["y"],
                        )
                        for a in anchors
                    )
                    * (0.5 + math.log1p(buckets[n]["w"]))
                ),
            )
            anchors.append(best_n)
            anchor_set.add(best_n)
            remaining.remove(best_n)

        merged = {a: dict(buckets[a]) for a in anchors}
        for n in remaining:
            nx_m, ny_m = G.nodes[n]["x"], G.nodes[n]["y"]
            nearest_a = min(
                anchors,
                key=lambda a: math.hypot(nx_m - G.nodes[a]["x"], ny_m - G.nodes[a]["y"]),
            )
            merged[nearest_a]["w"] += buckets[n]["w"]
            merged[nearest_a]["buildings"] += buckets[n]["buildings"]
            if buckets[n]["top_w"] > merged[nearest_a]["top_w"]:
                merged[nearest_a]["top_w"] = buckets[n]["top_w"]
                merged[nearest_a]["category"] = buckets[n]["category"]
                merged[nearest_a]["label"] = buckets[n]["label"]
        buckets = merged

    D = [
        {
            "node": n,
            "w": int(max(1, b["w"])),
            "category": b["category"],
            "buildings": int(b["buildings"]),
            "label": b["label"],
            "source": "osm",
        }
        for n, b in sorted(buckets.items())
    ]
    stats = {
        "features_total": total_features,
        "features_snapped": snapped_features,
        "clusters": len(D),
        "category_counts": category_counts,
        "total_weight": sum(d["w"] for d in D),
    }
    return D, stats


def parse_brownfield_csv(raw):
    """Parse uploaded ISP or OpenCelliD CSV into existing tower specs + warning strings."""
    text = raw.decode("utf-8", errors="replace") if isinstance(raw, (bytes, bytearray)) else str(raw)
    text = text.strip()
    if not text:
        return [], ["Uploaded CSV is empty."]

    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        return [], ["CSV header row is missing."]

    towers = []
    warnings = []
    for row_idx, raw_row in enumerate(reader, 2):
        row = {str(k).strip().lower(): ("" if v is None else str(v).strip())
               for k, v in raw_row.items() if k is not None}

        lat_str = row.get("lat") or row.get("latitude")
        lon_str = row.get("lon") or row.get("lng") or row.get("longitude")
        x_str = row.get("x")
        y_str = row.get("y")

        lat = lon = x_m = y_m = None
        if lat_str and lon_str:
            try:
                lat, lon = float(lat_str), float(lon_str)
            except ValueError:
                warnings.append(f"Row {row_idx}: invalid lat/lon ({lat_str!r}, {lon_str!r}), skipped.")
                continue
            if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
                warnings.append(f"Row {row_idx}: out-of-range lat/lon ({lat}, {lon}), skipped.")
                continue
        elif x_str and y_str:
            try:
                x_m, y_m = float(x_str), float(y_str)
            except ValueError:
                warnings.append(f"Row {row_idx}: invalid x/y ({x_str!r}, {y_str!r}), skipped.")
                continue
        else:
            warnings.append(f"Row {row_idx}: missing coordinates (lat/lon or x/y), skipped.")
            continue

        cap_str = row.get("capacity_mbps") or row.get("capacity") or row.get("cap")
        range_str = row.get("range")
        tier_str = (row.get("tier") or "").lower()

        cap = None
        if cap_str:
            try:
                cap = max(0, int(round(float(cap_str))))
            except ValueError:
                warnings.append(f"Row {row_idx}: invalid capacity {cap_str!r}, using tier default.")

        if tier_str in ("mid", "high"):
            tier = tier_str
        elif range_str:
            try:
                tier = "high" if float(range_str) >= 1200.0 else "mid"
            except ValueError:
                tier = "mid"
        elif cap is not None and cap >= 400:
            tier = "high"
        else:
            tier = "mid"

        if cap is None:
            cap = DEFAULT_EXISTING_CAPACITY[tier]

        label = (
            row.get("tower_id")
            or row.get("name")
            or row.get("id")
            or row.get("cell")
            or row.get("cellid")
            or f"LEGACY-{len(towers) + 1}"
        )
        towers.append({
            "lat": lat,
            "lon": lon,
            "x": x_m,
            "y": y_m,
            "tier": tier,
            "capacity_mbps": cap,
            "label": label,
            "radio": row.get("radio", ""),
        })
    return towers, warnings


def sample_brownfield_towers(G, n=3, seed=0):
    """Pick `n` realistic legacy tower specs inside `G` (for demos and CSV templates)."""
    nodes = sorted(G.nodes)
    if not nodes or n <= 0:
        return []
    rng = random.Random(seed + 7919)
    chosen = rng.sample(nodes, min(n, len(nodes)))
    out = []
    for idx, node in enumerate(chosen, 1):
        nd = G.nodes[node]
        tier = "high" if idx == 1 else "mid"
        cap = 250 if tier == "high" else 150
        out.append({
            "tower_id": f"LEGACY-{idx}",
            "lat": round(nd["lat"], 6),
            "lon": round(nd["lon"], 6),
            "tier": tier,
            "capacity_mbps": cap,
            "label": f"LEGACY-{idx}",
        })
    return out


def sample_brownfield_csv(G, n=3, seed=0):
    """Return a ready-to-upload Brownfield CSV string matched to `G`'s coordinates."""
    rows = sample_brownfield_towers(G, n=n, seed=seed)
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=["tower_id", "lat", "lon", "tier", "capacity_mbps"])
    writer.writeheader()
    for r in rows:
        writer.writerow({k: r[k] for k in ("tower_id", "lat", "lon", "tier", "capacity_mbps")})
    return buf.getvalue()


def fetch_opencellid_towers(G, api_key, radio=None, limit=50, timeout=15):
    """Fetch real cell towers from OpenCelliD inside a <= 4 km^2 box centered on `G`."""
    key = (api_key or "").strip()
    if not key:
        raise ValueError("Enter an OpenCelliD API key first.")
    if not G.number_of_nodes():
        raise ValueError("Road graph is empty.")

    lats = [d["lat"] for _, d in G.nodes(data=True)]
    lons = [d["lon"] for _, d in G.nodes(data=True)]
    lat_c = sum(lats) / len(lats)
    lon_c = sum(lons) / len(lons)
    # Keep BBOX <= ~3.6 km^2 (OpenCelliD enforces a hard 4 km^2 cap on getInArea).
    d_lat = 0.0085
    d_lon = 0.0085 / max(0.2, math.cos(math.radians(lat_c)))
    bbox = f"{lat_c - d_lat:.6f},{lon_c - d_lon:.6f},{lat_c + d_lat:.6f},{lon_c + d_lon:.6f}"

    params = {"key": key, "BBOX": bbox, "format": "json", "limit": int(min(50, max(1, limit)))}
    if radio:
        params["radio"] = radio
    url = "https://opencellid.org/cell/getInArea?" + urllib.parse.urlencode(params)

    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            payload = json.loads(resp.read().decode("utf-8", errors="replace"))
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"OpenCelliD request failed: {exc}") from exc

    if isinstance(payload, dict) and payload.get("error"):
        raise RuntimeError(f"OpenCelliD error: {payload['error']}")

    cells = payload.get("cells", []) if isinstance(payload, dict) else []
    towers = []
    for idx, cell in enumerate(cells, 1):
        try:
            lat = float(cell["lat"])
            lon = float(cell["lon"])
        except (KeyError, TypeError, ValueError):
            continue
        rng_m = float(cell.get("range") or 800.0)
        tier = "high" if rng_m >= 1200.0 else "mid"
        rad = str(cell.get("radio") or "LTE").upper()
        cap = 500 if (tier == "high" or rad in ("LTE", "NR")) else 250
        cid = cell.get("cellid") or cell.get("cell") or idx
        towers.append({
            "lat": lat,
            "lon": lon,
            "tier": tier,
            "capacity_mbps": cap,
            "label": f"{rad}-{cid}",
            "radio": rad,
        })
    return towers, {"bbox": bbox, "raw_count": len(cells)}


def build_instance(G, n_demand, n_cand, seed=0, osm_features_data=None, existing_towers=None):
    """Build `(D, C, dropped, meta)` from OSM buildings and/or Brownfield existing towers.

    Falls back to `planner.make_instance` demand sampling when `osm_features_data` is absent or
    yields zero features, and injects any snapped `existing_towers` as locked Brownfield sites.
    """
    nodes = list(G.nodes)
    if not nodes:
        raise ValueError("The road graph is empty. Choose a larger OSM radius.")
    if any(not isinstance(n, int) or n < 0 or n > len(nodes) for n in (n_demand, n_cand)):
        raise ValueError(f"Road graph has {len(nodes)} nodes. Request fewer demand points or "
                         "candidate towers, or choose a larger OSM radius.")

    rng = random.Random(seed)
    osm_stats = None
    D = []
    if osm_features_data is not None:
        D, osm_stats = extract_osm_demand(G, osm_features_data, max_points=n_demand)
    demand_source = "osm_buildings" if D else "synthetic_nodes"

    if not D:
        D = [{"node": n, "w": rng.randint(1, 20), "source": "random"}
             for n in rng.sample(nodes, n_demand)]

    # Weighted demand core determines where high-tier candidate towers are preferred.
    total_w = max(1, sum(d["w"] for d in D))
    cx = sum(G.nodes[d["node"]]["x"] * d["w"] for d in D) / total_w
    cy = sum(G.nodes[d["node"]]["y"] * d["w"] for d in D) / total_w
    core = set(sorted(nodes, key=lambda n: math.hypot(G.nodes[n]["x"] - cx, G.nodes[n]["y"] - cy))
               [: max(1, len(nodes) // 5)])

    C = []
    for n in rng.sample(nodes, n_cand):
        tier = "high" if n in core and rng.random() < 0.6 else "mid"
        C.append({
            "node": n,
            "tier": tier,
            "cost": round(BASE_COST[tier] * rng.uniform(0.8, 1.2), 2),
            "locked": False,
            "existing": False,
            "existing_cap": 0,
            "label": "",
        })

    snapped_existing = 0
    skipped_existing = 0
    for idx, et in enumerate(existing_towers or (), 1):
        if et.get("lat") is not None and et.get("lon") is not None:
            node, _ = snap_latlon_to_graph(G, et["lat"], et["lon"], max_dist_m=2000.0)
        elif et.get("x") is not None and et.get("y") is not None:
            node, _ = snap_xy_to_graph(G, et["x"], et["y"], max_dist_m=2000.0)
        else:
            node = None
        if node is None:
            skipped_existing += 1
            continue
        snapped_existing += 1
        tier = et.get("tier", "mid") if et.get("tier") in ("mid", "high") else "mid"
        cap = int(et.get("capacity_mbps", DEFAULT_EXISTING_CAPACITY[tier]))
        C.append({
            "node": node,
            "tier": tier,
            "cost": 0.0,
            "locked": True,
            "existing": True,
            "existing_cap": max(0, cap),
            "label": et.get("label") or f"LEGACY-{idx}",
        })

    for c in C:
        cn, mask = G.nodes[c["node"]], 0
        for j, d in enumerate(D):
            dn = G.nodes[d["node"]]
            if math.hypot(cn["x"] - dn["x"], cn["y"] - dn["y"]) <= RADIUS[c["tier"]]:
                mask |= 1 << j
        c["mask"] = mask

    covered = 0
    for c in C:
        covered |= c["mask"]
    req_n, req_w = len(D), sum(d["w"] for d in D)
    keep = [j for j in range(len(D)) if (covered >> j) & 1]
    if len(keep) < len(D):
        D = [D[j] for j in keep]
        for c in C:
            c["mask"] = sum(1 << k for k, j in enumerate(keep) if (c["mask"] >> j) & 1)
    kept_w = sum(d["w"] for d in D)
    dropped = {
        "count": req_n - len(D),
        "requested": req_n,
        "weight": req_w - kept_w,
        "requested_weight": req_w,
    }
    meta = {
        "demand_source": demand_source,
        "osm_stats": osm_stats,
        "existing_snapped": snapped_existing,
        "existing_skipped": skipped_existing,
    }
    return D, C, dropped, meta
