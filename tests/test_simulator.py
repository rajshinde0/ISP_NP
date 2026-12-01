"""Tests for road-snapped fiber, physical conduit SPOFs, and Break & Self-Heal simulator."""
import networkx as nx
import pytest
from streamlit.testing.v1 import AppTest

import planner as P
import resilience as R
import simulator as SIM


def test_road_distance_and_paths_matches_distance_matrix():
    G, _ = P.largest_component(P.synthetic_graph())
    D, C, _ = P.make_instance(G, 60, 20, 0)
    sites = P.exact_cover(C, D, 20)["sites"]
    towers = [C[s]["node"] for s in sites]

    dm_only = P.road_distance_matrix(G, towers)
    dm, paths = P.road_distance_and_paths(G, towers)

    assert dm == dm_only
    for i, src in enumerate(towers):
        for j, dst in enumerate(towers):
            path = paths[(i, j)]
            assert path[0] == src and path[-1] == dst
            total = sum(G[u][v]["length"] for u, v in zip(path, path[1:]))
            assert total == pytest.approx(dm[i][j])


def test_shared_conduit_detects_physical_spof_missed_by_tarjan():
    # Road graph: tower 0 reaches intersection 10 via one street (0-10), which forks to
    # tower 1 (10-1) and tower 2 (10-2); towers 1 and 2 also connect via street (1-2).
    # Logically, T0-T1, T0-T2, T1-T2 form a triangle with ZERO logical bridges,
    # yet street (0, 10) carries both T0-T1 and T0-T2 -> physical conduit SPOF!
    G = nx.Graph()
    G.add_edge(0, 10, length=200.0)
    G.add_edge(10, 1, length=300.0)
    G.add_edge(10, 2, length=300.0)
    G.add_edge(1, 2, length=400.0)
    towers = [0, 1, 2]
    dm, paths = P.road_distance_and_paths(G, towers)
    edges = [(0, 1, dm[0][1]), (0, 2, dm[0][2]), (1, 2, dm[1][2])]

    assert P.bridges(3, [(i, j) for i, j, _ in edges]) == set()
    conduit = SIM.shared_conduit_analysis(G, edges, paths, 3)

    assert len(conduit["shared_segments"]) == 1
    seg = conduit["shared_segments"][0]
    assert seg["edge_key"] == frozenset((0, 10))
    assert seg["logical_links"] == [(0, 1), (0, 2)]
    assert seg["is_physical_spof"] is True
    assert len(conduit["conduit_spofs"]) == 1
    assert conduit["shared_metres"] == pytest.approx(200.0)


def test_shared_conduit_non_spof_when_alternate_street_keeps_connected():
    # Add an alternate route from 0 to 2 via node 20 so street (0, 10) is shared by T0-T1
    # and another redundant link T0-T3, while T0-T2 still keeps T0 connected.
    G = nx.Graph()
    G.add_edge(0, 10, length=100.0)
    G.add_edge(10, 1, length=200.0)
    G.add_edge(10, 3, length=250.0)
    G.add_edge(0, 2, length=500.0)
    G.add_edge(1, 2, length=200.0)
    G.add_edge(2, 3, length=200.0)
    towers = [0, 1, 2, 3]
    dm, paths = P.road_distance_and_paths(G, towers)
    edges = [(0, 1, dm[0][1]), (0, 3, dm[0][3]), (0, 2, dm[0][2]), (1, 2, dm[1][2]), (2, 3, dm[2][3])]

    conduit = SIM.shared_conduit_analysis(G, edges, paths, 4)
    assert len(conduit["shared_segments"]) == 1
    assert conduit["shared_segments"][0]["is_physical_spof"] is False
    assert conduit["conduit_spofs"] == []


def test_simulate_break_and_heal_recovers_and_reroutes_crew():
    G, _ = P.largest_component(P.synthetic_graph())
    D, C, _ = P.make_instance(G, 60, 20, 0)
    sites = P.exact_cover(C, D, 20)["sites"]
    towers = [C[s]["node"] for s in sites]
    cust = P.assign_customers(G, C, D, sites)
    caps, _, _ = P.equip_towers(C, sites, [cust[k] * 5 for k in range(len(sites))], 12)
    loads, _ = P.assign_customers_flow(G, C, D, sites, caps, 5)
    dm, _ = P.road_distance_and_paths(G, towers)
    edges, _, dm = P.backbone(G, towers, 2, strategy="bridges", dm=dm)
    xy = [(G.nodes[t]["x"], G.nodes[t]["y"]) for t in towers]
    exch = P.choose_exchange(dm, "median", load=loads, xy=xy)
    base_state = R.plan_state(sites, caps, edges, exch, D)

    victim = next(k for k in range(len(sites)) if k != exch)
    res = SIM.simulate_break_and_heal(
        G, C, D, base_state, dm, cust, 5,
        failed_towers=[victim], failed_links=[], heal_strategy="greedy",
    )
    assert victim in res["damaged"].failed_towers
    assert not base_state.failed_towers
    assert res["crew"] is not None
    assert res["crew"]["mode"] == "repair"
    assert victim in res["crew"]["stops"]

    res_none = SIM.simulate_break_and_heal(
        G, C, D, base_state, dm, cust, 5,
        failed_towers=[victim], failed_links=[], heal_strategy="none",
    )
    assert res_none["recovery_plan"]["actions"] == []
    assert res_none["healed"].failed_towers == {victim}


def test_parse_map_click_handles_towers_links_and_ignores_other_layers():
    assert SIM.parse_map_click("Tower 3 (high, build 28k$) — click to fail", 8) == ("tower", 3)
    assert SIM.parse_map_click("FAILED Tower 3 (high, offline — click to restore)", 8) == ("tower", 3)
    assert SIM.parse_map_click("Link T4-T1: 920 m — click to cut", 8) == ("link", (1, 4))
    assert SIM.parse_map_click("CUT Link T1-T4: 920 m (click to restore)", 8) == ("link", (1, 4))
    assert SIM.parse_map_click("Tower 9 (out of bounds)", 8) is None
    assert SIM.parse_map_click("Link T2-T2: self", 8) is None
    assert SIM.parse_map_click("crew leg 1: T0 to T2", 8) is None
    assert SIM.parse_map_click("RECOVERY Standby Tower C4", 8) is None
    assert SIM.parse_map_click("T0 broadcasts on channel 1", 8) is None


def test_app_interactive_break_and_heal_controls_work():
    at = AppTest.from_file("app.py", default_timeout=300)
    at.run()
    next(b for b in at.button if "Plan network" in str(b.label)).click().run()
    assert not at.exception

    assert any("Break & Self-Heal Simulator" in str(h.value) for h in at.subheader)
    labels = [str(m.label) for m in at.metric]
    for expected in ("Live SLA", "Recovery spend", "Conduit SPOFs", "Crew tour"):
        assert any(expected in l for l in labels), f"missing simulator metric: {expected}"

    r = at.session_state["r"]
    victim = next(k for k in range(len(r["sites"])) if k != r["exch"])
    ms_towers = next(ms for ms in at.multiselect if "Kill / restore towers" in str(ms.label))
    ms_towers.set_value([victim]).run()
    assert not at.exception
    assert any("Simulator active:" in str(i.value) for i in at.info)

    reset_btn = next(b for b in at.button if "Reset to healthy" in str(b.label))
    reset_btn.click().run()
    assert not at.exception
    assert at.session_state["sim_failed_towers"] == []
