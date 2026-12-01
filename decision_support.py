"""Decision support: CAPEX-vs-SLA Pareto sweep and exportable Engineering Deployment Pack.

Turns a single-point network plan into an interactive engineering tradeoff analysis and a
downloadable Bill of Materials & Ops Manifest:

- `sweep_capex_vs_sla`: sweeps equipment budget and/or redundant backbone links while holding the
  stage-1 tower cover and stage-8 spectrum plan fixed, computing Total CAPEX
  (build + equipment + fiber + spectrum licence) vs. Delivered Bandwidth %.
- `pareto_frontier` & `find_knee`: extracts the non-dominated CAPEX-vs-SLA curve and identifies the
  diminishing-returns knee via maximum normalised chord distance.
- `plot_pareto_frontier`: plots the evaluated space, Pareto frontier, current point, and knee.
- `build_deployment_pack`, `deployment_pack_json`, `deployment_pack_csv`: builds and serialises
  the Bill of Materials & Operations Manifest (tower GPS coordinates, tiers, radio kit list,
  assigned channels, backbone cable lengths, and turn-by-turn Travelling Repairman dispatch order).
"""
import csv
import io
import json
import math

import dispatch as CR
import planner as P
from interface import (
    CABLE_COST_PER_KM,
    CHANNEL_LICENCE_COST,
    CHANNELS_AVAILABLE,
    CREW_SPEED_KMPH,
    REPAIR_HOURS_PER_SITE,
)

DEFAULT_BUDGET_SWEEP = (4, 6, 8, 10, 12, 14, 16, 18, 20, 23)
DEFAULT_EXTRA_SWEEP = (0, 1, 2, 3, 4, 5)


def capex_breakdown(build_cost, spends, cable_m, licence_cost):
    """Return Total CAPEX (k$) split into build, equipment, fiber, and spectrum licence."""
    build = float(build_cost)
    equipment = float(sum(spends))
    fiber = (float(cable_m) / 1000.0) * CABLE_COST_PER_KM
    spectrum = float(licence_cost)
    return {
        "build_k": round(build, 2),
        "equipment_k": round(equipment, 2),
        "fiber_k": round(fiber, 2),
        "spectrum_k": round(spectrum, 2),
        "total_k": round(build + equipment + fiber + spectrum, 2),
    }


def pareto_frontier(points):
    """Extract non-dominated (min CAPEX, max Delivered %) points, sorted by ascending CAPEX."""
    if not points:
        return []
    ordered = sorted(
        points,
        key=lambda p: (
            p["total_capex_k"],
            -p["delivered_mbps"],
            p["budget"],
            p["extra_links"],
        ),
    )
    frontier = []
    best_mbps = -1
    for pt in ordered:
        if pt["delivered_mbps"] > best_mbps:
            frontier.append(dict(pt))
            best_mbps = pt["delivered_mbps"]
    # Annotate marginal return between consecutive frontier steps.
    for i, pt in enumerate(frontier):
        if i == 0:
            pt["marginal_pct_per_k"] = None
            continue
        prev = frontier[i - 1]
        d_capex = pt["total_capex_k"] - prev["total_capex_k"]
        d_pct = pt["delivered_pct"] - prev["delivered_pct"]
        pt["marginal_pct_per_k"] = round(d_pct / d_capex, 3) if d_capex > 1e-9 else None
    return frontier


def find_knee(frontier):
    """Identify the diminishing-returns knee on the Pareto frontier.

    Normalises CAPEX and Delivered % to [0, 1] and selects the interior point with the largest
    perpendicular distance above the chord from the cheapest to the highest-SLA frontier point.
    """
    if not frontier:
        return None
    if len(frontier) <= 2:
        return frontier[-1]
    min_x, max_x = frontier[0]["total_capex_k"], frontier[-1]["total_capex_k"]
    min_y, max_y = frontier[0]["delivered_pct"], frontier[-1]["delivered_pct"]
    span_x = max_x - min_x
    span_y = max_y - min_y
    if span_x <= 1e-9 or span_y <= 1e-9:
        return frontier[0]

    best_pt = None
    best_score = -math.inf
    for pt in frontier[1:-1]:
        xn = (pt["total_capex_k"] - min_x) / span_x
        yn = (pt["delivered_pct"] - min_y) / span_y
        # Distance above the unit chord (0,0)-(1,1) is (yn - xn) / sqrt(2).
        score = yn - xn
        if score > best_score + 1e-12:
            best_score = score
            best_pt = pt
    if best_pt is None or best_score <= 0:
        return frontier[0]
    return best_pt


def sweep_capex_vs_sla(
    G,
    C,
    D,
    sites,
    dm,
    cust,
    total_demand,
    mbps,
    build_cost,
    licence_cost,
    exch_mode="median",
    redundancy="bridges",
    budgets=None,
    extra_links_range=None,
    current_budget=None,
    current_extra=None,
):
    """Evaluate Total CAPEX vs. Delivered Bandwidth % across budgets and/or redundant links.

    Reuses the stage-1 tower cover `sites`, the road distance matrix `dm`, and the stage-8
    spectrum licence so each grid point only runs knapsack DP, backbone link selection, and
    stage-4 max-flow. Returns `(points, frontier, knee)`.
    """
    budget_vals = sorted(set(DEFAULT_BUDGET_SWEEP if budgets is None else budgets)
                         | ({current_budget} if current_budget is not None else set()))
    extra_vals = sorted(set(DEFAULT_EXTRA_SWEEP if extra_links_range is None else extra_links_range)
                        | ({current_extra} if current_extra is not None else set()))

    towers = [C[s]["node"] for s in sites]
    xy = [(G.nodes[t]["x"], G.nodes[t]["y"]) for t in towers]
    dem_greedy = [cust[k] * mbps for k in range(len(sites))]

    # Precompute per-budget equipment & per-extra-link backbones once.
    equip_cache = {}
    for b in budget_vals:
        caps, _, spends = P.equip_towers(C, sites, dem_greedy, b)
        dem, _ = P.assign_customers_flow(G, C, D, sites, caps, mbps)
        exch = P.choose_exchange(dm, exch_mode, load=dem, xy=xy) if sites else 0
        equip_cache[b] = (caps, spends, exch)

    backbone_cache = {}
    for extra in extra_vals:
        edges, cable, _ = P.backbone(G, towers, extra, strategy=redundancy, dm=dm)
        backbone_cache[extra] = (edges, cable)

    flow_cache = {}
    points = []
    denom = max(1, total_demand)

    for b in budget_vals:
        caps, spends, exch = equip_cache[b]
        for extra in extra_vals:
            edges, cable = backbone_cache[extra]
            fkey = (tuple(caps), extra, exch)
            if fkey not in flow_cache:
                delivery = P.deliver_customers_flow(G, C, D, sites, caps, edges, exch, mbps)
                flow_cache[fkey] = delivery["delivered_mbps"]
            delivered_mbps = flow_cache[fkey]
            costs = capex_breakdown(build_cost, spends, cable, licence_cost)
            points.append({
                "budget": b,
                "extra_links": extra,
                "total_capex_k": costs["total_k"],
                "build_k": costs["build_k"],
                "equipment_k": costs["equipment_k"],
                "fiber_k": costs["fiber_k"],
                "spectrum_k": costs["spectrum_k"],
                "delivered_mbps": delivered_mbps,
                "delivered_pct": round(100.0 * delivered_mbps / denom, 2),
                "cable_km": round(cable / 1000.0, 2),
                "is_current": (b == current_budget and extra == current_extra),
                "on_frontier": False,
                "is_knee": False,
            })

    frontier = pareto_frontier(points)
    knee = find_knee(frontier)
    frontier_keys = {(p["budget"], p["extra_links"]) for p in frontier}
    for pt in points:
        pt["on_frontier"] = (pt["budget"], pt["extra_links"]) in frontier_keys
        pt["is_knee"] = knee is not None and (pt["budget"], pt["extra_links"]) == (
            knee["budget"],
            knee["extra_links"],
        )
    for pt in frontier:
        pt["on_frontier"] = True
        pt["is_knee"] = knee is not None and (pt["budget"], pt["extra_links"]) == (
            knee["budget"],
            knee["extra_links"],
        )
    return points, frontier, knee


def plot_pareto_frontier(points, frontier, current_point, knee_point, plt):
    """Plot Total CAPEX (k$) vs. Delivered Bandwidth (%) with Pareto frontier and knee."""
    fig, ax = plt.subplots(figsize=(9.5, 4.2))
    dominated = [p for p in points if not p["on_frontier"]]
    if dominated:
        ax.scatter(
            [p["total_capex_k"] for p in dominated],
            [p["delivered_pct"] for p in dominated],
            color="#94a3b8",
            alpha=0.55,
            s=32,
            label="Dominated configs",
            zorder=2,
        )
    if frontier:
        fx = [p["total_capex_k"] for p in frontier]
        fy = [p["delivered_pct"] for p in frontier]
        ax.plot(
            fx,
            fy,
            "-o",
            color="#1d4ed8",
            linewidth=2.2,
            markersize=6,
            label="Pareto frontier",
            zorder=3,
        )
    if knee_point is not None:
        ax.scatter(
            [knee_point["total_capex_k"]],
            [knee_point["delivered_pct"]],
            marker="*",
            s=220,
            color="#f59e0b",
            edgecolors="#111827",
            linewidths=1.0,
            label="Knee (diminishing-returns elbow)",
            zorder=5,
        )
        ax.annotate(
            f"Knee: {knee_point['total_capex_k']:.1f} k$ | {knee_point['delivered_pct']:.1f}%\n"
            f"(budget {knee_point['budget']} k$, +{knee_point['extra_links']} links)",
            xy=(knee_point["total_capex_k"], knee_point["delivered_pct"]),
            xytext=(10, -24),
            textcoords="offset points",
            fontsize=8,
            bbox=dict(boxstyle="round,pad=0.3", fc="#fffbeb", ec="#f59e0b", alpha=0.95),
            arrowprops=dict(arrowstyle="->", color="#b45309", lw=1.0),
            zorder=6,
        )
    if current_point is not None:
        ax.scatter(
            [current_point["total_capex_k"]],
            [current_point["delivered_pct"]],
            marker="D",
            s=95,
            color="#dc2626",
            edgecolors="#ffffff",
            linewidths=1.0,
            label="Current plan",
            zorder=4,
        )
    ax.set_xlabel("Total CAPEX (k$) = build + equipment + fiber + spectrum licence")
    ax.set_ylabel("Delivered Bandwidth (%)")
    ax.set_title("CAPEX vs. SLA Pareto Frontier")
    ax.set_ylim(0, 105)
    ax.grid(True, linestyle="--", alpha=0.3)
    ax.legend(loc="lower right", fontsize=8)
    fig.tight_layout()
    return fig


def _build_dispatch_steps(G, towers, dm, cust, crew):
    """Build turn-by-turn Travelling Repairman (or fallback) dispatch steps."""
    chosen = crew.get("min_downtime") or crew.get("two_opt") or crew.get("nearest_neighbour")
    if not chosen or not chosen.get("tour"):
        return {
            "mode": crew.get("mode"),
            "depot_tower": f"T{crew.get('depot', 0)}",
            "solver": "none",
            "total_tour_distance_km": 0.0,
            "total_customer_hours_lost": 0.0,
            "crew_speed_kmph": CREW_SPEED_KMPH,
            "repair_hours_per_site": REPAIR_HOURS_PER_SITE,
            "turn_by_turn_order": [],
        }

    tour = chosen["tour"]
    solver = "travelling_repairman_exact" if crew.get("min_downtime") else "two_opt_fallback"
    steps = []
    cum_hours = 0.0

    for idx, stop in enumerate(tour, 1):
        node = towers[stop]
        nd = G.nodes[node]
        if idx == 1:
            prev = None
            leg_m = 0.0
            drive_h = 0.0
            intersections = 1
            instruction = (
                f"Start at exchange depot T{stop}; perform on-site inspection/repair "
                f"({REPAIR_HOURS_PER_SITE:.1f} h)."
            )
        else:
            prev = tour[idx - 2]
            leg_m = float(dm[prev][stop])
            drive_h = CR.travel_hours(leg_m)
            _, seg = P.dijkstra(G, towers[prev], node)
            intersections = len(seg)
            instruction = (
                f"Drive {leg_m / 1000.0:.2f} km ({drive_h * 60.0:.0f} min, "
                f"{intersections} road intersections) from T{prev} to T{stop}; "
                f"service ({REPAIR_HOURS_PER_SITE:.1f} h)."
            )
        cum_hours += drive_h + REPAIR_HOURS_PER_SITE
        steps.append({
            "step": idx,
            "action": "depot_service" if idx == 1 else "inspect_and_service",
            "from_tower": None if prev is None else f"T{prev}",
            "to_tower": f"T{stop}",
            "gps": {"lat": round(nd["lat"], 6), "lon": round(nd["lon"], 6)},
            "leg_road_distance_m": round(leg_m, 2),
            "leg_drive_hours": round(drive_h, 4),
            "onsite_hours": REPAIR_HOURS_PER_SITE,
            "cumulative_restoration_hours": round(cum_hours, 4),
            "customers_at_stop": int(cust[stop]),
            "road_intersections": intersections,
            "instruction": instruction,
        })

    if len(tour) > 1:
        last_stop = tour[-1]
        depot = tour[0]
        back_m = float(dm[last_stop][depot])
        back_h = CR.travel_hours(back_m)
        _, seg = P.dijkstra(G, towers[last_stop], towers[depot])
        nd_depot = G.nodes[towers[depot]]
        steps.append({
            "step": len(tour) + 1,
            "action": "return_to_depot",
            "from_tower": f"T{last_stop}",
            "to_tower": f"T{depot}",
            "gps": {"lat": round(nd_depot["lat"], 6), "lon": round(nd_depot["lon"], 6)},
            "leg_road_distance_m": round(back_m, 2),
            "leg_drive_hours": round(back_h, 4),
            "onsite_hours": 0.0,
            "cumulative_restoration_hours": round(cum_hours + back_h, 4),
            "customers_at_stop": 0,
            "road_intersections": len(seg),
            "instruction": (
                f"Return to depot T{depot}: drive {back_m / 1000.0:.2f} km "
                f"({back_h * 60.0:.0f} min, {len(seg)} road intersections)."
            ),
        })

    return {
        "mode": crew["mode"],
        "depot_tower": f"T{crew['depot']}",
        "solver": solver,
        "total_tour_distance_km": round(chosen["metres"] / 1000.0, 3),
        "total_customer_hours_lost": round(chosen["customer_hours"], 2),
        "crew_speed_kmph": CREW_SPEED_KMPH,
        "repair_hours_per_site": REPAIR_HOURS_PER_SITE,
        "turn_by_turn_order": steps,
    }


def build_deployment_pack(r):
    """Build the full JSON-serialisable Engineering Bill of Materials & Ops Manifest from run state `r`."""
    G, D, C = r["G"], r["D"], r["C"]
    sites = r["sites"]
    towers = r["towers"]
    params = r["params"]
    dsatur_plan = r["channels"]["dsatur"]
    adj = dsatur_plan["adjacency"]
    colouring = dsatur_plan["colouring"]

    capex = capex_breakdown(r["ex"]["cost"], r["spends"], r["cable"], dsatur_plan["licence_cost"])
    delivered_pct = round(100.0 * r["flow"] / max(1, r["total_demand"]), 2)

    tower_bom = []
    for k, s in enumerate(sites):
        cand = C[s]
        nd = G.nodes[cand["node"]]
        ch = colouring[k] + 1 if k < len(colouring) else 1
        kit = [
            {"item": f"Radio-{cap}Mbps", "cost_k_usd": c, "capacity_mbps": cap}
            for c, cap in r["picks"][k]
        ]
        tower_bom.append({
            "tower_id": f"T{k}",
            "candidate_index": s,
            "graph_node_id": cand["node"],
            "gps": {"lat": round(nd["lat"], 6), "lon": round(nd["lon"], 6)},
            "projected_xy_m": {"x": round(nd["x"], 2), "y": round(nd["y"], 2)},
            "tier": cand["tier"],
            "coverage_radius_m": P.RADIUS[cand["tier"]],
            "is_exchange": k == r["exch"],
            "build_cost_k_usd": round(float(cand["cost"]), 2),
            "radio_kit": kit,
            "equipment_cost_k_usd": round(float(r["spends"][k]), 2),
            "total_capacity_mbps": int(r["caps"][k]),
            "sized_for_mbps": int(r["dem_greedy"][k]),
            "delivered_mbps": int(r["delivery"]["tower_load_mbps"][k]),
            "customers_nearest": int(r["cust"][k]),
            "assigned_channel": ch,
            "interfering_towers": [f"T{j}" for j in sorted(adj[k])],
            "own_kit_saturated": k in r["cut_nodes"],
        })

    backbone_links = []
    for idx, (i, j, dist) in enumerate(r["edges"], 1):
        pair = frozenset((i, j))
        backbone_links.append({
            "link_id": f"L{idx}",
            "from_tower": f"T{i}",
            "to_tower": f"T{j}",
            "cable_length_m": round(float(dist), 2),
            "cable_length_km": round(float(dist) / 1000.0, 4),
            "fiber_cost_k_usd": round((float(dist) / 1000.0) * CABLE_COST_PER_KM, 3),
            "is_single_point_of_failure": pair in r["spof"],
            "is_min_cut_saturated": pair in r["cut_links"],
        })

    return {
        "schema_version": "1.0",
        "metadata": {
            "seed": params["seed"],
            "road_network_source": params["src"],
            "place": params["place"],
            "n_demand_points": params["n_d"],
            "n_candidates": params["n_c"],
            "mbps_per_customer": params["mbps"],
            "per_tower_budget_k_usd": params["budget"],
            "extra_backbone_links": r["extra"],
            "redundancy_strategy": r["redundancy"],
            "exchange_mode": r["exch_mode"],
            "interference_model": r["interference"],
            "crew_mode": r["crew_mode"],
            "disruption_scenario": r["scenario"],
        },
        "capex_summary_k_usd": capex,
        "sla_summary": {
            "delivered_mbps": int(r["flow"]),
            "requested_mbps": int(r["total_demand"]),
            "delivered_bandwidth_pct": delivered_pct,
            "geometric_coverage_pct": P.coverage_of_requested(r["ex"], D, r["dropped"]),
            "channels_used": int(dsatur_plan["channels"]),
            "channels_available": CHANNELS_AVAILABLE,
            "channel_licence_unit_k_usd": CHANNEL_LICENCE_COST,
            "spectrum_feasible": bool(dsatur_plan["feasible"]),
            "total_backbone_cable_m": round(float(r["cable"]), 2),
            "total_backbone_cable_km": round(float(r["cable"]) / 1000.0, 4),
        },
        "towers": tower_bom,
        "backbone_links": backbone_links,
        "dispatch_manifest": _build_dispatch_steps(G, towers, r["dm"], r["cust"], r["crew"]),
    }


def deployment_pack_json(manifest):
    """Serialise the deployment manifest to formatted JSON."""
    return json.dumps(manifest, indent=2)


def deployment_pack_csv(manifest):
    """Serialise the deployment manifest to a clean, tabular CSV Bill of Materials & Ops Manifest."""
    fields = [
        "section",
        "id",
        "tier_or_type",
        "lat",
        "lon",
        "channel",
        "radio_kit",
        "capacity_mbps",
        "cable_length_m",
        "cost_k_usd",
        "dispatch_order",
        "from_tower",
        "to_tower",
        "leg_distance_m",
        "cumulative_hours",
        "customers",
        "notes",
    ]
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=fields)
    writer.writeheader()

    capex = manifest["capex_summary_k_usd"]
    sla = manifest["sla_summary"]
    for key, label in (
        ("build_k", "CAPEX: Tower Build"),
        ("equipment_k", "CAPEX: Radio Equipment"),
        ("fiber_k", "CAPEX: Backbone Fiber"),
        ("spectrum_k", "CAPEX: Spectrum Licence"),
        ("total_k", "CAPEX: Total"),
    ):
        writer.writerow({
            "section": "CAPEX_SUMMARY",
            "id": label,
            "tier_or_type": "summary",
            "cost_k_usd": capex[key],
            "cable_length_m": sla["total_backbone_cable_m"] if key == "fiber_k" else "",
            "notes": (
                f"Delivered {sla['delivered_mbps']}/{sla['requested_mbps']} Mbps "
                f"({sla['delivered_bandwidth_pct']}%)"
                if key == "total_k"
                else ""
            ),
        })

    for t in manifest["towers"]:
        kit_str = " + ".join(f"{item['cost_k_usd']}k$/{item['capacity_mbps']}Mbps" for item in t["radio_kit"])
        notes = []
        if t["is_exchange"]:
            notes.append("EXCHANGE")
        if t["own_kit_saturated"]:
            notes.append("OWN_KIT_SATURATED")
        if t["interfering_towers"]:
            notes.append("interferes=" + ",".join(t["interfering_towers"]))
        writer.writerow({
            "section": "TOWER_BOM",
            "id": t["tower_id"],
            "tier_or_type": t["tier"],
            "lat": t["gps"]["lat"],
            "lon": t["gps"]["lon"],
            "channel": t["assigned_channel"],
            "radio_kit": kit_str,
            "capacity_mbps": t["total_capacity_mbps"],
            "cost_k_usd": round(t["build_cost_k_usd"] + t["equipment_cost_k_usd"], 2),
            "customers": t["customers_nearest"],
            "notes": "; ".join(notes),
        })

    for link in manifest["backbone_links"]:
        flags = []
        if link["is_single_point_of_failure"]:
            flags.append("SPOF")
        if link["is_min_cut_saturated"]:
            flags.append("MIN_CUT_SATURATED")
        writer.writerow({
            "section": "BACKBONE_LINK",
            "id": link["link_id"],
            "tier_or_type": "fiber_link",
            "cable_length_m": link["cable_length_m"],
            "cost_k_usd": link["fiber_cost_k_usd"],
            "from_tower": link["from_tower"],
            "to_tower": link["to_tower"],
            "notes": "; ".join(flags) or "redundant",
        })

    dm_info = manifest["dispatch_manifest"]
    for step in dm_info["turn_by_turn_order"]:
        writer.writerow({
            "section": "DISPATCH_STEP",
            "id": f"STEP_{step['step']}",
            "tier_or_type": f"{dm_info['mode']}:{step['action']} ({dm_info['solver']})",
            "lat": step["gps"]["lat"],
            "lon": step["gps"]["lon"],
            "dispatch_order": step["step"],
            "from_tower": step["from_tower"] or "DEPOT",
            "to_tower": step["to_tower"],
            "leg_distance_m": step["leg_road_distance_m"],
            "cumulative_hours": step["cumulative_restoration_hours"],
            "customers": step["customers_at_stop"],
            "notes": step["instruction"],
        })

    return buf.getvalue()
