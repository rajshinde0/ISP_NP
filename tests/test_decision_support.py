"""Tests for CAPEX-vs-SLA Pareto tradeoff sweep and Deployment Pack export."""
import csv
import io
import json

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pytest
from streamlit.testing.v1 import AppTest

import decision_support as DS
import dispatch as CR
import planner as P
import resilience as R
import spectrum as CH
from interface import CABLE_COST_PER_KM, CHANNEL_LICENCE_COST


def _build_run_state(seed=0, budget=12, extra=2, mbps=5):
    G, comps_dropped = P.largest_component(P.synthetic_graph())
    D, C, dropped = P.make_instance(G, 60, 20, seed)
    ex = P.exact_cover(C, D, 20)
    gr = P.greedy_cover(C, D)
    sites = ex["sites"]
    towers = [C[i]["node"] for i in sites]
    cust = P.assign_customers(G, C, D, sites)
    dem_greedy = [cust[k] * mbps for k in range(len(sites))]
    caps, picks, spends = P.equip_towers(C, sites, dem_greedy, budget)
    dem, unserved = P.assign_customers_flow(G, C, D, sites, caps, mbps)
    total_demand = dropped["requested_weight"] * mbps
    edges, cable, dm = P.backbone(G, towers, extra, strategy="bridges")
    xy = [(G.nodes[t]["x"], G.nodes[t]["y"]) for t in towers]
    exch = P.choose_exchange(dm, "median", load=dem, xy=xy)
    spof = P.bridges(len(sites), [(i, j) for i, j, _ in edges])
    delivery = P.deliver_customers_flow(G, C, D, sites, caps, edges, exch, mbps)
    flow, cut = delivery["delivered_mbps"], delivery["cut"]
    cut_rows, cut_links, cut_nodes = P.describe_cut(cut)
    base_state = R.plan_state(sites, caps, edges, exch, D)
    channels = {"dsatur": CH.channel_plan(G, C, sites, model="geometric", strategy="dsatur")}
    crew = CR.crew_plan(base_state, dm, cust, mode="maintenance")
    return dict(
        G=G, D=D, C=C, ex=ex, gr=gr, sites=sites, towers=towers, edges=edges,
        cable=cable, flow=flow, cut_rows=cut_rows, cut_links=cut_links,
        cut_nodes=cut_nodes, dem=dem, exch=exch, caps=caps, picks=picks,
        spends=spends, dropped=dropped, comps_dropped=comps_dropped,
        dem_greedy=dem_greedy, unserved=unserved, total_demand=total_demand,
        spof=spof, extra=extra, redundancy="bridges", dm=dm, exch_mode="median",
        delivery=delivery, channels=channels, crew=crew, cust=cust,
        interference="geometric", crew_mode="maintenance", scenario="normal",
        params=dict(n_d=60, n_c=20, seed=seed, limit=20, budget=budget,
                    mbps=mbps, src="Synthetic grid (offline)", place=None, osm_dist=3000),
    )


def test_capex_breakdown_includes_all_four_components():
    res = DS.capex_breakdown(80.0, [4, 7, 10], 5500.0, 45.0)
    assert res["build_k"] == 80.0
    assert res["equipment_k"] == 21.0
    assert res["fiber_k"] == pytest.approx(5.5 * CABLE_COST_PER_KM)
    assert res["spectrum_k"] == 45.0
    assert res["total_k"] == pytest.approx(80.0 + 21.0 + 5.5 * CABLE_COST_PER_KM + 45.0)


def test_pareto_frontier_filters_dominated_and_knee_picks_elbow():
    pts = [
        {"budget": 4, "extra_links": 0, "total_capex_k": 100.0, "delivered_mbps": 400, "delivered_pct": 40.0},
        {"budget": 6, "extra_links": 0, "total_capex_k": 110.0, "delivered_mbps": 700, "delivered_pct": 70.0},
        {"budget": 8, "extra_links": 0, "total_capex_k": 120.0, "delivered_mbps": 900, "delivered_pct": 90.0},
        # Dominated: costs more than 120k$ for less SLA than 90%.
        {"budget": 4, "extra_links": 5, "total_capex_k": 125.0, "delivered_mbps": 650, "delivered_pct": 65.0},
        {"budget": 12, "extra_links": 2, "total_capex_k": 160.0, "delivered_mbps": 950, "delivered_pct": 95.0},
        {"budget": 20, "extra_links": 5, "total_capex_k": 200.0, "delivered_mbps": 960, "delivered_pct": 96.0},
    ]
    frontier = DS.pareto_frontier(pts)
    assert [p["delivered_mbps"] for p in frontier] == [400, 700, 900, 950, 960]
    assert all(frontier[i]["total_capex_k"] < frontier[i + 1]["total_capex_k"] for i in range(len(frontier) - 1))
    knee = DS.find_knee(frontier)
    assert knee is not None
    assert (knee["budget"], knee["extra_links"]) == (8, 0)


def test_find_knee_handles_small_frontiers():
    assert DS.find_knee([]) is None
    one = [{"total_capex_k": 100.0, "delivered_pct": 80.0}]
    assert DS.find_knee(one) == one[0]
    two = [
        {"total_capex_k": 100.0, "delivered_pct": 60.0},
        {"total_capex_k": 120.0, "delivered_pct": 90.0},
    ]
    assert DS.find_knee(two) == two[1]


def test_sweep_capex_vs_sla_matches_direct_solver_and_plots():
    r = _build_run_state(seed=0, budget=12, extra=2)
    pts, frontier, knee = DS.sweep_capex_vs_sla(
        r["G"], r["C"], r["D"], r["sites"], r["dm"], r["cust"],
        r["total_demand"], r["params"]["mbps"], r["ex"]["cost"],
        r["channels"]["dsatur"]["licence_cost"],
        exch_mode=r["exch_mode"], redundancy=r["redundancy"],
        budgets=[4, 8, 12, 18], extra_links_range=[0, 2, 5],
        current_budget=12, current_extra=2,
    )
    assert len(pts) == 12
    cur = [p for p in pts if p["is_current"]]
    assert len(cur) == 1
    assert cur[0]["delivered_mbps"] == r["flow"]
    expected_capex = DS.capex_breakdown(
        r["ex"]["cost"], r["spends"], r["cable"], r["channels"]["dsatur"]["licence_cost"]
    )["total_k"]
    assert cur[0]["total_capex_k"] == pytest.approx(expected_capex)
    assert len(frontier) >= 2
    assert knee is not None and knee["is_knee"]

    fig = DS.plot_pareto_frontier(pts, frontier, cur[0], knee, plt)
    assert fig.axes[0].get_xlabel()
    plt.close(fig)


def test_deployment_pack_json_and_csv_contain_required_bom_and_dispatch():
    r = _build_run_state(seed=0, budget=12, extra=2)
    manifest = DS.build_deployment_pack(r)
    parsed = json.loads(DS.deployment_pack_json(manifest))

    assert parsed["capex_summary_k_usd"]["spectrum_k"] == pytest.approx(
        r["channels"]["dsatur"]["channels"] * CHANNEL_LICENCE_COST
    )
    assert len(parsed["towers"]) == len(r["sites"])
    for k, tower in enumerate(parsed["towers"]):
        nd = r["G"].nodes[r["towers"][k]]
        assert tower["tower_id"] == f"T{k}"
        assert tower["gps"]["lat"] == pytest.approx(nd["lat"], abs=1e-6)
        assert tower["gps"]["lon"] == pytest.approx(nd["lon"], abs=1e-6)
        assert tower["tier"] == r["C"][r["sites"][k]]["tier"]
        assert len(tower["radio_kit"]) == len(r["picks"][k])
        assert tower["assigned_channel"] == r["channels"]["dsatur"]["colouring"][k] + 1

    assert len(parsed["backbone_links"]) == len(r["edges"])
    for link, (_, _, dist) in zip(parsed["backbone_links"], r["edges"]):
        assert link["cable_length_m"] == pytest.approx(dist, abs=0.05)

    disp = parsed["dispatch_manifest"]
    expected_tour = r["crew"]["min_downtime"]["tour"]
    assert disp["solver"] == "travelling_repairman_exact"
    visit_steps = [s for s in disp["turn_by_turn_order"] if s["action"] != "return_to_depot"]
    assert [s["to_tower"] for s in visit_steps] == [f"T{t}" for t in expected_tour]
    assert visit_steps[-1]["cumulative_restoration_hours"] > 0

    csv_text = DS.deployment_pack_csv(manifest)
    rows = list(csv.DictReader(io.StringIO(csv_text)))
    sections = {row["section"] for row in rows}
    assert sections == {"CAPEX_SUMMARY", "TOWER_BOM", "BACKBONE_LINK", "DISPATCH_STEP"}
    tower_rows = [row for row in rows if row["section"] == "TOWER_BOM"]
    assert len(tower_rows) == len(r["sites"])
    assert all(row["lat"] and row["lon"] and row["channel"] and row["radio_kit"] for row in tower_rows)
    link_rows = [row for row in rows if row["section"] == "BACKBONE_LINK"]
    assert len(link_rows) == len(r["edges"])
    step_rows = [row for row in rows if row["section"] == "DISPATCH_STEP"]
    assert len(step_rows) == len(disp["turn_by_turn_order"])


def test_deployment_pack_falls_back_when_exact_tour_unavailable():
    r = _build_run_state(seed=0, budget=12, extra=2)
    r["crew"] = {
        **r["crew"],
        "exact_available": False,
        "min_downtime": None,
        "shortest": None,
    }
    manifest = DS.build_deployment_pack(r)
    assert manifest["dispatch_manifest"]["solver"] == "two_opt_fallback"
    assert len(manifest["dispatch_manifest"]["turn_by_turn_order"]) >= len(r["sites"])


def test_app_renders_pareto_tradeoff_and_export_controls():
    at = AppTest.from_file("app.py", default_timeout=300)
    at.run()
    assert not at.exception
    plan_btn = next(b for b in at.button if "Plan network" in str(b.label))
    plan_btn.click().run()
    assert not at.exception

    assert any("CAPEX-vs-SLA Tradeoff" in str(h.value) for h in at.subheader)
    labels = [str(m.label) for m in at.metric]
    for expected in ("Total CAPEX", "Knee CAPEX", "Knee SLA"):
        assert any(expected in l for l in labels), f"missing metric: {expected}"

    # Switch sweep axis and click the sweep button.
    sweep_radio = next(rd for rd in at.radio if "Sweep axis" in str(rd.label))
    sweep_radio.set_value("Equipment budget only").run()
    sweep_btn = next(b for b in at.button if "Run CAPEX-vs-SLA sweep" in str(b.label))
    sweep_btn.click().run()
    assert not at.exception

    # Verify both download buttons exist in the rendered tree (st.download_button).
    dl_buttons = at.get("download_button")
    assert len(dl_buttons) == 2
    dl_labels = [str(b.label) for b in dl_buttons]
    assert any("JSON" in l for l in dl_labels)
    assert any("CSV" in l for l in dl_labels)


def test_assign_customers_flow_distance_vs_min_cost():
    r = _build_run_state(seed=0, budget=12, extra=2)
    mf_flows = {}
    mf_load, mf_unserved = P.assign_customers_flow(
        r["G"], r["C"], r["D"], r["sites"], r["caps"], r["params"]["mbps"], flows=mf_flows
    )
    mf_dist = P.assignment_distance_cost(r["G"], r["C"], r["D"], r["sites"], mf_flows)
    mc_load, mc_unserved, mc_dist = P.assign_customers_min_cost(
        r["G"], r["C"], r["D"], r["sites"], r["caps"], r["params"]["mbps"]
    )
    assert sum(mf_load) == sum(mc_load)
    assert mf_unserved == mc_unserved
    assert mc_dist <= mf_dist


def test_app_four_executive_tabs_and_min_cost_toggle():
    at = AppTest.from_file("app.py", default_timeout=300)
    at.run()
    assert any("Advanced parameters" in str(e.label) for e in at.expander)
    next(b for b in at.button if "Plan network" in str(b.label)).click().run()
    assert not at.exception

    tab_labels = [str(t.label) for t in at.tabs]
    for expected in (
        "1. Interactive Map & KPIs",
        "2. Coverage, Capacity & Flow",
        "3. Resilience, Recovery & Spectrum",
        "4. Field Dispatch & Benchmarks",
    ):
        assert expected in tab_labels, f"missing tab {expected} in {tab_labels}"

    solver_radio = next(rd for rd in at.radio if "Stage 2b assignment solver" in str(rd.label))
    solver_radio.set_value("Min-Cost Flow (nearest tie-break)").run()
    assert not at.exception
    assert any("Min-Cost Flow (nearest tie-break)" in str(c.value) for c in at.caption)


def test_frontier_admits_no_dominated_point():
    """A Pareto frontier must contain no point another point beats on both axes.

    Regression, found by mutation testing. `pareto_frontier` keeps a candidate when its delivery
    strictly exceeds the best seen so far; relaxing that `>` to `>=` lets through points that
    merely TIE on delivered Mbps while costing more, which are dominated by definition. Every
    other test in this file passed with that mutation in place, and on real sweeps it inflated
    the frontier from 5-15 points to 28-51, admitting 12-46 dominated points per seed.

    Ties are common here rather than exotic: delivered Mbps is an integer coming out of max-flow,
    so many budget/redundancy combinations land on exactly the same figure at different prices.
    """
    for seed in (0, 3, 5):
        r = _build_run_state(seed=seed)
        pts, frontier, _knee = DS.sweep_capex_vs_sla(
            r["G"], r["C"], r["D"], r["sites"], r["dm"], r["cust"], r["total_demand"],
            r["params"]["mbps"], r["ex"]["cost"],
            r["channels"]["dsatur"]["licence_cost"],
            exch_mode=r["exch_mode"], redundancy=r["redundancy"],
            current_budget=12, current_extra=2)
        assert frontier, f"seed {seed}: sweep produced no frontier"
        for a in frontier:
            for b in frontier:
                if a is b:
                    continue
                dominated = (b["delivered_mbps"] >= a["delivered_mbps"]
                             and b["total_capex_k"] < a["total_capex_k"] - 1e-9)
                assert not dominated, (
                    f"seed {seed}: frontier point {a['total_capex_k']:.1f} k$ / "
                    f"{a['delivered_mbps']} Mbps is dominated by "
                    f"{b['total_capex_k']:.1f} k$ / {b['delivered_mbps']} Mbps")
        # and the frontier must be a strict improvement ladder in delivered Mbps
        ladder = [f["delivered_mbps"] for f in frontier]
        assert ladder == sorted(set(ladder)), \
            f"seed {seed}: frontier delivery is not strictly increasing: {ladder}"
