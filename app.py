import random

import folium, streamlit as st
import matplotlib.pyplot as plt
from streamlit_folium import st_folium
import bench
import decision_support as DS
import dispatch as CR
import geodata as GD
import planner as P
import resilience as R
import simulator as SIM
import spectral as SP
import spectrum as CH

st.set_page_config(page_title="ISP Network Planner", layout="wide")
st.title("ISP Network Planner")

with st.sidebar:
    src = st.radio("Road network", ["Synthetic grid (offline)", "OpenStreetMap place"])
    place = st.text_input("Place", "Pune, India") if src.startswith("Open") else None
    osm_dist = st.slider("OSM radius (m)", 1000, 8000, 3000,
                         help="Fetch roads within this distance of the geocoded place. "
                              "Applies to every place name, including cities.") if src.startswith("Open") else 3000
    use_osm_buildings = st.checkbox(
        "Real OSM buildings & land-use demand", value=True,
        help="Uses osmnx.features_from_address() to weight demand by real apartments, commercial "
             "complexes, hospitals, and schools rather than random intersections.",
    ) if src.startswith("Open") else False
    n_d = st.slider("Demand points", 20, 150, 60)
    n_c = st.slider("Candidate towers |C|", 8, 40, 20)
    mbps = st.slider("Mbps per customer", 1, 20, 5)
    budget = st.slider("Per-tower equipment budget (k$)", 4, 23, 12)
    extra = st.slider("Redundant backbone links", 0, 5, 2)
    scenario = st.selectbox("Disruption scenario (stage 7)", list(R.SCENARIOS),
                            help="Breaks the planned network on purpose, then compares recovery "
                                 "strategies. 'normal' leaves it untouched.")
    deploy_mode = st.radio(
        "Deployment mode",
        ["Greenfield (empty city)", "Brownfield (expand existing)"],
        horizontal=True,
        help="Greenfield plans from scratch. Brownfield keeps uploaded or OpenCelliD legacy "
             "towers locked and adds new towers only where capacity or coverage fails.",
    )
    bf_csv = None
    bf_seed_fallback = True
    if deploy_mode.startswith("Brownfield"):
        bf_csv = st.file_uploader(
            "Existing towers CSV (lat, lon, tier, capacity_mbps)",
            type=["csv"],
            help="Supports custom ISP tower CSVs (lat/lon or x/y) as well as OpenCelliD CSV exports.",
        )
        bf_seed_fallback = st.checkbox(
            "Auto-seed 3 sample legacy towers when no CSV/API loaded",
            value=True,
        )
        with st.expander("OpenCelliD API & Sample CSV"):
            # Flagged rather than hidden: this is the one path in the app that needs a key and a
            # working network, so it is the one that can fail in a demo room. Brownfield mode
            # itself does not depend on it - the auto-seed above keeps that path offline.
            st.caption("The CSV download and auto-seed work offline. The API pull below needs an "
                       "OpenCelliD key and network access, so it is not part of the offline demo "
                       "path; brownfield planning works without it.")
            _sample_g = st.session_state["r"]["G"] if "r" in st.session_state else P.synthetic_graph()
            st.download_button(
                "Download sample Brownfield CSV",
                data=GD.sample_brownfield_csv(_sample_g, n=3, seed=0),
                file_name="sample_existing_towers.csv",
                mime="text/csv",
            )
            oc_key = st.text_input("OpenCelliD API key", type="password")
            if st.button("Pull OpenCelliD towers"):
                try:
                    _g_oc, _ = load(src, place, osm_dist)
                    _oc_list, _oc_meta = GD.fetch_opencellid_towers(_g_oc, oc_key)
                    st.session_state["oc_towers"] = _oc_list
                    st.success(f"Loaded {len(_oc_list)} towers from OpenCelliD ({_oc_meta['bbox']}).")
                except Exception as exc:
                    st.error(str(exc))
            if st.session_state.get("oc_towers"):
                st.caption(f"OpenCelliD cache: {len(st.session_state['oc_towers'])} towers ready.")
    with st.expander("Advanced parameters"):
        seed = st.number_input("Seed", 0, 999, 0)
        limit = st.slider("Exact solver time limit (s)", 5, 60, 20)
        exch_mode = st.radio("Exchange placement", ["median", "center", "centroid"], horizontal=True,
                             help="median: least total road distance to the towers, weighted by "
                                  "customer load. center: least worst-case distance. centroid: the "
                                  "original rule, nearest the geometric middle, ignores the roads.")
        interference = st.radio("Interference model (stage 8)", list(CH.MODELS), horizontal=True,
                                help="geometric: coverage circles overlap at all. shared_customer: "
                                     "the towers have a demand point in common, so the clash is "
                                     "audible to someone. The second is a subset of the first.")
        crew_mode = st.radio("Crew round (stage 9)", list(CR.MODES), horizontal=True,
                             help="maintenance: visit every built tower. repair: visit only what the "
                                  "disruption scenario broke.")
        redundancy = st.radio("Redundancy placement", ["bridges", "cheapest"], horizontal=True,
                              help="bridges: spend each link where it removes a single point of "
                                   "failure. cheapest: the globally cheapest links, which may leave "
                                   "a bridge standing.")
    run = st.button("Plan network", type="primary")


@st.cache_resource(show_spinner="Loading graph (OpenStreetMap can take a minute)...")
def load(src, place, osm_dist):
    # `src` is unused on purpose: it is here only so switching source invalidates the cache.
    # cache_resource, not cache_data - the latter deep-copies the whole graph on every rerun.
    if not src.startswith("Open"):
        return P.largest_component(P.synthetic_graph())

    # Overpass sheds load under pressure and asks callers to back off and retry. Say so while it
    # happens: a silent three-minute wait is indistinguishable from a hang.
    def note(attempt, total, delay, exc):
        st.info(f"OpenStreetMap's Overpass server was busy (attempt {attempt} of {total}: "
                f"{type(exc).__name__}). Waiting {delay:.0f}s and retrying - this is its load, "
                f"not your query.")

    return P.largest_component(P.osm_graph(place, dist=osm_dist, on_retry=note))


@st.cache_resource(show_spinner="Fetching OSM building & land-use demand...")
def load_osm_demand(place, osm_dist):
    def note(attempt, total, delay, exc):
        st.info(f"Overpass busy while fetching buildings (attempt {attempt} of {total}: "
                f"{type(exc).__name__}). Waiting {delay:.0f}s and retrying.")

    return GD.osm_features(place, dist=osm_dist, on_retry=note)


if run:
    try:
        G, comps_dropped = load(src, place, osm_dist)
    except P.OsmFetchError as e:
        # OSM has two separate services behind it and either can fail; show which, and let the
        # user fall back to the offline grid rather than reading a traceback.
        st.error(str(e))
        st.stop()
    except ValueError as e:
        st.error(str(e))
        st.stop()

    osm_gdf = None
    geo_notes = []
    if src.startswith("Open") and use_osm_buildings:
        try:
            osm_gdf = load_osm_demand(place, osm_dist)
            if osm_gdf is None or (hasattr(osm_gdf, "empty") and osm_gdf.empty):
                geo_notes.append("No OSM buildings/land-use footprints matched; fell back to road-node demand.")
                osm_gdf = None
        except (P.OsmFetchError, ValueError) as exc:
            geo_notes.append(f"OSM building fetch unavailable ({exc}); fell back to road-node demand.")
            osm_gdf = None

    existing_towers = []
    bf_warnings = []
    if deploy_mode.startswith("Brownfield"):
        if bf_csv is not None:
            existing_towers, bf_warnings = GD.parse_brownfield_csv(bf_csv.getvalue())
        elif st.session_state.get("oc_towers"):
            existing_towers = list(st.session_state["oc_towers"])
        elif bf_seed_fallback:
            existing_towers = GD.sample_brownfield_towers(G, n=3, seed=seed)

    try:
        if osm_gdf is not None or existing_towers:
            D, C, dropped, geo_meta = GD.build_instance(
                G, n_d, n_c, seed, osm_features_data=osm_gdf, existing_towers=existing_towers
            )
        else:
            D, C, dropped = P.make_instance(G, n_d, n_c, seed)
            geo_meta = {
                "demand_source": "synthetic_nodes",
                "osm_stats": None,
                "existing_snapped": 0,
                "existing_skipped": 0,
            }
    except ValueError as e:
        st.error(str(e))
        st.stop()
    if not D:
        st.warning("No reachable demand remains. Add candidate towers or choose a smaller service area.")
        st.stop()
    if any(c.get("locked") for c in C):
        ex, gr = P.brownfield_cover(G, C, D, mbps, budget=budget, time_limit=limit)
    else:
        ex, gr = P.exact_cover(C, D, limit), P.greedy_cover(C, D)
    if not ex["found"]:
        st.error("No feasible tower cover was found. Increase the time limit or candidate count.")
        st.stop()
    sites = ex["sites"]
    towers = [C[i]["node"] for i in sites]
    # Capacity and assignment are circular: stage 2 sizes equipment from the load, but a
    # capacity-aware assignment needs the capacities. Break it in two phases - the provisional
    # pass sizes new towers (routing around locked brownfield caps), then max-flow / min-cost
    # flow reassigns optimally against what was actually bought.
    cust = P.assign_customers(G, C, D, sites)
    dem_greedy = P.provisional_tower_demand(G, C, D, sites, mbps)
    caps, picks, spends = P.equip_towers(C, sites, dem_greedy, budget)
    mf_flows = {}
    dem, unserved = P.assign_customers_flow(G, C, D, sites, caps, mbps, flows=mf_flows)
    dist_cost_maxflow = P.assignment_distance_cost(G, C, D, sites, mf_flows)
    dem_mincost, unserved_mincost, dist_cost_mincost = P.assign_customers_min_cost(
        G, C, D, sites, caps, mbps
    )
    total_demand = dropped["requested_weight"] * mbps
    dm, road_paths = P.road_distance_and_paths(G, towers)
    edges, cable, dm = P.backbone(G, towers, extra, strategy=redundancy, dm=dm)
    conduit_risk = SIM.shared_conduit_analysis(G, edges, road_paths, len(sites))
    xy = [(G.nodes[t]["x"], G.nodes[t]["y"]) for t in towers]
    exch = P.choose_exchange(dm, exch_mode, load=dem, xy=xy)
    exch_compare = {m: P.choose_exchange(dm, m, load=dem, xy=xy)
                    for m in ("median", "center", "centroid")}
    spof = P.bridges(len(sites), [(i, j) for i, j, _ in edges])
    spec = SP.spectral_analysis(len(sites), [(i, j) for i, j, _ in edges])
    delivery = P.deliver_customers_flow(G, C, D, sites, caps, edges, exch, mbps)
    flow, cut = delivery["delivered_mbps"], delivery["cut"]
    accounting = {"Unreachable": dropped["weight"] * mbps,
                  "Access capacity shortfall": unserved,
                  "Additional backbone shortfall": sum(dem) - flow,
                  "Delivered": flow}
    cut_rows, cut_links, cut_nodes = P.describe_cut(cut)
    # ---- stage 7: disruption and recovery ----
    base_state = R.plan_state(sites, caps, edges, exch, D)
    damaged, applied = R.run_scenario(base_state, scenario, random.Random(seed))
    healthy_score = R.score(base_state, G, C, D, mbps)
    damage_score = R.score(damaged, G, C, D, mbps)
    plans = {}
    for strat in R.STRATEGIES:
        try:
            plan, _ = R.recover(damaged, G, C, D, mbps, strategy=strat, dm=dm,
                                max_actions=10, max_links=4, max_towers=6)
            plan["audit"] = R.validate_recovery_plan(damaged, plan, G, C, D, mbps, dm=dm)
        except ValueError as exc:
            plan = {"strategy": strat, "error": str(exc)}
        plans[strat] = plan
    # ---- stage 8: channel assignment ----
    channels = {strat: CH.channel_plan(G, C, sites, model=interference, strategy=strat)
                for strat in ("naive", "dsatur", "exact")}
    # The same colouring applied to the plan stage 1 rejected, which is where E7 found the only
    # effect that mattered: a greedy build needs more spectrum than the optimal one.
    channels["greedy_build"] = CH.channel_plan(G, C, gr["sites"], model=interference,
                                               strategy="dsatur")
    # ---- stage 9: crew dispatch ----
    # Weighted by customers per tower, not Mbps, so "customer-hours" means what it says. Built
    # from the DAMAGED state so repair mode sees the scenario's casualties.
    crew = CR.crew_plan(damaged, dm, cust, mode=crew_mode)
    st.session_state["r"] = dict(G=G, D=D, C=C, ex=ex, gr=gr, sites=sites, towers=towers, edges=edges,
                                 cable=cable, flow=flow, cut_rows=cut_rows, cut_links=cut_links,
                                 cut_nodes=cut_nodes, dem=dem, exch=exch, caps=caps, picks=picks,
                                 spends=spends, dropped=dropped, comps_dropped=comps_dropped,
                                 dem_greedy=dem_greedy, unserved=unserved,
                                 dem_mincost=dem_mincost, unserved_mincost=unserved_mincost,
                                 dist_cost_maxflow=dist_cost_maxflow,
                                 dist_cost_mincost=dist_cost_mincost,
                                 total_demand=total_demand, spof=spof, extra=extra,
                                 spec=spec, redundancy=redundancy, dm=dm, exch_compare=exch_compare,
                                 exch_mode=exch_mode, delivery=delivery, accounting=accounting,
                                 channels=channels, crew=crew, cust=cust,
                                 interference=interference, crew_mode=crew_mode,
                                 scenario=scenario, applied=applied, healthy_score=healthy_score,
                                 damage_score=damage_score, plans=plans, damaged=damaged,
                                 base_state=base_state, road_paths=road_paths,
                                 conduit_risk=conduit_risk,
                                 geo_meta=geo_meta, geo_notes=geo_notes,
                                 bf_warnings=bf_warnings, deploy_mode=deploy_mode,
                                 params=dict(n_d=n_d, n_c=n_c, seed=seed, limit=limit,
                                             budget=budget, mbps=mbps, src=src, place=place,
                                             osm_dist=osm_dist))
    st.session_state["sim_failed_towers"] = sorted(damaged.failed_towers)
    st.session_state["sim_failed_links"] = [
        tuple(sorted(e)) for e in sorted(tuple(sorted(lk)) for lk in damaged.failed_links)
    ]
    st.session_state["sim_ver"] = st.session_state.get("sim_ver", 0) + 1
    st.session_state.pop("last_processed_map_click", None)
    st.session_state.pop("pareto_cache", None)

r = st.session_state.get("r")
if not r:
    st.info("Set parameters and click **Plan network**.")
    st.stop()

G, D, C = r["G"], r["D"], r["C"]
P_SHORTAGE = R.SHORTAGE_PENALTY_PER_MBPS


def md(text):
    """Escape dollar signs for Streamlit's markdown.

    Streamlit renders $...$ as inline LaTeX, so a caption quoting two amounts in k$ silently
    swallows everything between them into a maths span. Found by looking at a screenshot: the
    stage 8 caption rendered half its text as monospace maths, and the stage 7 caption had been
    doing the same thing since it was written.
    """
    return text.replace("$", r"\$")


def ll(n):
    return (G.nodes[n]["lat"], G.nodes[n]["lon"])


# Precompute Stage 5 route from session state so Tab 1's map draws the active path while
# Stage 5's selector controls live in Tab 4.
_s5_tk = min(st.session_state.get("s5_tk", 0), max(0, len(r["sites"]) - 1))
_s5_dj = min(st.session_state.get("s5_dj", 0), max(0, len(D) - 1))
s_d, s_a = {}, {}
dist, path = P.dijkstra(G, r["towers"][_s5_tk], D[_s5_dj]["node"], stats=s_d)
dist_a, path_a = P.astar(G, r["towers"][_s5_tk], D[_s5_dj]["node"], stats=s_a)

tab_map, tab_cap, tab_res, tab_ops = st.tabs([
    "1. Interactive Map & KPIs",
    "2. Coverage, Capacity & Flow",
    "3. Resilience, Recovery & Spectrum",
    "4. Field Dispatch & Benchmarks",
])

# ==============================================================================
# TAB 1: Interactive Map & KPIs (+ Decision Support Tradeoff & Deployment Pack)
# ==============================================================================
with tab_map:
    build, equip = r["ex"]["cost"], sum(r["spends"])
    c1, c2, c3, c4, c5 = st.columns(5)
    c1.metric("Towers built" + (" (optimal)" if r["ex"]["optimal"] else " (best found)"), len(r["sites"]))
    c2.metric("Project cost", f"{build + equip:.1f} k$", f"{build:.1f} build + {equip:.1f} equipment",
              delta_color="off")
    c3.metric("Backbone cable", f"{r['cable'] / 1000:.1f} km")
    c4.metric("Bandwidth served", f"{100 * r['flow'] / max(1, r['total_demand']):.0f}%",
              f"{r['flow']} of {r['total_demand']} Mbps", delta_color="off")
    c5.metric("Customers covered (geometric)", f"{P.coverage_of_requested(r['ex'], D, r['dropped'])}%",
              f"{r['dropped']['count']} of {r['dropped']['requested']} unreachable", delta_color="off")

    if r["dropped"]["count"]:
        st.warning(
            f"{r['dropped']['count']} of {r['dropped']['requested']} demand points "
            f"({r['dropped']['weight']} customers) lie outside all candidate radii; "
            f"citywide coverage is {P.coverage_of_requested(r['ex'], D, r['dropped'])}%."
        )
    if r["comps_dropped"]:
        st.caption(f"Stage 0: {r['comps_dropped']} disconnected road component(s) excluded by the BFS check.")
    _gm = r.get("geo_meta", {})
    if _gm.get("demand_source") == "osm_buildings" and _gm.get("osm_stats"):
        _os = _gm["osm_stats"]
        _cats = ", ".join(f"{k}: {v}" for k, v in sorted(_os["category_counts"].items()))
        st.info(f"**Real OSM demand active:** {_os['clusters']} population-weighted clusters "
                f"aggregated from {_os['features_snapped']} buildings/land-use features ({_cats}).")
    if _gm.get("existing_snapped"):
        st.info(md(
            f"**Brownfield Mode active:** {r['ex'].get('existing_count', 0)} existing tower(s) locked, "
            f"{r['ex'].get('added_count', 0)} new tower(s) added ({build:.1f} k$ expansion build) "
            f"— resolving {r['ex'].get('coverage_gap_points', 0)} coverage-gap and "
            f"{r['ex'].get('capacity_gap_points', 0)} capacity-shortfall cluster(s)."
        ))
    for _note in r.get("geo_notes", []):
        st.info(_note)
    for _w in r.get("bf_warnings", []):
        st.info(_w)

    # ---- interactive Break & Self-Heal simulator + road-snapped map ----
    st.subheader("Interactive Break & Self-Heal Simulator (Road-Snapped Map)")
    _n_orig = len(r["sites"])
    _link_options = [tuple(sorted((i, j))) for i, j, _ in r["edges"]]
    _sim_ver = st.session_state.get("sim_ver", 0)
    _saved_towers = [t for t in st.session_state.get("sim_failed_towers", []) if 0 <= t < _n_orig]
    _saved_links = [lk for lk in st.session_state.get("sim_failed_links", []) if lk in _link_options]

    sc1, sc2, sc3, sc4 = st.columns([2, 2, 1.5, 1])
    with sc1:
        sel_towers = st.multiselect(
            "Kill / restore towers",
            options=list(range(_n_orig)),
            default=_saved_towers,
            format_func=lambda k: f"T{k}" + (" (EXCH)" if k == r["exch"] else ""),
            key=f"sim_towers_ms_{_sim_ver}",
        )
    with sc2:
        sel_links = st.multiselect(
            "Cut / restore backbone links",
            options=_link_options,
            default=_saved_links,
            format_func=lambda lk: f"T{lk[0]}-T{lk[1]}",
            key=f"sim_links_ms_{_sim_ver}",
        )
    with sc3:
        heal_strat = st.radio(
            "Auto-heal strategy",
            ["greedy", "exact", "none"],
            horizontal=True,
            key="sim_heal_strat",
        )
    with sc4:
        st.write("")
        if st.button("Reset to healthy"):
            st.session_state["sim_failed_towers"] = []
            st.session_state["sim_failed_links"] = []
            st.session_state["sim_ver"] = _sim_ver + 1
            st.session_state.pop("last_processed_map_click", None)
            st.rerun()

    st.session_state["sim_failed_towers"] = list(sel_towers)
    st.session_state["sim_failed_links"] = list(sel_links)

    _has_live_breaks = bool(sel_towers or sel_links)
    if _has_live_breaks:
        _sim = SIM.simulate_break_and_heal(
            G, C, D, r["base_state"], r["dm"], r["cust"], r["params"]["mbps"],
            failed_towers=sel_towers, failed_links=sel_links, heal_strategy=heal_strat,
        )
        _sim_damaged = _sim["damaged"]
        _sim_healed = _sim["healed"]
        _sim_plan = _sim["recovery_plan"]
        _sim_delivery = R.deliver(_sim_healed, G, C, D, r["params"]["mbps"])
        _, _sim_cut_links, _sim_cut_nodes = P.describe_cut(_sim_delivery["cut"])
        _sim_spof = P.bridges(len(_sim_healed.sites), [(i, j) for i, j, _ in _sim_healed.edges])
        _sim_crew = _sim["crew"]
        _sim_actions = _sim_plan.get("actions", [])
    else:
        _sim_damaged = r["base_state"]
        _sim_healed = r["base_state"]
        _sim_plan = {"delivered_mbps": r["flow"], "action_cost": 0.0, "actions": []}
        _sim_delivery = r["delivery"]
        _sim_cut_links = r["cut_links"]
        _sim_cut_nodes = r["cut_nodes"]
        _sim_spof = r["spof"]
        _sim_crew = r["crew"]
        _sim_actions = []

    _conduit = r["conduit_risk"]
    _sim_pct = 100 * _sim_delivery["delivered_mbps"] / max(1, r["total_demand"])
    _sim_crew_draw = (_sim_crew.get("min_downtime") or _sim_crew.get("two_opt")) if _sim_crew else None
    _sim_crew_km = (_sim_crew_draw["metres"] / 1000.0) if _sim_crew_draw else 0.0

    sm1, sm2, sm3, sm4 = st.columns(4)
    sm1.metric("Live SLA", f"{_sim_pct:.0f}%",
               f"{_sim_delivery['delivered_mbps']} of {r['total_demand']} Mbps", delta_color="off")
    sm2.metric("Recovery spend", f"{_sim_plan.get('action_cost', 0.0):.1f} k$",
               f"{len(_sim_actions)} action(s)" if _has_live_breaks else "healthy baseline", delta_color="off")
    sm3.metric("Conduit SPOFs", f"{len(_conduit['conduit_spofs'])}",
               f"{len(_conduit['shared_segments'])} shared trench(es)", delta_color="off")
    sm4.metric("Crew tour", f"{_sim_crew_km:.1f} km",
               f"{len(_sim_crew_draw['tour'])} stop(s)" if _sim_crew_draw else "no stops", delta_color="off")

    if _has_live_breaks:
        _act_desc = "; ".join(a.describe() for a in _sim_actions) if _sim_actions else "no recovery action selected"
        st.info(md(f"**Simulator active:** broken={len(_sim_damaged.failed_towers)} tower(s), "
                   f"{len(_sim_damaged.failed_links)} link(s) -> **{heal_strat}** recovery: {_act_desc}. "
                   f"Click any tower pin or backbone link on the map to toggle its failure live."))
    elif _conduit["conduit_spofs"]:
        _ex_seg = _conduit["conduit_spofs"][0]
        _ex_links = ", ".join(f"T{a}-T{b}" for a, b in _ex_seg["logical_links"])
        st.info(f"**Shared physical conduit SPOF detected:** {len(_conduit['conduit_spofs'])} street segment(s) "
                f"({_conduit['shared_metres']:.0f} m total shared trench) carry multiple logical links (e.g. {_ex_links}); "
                f"a single street cut there splits the backbone. Click any tower or link on the map to simulate a failure.")

    m = folium.Map(location=ll(r["towers"][0]), zoom_start=14)
    for _idx_d, d in enumerate(D):
        _d_cat = d.get("category", "cluster")
        _d_bldg = f" · {d['buildings']} buildings" if d.get("buildings") else ""
        folium.CircleMarker(
            ll(d["node"]),
            radius=min(16, 2 + d["w"] / 8),
            color="#0284c7" if d.get("source") == "osm" else "gray",
            fill=True,
            weight=1,
            tooltip=f"Demand D{_idx_d}: {_d_cat} ({d['w']} customers, {d['w'] * r['params']['mbps']} Mbps{_d_bldg})",
        ).add_to(m)

    for i, j, dist_m in r["edges"]:
        lk = frozenset((i, j))
        road_nodes = r["road_paths"].get((i, j)) or r["road_paths"].get((j, i)) or [r["towers"][i], r["towers"][j]]
        coords = [ll(n) for n in road_nodes]
        is_cut = (
            lk in _sim_damaged.failed_links
            or i in _sim_damaged.failed_towers
            or j in _sim_damaged.failed_towers
        )
        if is_cut:
            folium.PolyLine(
                coords, color="#dc2626", weight=4, dash_array="8,8", opacity=0.85,
                tooltip=f"CUT Link T{i}-T{j}: {dist_m:.0f} m (click to restore)",
            ).add_to(m)
        else:
            bott = lk in _sim_cut_links
            brid = lk in _sim_spof
            colour = "red" if bott else ("darkorange" if brid else "blue")
            folium.PolyLine(
                coords, color=colour, weight=6 if (bott or brid) else 3,
                dash_array="12,8" if brid and not bott else None,
                tooltip=f"Link T{i}-T{j}: {dist_m:.0f} m"
                        + (" (saturated: min-cut)" if bott else "")
                        + (" (single point of failure)" if brid else "")
                        + " — click to cut",
            ).add_to(m)

    for seg in _conduit["shared_segments"]:
        u, v = seg["segment"]
        link_names = ", ".join(f"T{a}-T{b}" for a, b in seg["logical_links"])
        folium.PolyLine(
            [ll(u), ll(v)],
            color="#d946ef",
            weight=7,
            opacity=0.85,
            tooltip=f"SHARED CONDUIT ({link_names} · {seg['length_m']:.0f} m)"
                    + (" — PHYSICAL SPOF: cutting this street splits the backbone!"
                       if seg["is_physical_spof"] else " — shared street trench"),
        ).add_to(m)

    for act in _sim_actions:
        if act.kind == "lay_link":
            i, j = act.target
            road_nodes = r["road_paths"].get((i, j)) or P.dijkstra(G, r["towers"][i], r["towers"][j])[1]
            if road_nodes:
                folium.PolyLine(
                    [ll(n) for n in road_nodes], color="#16a34a", weight=5, dash_array="10,4", opacity=0.95,
                    tooltip=f"RECOVERY Link T{i}-T{j} ({act.cost:.1f} k$)",
                ).add_to(m)
        elif act.kind == "activate_tower":
            cand = act.target
            cand_obj = C[cand]
            cand_node = cand_obj["node"]
            k_new = _sim_healed.sites.index(cand) if cand in _sim_healed.sites else None
            if k_new is not None:
                for e in _sim_healed.edges:
                    if k_new in (e[0], e[1]):
                        other = e[1] if e[0] == k_new else e[0]
                        other_node = C[_sim_healed.sites[other]]["node"]
                        _, seg_nodes = P.dijkstra(G, other_node, cand_node)
                        pts = [ll(n) for n in seg_nodes] if seg_nodes else [ll(other_node), ll(cand_node)]
                        folium.PolyLine(
                            pts, color="#16a34a", weight=5, dash_array="10,4", opacity=0.95,
                            tooltip=f"RECOVERY Link T{other}-C{cand} ({act.cost:.1f} k$)",
                        ).add_to(m)
            folium.Circle(
                ll(cand_node), radius=P.RADIUS[cand_obj["tier"]], color="#16a34a",
                fill=True, fill_opacity=0.12, weight=2,
            ).add_to(m)
            folium.Marker(
                ll(cand_node),
                icon=folium.Icon(color="green", icon="plus-sign"),
                tooltip=f"RECOVERY Standby Tower C{cand} ({cand_obj['tier']}, {act.cost:.1f} k$)",
            ).add_to(m)

    CHANNEL_HEX = ["#1f77b4", "#2ca02c", "#9467bd", "#8c564b", "#17becf", "#e377c2", "#7f7f7f",
                   "#bcbd22"]
    _colouring = r["channels"]["dsatur"]["colouring"]
    for k, s in enumerate(r["sites"]):
        c = C[s]
        is_failed = k in _sim_damaged.failed_towers
        ch = _colouring[k] if k < len(_colouring) else 0
        if is_failed:
            folium.Circle(
                ll(c["node"]), radius=P.RADIUS[c["tier"]], color="#dc2626",
                fill=True, fill_opacity=0.03, weight=1, dash_array="6,6",
            ).add_to(m)
            folium.Marker(
                ll(c["node"]),
                icon=folium.Icon(color="red", icon="remove-sign"),
                tooltip=f"FAILED Tower {k} ({c['tier']}, offline — click to restore)",
            ).add_to(m)
        else:
            folium.Circle(
                ll(c["node"]), radius=P.RADIUS[c["tier"]],
                color="green" if c["tier"] == "mid" else "purple",
                fill=True, fill_opacity=0.08, weight=1,
            ).add_to(m)
            folium.CircleMarker(
                ll(c["node"]), radius=18, color=CHANNEL_HEX[ch % len(CHANNEL_HEX)],
                weight=5, fill=False, opacity=0.95,
                tooltip=f"T{k} broadcasts on channel {ch + 1}",
            ).add_to(m)
            _is_locked = bool(c.get("locked"))
            _prefix = f"EXISTING Tower {k} ({c.get('label', 'legacy')}, locked, " if _is_locked else f"Tower {k} ("
            _pin_icon = folium.Icon(color="cadetblue", icon="home") if _is_locked else None
            folium.Marker(
                ll(c["node"]),
                icon=_pin_icon,
                tooltip=f"{_prefix}{c['tier']}, build {c['cost']}k$, "
                        f"{_sim_healed.caps[k]} Mbps capacity, {_sim_delivery['tower_load_mbps'][k]} Mbps delivered"
                        f", channel {ch + 1}"
                        f"{', EXCHANGE' if k == r['exch'] else ''}"
                        f"{', OWN KIT SATURATED' if k in _sim_cut_nodes else ''}) — click to fail",
            ).add_to(m)

    if path:
        folium.PolyLine([ll(n) for n in path], color="orange", weight=5,
                        tooltip=f"routed path, {dist:.0f} m").add_to(m)

    if _sim_crew_draw and len(_sim_crew_draw["tour"]) > 1:
        _tour = _sim_crew_draw["tour"]
        for _leg, (_a, _b) in enumerate(zip(_tour, _tour[1:] + _tour[:1]), 1):
            _seg = r["road_paths"].get((_a, _b)) or P.dijkstra(G, r["towers"][_a], r["towers"][_b])[1]
            if _seg:
                folium.PolyLine([ll(n) for n in _seg], color="#111111", weight=3,
                                dash_array="2,12", opacity=0.9,
                                tooltip=f"crew leg {_leg}: T{_a} to T{_b}").add_to(m)
        for _order, _stop in enumerate(_tour, 1):
            folium.Marker(
                ll(r["towers"][_stop]),
                icon=folium.DivIcon(
                    icon_size=(22, 22), icon_anchor=(-18, 30),
                    html=(
                        '<div style="background:#111;color:#fff;border-radius:50%;width:22px;'
                        'height:22px;line-height:22px;text-align:center;font:bold 13px sans-serif;'
                        f'box-shadow:0 0 4px #fff">{_order}</div>')),
                tooltip=f"crew stop {_order} of {len(_tour)}: T{_stop}").add_to(m)

    _map_state = st_folium(
        m,
        height=550,
        width=None,
        returned_objects=["last_object_clicked", "last_object_clicked_tooltip"],
        key="isp_network_map",
    )
    if isinstance(_map_state, dict):
        _clicked_tt = _map_state.get("last_object_clicked_tooltip")
        _clicked_pt = _map_state.get("last_object_clicked")
        _click_sig = (_clicked_tt, _clicked_pt.get("lat") if isinstance(_clicked_pt, dict) else None,
                      _clicked_pt.get("lng") if isinstance(_clicked_pt, dict) else None)
        if _clicked_tt and _click_sig != st.session_state.get("last_processed_map_click"):
            _parsed = SIM.parse_map_click(_clicked_tt, _n_orig)
            if _parsed is not None:
                st.session_state["last_processed_map_click"] = _click_sig
                _kind, _target = _parsed
                if _kind == "tower":
                    _cur_t = list(st.session_state["sim_failed_towers"])
                    if _target in _cur_t:
                        _cur_t.remove(_target)
                    else:
                        _cur_t.append(_target)
                    st.session_state["sim_failed_towers"] = sorted(_cur_t)
                else:
                    _cur_l = list(st.session_state["sim_failed_links"])
                    if _target in _cur_l:
                        _cur_l.remove(_target)
                    else:
                        _cur_l.append(_target)
                    st.session_state["sim_failed_links"] = sorted(_cur_l)
                st.session_state["sim_ver"] = _sim_ver + 1
                st.rerun()

    with st.expander("Map Legend"):
        st.caption(
            "**grey / sky-blue dots** demand clusters (OSM buildings when in OSM mode, size = weight) · "
            "**cadet-blue home pins** locked Brownfield existing towers · "
            "**green / purple circles** mid- and high-tier coverage · "
            "**blue (road-snapped)** healthy backbone link · "
            "**magenta** shared physical conduit (multiple logical links on one street) · "
            "**thick red / dashed red** saturated or cut link, **red pin** failed tower · "
            "**bright green** Stage 7 recovery standby tower & link · "
            "**dashed orange** logical single point of failure · "
            "**solid orange** Stage 5 routed path · "
            "**coloured ring** Stage 8 frequency channel · "
            "**dotted black + numbered badges** Stage 9 repairman/crew round."
        )

    # ---- decision support: CAPEX-vs-SLA tradeoff & deployment pack ----
    st.subheader("Decision Support: CAPEX-vs-SLA Tradeoff & Deployment Pack")
    _capex_now = DS.capex_breakdown(
        r["ex"]["cost"], r["spends"], r["cable"], r["channels"]["dsatur"]["licence_cost"]
    )
    sub_tradeoff, sub_export = st.tabs([
        "CAPEX vs. SLA Pareto Frontier",
        "Deployment Pack (BOM & Ops Manifest)",
    ])

    with sub_tradeoff:
        t1, t2, t3, t4, t5 = st.columns(5)
        t1.metric("Total CAPEX", f"{_capex_now['total_k']:.1f} k$")
        t2.metric("Tower build", f"{_capex_now['build_k']:.1f} k$")
        t3.metric("Equipment", f"{_capex_now['equipment_k']:.1f} k$")
        t4.metric("Backbone fiber", f"{_capex_now['fiber_k']:.1f} k$")
        t5.metric("Spectrum licence", f"{_capex_now['spectrum_k']:.1f} k$")

        sweep_axis = st.radio(
            "Sweep axis",
            ["Budgets × Extra links", "Equipment budget only", "Extra links only"],
            horizontal=True,
            help="Vary per-tower equipment budget, redundant backbone links, or both while holding the "
                 "optimal stage-1 tower sites and stage-8 spectrum licence fixed.",
        )
        run_sweep = st.button("Run CAPEX-vs-SLA sweep")
        _budgets_arg = (
            [r["params"]["budget"]]
            if sweep_axis == "Extra links only"
            else list(DS.DEFAULT_BUDGET_SWEEP)
        )
        _extra_arg = (
            [r["extra"]]
            if sweep_axis == "Equipment budget only"
            else list(DS.DEFAULT_EXTRA_SWEEP)
        )
        _cache = st.session_state.setdefault("pareto_cache", {})
        if run_sweep or sweep_axis not in _cache:
            _cache[sweep_axis] = DS.sweep_capex_vs_sla(
                G, C, D, r["sites"], r["dm"], r["cust"], r["total_demand"],
                r["params"]["mbps"], r["ex"]["cost"], r["channels"]["dsatur"]["licence_cost"],
                exch_mode=r["exch_mode"], redundancy=r["redundancy"],
                budgets=_budgets_arg, extra_links_range=_extra_arg,
                current_budget=r["params"]["budget"], current_extra=r["extra"],
            )
        _pts, _frontier, _knee = _cache[sweep_axis]
        _cur_pt = next((p for p in _pts if p["is_current"]), None)
        _fig_pareto = DS.plot_pareto_frontier(_pts, _frontier, _cur_pt, _knee, plt)
        st.pyplot(_fig_pareto)
        plt.close(_fig_pareto)

        if _knee is not None:
            k_col1, k_col2, k_col3 = st.columns(3)
            k_col1.metric("Knee CAPEX", f"{_knee['total_capex_k']:.1f} k$",
                          f"budget {_knee['budget']} k$, +{_knee['extra_links']} links", delta_color="off")
            k_col2.metric("Knee SLA", f"{_knee['delivered_pct']:.1f}%",
                          f"{_knee['delivered_mbps']} of {r['total_demand']} Mbps", delta_color="off")
            _gap_k = _capex_now["total_k"] - _knee["total_capex_k"]
            k_col3.metric("Current vs. Knee", f"{_gap_k:+.1f} k$",
                          f"{(100 * r['flow'] / max(1, r['total_demand'])) - _knee['delivered_pct']:+.1f}% SLA",
                          delta_color="off")
            # E11 measured what the knee actually costs, and it does not support calling this
            # point "the recommendation". Over 20 plans it surrenders 25.2 +/- 9.1 points of
            # delivered bandwidth to save 23.2 +/- 6.4 k$ - about 2.5 k$ per point given up.
            # Whether that is a good trade depends on what a point of bandwidth is worth to the
            # operator, and the model never prices one. So the knee is reported as a landmark on
            # the curve, with what it forgoes stated next to it, rather than as an answer.
            _best_pt = max(_frontier, key=lambda f: f["delivered_pct"]) if _frontier else None
            _txt = (f"Pareto knee at **{_knee['total_capex_k']:.1f} k$** (budget "
                    f"{_knee['budget']} k$/tower, +{_knee['extra_links']} redundant links) "
                    f"delivering **{_knee['delivered_pct']:.1f}%** ({_knee['delivered_mbps']} Mbps). "
                    f"This is the point furthest above the chord across the frontier — the "
                    f"maximum-chord rule — **not a recommendation**. ")
            if _best_pt is not None and _best_pt["delivered_pct"] > _knee["delivered_pct"] + 1e-9:
                _up = _best_pt["delivered_pct"] - _knee["delivered_pct"]
                _pay = _best_pt["total_capex_k"] - _knee["total_capex_k"]
                _txt += (f"Buying up to the frontier's best instead costs **{_pay:.1f} k$ more** "
                         f"for **{_up:.1f} more points** of delivered bandwidth "
                         f"({_pay / _up:.1f} k$ per point). Whether that is worth it depends on "
                         f"what a point of bandwidth is worth, which this model does not price. ")
            _txt += ("Across 20 plans E11 measured the knee surrendering 25.2 ± 9.1 points to "
                     "save 23.2 ± 6.4 k$.")
            st.caption(md(_txt))
        if _frontier:
            st.dataframe(
                [
                    {
                        "budget k$/tower": p["budget"],
                        "extra links": p["extra_links"],
                        "total CAPEX k$": f"{p['total_capex_k']:.1f}",
                        "equipment k$": f"{p['equipment_k']:.1f}",
                        "fiber k$": f"{p['fiber_k']:.1f}",
                        "delivered Mbps": p["delivered_mbps"],
                        "delivered %": f"{p['delivered_pct']:.1f}%",
                        "marginal %/k$": f"{p['marginal_pct_per_k']:.3f}" if p["marginal_pct_per_k"] is not None else "-",
                        "tag": ("KNEE" if p["is_knee"] else "") + (" CURRENT" if p["is_current"] else ""),
                    }
                    for p in _frontier
                ],
                use_container_width=True,
                hide_index=True,
            )

    with sub_export:
        _manifest = DS.build_deployment_pack(r)
        _manifest_json = DS.deployment_pack_json(_manifest)
        _manifest_csv = DS.deployment_pack_csv(_manifest)
        _disp = _manifest["dispatch_manifest"]

        st.caption(md(
            f"Exports {len(_manifest['towers'])} built towers (GPS, tier, radio kit, channel), "
            f"{len(_manifest['backbone_links'])} backbone fiber links ({_manifest['sla_summary']['total_backbone_cable_km']:.2f} km), "
            f"CAPEX summary ({_manifest['capex_summary_k_usd']['total_k']:.1f} k$), and the "
            f"{len(_disp['turn_by_turn_order'])}-step Travelling Repairman dispatch order ({_disp['solver']})."
        ))
        dl1, dl2 = st.columns(2)
        dl1.download_button(
            "Download Deployment Pack (JSON)",
            data=_manifest_json,
            file_name=f"isp_deployment_pack_seed_{r['params']['seed']}.json",
            mime="application/json",
        )
        dl2.download_button(
            "Download BOM & Ops Manifest (CSV)",
            data=_manifest_csv,
            file_name=f"isp_bom_ops_manifest_seed_{r['params']['seed']}.csv",
            mime="text/csv",
        )
        with st.expander("Preview Deployment Pack tables"):
            st.markdown("**Tower Bill of Materials**")
            st.dataframe(
                [
                    {
                        "tower": t["tower_id"] + (" (EXCH)" if t["is_exchange"] else ""),
                        "tier": t["tier"],
                        "lat": f"{t['gps']['lat']:.5f}",
                        "lon": f"{t['gps']['lon']:.5f}",
                        "channel": t["assigned_channel"],
                        "radio kit": " + ".join(f"{x['cost_k_usd']}k USD/{x['capacity_mbps']}M" for x in t["radio_kit"]),
                        "capacity Mbps": t["total_capacity_mbps"],
                    }
                    for t in _manifest["towers"]
                ],
                use_container_width=True,
                hide_index=True,
            )
            if _disp["turn_by_turn_order"]:
                st.markdown("**Turn-by-turn Travelling Repairman dispatch order**")
                st.dataframe(
                    [
                        {
                            "step": s["step"],
                            "from": s["from_tower"] or "DEPOT",
                            "to": s["to_tower"],
                            "leg m": f"{s['leg_road_distance_m']:.0f}",
                            "restored @ h": f"{s['cumulative_restoration_hours']:.2f}",
                            "instruction": s["instruction"],
                        }
                        for s in _disp["turn_by_turn_order"]
                    ],
                    use_container_width=True,
                    hide_index=True,
                )

# ==============================================================================
# TAB 2: Coverage, Capacity & Flow
# ==============================================================================
with tab_cap:
    # ---- stage 1 ----
    st.subheader("Stage 1: exact vs greedy (the headline)")
    gap = 100 * (r["gr"]["cost"] - r["ex"]["cost"]) / max(1e-9, r["ex"]["cost"])
    st.table([
        {
            "Solver": x["solver"],
            "Cost (k$)": f"{x['cost']:.1f}",
            "Coverage (%)": f"{x['coverage_pct']:.1f}%",
            "Nodes": f"{x['nodes']:,}" if "nodes" in x else "—",   # em dash: a lone "-" renders as a list bullet
            "Time (s)": f"{x['runtime_s']:.3f}",
            "Status": (
                "Optimal" if x.get("optimal")
                else ("Best found" if "nodes" in x else "Heuristic")
            ),
        }
        for x in (r["ex"], r["gr"])
    ])
    if r["ex"]["optimal"]:
        st.caption(f"Greedy costs **{gap:.1f}% more** than the proven optimum "
                   "(B&B search runtime excludes the greedy warm start).")
    else:
        st.warning("Exact search hit its time limit. Using the best feasible solution found; "
                   "the optimality gap is unknown.")

    # ---- stage 2 ----
    st.subheader("Stage 2: equipment per tower (0/1 knapsack DP)")
    st.table([{"tower": f"T{k}" + (" (EXISTING)" if C[s].get("locked") else ""),
               "tier": C[s]["tier"], "sized for Mbps": int(r["dem_greedy"][k]),
               "capacity Mbps": int(r["caps"][k]), "spend k$": f"{r['spends'][k]:.1f}",
               "bought (cost, Mbps)": "EXISTING (locked)" if C[s].get("locked") else str(r["picks"][k]),
               "covers its load": "yes" if r["caps"][k] >= r["dem_greedy"][k] else "NO - capped"}
              for k, s in enumerate(r["sites"])])
    st.caption(f"Sized for {r['params']['mbps']} Mbps/customer with {P.HEADROOM}x transit headroom "
               f"(allowance = {r['params']['budget']} + {P.TIER_BONUS['high']} k$ for high-tier sites).")

    # ---- stage 2b: Max-Flow vs Min-Cost Flow toggle ----
    st.subheader("Stage 2b: customer assignment — nearest tower vs max-flow vs min-cost flow")
    assign_solver = st.radio(
        "Stage 2b assignment solver",
        ["Max-Flow (arbitrary tie-break)", "Min-Cost Flow (nearest tie-break)"],
        horizontal=True,
        help="Experiment E5 compares unweighted Edmonds-Karp max-flow against successive-shortest-path "
             "min-cost flow (edge cost = distance in metres). Both serve the exact same Mbps, while "
             "Min-Cost Flow avoids sending customers to distant towers.",
    )
    _use_mc = assign_solver.startswith("Min-Cost")
    _active_dem = r["dem_mincost"] if _use_mc else r["dem"]
    _mf_d = r["dist_cost_maxflow"]
    _mc_d = r["dist_cost_mincost"]
    _dist_save_pct = 100.0 * (_mf_d - _mc_d) / max(1, _mf_d)

    mc1, mc2, mc3, mc4 = st.columns(4)
    mc1.metric("Max-Flow served", f"{sum(r['dem'])} Mbps")
    mc2.metric("Min-Cost served", f"{sum(r['dem_mincost'])} Mbps",
               f"{sum(r['dem_mincost']) - sum(r['dem']):+d} Mbps", delta_color="off")
    mc3.metric("Max-Flow dist", f"{_mf_d / 1000:.0f} km·M", "customer-distance cost", delta_color="off")
    mc4.metric("Min-Cost dist", f"{_mc_d / 1000:.0f} km·M",
               f"{-_dist_save_pct:.1f}% vs Max-Flow", delta_color="off")

    st.table([{"Tower": f"T{k}",
               "Capacity": int(r["caps"][k]),
               "Nearest Load": int(r["dem_greedy"][k]),
               "Active Flow": int(_active_dem[k]),
               "Delivered": int(r["delivery"]["tower_load_mbps"][k]),
               "Overloaded?": "YES" if r["dem_greedy"][k] > r["caps"][k] else ""}
              for k in range(len(r["sites"]))])
    st.caption(
        f"Active: **{assign_solver}** · Min-Cost Flow serves the same {sum(r['dem_mincost'])} Mbps "
        f"with **{_dist_save_pct:.1f}% less** customer-to-tower distance."
    )

    # ---- stage 4 ----
    st.subheader("Stage 4: bottleneck (min-cut)")
    st.dataframe(
        [{"bandwidth accounting": label, "Mbps": int(value)}
         for label, value in r["accounting"].items()],
        use_container_width=True,
        hide_index=True,
    )
    if r["flow"] == r["total_demand"]:
        st.success("Demand fully served.")
    elif r["flow"] == sum(d["w"] for d in D) * r["params"]["mbps"]:
        st.info("All reachable demand is served; the remaining shortfall is outside candidate coverage.")
    else:
        st.warning(f"{r['total_demand'] - r['flow']} Mbps of requested demand remains unserved.")
    if r["cut_rows"]:
        _infra_cut = [
            {"from (bottleneck)": u, "to": v, "capacity Mbps": int(c)}
            for u, v, c in r["cut_rows"]
            if "customer demand" not in u and "coverage" not in u and "tower demand" not in u
        ]
        if _infra_cut:
            st.dataframe(_infra_cut, use_container_width=True, hide_index=True)
        with st.expander(f"Full min-cut details ({len(r['cut_rows'])} arcs, including customer demand)"):
            st.dataframe(
                [{"from (cut category)": u, "to": v, "capacity Mbps": int(c)}
                 for u, v, c in r["cut_rows"]],
                use_container_width=True,
                hide_index=True,
            )

# ==============================================================================
# TAB 3: Resilience, Recovery & Spectrum
# ==============================================================================
with tab_res:
    # ---- stage 3 resilience ----
    st.subheader("Stage 3: backbone resilience (single points of failure)")
    spof = sorted(tuple(sorted(b)) for b in r["spof"])
    _crisk = r["conduit_risk"]
    if spof:
        st.warning(
            f"**{len(spof)} single point(s) of failure** "
            f"({', '.join(f'T{i}-T{j}' for i, j in spof)}) · "
            f"{len(_crisk['conduit_spofs'])} Conduit SPOFs · "
            f"{len(_crisk['shared_segments'])} Shared Trenches"
        )
    elif len(r["sites"]) == 1:
        st.success("Single-tower network: no single points of failure.")
    else:
        st.success(
            f"No single points of failure · "
            f"{len(_crisk['conduit_spofs'])} Conduit SPOFs · "
            f"{len(_crisk['shared_segments'])} Shared Trenches"
        )

    _sp = r["spec"]
    e1, e2, e3 = st.columns(3)
    e1.metric("Algebraic connectivity λ₂", f"{_sp['algebraic_connectivity']:.3f}",
              "higher is harder to split", delta_color="off")
    e2.metric("Connected pieces", _sp["components"],
              "0 eigenvalues = components", delta_color="off")
    e3.metric("Fiedler seam", f"{len(_sp['crossing_links'])} link(s)",
              ", ".join(f"T{i}-T{j}" for i, j in _sp["crossing_links"]) or "none",
              delta_color="off")

    with st.expander("How Tarjan bridges, physical conduits, and spectral λ₂ work"):
        st.caption(
            f"{len(r['edges'])} links = {max(0, len(r['sites']) - 1)} spanning-tree links + "
            f"{len(r['edges']) - max(0, len(r['sites']) - 1)} redundant ({r['redundancy']} rule). "
            "Tarjan's DFS low-link algorithm finds logical bridges in O(V+E); physical conduit "
            f"analysis flags street trenches shared by multiple links ({_crisk['shared_metres']:.0f} m). "
            + SP.describe(_sp, bridges=r["spof"])
            + " Computed with a hand-written cyclic Jacobi eigensolver on L = D - A."
        )

    st.subheader("Stage 3: where to put the exchange")
    _dm = r["dm"]
    st.dataframe(
        [{"rule": mode + (" (in use)" if mode == r["exch_mode"] else ""),
          "picks": f"T{i}",
          "total road distance": f"{sum(_dm[i]) / 1000:.2f} km",
          "worst single hop": f"{max(_dm[i]) / 1000:.2f} km"}
         for mode, i in r["exch_compare"].items()],
        use_container_width=True,
        hide_index=True,
    )

    # ---- stage 7: disruption and recovery ----
    st.subheader("Stage 7: disruption and recovery")
    _healthy, _damage = r["healthy_score"], r["damage_score"]
    if not r["applied"]:
        st.info(f"Scenario **{r['scenario']}** leaves the network untouched: "
                f"{_healthy['delivered_mbps']} of {_healthy['requested_mbps']} Mbps delivered.")
    else:
        st.write("**What happened:** " + "; ".join(R.describe(e) for e in r["applied"]) + ".")
        lost = _healthy["delivered_mbps"] - _damage["delivered_mbps"]
        d1, d2, d3 = st.columns(3)
        d1.metric("Delivered before", f"{_healthy['delivered_mbps']} Mbps")
        d2.metric("Delivered after", f"{_damage['delivered_mbps']} Mbps",
                  f"{-lost:+d} Mbps", delta_color="normal")
        _extra = _damage["shortage_cost"] - _healthy["shortage_cost"]
        d3.metric("Cost of this scenario", f"{_extra:+.0f} k$",
                  f"shortfall {_damage['shortage_cost']:.0f} k$ at {P_SHORTAGE} k$/Mbps", delta_color="off")

        rows = []
        for strat in R.STRATEGIES:
            plan = r["plans"][strat]
            if "error" in plan:
                rows.append({"strategy": strat, "total cost (k USD)": "-", "delivered Mbps": "-",
                             "actions": plan["error"][:60], "spend (k USD)": "-",
                             "flow solves": "-", "audit": "-"})
                continue
            _act_text = "; ".join(a.describe() for a in plan["actions"]) or "none"
            rows.append({"strategy": strat,
                         "total cost (k USD)": f"{plan['total_cost']:.1f}",
                         "delivered Mbps": int(plan["delivered_mbps"]),
                         "actions": _act_text.replace("k$", "k USD"),
                         "spend (k USD)": f"{plan['action_cost']:.1f}",
                         "flow solves": int(plan["flow_solves"]),
                         "audit": "valid" if not plan["audit"] else "FAILED: " + "; ".join(plan["audit"])})
        st.dataframe(rows, use_container_width=True, hide_index=True)

    # ---- stage 8: channel assignment ----
    st.subheader("Stage 8: frequency channels (graph colouring)")
    _smart = r["channels"]["dsatur"]
    _naive, _exact = r["channels"]["naive"], r["channels"]["exact"]
    _greedy_build = r["channels"]["greedy_build"]
    g1, g2, g3, g4 = st.columns(4)
    g1.metric("Channels needed", _smart["channels"],
              f"{_smart['licence_cost']:.0f} k$ licence", delta_color="off")
    g2.metric("Unavoidable (omega)", _smart["omega"],
              "largest all-overlapping set", delta_color="off")
    g3.metric("Naive order", _naive["channels"],
              f"{_naive['channels'] - _smart['channels']:+d} vs DSATUR", delta_color="off")
    g4.metric("Exhaustive search", _exact["channels"],
              f"{_exact['nodes']} nodes explored", delta_color="off")

    if _smart["violations"]:
        st.error(f"The colouring is not proper: {_smart['violations']}. This is an auditor failure, "
                 "not a planning result.")
    if not _smart["feasible"]:
        st.warning(f"**Infeasible on this band:** {_smart['channels']} channels needed vs. "
                   f"{_smart['available']} licensed (2.4 GHz has 1, 6, 11).")
    elif _smart["certified_optimal"]:
        st.success(
            f"**Provably optimal ({_smart['channels']} channels):** clique "
            + ", ".join(f"T{t}" for t in _smart["clique"])
            + f" forces omega = {_smart['omega']}."
        )
    else:
        st.info(f"Best found: {_smart['channels']} channels (lower bound omega = {_smart['omega']}).")

    st.dataframe(
        [{"tower": f"T{k}", "tier": C[s]["tier"], "channel": int(_smart["colouring"][k]) + 1,
          "interferes with": ", ".join(f"T{j}" for j in sorted(_smart["adjacency"][k])) or "nobody",
          "customers": int(r["cust"][k])}
         for k, s in enumerate(r["sites"])],
        use_container_width=True,
        hide_index=True,
    )
    with st.expander("Bounds & greedy-build spectrum overhead (Brooks / ω / E7)"):
        st.caption(md(
            f"{CH.describe(_smart)} Interference model: **{r['interference']}**. "
            f"Bounds: omega = {_smart['omega']} <= chi <= Brooks {_smart['brooks_bound']} <= Delta+1 = {_smart['max_degree'] + 1}. "
            f"Greedy's rejected stage-1 build ({_greedy_build['towers']} towers) needs "
            f"{_greedy_build['channels']} channels ({_greedy_build['licence_cost']:.0f} k$); E7 measures +0.500 +/- 0.284 channels over 20 plans."
        ))

# ==============================================================================
# TAB 4: Field Dispatch & Benchmarks
# ==============================================================================
with tab_ops:
    # ---- stage 5 ----
    st.subheader("Stage 5: signal routing — Dijkstra vs A*")
    s5_c1, s5_c2 = st.columns(2)
    tk = s5_c1.selectbox("From tower", range(len(r["sites"])), key="s5_tk")
    dj = s5_c2.selectbox("To customer", range(len(D)), key="s5_dj")
    if (tk, dj) != (_s5_tk, _s5_dj):
        s_d, s_a = {}, {}
        dist, path = P.dijkstra(G, r["towers"][tk], D[dj]["node"], stats=s_d)
        dist_a, path_a = P.astar(G, r["towers"][tk], D[dj]["node"], stats=s_a)
    saved = 1 - s_a["popped"] / max(1, s_d["popped"])
    st.write(
        f"Shortest road path: **{dist:,.0f} m** ({len(path)} intersections) — "
        f"A* found the exact same path with **{saved:.0%} fewer heap pops**."
    )
    st.table([{"algorithm": "Dijkstra", "distance m": round(dist), "heap pops": int(s_d["popped"]),
               "guarantee": "optimal"},
              {"algorithm": "A* (scaled straight-line h)", "distance m": round(dist_a),
               "heap pops": int(s_a["popped"]), "guarantee": "optimal (h is admissible)"}])
    if abs(dist - dist_a) > 1e-6:
        st.error(f"A* and Dijkstra disagree ({dist_a:.1f} vs {dist:.1f}) - the heuristic is not admissible.")
    with st.expander("Heuristic admissibility & O(E) scaling note"):
        st.caption(
            "The straight-line Euclidean heuristic is scaled to a lower bound consistent with every "
            "stored edge length (including OSM projection differences), adding an O(E) scan per query."
        )

    # ---- stage 9: crew dispatch ----
    st.subheader("Stage 9: crew dispatch — the shortest tour is not the fastest recovery")
    _cr = r["crew"]
    if _cr["n_stops"] <= 1:
        st.info(CR.describe(_cr))
    else:
        if _cr["exact_available"]:
            _short, _quick = _cr["shortest"], _cr["min_downtime"]
            k1, k2, k3 = st.columns(3)
            k1.metric("Shortest tour", f"{_short['metres'] / 1000:.2f} km",
                      f"{round(_short['customer_hours']):,} cust-hours", delta_color="off")
            k2.metric("Downtime-optimal", f"{_quick['metres'] / 1000:.2f} km",
                      f"{round(_quick['customer_hours']):,} cust-hours", delta_color="off")
            k3.metric("Cost of the wrong metric", f"{_cr['downtime_penalty_pct']:.0f}%",
                      f"for {_cr['detour_pct']:.0f}% less driving", delta_color="off")
            if _cr["objectives_agree"]:
                st.info("Both TSP and Travelling Repairman pick the same tour on this round.")
            else:
                st.warning(
                    f"Shortest-distance routing adds **{_cr['downtime_penalty_pct']:.0f}%** "
                    f"customer downtime to save **{_cr['detour_pct']:.0f}%** driving."
                )
        else:
            st.info(f"{_cr['n_stops']} stops is past the exact ceiling of {_cr['max_exact_stops']}; "
                    "showing heuristic bounds only.")

        _labels = [("nearest_neighbour", "nearest neighbour", "O(n^2) greedy", "none"),
                   ("two_opt", "2-opt local search", "O(n^2) per pass", "none"),
                   ("mst_double", "MST doubling", "O(n^2)", "<= 2x optimal"),
                   ("shortest", "Held-Karp (min distance)", "O(2^n n^2)", "exact"),
                   ("min_downtime", "travelling repairman (min downtime)", "O(2^n n^2)", "exact")]
        _rows = []
        for _key, _name, _cost, _guar in _labels:
            _e = _cr.get(_key)
            if not _e:
                continue
            _rows.append({"solver": _name, "complexity": _cost, "guarantee": _guar,
                          "tour km": f"{_e['metres'] / 1000:.2f}",
                          "customer-hours lost": f"{round(_e['customer_hours']):,}",
                          "visit order": " -> ".join(f"T{t}" for t in _e["tour"])})
        st.dataframe(_rows, use_container_width=True, hide_index=True)

        with st.expander("TSP vs. Travelling Repairman proof & empirical findings (E8 / E9)"):
            st.caption(
                f"Depot: T{_cr['depot']} ({_cr['mode']} mode). {CR.describe(_cr)} "
                "The MST 2-approximation relies on the triangle inequality, which holds on shortest ROAD "
                "distances. E8 measured 15.0% +/- 7.3 downtime penalty over 20 plans (0 agreements); "
                "E9 measured MST doubling at 1.146x optimal and 2-opt matching exact on all 20 plans."
            )

    # ---- stage 1 scaling ----
    st.subheader("Stage 1: runtime scaling (what branch-and-bound buys)")
    st.caption("Benchmarks naive backtracking vs. branch-and-bound vs. greedy across |C|.")
    if st.button("Run benchmark"):
        bar = st.progress(0.0, text="benchmarking stage 1...")
        rows = P.benchmark(G, sizes=tuple(n for n in (8, 12, 16, 20, 24, 28) if n <= len(G)),
                           n_demand=r["params"]["n_d"], seed=r["params"]["seed"], limit=r["params"]["limit"],
                           progress=lambda f, n: bar.progress(f, text=f"|C| = {n} done"))
        bar.empty()
        st.pyplot(bench.plot_benchmark(rows, plt))
        st.dataframe(bench.table_rows(rows), use_container_width=True, hide_index=True)
