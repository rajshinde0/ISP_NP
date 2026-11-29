"""Min-cost flow, and the assignment built on it.

Oracle discipline matches the rest of the suite: NetworkX where a built-in exists, brute force
where the instance is small, and the algorithm's own optimality conditions otherwise.
"""
import random

import networkx as nx
import pytest

import planner as P


def _rand_net(rng, n, p, antiparallel=True):
    """Random capacitated/costed digraph. Antiparallel arcs are included by default on purpose -
    the undirected backbone produces them constantly and they are what broke the first version."""
    cap, cost = {}, {}
    for u in range(n):
        for v in range(n):
            if u == v or (not antiparallel and v < u):
                continue
            if rng.random() < p:
                cap.setdefault(u, {})[v] = rng.randint(1, 9)
                cost.setdefault(u, {})[v] = rng.randint(0, 9)
    cap.setdefault(0, {}); cap.setdefault(n - 1, {})
    return cap, cost


def _to_digraph(cap, cost):
    G = nx.DiGraph()
    for u, vs in cap.items():
        for v, c in vs.items():
            G.add_edge(u, v, capacity=c, weight=cost[u][v])
    return G


# ---------------- core correctness ----------------
def test_matches_networkx_max_flow_min_cost():
    """Both the volume and the cost must match an independent solver."""
    rng = random.Random(5)
    compared = 0
    for _ in range(150):
        n = rng.randint(4, 7)
        cap, cost = _rand_net(rng, n, 0.4)
        G = _to_digraph(cap, cost)
        if 0 not in G or n - 1 not in G:
            continue
        flow, total = P.min_cost_flow(cap, cost, 0, n - 1)
        ref_flow = nx.maximum_flow_value(G, 0, n - 1, capacity="capacity")
        assert flow == ref_flow
        if ref_flow == 0:
            continue
        ref = nx.max_flow_min_cost(G, 0, n - 1, capacity="capacity", weight="weight")
        assert total == nx.cost_of_flow(G, ref, weight="weight")
        compared += 1
    assert compared > 50, "too few comparable networks generated to be meaningful"


def test_it_is_still_a_maximum_flow_and_never_dearer_than_one():
    """Min-cost flow must not buy its cheapness with lost service, and must never be worse on
    cost than whatever arbitrary maximum flow edmonds_karp happens to return."""
    rng = random.Random(7)
    strictly_cheaper = 0
    for _ in range(150):
        n = rng.randint(4, 7)
        cap, cost = _rand_net(rng, n, 0.45)
        mf, _ = P.edmonds_karp(cap, 0, n - 1)
        flow, total = P.min_cost_flow(cap, cost, 0, n - 1)
        assert flow == mf, "min-cost flow lost volume against plain max-flow"
        ek = {}
        P.edmonds_karp(cap, 0, n - 1, flows=ek)
        ek_cost = sum(v * cost[u][w] for (u, w), v in ek.items() if v > 0)
        assert total <= ek_cost
        strictly_cheaper += total < ek_cost
    assert strictly_cheaper > 0, "never improved on max-flow: the cost term is doing nothing"


def test_flows_dict_conserves_and_respects_capacity():
    rng = random.Random(9)
    for _ in range(80):
        n = rng.randint(4, 7)
        cap, cost = _rand_net(rng, n, 0.45)
        fl = {}
        flow, _ = P.min_cost_flow(cap, cost, 0, n - 1, flows=fl)
        for (u, v), f in fl.items():
            assert 0 <= f <= cap[u][v]
        for node in range(1, n - 1):
            inflow = sum(f for (_, b), f in fl.items() if b == node)
            outflow = sum(f for (a, _), f in fl.items() if a == node)
            assert inflow == outflow, f"node {node} does not conserve"
        out0 = sum(f for (a, _), f in fl.items() if a == 0)
        in0 = sum(f for (_, b), f in fl.items() if b == 0)
        assert out0 - in0 == flow


# ---------------- regressions for bugs this code actually had ----------------
def test_antiparallel_arcs_do_not_corrupt_costs():
    """Regression. The first version stored the residual graph keyed by (u, v), so the reverse arc
    of u->v overwrote the real arc v->u with a NEGATIVE cost. Successive shortest paths then chased
    a negative cycle forever and died of MemoryError. Every pair here is antiparallel."""
    cap = {0: {1: 8, 2: 1}, 1: {0: 3, 3: 4}, 2: {3: 5, 0: 2}, 3: {0: 9, 1: 3, 2: 9}}
    cost = {0: {1: 2, 2: 7}, 1: {0: 1, 3: 3}, 2: {3: 2, 0: 4}, 3: {0: 5, 1: 6, 2: 1}}
    flow, total = P.min_cost_flow(cap, cost, 0, 3)
    G = _to_digraph(cap, cost)
    assert flow == nx.maximum_flow_value(G, 0, 3, capacity="capacity")
    ref = nx.max_flow_min_cost(G, 0, 3, capacity="capacity", weight="weight")
    assert total == nx.cost_of_flow(G, ref, weight="weight")


def test_johnson_potentials_are_load_bearing():
    """Regression, found by searching 43k random networks. Residual reverse arcs carry NEGATIVE
    cost, so without Johnson reweighting Dijkstra is invalid - it can settle a node too early and
    miss the cheapest augmenting path. On this network that costs 2 units: the correct answer is
    (11, 90), and dropping the potential term silently returns (11, 92). Same flow, dearer. Nothing
    else in the suite distinguishes the two, because it only bites when an optimal solution needs
    flow cancellation, which random dense networks rarely force."""
    cap = {0: {1: 4, 2: 2, 3: 3, 4: 5, 5: 1}, 1: {3: 1, 4: 6, 5: 3}, 2: {1: 1, 5: 6},
           3: {2: 4, 4: 6}, 4: {1: 2, 2: 5, 3: 2, 5: 1}, 5: {1: 1, 3: 1, 4: 1}}
    cost = {0: {1: 6, 2: 3, 3: 1, 4: 0, 5: 5}, 1: {3: 3, 4: 1, 5: 3}, 2: {1: 1, 5: 6},
            3: {2: 5, 4: 4}, 4: {1: 5, 2: 4, 3: 5, 5: 0}, 5: {1: 5, 3: 5, 4: 4}}
    assert P.min_cost_flow(cap, cost, 0, 5) == (11, 90)
    G = _to_digraph(cap, cost)
    ref = nx.max_flow_min_cost(G, 0, 5, capacity="capacity", weight="weight")
    assert nx.cost_of_flow(G, ref, weight="weight") == 90


def test_heterogeneous_node_labels_are_safe():
    """Regression. The heap entries were (dist, node); on a tie Python compared the nodes, and
    every network in this project mixes "SRC" with ("d", 3) - str < tuple is a TypeError."""
    cap = {"SRC": {("d", 0): 5, ("d", 1): 5},
           ("d", 0): {("t", 0): 5}, ("d", 1): {("t", 0): 5},
           ("t", 0): {"SINK": 10}, "SINK": {}}
    cost = {"SRC": {("d", 0): 0, ("d", 1): 0},
            ("d", 0): {("t", 0): 3}, ("d", 1): {("t", 0): 3},
            ("t", 0): {"SINK": 0}, "SINK": {}}
    flow, total = P.min_cost_flow(cap, cost, "SRC", "SINK")
    assert (flow, total) == (10, 30)


# ---------------- interface ----------------
def test_required_stops_at_exactly_that_volume():
    """The cheap route holds 5 units at 2/unit; the overflow costs 10/unit."""
    cap = {"s": {"a": 5, "b": 5}, "a": {"t": 5}, "b": {"t": 5}, "t": {}}
    cost = {"s": {"a": 1, "b": 9}, "a": {"t": 1}, "b": {"t": 1}, "t": {}}
    assert P.min_cost_flow(cap, cost, "s", "t", required=0) == (0, 0)
    assert P.min_cost_flow(cap, cost, "s", "t", required=5) == (5, 10)
    assert P.min_cost_flow(cap, cost, "s", "t", required=7) == (7, 30)
    assert P.min_cost_flow(cap, cost, "s", "t", required=99) == (10, 60)   # capped at the max
    assert P.min_cost_flow(cap, cost, "s", "t") == (10, 60)
    # and it really does take the cheap route first
    assert P.min_cost_flow(cap, cost, "s", "t", required=5)[1] < \
           P.min_cost_flow(cap, cost, "s", "t", required=10)[1] / 2


def test_rejects_malformed_input():
    with pytest.raises(ValueError, match="must differ"):
        P.min_cost_flow({"s": {}}, {"s": {}}, "s", "s")
    with pytest.raises(ValueError, match="no cost"):
        P.min_cost_flow({"s": {"t": 1}, "t": {}}, {"s": {}}, "s", "t")
    with pytest.raises(ValueError, match="non-negative"):
        P.min_cost_flow({"s": {"t": 1}, "t": {}}, {"s": {"t": -1}}, "s", "t")


def test_disconnected_sink_is_zero_flow():
    cap = {"s": {"a": 5}, "a": {}, "t": {}}
    cost = {"s": {"a": 1}, "a": {}, "t": {}}
    assert P.min_cost_flow(cap, cost, "s", "t") == (0, 0)


# ---------------- the assignment built on it ----------------
@pytest.fixture(scope="module")
def planned(graph_module):
    D, C, _ = P.make_instance(graph_module, 60, 20, 0)
    sites = P.exact_cover(C, D, 20)["sites"]
    nearest = P.assign_customers(graph_module, C, D, sites)
    caps, _, _ = P.equip_towers(C, sites, [nearest[k] * 5 for k in range(len(sites))])
    return D, C, sites, caps


@pytest.fixture(scope="module")
def graph_module():
    G, _ = P.largest_component(P.synthetic_graph())
    return G


def test_min_cost_assignment_serves_exactly_as_many_customers(graph_module):
    """It must buy its shorter distances with nothing. Same service, every seed."""
    for seed in range(5):
        D, C, _ = P.make_instance(graph_module, 60, 20, seed)
        sites = P.exact_cover(C, D, 20)["sites"]
        nearest = P.assign_customers(graph_module, C, D, sites)
        caps, _, _ = P.equip_towers(C, sites, [nearest[k] * 5 for k in range(len(sites))])
        load_mf, uns_mf = P.assign_customers_flow(graph_module, C, D, sites, caps, 5)
        load_mc, uns_mc, _ = P.assign_customers_min_cost(graph_module, C, D, sites, caps, 5)
        assert sum(load_mc) == sum(load_mf), f"seed {seed}: service level changed"
        assert uns_mc == uns_mf


def test_min_cost_assignment_respects_capacity_and_radius(planned, graph_module):
    D, C, sites, caps = planned
    load, unserved, _ = P.assign_customers_min_cost(graph_module, C, D, sites, caps, 5)
    for k, c in enumerate(caps):
        assert load[k] <= c, f"tower {k} over capacity"
    assert sum(load) + unserved == sum(d["w"] for d in D) * 5
    # a tower with no covered demand must receive nothing
    cov = P._covering(graph_module, C, D, sites)
    reachable = {k for hits in cov for _, k in hits}
    for k in range(len(sites)):
        if k not in reachable:
            assert load[k] == 0


def test_reported_distance_matches_the_assignment_it_came_from(planned, graph_module):
    """Audit the number against the decision. Comparing the function's SELF-REPORTED cost against
    an external one is circular: an implementation that priced every coverage arc at 1 instead of
    its distance would report a meaningless total and still pass. This recomputes the distance
    from the actual customer->tower assignment."""
    D, C, sites, caps = planned
    cov = P._covering(graph_module, C, D, sites)
    dist_of = {(j, k): d for j, hits in enumerate(cov) for d, k in hits}
    picked = {}
    load, _, reported = P.assign_customers_min_cost(graph_module, C, D, sites, caps, 5,
                                                    flows=picked)
    assert picked, "no customer->tower assignment was reported"
    true_cost = 0
    per_tower = [0] * len(sites)
    for (a, b), mbps in picked.items():
        j, k = a[1], b[1]
        assert (j, k) in dist_of, f"customer {j} assigned to tower {k}, which does not cover it"
        true_cost += mbps * round(dist_of[(j, k)])
        per_tower[k] += mbps
    assert true_cost == reported, f"reported {reported} but the assignment costs {true_cost}"
    assert per_tower == load, "per-tower load disagrees with the assignment"


def test_min_cost_assignment_is_never_longer_than_max_flow(planned, graph_module):
    """The point of the feature: among equally-large assignments, pick a shortest one."""
    D, C, sites, caps = planned
    cov = P._covering(graph_module, C, D, sites)
    _, _, mc_cost = P.assign_customers_min_cost(graph_module, C, D, sites, caps, 5)

    cap, cost = {}, {}
    for j, d in enumerate(D):
        if not cov[j]:
            continue
        need = d["w"] * 5
        cap.setdefault("SRC", {})[("d", j)] = need
        for dist, k in cov[j]:
            cap.setdefault(("d", j), {})[("t", k)] = need
            cost.setdefault(("d", j), {})[("t", k)] = round(dist)
    for k, c in enumerate(caps):
        cap[("t", k)] = {"SINK": c}
    cap["SINK"] = {}
    fl = {}
    P.edmonds_karp(cap, "SRC", "SINK", flows=fl)
    mf_cost = sum(v * cost[a][b] for (a, b), v in fl.items() if v > 0 and b in cost.get(a, {}))
    assert mc_cost <= mf_cost
