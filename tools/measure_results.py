"""Reproduce network service and routing figures, independent of the dashboard."""
import json
import math
from pathlib import Path
import random
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import planner as P


def measure():
    G, _ = P.largest_component(P.synthetic_graph())
    rows = []
    for seed in range(6):
        D, C, dropped = P.make_instance(G, 60, 20, seed)
        ex, gr = P.exact_cover(C, D, 20), P.greedy_cover(C, D)
        sites = ex["sites"]
        towers = [C[s]["node"] for s in sites]
        nearest = P.assign_customers(G, C, D, sites)
        provisional = [nearest[k] * 5 for k in range(len(sites))]
        caps, _, spends = P.equip_towers(C, sites, provisional)
        loads, unserved = P.assign_customers_flow(G, C, D, sites, caps, 5)
        edges, cable, dm = P.backbone(G, towers, 2)
        xy = [(G.nodes[t]["x"], G.nodes[t]["y"]) for t in towers]
        delivered, fixed_assignment = {}, {}
        for mode in ("median", "center", "centroid"):
            exchange = P.choose_exchange(dm, mode, load=loads, xy=xy)
            delivered[mode] = P.deliver_customers_flow(G, C, D, sites, caps, edges, exchange, 5)["delivered_mbps"]
            fixed_assignment[mode], _ = P.edmonds_karp(
                P.build_flow_network(caps, edges, loads, exchange), "EX", "SINK")
        rows.append(dict(seed=seed, towers=len(sites), build=ex["cost"], greedy=gr["cost"],
                         equipment=sum(spends), cable_m=round(cable, 2),
                         requested_mbps=dropped["requested_weight"] * 5,
                         unreachable_mbps=dropped["weight"] * 5,
                         access_shortfall_mbps=unserved, delivered_mbps=delivered,
                         fixed_assignment_mbps=fixed_assignment))
    rng = random.Random(11)
    pops = {"dijkstra": 0, "astar": 0}
    for _ in range(40):
        src, dst = rng.sample(list(G), 2)
        sd, sa = {}, {}
        d, _ = P.dijkstra(G, src, dst, sd)
        a, _ = P.astar(G, src, dst, sa)
        assert math.isclose(d, a, rel_tol=1e-9)
        pops["dijkstra"] += sd["popped"]
        pops["astar"] += sa["popped"]
    return dict(graph_nodes=len(G), graph_edges=G.number_of_edges(),
                configurations=rows, routing_40_pairs_seed_11=pops)


if __name__ == "__main__":
    result = measure()
    out = Path(__file__).resolve().parents[1] / "bench" / "network_results.json"
    out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2))
