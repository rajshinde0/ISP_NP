"""Tests for OSM real building demand and Brownfield CSV / OpenCelliD expansion."""
import io
import json

import networkx as nx
import pytest
from streamlit.testing.v1 import AppTest

import geodata as GD
import planner as P


def test_classify_osm_feature_weights_and_levels():
    assert GD.classify_osm_feature({"amenity": "hospital", "name": "City Hospital"}) == (18, "hospital", "City Hospital")
    w_apt, cat_apt, _ = GD.classify_osm_feature({"building": "apartments", "building:levels": "6"})
    assert cat_apt == "apartments" and w_apt == 28
    assert GD.classify_osm_feature({"building": "commercial"})[0:2] == (12, "commercial")
    assert GD.classify_osm_feature({"amenity": "school"})[0:2] == (11, "school")
    assert GD.classify_osm_feature({"building": "yes", "amenity": float("nan")})[0:2] == (4, "building")


def test_extract_osm_demand_clusters_geodataframe_and_preserves_weight():
    geopandas = pytest.importorskip("geopandas")
    from shapely.geometry import Point, Polygon

    G, _ = P.largest_component(P.synthetic_graph(n=10, spacing=150, seed=0))
    nodes = sorted(G.nodes)
    rows = []
    # Put two hospitals near node 0 and apartments/schools across 15 nodes.
    for idx, n in enumerate(nodes[:15]):
        lat, lon = G.nodes[n]["lat"], G.nodes[n]["lon"]
        if idx < 2:
            geom = Polygon([(lon - 0.0001, lat - 0.0001), (lon + 0.0001, lat - 0.0001),
                            (lon + 0.0001, lat + 0.0001), (lon - 0.0001, lat + 0.0001)])
            rows.append({"geometry": geom, "amenity": "hospital", "building": "hospital", "name": f"Hosp {idx}"})
        elif idx < 7:
            rows.append({"geometry": Point(lon, lat), "building": "apartments", "building:levels": "4"})
        else:
            rows.append({"geometry": Point(lon, lat), "building": "commercial"})
    # One faraway outlier > 5 km outside the grid must be excluded.
    rows.append({"geometry": Point(G.nodes[0]["lon"] + 0.2, G.nodes[0]["lat"] + 0.2), "building": "yes"})

    gdf = geopandas.GeoDataFrame(rows, crs="EPSG:4326")
    D, stats = GD.extract_osm_demand(G, gdf, max_points=8, max_snap_m=1500.0)

    assert stats["features_total"] == 16
    assert stats["features_snapped"] == 15
    assert len(D) == 8
    # Conservation of weight when clustering 15 nodes down to 8 clusters.
    expected_total_w = 2 * 18 + 5 * (10 + 3 * 4) + 8 * 12
    assert sum(d["w"] for d in D) == expected_total_w
    assert all(d["source"] == "osm" and d["buildings"] >= 1 for d in D)


def test_osm_features_retries_and_handles_empty(monkeypatch):
    import osmnx as ox

    calls = {"n": 0}

    def flaky(address, tags, dist):
        calls["n"] += 1
        if calls["n"] == 1:
            raise TimeoutError("Overpass timed out")
        raise ox._errors.InsufficientResponseError("No matching features")

    monkeypatch.setattr(ox, "features_from_address", flaky)
    monkeypatch.setattr(GD.time, "sleep", lambda _s: None)
    assert GD.osm_features("Pune, India", dist=2000, attempts=2) is None
    assert calls["n"] == 2


def test_parse_brownfield_csv_supports_isp_and_opencellid_formats():
    isp_csv = (
        "tower_id,lat,lon,tier,capacity_mbps\n"
        "LEG-1,18.5204,73.8567,high,400\n"
        "LEG-2,18.5250,73.8600,mid,200\n"
        "BAD,not_a_lat,73.8600,mid,200\n"
    )
    towers, warns = GD.parse_brownfield_csv(isp_csv)
    assert len(towers) == 2
    assert towers[0]["tier"] == "high" and towers[0]["capacity_mbps"] == 400
    assert towers[1]["label"] == "LEG-2" and towers[1]["capacity_mbps"] == 200
    assert len(warns) == 1

    oc_csv = (
        "radio,mcc,net,area,cell,unit,lon,lat,range,samples\n"
        "LTE,404,20,101,9988,0,73.8567,18.5204,1800,12\n"
        "GSM,404,20,101,9989,0,73.8600,18.5250,600,5\n"
    )
    oc_towers, oc_warns = GD.parse_brownfield_csv(oc_csv)
    assert not oc_warns
    assert oc_towers[0]["tier"] == "high" and oc_towers[0]["label"] == "9988"
    assert oc_towers[1]["tier"] == "mid"


def test_fetch_opencellid_towers_parses_json_and_validates_bbox(monkeypatch):
    G, _ = P.largest_component(P.synthetic_graph(n=6))
    captured = {}

    class _Resp:
        def __init__(self, body):
            self._body = body.encode("utf-8")

        def read(self):
            return self._body

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def fake_urlopen(url, timeout=15):
        captured["url"] = url
        return _Resp(json.dumps({
            "cells": [
                {"lat": G.nodes[0]["lat"], "lon": G.nodes[0]["lon"], "radio": "LTE", "range": 1500, "cellid": 42},
                {"lat": G.nodes[1]["lat"], "lon": G.nodes[1]["lon"], "radio": "GSM", "range": 500, "cellid": 43},
            ]
        }))

    monkeypatch.setattr(GD.urllib.request, "urlopen", fake_urlopen)
    towers, meta = GD.fetch_opencellid_towers(G, "demo-key")
    assert "key=demo-key" in captured["url"]
    assert "BBOX=" in captured["url"]
    assert len(towers) == 2
    assert towers[0]["tier"] == "high" and towers[0]["label"] == "LTE-42"
    assert towers[1]["tier"] == "mid" and towers[1]["label"] == "GSM-43"

    with pytest.raises(ValueError, match="API key"):
        GD.fetch_opencellid_towers(G, "")


def test_brownfield_cover_adds_towers_only_for_coverage_or_capacity_failures():
    # Line graph: nodes at x = 0 (existing), x = 200 (dense demand), x = 2500 (uncovered demand).
    G = nx.Graph()
    G.add_node(0, x=0.0, y=0.0)
    G.add_node(1, x=200.0, y=0.0)
    G.add_node(2, x=2500.0, y=0.0)
    G.add_edge(0, 1, length=200.0)
    G.add_edge(1, 2, length=2300.0)
    P._add_latlon(G)

    # Case 1: Coverage gap only (existing tower at 0 has 500 Mbps cap; node 1 needs 100 Mbps, node 2 needs 100 Mbps).
    D = [{"node": 1, "w": 20}, {"node": 2, "w": 20}]  # 100 Mbps each at mbps=5
    C = [
        {"node": 0, "tier": "mid", "cost": 0.0, "locked": True, "existing": True, "existing_cap": 500, "mask": 0b01},
        {"node": 1, "tier": "mid", "cost": 10.0, "locked": False, "existing": False, "existing_cap": 0, "mask": 0b01},
        {"node": 2, "tier": "mid", "cost": 10.0, "locked": False, "existing": False, "existing_cap": 0, "mask": 0b10},
    ]
    ex, _ = P.brownfield_cover(G, C, D, mbps=5, budget=12)
    assert ex["sites"] == [0, 2]  # node 1 already satisfied by locked tower 0; only node 2 added!
    assert ex["existing_count"] == 1 and ex["added_count"] == 1
    assert ex["coverage_gap_points"] == 1 and ex["capacity_gap_points"] == 0

    # Case 2: Capacity failure inside existing coverage (locked tower 0 has only 100 Mbps for 400 Mbps demand at node 1).
    D_heavy = [{"node": 1, "w": 80}]  # 400 Mbps at mbps=5
    C_cap = [
        {"node": 0, "tier": "mid", "cost": 0.0, "locked": True, "existing": True, "existing_cap": 100, "mask": 0b1},
        {"node": 1, "tier": "mid", "cost": 10.0, "locked": False, "existing": False, "existing_cap": 0, "mask": 0b1},
    ]
    ex_cap, _ = P.brownfield_cover(G, C_cap, D_heavy, mbps=5, budget=12)
    assert ex_cap["sites"] == [0, 1]
    assert ex_cap["capacity_gap_points"] == 1
    dem_prov = P.provisional_tower_demand(G, C_cap, D_heavy, ex_cap["sites"], 5)
    assert dem_prov == [100, 300]  # overflow properly sized onto the new tower!
    caps, picks, spends = P.equip_towers(C_cap, ex_cap["sites"], dem_prov, base_budget=12)
    assert caps[0] == 100 and spends[0] == 0.0 and picks[0] == [(0, 100)]
    assert caps[1] >= 300 and spends[1] > 0

    # Case 3: Fully satisfied brownfield (locked tower covers all with ample capacity) -> 0 new towers.
    C_ok = [
        {"node": 0, "tier": "mid", "cost": 0.0, "locked": True, "existing": True, "existing_cap": 600, "mask": 0b1},
        {"node": 1, "tier": "mid", "cost": 10.0, "locked": False, "existing": False, "existing_cap": 0, "mask": 0b1},
    ]
    ex_ok, _ = P.brownfield_cover(G, C_ok, D_heavy, mbps=5, budget=12)
    assert ex_ok["sites"] == [0] and ex_ok["added_count"] == 0 and ex_ok["cost"] == 0.0


def test_app_brownfield_mode_plans_with_locked_existing_towers():
    at = AppTest.from_file("app.py", default_timeout=300)
    at.run()
    assert not at.exception

    mode_radio = next(rd for rd in at.radio if "Deployment mode" in str(rd.label))
    mode_radio.set_value("Brownfield (expand existing)").run()
    assert not at.exception

    plan_btn = next(b for b in at.button if "Plan network" in str(b.label))
    plan_btn.click().run()
    assert not at.exception

    assert any("Brownfield Mode active:" in str(i.value) for i in at.info)
    stage2 = at.table[1].value
    assert any("EXISTING (locked)" in str(v) for v in stage2["bought (cost, Mbps)"])
    assert any(float(v) == 0.0 for v in stage2["spend k$"])
