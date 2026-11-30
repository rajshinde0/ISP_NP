import random

import folium, streamlit as st
import matplotlib.pyplot as plt
from streamlit_folium import st_folium
import dispatch as CR
import planner as P
import resilience as R
import spectral as SP
import spectrum as CH
import bench

st.set_page_config(page_title="ISP Network Planner", layout="wide")
st.title("ISP Network Planner")

with st.sidebar:
    src = st.radio("Road network", ["Synthetic grid (offline)", "OpenStreetMap place"])
    place = st.text_input("Place", "Pune, India") if src.startswith("Open") else None
    osm_dist = st.slider("OSM radius (m)", 1000, 8000, 3000,
                         help="Fetch roads within this distance of the geocoded place. "
                              "Applies to every place name, including cities.") if src.startswith("Open") else 3000
    n_d = st.slider("Demand points", 20, 150, 60)
    n_c = st.slider("Candidate towers |C|", 8, 40, 20)
    seed = st.number_input("Seed", 0, 999, 0)
    limit = st.slider("Exact solver time limit (s)", 5, 60, 20)
    extra = st.slider("Redundant backbone links", 0, 5, 2)
    exch_mode = st.radio("Exchange placement", ["median", "center", "centroid"], horizontal=True,
                         help="median: least total road distance to the towers, weighted by "
                              "customer load. center: least worst-case distance. centroid: the "
                              "original rule, nearest the geometric middle, ignores the roads.")
    scenario = st.selectbox("Disruption scenario (stage 7)", list(R.SCENARIOS),
                            help="Breaks the planned network on purpose, then compares recovery "
                                 "strategies. 'normal' leaves it untouched.")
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
    mbps = st.slider("Mbps per customer", 1, 20, 5)
    budget = st.slider("Per-tower equipment budget (k$)", 4, 23, 12)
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
    try:
        D, C, dropped = P.make_instance(G, n_d, n_c, seed)
    except ValueError as e:
        st.error(str(e))
        st.stop()
    if not D:
        st.warning("No reachable demand remains. Add candidate towers or choose a smaller service area.")
        st.stop()
    ex, gr = P.exact_cover(C, D, limit), P.greedy_cover(C, D)
    if not ex["found"]:
        st.error("No feasible tower cover was found. Increase the time limit or candidate count.")
        st.stop()
    sites = ex["sites"]
    towers = [C[i]["node"] for i in sites]
    # Capacity and assignment are circular: stage 2 sizes equipment from the load, but a
    # capacity-aware assignment needs the capacities. Break it in two phases - the greedy
    # nearest-tower pass gives a provisional load to buy equipment against, then max-flow
    # reassigns optimally against what was actually bought.
    cust = P.assign_customers(G, C, D, sites)
    dem_greedy = [cust[k] * mbps for k in range(len(sites))]
    caps, picks, spends = P.equip_towers(C, sites, dem_greedy, budget)
    dem, unserved = P.assign_customers_flow(G, C, D, sites, caps, mbps)
    total_demand = dropped["requested_weight"] * mbps
    edges, cable, dm = P.backbone(G, towers, extra, strategy=redundancy)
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
                                 total_demand=total_demand, spof=spof, extra=extra,
                                 spec=spec, redundancy=redundancy, dm=dm, exch_compare=exch_compare,
                                 exch_mode=exch_mode, delivery=delivery, accounting=accounting,
                                 channels=channels, crew=crew, cust=cust,
                                 interference=interference, crew_mode=crew_mode,
                                 scenario=scenario, applied=applied, healthy_score=healthy_score,
                                 damage_score=damage_score, plans=plans, damaged=damaged,
                                 params=dict(n_d=n_d, n_c=n_c, seed=seed, limit=limit,
                                             budget=budget, mbps=mbps, src=src, place=place,
                                             osm_dist=osm_dist))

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
build, equip = r["ex"]["cost"], sum(r["spends"])
c1, c2, c3, c4, c5 = st.columns(5)
c1.metric("Towers built" + (" (optimal)" if r["ex"]["optimal"] else " (best found)"), len(r["sites"]))
c2.metric("Project cost", f"{build + equip:.1f} k$", f"{build:.1f} build + {equip:.1f} equipment",
          delta_color="off")
c3.metric("Backbone cable", f"{r['cable'] / 1000:.1f} km")
# Percentage as the headline, absolutes underneath - matching the "Customers covered" tile. The
# old form put "2510 / 2715 Mbps" in the value, which overflows a five-column row and renders as
# "2510 / 2715 ..." with the figure that matters cut off.
c4.metric("Bandwidth served", f"{100 * r['flow'] / max(1, r['total_demand']):.0f}%",
          f"{r['flow']} of {r['total_demand']} Mbps", delta_color="off")
c5.metric("Customers covered (geometric)", f"{P.coverage_of_requested(r['ex'], D, r['dropped'])}%",
          f"{r['dropped']['count']} of {r['dropped']['requested']} unreachable", delta_color="off")

st.caption(f"Completed run: seed {r['params']['seed']}, {r['params']['n_c']} candidates, "
           f"{r['params']['mbps']} Mbps/customer, equipment budget {r['params']['budget']} k$/tower.")

if r["dropped"]["count"]:
    st.warning(f"{r['dropped']['count']} of {r['dropped']['requested']} demand points "
               f"({r['dropped']['weight']} customers) lie outside **every** candidate site's radius, so they "
               f"are excluded from the set-cover instance. The solvers' own 'coverage' figures below are "
               f"100% of the {len(D)} reachable points; the tile above is the honest citywide number.")
if r["comps_dropped"]:
    st.caption(f"Stage 0: {r['comps_dropped']} disconnected road component(s) excluded by the BFS check.")

# ---- stage 1 ----
st.subheader("Stage 1: exact vs greedy (the headline)")
gap = 100 * (r["gr"]["cost"] - r["ex"]["cost"]) / max(1e-9, r["ex"]["cost"])
st.table([{k: (f"{v:.5f}" if k in ("runtime_s", "warmstart_s") else v)
           for k, v in x.items() if k != "sites"} for x in (r["ex"], r["gr"])])
if r["ex"]["optimal"]:
    st.caption(f"Greedy costs **{gap:.1f}% more** than the proven optimum. "
               "Its bound is H(d), with d the largest total demand weight covered by a candidate. "
               "B&B search runtime excludes the separately reported greedy warm start.")
else:
    st.warning("Exact search hit its time limit. Using the best feasible solution found; "
               "the optimality gap is unknown.")

# ---- stage 2 ----
st.subheader("Stage 2: equipment per tower (0/1 knapsack DP)")
st.table([{"tower": f"T{k}", "tier": C[s]["tier"], "sized for Mbps": r["dem_greedy"][k],
           "capacity Mbps": r["caps"][k], "spend k$": r["spends"][k],
           "bought (cost, Mbps)": str(r["picks"][k]),
           "covers its load": "yes" if r["caps"][k] >= r["dem_greedy"][k] else "NO - capped"}
          for k, s in enumerate(r["sites"])])
st.caption(f"Each tower runs its own DP: allowance = {r['params']['budget']} + {P.TIER_BONUS['high']} k$ for high-tier sites, "
           f"and the purchase is trimmed to the cheapest level meeting {P.HEADROOM}x its own load "
           f"(the multiple leaves capacity to relay neighbours' traffic).")

# ---- stage 2b ----
st.subheader("Stage 2b: customer assignment — nearest tower vs max-flow")
st.table([{"tower": f"T{k}", "capacity Mbps": r["caps"][k],
           "nearest-tower Mbps": r["dem_greedy"][k],
           "nearest util": f"{100 * r['dem_greedy'][k] / max(1, r['caps'][k]):.0f}%",
           "max-flow Mbps": r["dem"][k],
           "delivered Mbps": r["delivery"]["tower_load_mbps"][k],
           "flow util": f"{100 * r['dem'][k] / max(1, r['caps'][k]):.0f}%",
           "over capacity?": "YES" if r["dem_greedy"][k] > r["caps"][k] else ""}
          for k in range(len(r["sites"]))])
st.caption("Nearest-tower loads size the equipment. Capacity-only max-flow is an access "
           "upper bound; the final combined flow can reassign customers around backbone bottlenecks.")
st.caption("Flows measure Mbps and can split a demand cluster across towers. They do not "
           "guarantee whole-customer assignments or prefer nearer towers among tied solutions.")

# ---- map ----
def ll(n): return (G.nodes[n]["lat"], G.nodes[n]["lon"])

m = folium.Map(location=ll(r["towers"][0]), zoom_start=14)
for d in D:
    folium.CircleMarker(ll(d["node"]), radius=2 + d["w"] / 8, color="gray", fill=True, weight=1).add_to(m)
for i, j, dist in r["edges"]:
    bott = frozenset((i, j)) in r["cut_links"]
    brid = frozenset((i, j)) in r["spof"]
    colour = "red" if bott else ("darkorange" if brid else "blue")
    # A single point of failure is DASHED, not merely a different colour. Solid darkorange was
    # near-indistinguishable from the solid orange stage-5 route at the same weight, so on the
    # rendered map you could not tell the failure link from the path you had just asked for.
    # Dashing also survives colour-blind viewing, which colour alone does not.
    folium.PolyLine([ll(r["towers"][i]), ll(r["towers"][j])], color=colour,
                    weight=6 if (bott or brid) else 2,
                    dash_array="12,8" if brid and not bott else None,
                    tooltip=f"{dist:.0f} m"
                            + (" (saturated: min-cut)" if bott else "")
                            + (" (single point of failure)" if brid else "")).add_to(m)
# Stage 8's answer, drawn as a ring round each tower. Deliberately a ring rather than a
# recoloured pin: the pin colours would have to come from folium's fixed named palette, which
# already collides with the link and route colours the legend below defines.
CHANNEL_HEX = ["#1f77b4", "#2ca02c", "#9467bd", "#8c564b", "#17becf", "#e377c2", "#7f7f7f",
               "#bcbd22"]
_colouring = r["channels"]["dsatur"]["colouring"]
for k, s in enumerate(r["sites"]):
    c = C[s]
    folium.Circle(ll(c["node"]), radius=P.RADIUS[c["tier"]], color="green" if c["tier"] == "mid" else "purple",
                  fill=True, fill_opacity=0.08, weight=1).add_to(m)
    ch = _colouring[k] if k < len(_colouring) else 0
    # Radius 18, not 12: at 12 the ring sat exactly under the stage-9 badge and the tower pin,
    # and the browser check showed it present in the DOM but invisible on the rendered map.
    folium.CircleMarker(ll(c["node"]), radius=18, color=CHANNEL_HEX[ch % len(CHANNEL_HEX)],
                        weight=5, fill=False, opacity=0.95,
                        tooltip=f"T{k} broadcasts on channel {ch + 1}").add_to(m)
    folium.Marker(ll(c["node"]), tooltip=f"Tower {k} ({c['tier']}, build {c['cost']}k$, "
                  f"{r['caps'][k]} Mbps capacity, {r['delivery']['tower_load_mbps'][k]} Mbps delivered"
                  f", channel {ch + 1}"
                  f"{', EXCHANGE' if k == r['exch'] else ''}"
                  f"{', OWN KIT SATURATED' if k in r['cut_nodes'] else ''})").add_to(m)

st.subheader("Stage 5: signal routing — Dijkstra vs A*")
tk = st.selectbox("From tower", range(len(r["sites"])))
dj = st.selectbox("To customer", range(len(D)))
s_d, s_a = {}, {}
dist, path = P.dijkstra(G, r["towers"][tk], D[dj]["node"], stats=s_d)
dist_a, path_a = P.astar(G, r["towers"][tk], D[dj]["node"], stats=s_a)
st.write(f"Shortest road path: **{dist:.0f} m**, {len(path)} intersections")
saved = 1 - s_a["popped"] / max(1, s_d["popped"])
st.table([{"algorithm": "Dijkstra", "distance m": round(dist), "heap pops": s_d["popped"],
           "guarantee": "optimal"},
          {"algorithm": "A* (scaled straight-line h)", "distance m": round(dist_a),
           "heap pops": s_a["popped"], "guarantee": "optimal (h is admissible)"}])
st.caption(f"A* used **{saved:.0%} fewer heap pops** for the same answer. "
           "The straight-line heuristic is scaled to a lower bound consistent with every "
           "stored edge length, including OSM projection differences. Scaling adds an O(E) scan per query.")
if abs(dist - dist_a) > 1e-6:
    st.error(f"A* and Dijkstra disagree ({dist_a:.1f} vs {dist:.1f}) - the heuristic is not admissible.")
if path:
    folium.PolyLine([ll(n) for n in path], color="orange", weight=5,
                    tooltip=f"routed path, {dist:.0f} m").add_to(m)

# ---- stage 9: the crew round, drawn along the actual roads ----
# Each leg is re-routed with Dijkstra rather than drawn as a straight line between towers. The
# distance matrix already holds ROAD distances, so a straight line would understate the drive it
# is labelled with - and at most ten legs, one Dijkstra each, is cheap.
_crew_draw = r["crew"].get("min_downtime") or r["crew"].get("two_opt")
if _crew_draw and len(_crew_draw["tour"]) > 1:
    _tour = _crew_draw["tour"]
    for _leg, (_a, _b) in enumerate(zip(_tour, _tour[1:] + _tour[:1]), 1):
        _, _seg = P.dijkstra(G, r["towers"][_a], r["towers"][_b])
        if _seg:
            folium.PolyLine([ll(n) for n in _seg], color="#111111", weight=3,
                            dash_array="2,12", opacity=0.9,
                            tooltip=f"crew leg {_leg}: T{_a} to T{_b}").add_to(m)
    for _order, _stop in enumerate(_tour, 1):
        folium.Marker(
            ll(r["towers"][_stop]),
            # Offset to the upper right of the tower rather than centred on it: a badge sitting
            # on the location covered both the channel ring and the pin, which the DOM could not
            # tell us and the screenshot could.
            icon=folium.DivIcon(
                icon_size=(22, 22), icon_anchor=(-18, 30),
                html=(
                    '<div style="background:#111;color:#fff;border-radius:50%;width:22px;'
                    'height:22px;line-height:22px;text-align:center;font:bold 13px sans-serif;'
                    f'box-shadow:0 0 4px #fff">{_order}</div>')),
            tooltip=f"crew stop {_order} of {len(_tour)}: T{_stop}").add_to(m)
st_folium(m, height=550, width=None, returned_objects=[])
# The map had no legend at all, so none of these encodings were discoverable.
st.caption(
    "Map key — "
    "**grey dots** customers (size = weight) · "
    "**green / purple circles** mid- and high-tier coverage · "
    "**blue** backbone link · "
    "**thick red** saturated link (stage 4 min-cut) · "
    "**dashed orange** single point of failure · "
    "**solid orange** the stage 5 routed path · "
    "**coloured ring** the tower's stage 8 frequency channel · "
    "**dotted black + numbered badges** the stage 9 crew round, in visit order · "
    "pin tooltips carry each tower's tier, cost, capacity and channel.")

# ---- stage 3 resilience ----
st.subheader("Stage 3: backbone resilience (single points of failure)")
spof = sorted(tuple(sorted(b)) for b in r["spof"])
if spof:
    st.warning(f"**{len(spof)} single point(s) of failure**: "
               + ", ".join(f"T{i}-T{j}" for i, j in spof)
               + ". Cutting any one of these splits the backbone in two.")
elif len(r["sites"]) == 1:
    st.success("Single-tower network: no backbone links to fail.")
else:
    st.success(f"No single points of failure: every tower has at least two independent paths "
               f"to the rest of the backbone.")
st.caption(f"{len(r['edges'])} links = {len(r['sites']) - 1} spanning-tree links + {len(r['edges']) - max(0, len(r['sites']) - 1)} "
           f"redundant, placed by the **{r['redundancy']}** rule. A spanning tree alone is all "
           f"bridges by definition, so redundancy is the only thing that removes them. Found with "
           f"Tarjan's DFS low-link algorithm, O(V+E).")

st.caption(
    "Tarjan answers yes or no: *is* there a link whose loss splits the backbone. The Laplacian "
    "spectrum grades the same question continuously, and keeps discriminating once redundancy "
    "has removed every bridge and Tarjan has gone quiet.")
_sp = r["spec"]
e1, e2, e3 = st.columns(3)
e1.metric("Algebraic connectivity λ₂", f"{_sp['algebraic_connectivity']:.3f}",
          "higher is harder to split", delta_color="off")
e2.metric("Connected pieces", _sp["components"],
          "0 eigenvalues = components", delta_color="off")
e3.metric("Fiedler seam", f"{len(_sp['crossing_links'])} link(s)",
          ", ".join(f"T{i}-T{j}" for i, j in _sp["crossing_links"]) or "none",
          delta_color="off")
st.caption(SP.describe(_sp, bridges=r["spof"]) +
           " Computed with a hand-written cyclic Jacobi eigensolver on L = D - A over the built "
           "towers. This **explains** the backbone; it does not change any build decision.")

st.subheader("Stage 3: where to put the exchange")
_dm = r["dm"]
st.table([{"rule": mode + (" (in use)" if mode == r["exch_mode"] else ""),
           "picks": f"T{i}",
           "total road distance": f"{sum(_dm[i]) / 1000:.2f} km",
           "worst single hop": f"{max(_dm[i]) / 1000:.2f} km"}
          for mode, i in r["exch_compare"].items()])
st.caption("The exchange must sit at a tower, so 1-median and 1-center are solvable exactly by "
           "enumerating the k candidates - unlike general k-median, which is NP-hard. The original "
           "`centroid` rule ignores the road network, which is why it can lose on both measures.")

# ---- stage 8: channel assignment ----
st.subheader("Stage 8: frequency channels (graph colouring)")
_smart = r["channels"]["dsatur"]
_naive, _exact = r["channels"]["naive"], r["channels"]["exact"]
_greedy_build = r["channels"]["greedy_build"]
st.caption(
    "Two towers whose coverage overlaps cannot share a channel, so assigning channels is "
    "**graph colouring** on the interference graph - NP-complete for three colours or more "
    f"(Karp 1972). Interference model in use: **{r['interference']}**.")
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
    # st.warning, not st.error: needing more spectrum than you hold is a real planning OUTCOME
    # that the operator has to decide about, not a fault in the app. st.error stays reserved for
    # "this should be impossible" - the auditor check above - which is also what lets
    # test_no_streamlit_exceptions_anywhere keep meaning something.
    st.warning(f"**Infeasible on this band.** The plan needs {_smart['channels']} channels but only "
             f"{_smart['available']} non-overlapping ones are licensed (2.4 GHz has just three: "
             "1, 6 and 11). The real choices are to licence 5 GHz, re-site a tower, or accept "
             "interference - all decisions a planner should be told it has to make.")
elif _smart["certified_optimal"]:
    st.success(
        "**Provably optimal, without searching.** Towers "
        + ", ".join(f"T{t}" for t in _smart["clique"])
        + f" all overlap one another, so at least {_smart['omega']} channels are unavoidable - and "
        f"this plan uses {_smart['channels']}. The lower bound and the greedy answer meet, which "
        "is a certificate no amount of search could improve on.")
else:
    st.info(f"Best found: {_smart['channels']} channels against a lower bound of "
            f"{_smart['omega']}, so up to {_smart['channels'] - _smart['omega']} may be removable.")

st.table([{"tower": f"T{k}", "tier": C[s]["tier"], "channel": _smart["colouring"][k] + 1,
           "interferes with": ", ".join(f"T{j}" for j in sorted(_smart["adjacency"][k])) or "nobody",
           "customers": r["cust"][k]}
          for k, s in enumerate(r["sites"])])
st.caption(md(
    f"{CH.describe(_smart)} Bounds: omega = {_smart['omega']} <= chi <= Brooks "
    f"{_smart['brooks_bound']} <= Delta+1 = {_smart['max_degree'] + 1}. "
    f"The plan stage 1 rejected - greedy's {_greedy_build['towers']} towers rather than "
    f"{_smart['towers']} - needs {_greedy_build['channels']} channels "
    f"({_greedy_build['licence_cost']:.0f} k$), so the cheaper build is usually the one that "
    "needs less spectrum too. E7 measures that at 0.500 channels +/- 0.284 over 20 plans. "
    "Nothing here changes a build decision; it prices and validates one."))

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
    # The healthy network already fails to serve some demand, so the shortage cost AFTER a
    # disruption is not what the disruption cost - report the increment, or a scenario that
    # happened to break something redundant looks expensive when it cost nothing.
    _extra = _damage["shortage_cost"] - _healthy["shortage_cost"]
    d3.metric("Cost of this scenario", f"{_extra:+.0f} k$",
              f"total shortfall now {_damage['shortage_cost']:.0f} k$ "
              f"at {P_SHORTAGE} k$/Mbps", delta_color="off")

    if lost == 0:
        st.info("This disruption cost no delivered bandwidth - the redundancy absorbed it. "
                "Recovery below still helps, but against the shortfall the network already had, "
                "not against damage from this scenario.")
    rows = []
    for strat in R.STRATEGIES:
        plan = r["plans"][strat]
        if "error" in plan:
            rows.append({"strategy": strat, "total cost k$": "-", "delivered Mbps": "-",
                         "actions": plan["error"][:60], "spend k$": "-",
                         "flow solves": "-", "audit": "-"})
            continue
        rows.append({"strategy": strat,
                     "total cost k$": round(plan["total_cost"], 1),
                     "delivered Mbps": plan["delivered_mbps"],
                     "actions": "; ".join(a.describe() for a in plan["actions"]) or "none",
                     "spend k$": round(plan["action_cost"], 1),
                     "flow solves": plan["flow_solves"],
                     "audit": "valid" if not plan["audit"] else "FAILED: " + "; ".join(plan["audit"])})
    st.table(rows)

    _best = min((p for p in r["plans"].values() if "error" not in p),
                key=lambda p: p["total_cost"], default=None)
    if _best is not None:
        st.caption(md(
            f"Total cost = unserved Mbps x {P_SHORTAGE} k$ + what the actions cost, so every "
            f"strategy is scored by one number. Cheapest here: **{_best['strategy']}** at "
            f"{_best['total_cost']:.1f} k$ against {r['plans']['none']['total_cost']:.1f} k$ for "
            f"doing nothing. `exact` enumerates every subset of candidate actions (2^k flow "
            f"solves) and is the reference `greedy` is measured against; it refuses to run rather "
            f"than truncate its candidate pool. Every plan is re-derived from scratch by an "
            f"independent auditor - the `audit` column is that check, not the strategy's own word."))

# ---- stage 9: crew dispatch ----
st.subheader("Stage 9: crew dispatch — the shortest tour is not the fastest recovery")
_cr = r["crew"]
st.caption(
    f"One van leaves the exchange (T{_cr['depot']}), visits every stop the **{_cr['mode']}** round "
    "requires and returns. Minimising the drive is the TRAVELLING SALESMAN problem; minimising how "
    "long customers are offline is the TRAVELLING REPAIRMAN problem. Both are NP-hard, and they do "
    "not have the same answer.")
if _cr["n_stops"] <= 1:
    st.info(CR.describe(_cr))
else:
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
                      "tour km": round(_e["metres"] / 1000, 2),
                      "customer-hours lost": round(_e["customer_hours"]),
                      "visit order": " -> ".join(f"T{t}" for t in _e["tour"])})
    st.table(_rows)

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
            st.info("On this round the two objectives happen to pick the same tour. E8 found that "
                    "on 0 of 20 plans, so do not read it as the general case.")
        else:
            st.warning(
                f"**Driving the shortest route costs customers "
                f"{_cr['downtime_penalty_pct']:.0f}% more downtime.** Same stops, same roads, "
                f"different objective: the repairman order reaches the busiest towers earlier and "
                f"accepts {_cr['detour_pct']:.0f}% more driving to do it. E8 measures this at "
                "15.0% +/- 7.3 over 20 plans, with the two optima never once agreeing.")
    else:
        st.info(f"{_cr['n_stops']} stops is past the exact ceiling of "
                f"{_cr['max_exact_stops']}, so Held-Karp and the repairman solver refuse to run "
                "rather than solve a truncated instance and call it exact. The heuristics above "
                "still bound the answer; nothing here proves it optimal.")
    st.caption(CR.describe(_cr) +
               " The MST 2-approximation is the only heuristic with a proof attached, and it needs "
               "the triangle inequality - which holds because the matrix holds shortest ROAD "
               "distances, asserted by a test rather than assumed. E9 measured it at 1.146x "
               "optimal on average against its 2.000 ceiling, and found 2-opt matched the exact "
               "tour on all 20 plans.")

# ---- stage 4 ----
st.subheader("Stage 4: bottleneck (min-cut)")
st.table([{"bandwidth accounting": label, "Mbps": value}
          for label, value in r["accounting"].items()])
if r["flow"] == r["total_demand"]:
    st.success("Demand fully served.")
elif r["flow"] == sum(d["w"] for d in D) * r["params"]["mbps"]:
    st.info("All reachable demand is served; the remaining shortfall is outside candidate coverage.")
else:
    st.warning(f"{r['total_demand'] - r['flow']} Mbps of requested demand remains unserved.")
if r["cut_rows"]:
    st.table([{"from (cut category)": u, "to": v, "capacity Mbps": c}
              for u, v, c in r["cut_rows"]])
    st.caption("The cut can contain backbone, transit, access, coverage and fulfilled-demand arcs. "
               "Fulfilled customer demand in a minimum cut is not an equipment bottleneck. "
               "Delivery is maximised for the fixed towers, equipment, links and exchange.")

# ---- stage 1 scaling ----
st.subheader("Stage 1: runtime scaling (what branch-and-bound buys)")
st.caption("Runs naive backtracking (every bound removed), branch-and-bound, and greedy on the same "
           "instance at each |C|. Naive hits the time limit around |C|=24 - that is the 2^n wall the "
           "plan predicts. This can take a few minutes.")
if st.button("Run benchmark"):
    bar = st.progress(0.0, text="benchmarking stage 1...")
    rows = P.benchmark(G, sizes=tuple(n for n in (8, 12, 16, 20, 24, 28) if n <= len(G)),
                       n_demand=r["params"]["n_d"], seed=r["params"]["seed"], limit=r["params"]["limit"],
                       progress=lambda f, n: bar.progress(f, text=f"|C| = {n} done"))
    bar.empty()
    # same plotting code the CLI uses, so the app chart and the report figure cannot drift apart
    st.pyplot(bench.plot_benchmark(rows, plt))
    st.table(bench.table_rows(rows))
    st.caption("Naive cost is omitted from the quality panel: once it times out its incumbent is "
               "not an optimum. Node counts are directly comparable - both modes run the identical "
               "recursion. `python bench.py` writes these same figures plus a CSV for the report.")
