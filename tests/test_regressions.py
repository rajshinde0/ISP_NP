"""Regressions for joint delivery, distance units, accounting and solver status."""
import csv
import math
import random

import networkx as nx
import pytest

import bench
import planner as P
from streamlit.testing.v1 import AppTest


def plan(seed):
    G, _ = P.largest_component(P.synthetic_graph())
    D, C, dropped = P.make_instance(G, 60, 20, seed)
    sites = P.exact_cover(C, D, 20)["sites"]
    nearest = P.assign_customers(G, C, D, sites)
    caps, _, _ = P.equip_towers(C, sites, [nearest[k] * 5 for k in range(len(sites))])
    loads, _ = P.assign_customers_flow(G, C, D, sites, caps, 5)
    edges, _, dm = P.backbone(G, [C[s]["node"] for s in sites], 2)
    exchange = P.choose_exchange(dm, load=loads)
    return G, C, D, sites, caps, edges, exchange, dropped


def reference(G, C, D, sites, caps, edges, exchange, mbps):
    """Build the model independently, without the production network builder."""
    H = nx.DiGraph()
    H.add_nodes_from(["source", "sink"])
    if not sites:
        return 0
    H.add_edge("source", ("out", exchange), capacity=sum(caps))
    for k, cap in enumerate(caps):
        H.add_edge(("in", k), ("out", k), capacity=cap)
        H.add_edge(("out", k), ("radio", k), capacity=cap)
    for i, j, _ in edges:
        H.add_edge(("out", i), ("in", j), capacity=min(caps[i], caps[j]))
        H.add_edge(("out", j), ("in", i), capacity=min(caps[i], caps[j]))
    for j, d in enumerate(D):
        need = d["w"] * mbps
        H.add_edge(("demand", j), "sink", capacity=need)
        dn = G.nodes[d["node"]]
        for k, site in enumerate(sites):
            cn = G.nodes[C[site]["node"]]
            if math.hypot(cn["x"] - dn["x"], cn["y"] - dn["y"]) <= P.RADIUS[C[site]["tier"]]:
                H.add_edge(("radio", k), ("demand", j), capacity=need)
    return nx.maximum_flow_value(H, "source", "sink")


def test_joint_flow_recovers_seed_three_demand():
    G, C, D, sites, caps, edges, exchange, _ = plan(3)
    loads, _ = P.assign_customers_flow(G, C, D, sites, caps, 5)
    baseline, _ = P.edmonds_karp(P.build_flow_network(caps, edges, loads, exchange), "EX", "SINK")
    result = P.deliver_customers_flow(G, C, D, sites, caps, edges, exchange, 5)
    assert baseline == 2835
    assert result["delivered_mbps"] == 2955
    assert result["delivered_mbps"] == reference(G, C, D, sites, caps, edges, exchange, 5)


def test_joint_flow_random_networks_match_independent_oracle():
    rng = random.Random(52)
    for _ in range(60):
        k = rng.randint(1, 6)
        G = nx.Graph()
        for j in range(k + 5):
            G.add_node(j, x=rng.uniform(0, 2500), y=rng.uniform(0, 2500))
        C = [{"node": i, "tier": "mid"} for i in range(k)]
        D = [{"node": j, "w": rng.randint(1, 20)} for j in range(k, k + 5)]
        caps = [rng.randint(0, 40) for _ in C]
        edges = [(i, j, 1) for i in range(k) for j in range(i + 1, k) if rng.random() < .5]
        exchange = rng.randrange(k)
        r = P.deliver_customers_flow(G, C, D, list(range(k)), caps, edges, exchange, 3)
        assert r["delivered_mbps"] == reference(G, C, D, list(range(k)), caps, edges, exchange, 3)
        assert sum(r["tower_load_mbps"]) == sum(r["customer_delivered_mbps"]) == r["delivered_mbps"]
        assert all(0 <= f <= c for f, c in zip(r["tower_load_mbps"], caps))
        assert all(0 <= f <= d["w"] * 3 for f, d in zip(r["customer_delivered_mbps"], D))
        assert sum(c for _, _, c in r["cut"]) == r["delivered_mbps"]


def test_exchange_local_radio_is_limited_but_transit_can_bypass():
    G = nx.Graph()
    G.add_node(0, x=0, y=0)
    G.add_node(1, x=1500, y=0)
    C = [{"node": 0, "tier": "mid"}, {"node": 1, "tier": "mid"}]
    D = [{"node": 0, "w": 500}, {"node": 1, "w": 500}]
    r = P.deliver_customers_flow(G, C, D, [0, 1], [100, 1000], [(0, 1, 1500)], 0, 1)
    assert r["tower_load_mbps"] == [100, 100]
    assert r["delivered_mbps"] == 200


def test_cut_categories_do_not_confuse_customers_with_towers():
    cut = [(("out", 0), ("in", 1), 10), (("in", 1), ("out", 1), 20),
           (("out", 2), ("access", 2), 30), (("customer", 1), "SINK", 40)]
    rows, links, nodes = P.describe_cut(cut)
    assert links == {frozenset((0, 1))}
    assert nodes == {1, 2}
    for kind in ("backbone", "transit equipment", "access equipment", "fulfilled customer demand"):
        assert any(kind in row[0] for row in rows)


def test_astar_handles_mixed_distance_models_and_graph_mutation():
    G = nx.Graph()
    for i in range(3):
        G.add_node(i, x=i * 52.7836, y=0)
    G.add_edge(0, 1, length=52.7183)
    G.add_edge(1, 2, length=52.7183)
    G.add_edge(0, 2, length=105.4692)
    stats = {}
    assert P.astar(G, 0, 2, stats)[0] == pytest.approx(P.dijkstra(G, 0, 2)[0])
    assert stats["heuristic_scale"] < 1
    G[1][2]["length"] = .1
    assert P.astar(G, 0, 2)[0] == pytest.approx(P.dijkstra(G, 0, 2)[0])
    scale = P.heuristic_scale(G)
    for target in G:
        h = lambda n: scale * abs(G.nodes[n]["x"] - G.nodes[target]["x"])
        for u, v, e in G.edges(data=True):
            assert h(u) <= e["length"] + h(v) + 1e-9
            assert h(v) <= e["length"] + h(u) + 1e-9


@pytest.mark.parametrize("length", [-1, math.inf, math.nan])
def test_astar_rejects_invalid_edge_lengths(length):
    G = nx.Graph()
    G.add_node(0, x=0, y=0)
    G.add_node(1, x=1, y=0)
    G.add_edge(0, 1, length=length)
    with pytest.raises(ValueError, match="finite and nonnegative"):
        P.astar(G, 0, 1)


def test_empty_inputs_and_infeasible_cover():
    G = nx.Graph()
    assert P.exact_cover([], [])["optimal"]
    assert P.exact_cover([], [])["coverage_pct"] == 100
    r = P.exact_cover([{"mask": 1, "cost": 1}], [{"w": 1}, {"w": 1}])
    assert not r["found"] and not r["optimal"]
    assert P.assign_customers_flow(G, [], [], [], [], 5) == ([], 0)
    assert P.backbone(G, []) == ([], 0, [])
    assert P.deliver_customers_flow(G, [], [{"w": 10}], [], [], [], 0, 5)["delivered_mbps"] == 0
    with pytest.raises(ValueError, match="empty"):
        P.largest_component(G)
    with pytest.raises(ValueError, match="empty"):
        P.make_instance(G, 1, 1)
    with pytest.raises(ValueError, match="fewer demand"):
        P.make_instance(P.synthetic_graph(n=2), 20, 8)
    with pytest.raises(ValueError, match="positive OSM radius"):
        P.osm_graph("")
    with pytest.raises(ValueError, match="positive OSM radius"):
        P.osm_graph("Pune", dist=0)


def test_timeout_status_in_benchmark_outputs(artifact_dir):
    G, _ = P.largest_component(P.synthetic_graph())
    rows = P.benchmark(G, sizes=(12,), limit=0, naive=False)
    assert rows[0]["bb"]["timed_out"] and not rows[0]["bb"]["optimal"]
    table = bench.table_rows(rows)[0]
    assert table["greedy gap"] == "unknown" and table["naive nodes"] == "skipped"
    path = artifact_dir / "results.csv"
    bench.write_csv(rows, path)
    row = next(csv.DictReader(path.open()))
    assert row["naive_status"] == "skipped" and not row["naive_cost"]
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig = bench.plot_benchmark(rows, plt)
    assert any("not proven optimal" in line.get_label() for line in fig.axes[1].lines)
    plt.close(fig)


def test_dashboard_requested_denominator_and_saved_parameters():
    at = AppTest.from_file("app.py", default_timeout=120).run()
    at.button[0].click().run()
    assert not at.exception
    r = at.session_state["r"]
    assert r["flow"] == 2510 and r["total_demand"] == 3315
    assert sum(r["accounting"].values()) == r["total_demand"]
    metric = next(m for m in at.metric if m.label == "Bandwidth served")
    assert metric.value == "76%" and metric.delta == "2510 of 3315 Mbps"
    next(s for s in at.slider if "Mbps per customer" in s.label).set_value(10).run()
    assert at.session_state["r"]["params"]["mbps"] == 5
    assert any("5 Mbps/customer" in c.value for c in at.caption)


def test_dashboard_handles_small_graph_and_empty_demand(monkeypatch):
    monkeypatch.setattr(P, "synthetic_graph", lambda: nx.path_graph(3))
    # Supply coordinates so graph loading succeeds and input validation is reached.
    small = nx.path_graph(3)
    nx.set_node_attributes(small, {i: {"x": i, "y": 0} for i in small})
    monkeypatch.setattr(P, "synthetic_graph", lambda: small)
    import streamlit as st
    st.cache_resource.clear()
    at = AppTest.from_file("app.py", default_timeout=120).run()
    at.button[0].click().run()
    assert not at.exception and any("fewer demand" in e.value for e in at.error)
    monkeypatch.setattr(P, "make_instance", lambda *a: ([], [], {"weight": 10}))
    at.button[0].click().run()
    assert not at.exception and any("No reachable demand" in w.value for w in at.warning)
    st.cache_resource.clear()


def test_dashboard_timeout_does_not_claim_optimality(monkeypatch):
    exact = P.exact_cover
    def timed_out(*args, **kwargs):
        r = exact(*args, **kwargs)
        return {**r, "timed_out": True, "optimal": False}
    monkeypatch.setattr(P, "exact_cover", timed_out)
    at = AppTest.from_file("app.py", default_timeout=120).run()
    at.button[0].click().run()
    assert not at.exception
    assert any("optimality gap is unknown" in w.value for w in at.warning)
    assert not any("proven optimum" in c.value for c in at.caption)


def test_fully_served_dashboard_does_not_call_demand_arcs_bottlenecks(monkeypatch):
    monkeypatch.setattr(P, "make_instance", lambda *a: (
        [{"node": 0, "w": 10}],
        [{"node": 0, "tier": "mid", "cost": 10, "mask": 1}],
        {"count": 0, "requested": 1, "weight": 0, "requested_weight": 10}))
    at = AppTest.from_file("app.py", default_timeout=120).run()
    at.button[0].click().run()
    assert not at.exception
    assert at.session_state["r"]["cut_rows"]
    assert any(s.value == "Demand fully served." for s in at.success)
    assert not at.warning
