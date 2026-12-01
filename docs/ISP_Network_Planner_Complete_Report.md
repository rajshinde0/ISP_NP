# ISP Network Planner — Comprehensive Technical, Algorithmic & Engineering Report

**Project:** ISP Network Planner (`ISP_NP`)  
**Scope:** End-to-End System Architecture, Features, Exact Parameter Calculations, Algorithms, Complexity Analysis, Empirical Validation, and Operational Methodology

---

## Table of Contents

1. [Executive Summary](#1-executive-summary)
2. [System Architecture & Module Inventory](#2-system-architecture--module-inventory)
3. [Data Contract & Exact Parameter Calculations (`interface.py`)](#3-data-contract--exact-parameter-calculations-interfacepy)
4. [Stage-by-Stage Algorithmic Methodology](#4-stage-by-stage-algorithmic-methodology)
   - [Stage 0: Road Graph Acquisition & Geographic Demand (`planner.py`, `geodata.py`)](#41-stage-0-road-graph-acquisition--geographic-demand-plannerpy-geodatapy)
   - [Stage 1: Tower Placement & Brownfield Expansion (`planner.py`)](#42-stage-1-tower-placement--brownfield-expansion-plannerpy)
   - [Stage 2: Per-Tower Equipment Sizing (`planner.py`)](#43-stage-2-per-tower-equipment-sizing-plannerpy)
   - [Stage 2b: Customer Assignment — Max-Flow vs. Min-Cost Flow (`planner.py`)](#44-stage-2b-customer-assignment--max-flow-vs-min-cost-flow-plannerpy)
   - [Stage 3: Backbone Topology, Resilience, Conduit SPOFs & Exchange Siting (`planner.py`, `spectral.py`, `simulator.py`)](#45-stage-3-backbone-topology-resilience-conduit-spofs--exchange-siting-plannerpy-spectralpy-simulatorpy)
   - [Stage 4: Joint Access-Backbone Delivery & Min-Cut Bottlenecks (`planner.py`)](#46-stage-4-joint-access-backbone-delivery--min-cut-bottlenecks-plannerpy)
   - [Stage 5: Signal Road Routing — Dijkstra vs. Scaled A* (`planner.py`)](#47-stage-5-signal-road-routing--dijkstra-vs-scaled-a-plannerpy)
   - [Stage 7: Disruption & Recovery Optimization (`resilience.py`)](#48-stage-7-disruption-and-recovery-optimization-resiliencepy)
   - [Stage 8: Frequency Channel Assignment (`spectrum.py`)](#49-stage-8-frequency-channel-assignment-spectrumpy)
   - [Stage 9: Maintenance & Repair Crew Dispatch (`dispatch.py`)](#410-stage-9-maintenance--repair-crew-dispatch-dispatchpy)
5. [Decision Support, Tradeoff Analytics & Simulator Features](#5-decision-support-tradeoff-analytics--simulator-features)
   - [5.1 CAPEX-vs-SLA Pareto Frontier & Knee Detection (`decision_support.py`)](#51-capex-vs-sla-pareto-frontier--knee-detection-decision_supportpy)
   - [5.2 Exportable Engineering Deployment Pack (`decision_support.py`)](#52-exportable-engineering-deployment-pack-decision_supportpy)
   - [5.3 Interactive Break & Self-Heal Map Simulator (`simulator.py`)](#53-interactive-break--self-heal-map-simulator-simulatorpy)
   - [5.4 Executive 4-Tab Dashboard Architecture (`app.py`)](#54-executive-4-tab-dashboard-architecture-apppy)
6. [Algorithmic Complexity Summary](#6-algorithmic-complexity-summary)
7. [Empirical Validation & Experimental Findings (E1–E11)](#7-empirical-validation--experimental-findings-e1e9)
8. [Verification, Auditing & Limitations](#8-verification-auditing--limitations)
9. [Reproduction & Usage Guide](#9-reproduction--usage-guide)

---

## 1. Executive Summary

The **ISP Network Planner** is an end-to-end algorithmic planning, simulation, and decision-support platform for designing, pricing, stress-testing, and operating fixed-wireless + fiber-backhaul ISP networks over real or synthetic city road networks.

Every core combinatorial and graph algorithm—weighted set cover (branch-and-bound and greedy), 0/1 knapsack dynamic programming, Prim's and Kruskal's MSTs with path-compressed Union-Find, Tarjan's iterative bridge-finding, cyclic Jacobi Laplacian eigensolver, Edmonds-Karp maximum flow, Johnson-reweighted successive-shortest-path min-cost flow, Dijkstra and admissible scaled-heuristic A*, DSATUR and exact graph colouring with clique lower bounds, and Held-Karp / Travelling Repairman subset DP—is **hand-written in Python**. `NetworkX` is used strictly as a graph container and as an independent oracle inside the automated test suite.

Beyond baseline planning, the system provides engineering decision support:
- **Real Geographic Data & Brownfield Mode**: Pulls real OpenStreetMap building footprints and land-use polygons via `osmnx.features_from_address()`, weights clusters by building/amenity class, and supports Brownfield expansion around uploaded CSV or OpenCelliD legacy towers.
- **Interactive Break & Self-Heal Map Simulator**: Draws road-snapped backbone fiber along cached Dijkstra paths, detects shared physical road-conduit SPOFs missed by logical graph analysis, and lets users click towers/links directly on the map to trigger live Stage 7 self-healing and Stage 9 crew re-routing.
- **CAPEX-vs-SLA Pareto Tradeoff & Exportable Deployment Pack**: Sweeps per-tower equipment budgets and redundant link counts to compute Total CAPEX (`build + equipment + fiber + spectrum licence`) vs. Delivered Bandwidth %, identifies the diminishing-returns knee, and exports clean JSON/CSV Engineering Bills of Materials & Operations Manifests.

---

## 2. System Architecture & Module Inventory

| Module | Role | Key Responsibilities |
|---|---|---|
| [`interface.py`](../interface.py) | Shared Data Contract | `Demand`, `Candidate`, `DeliveryResult` TypedDicts and all calibrated physical/economic constants. |
| [`planner.py`](../planner.py) | Stages 0–5 Core Algorithms | Synthetic/OSM graph loading, BFS connectivity, set cover (exact B&B, greedy, brownfield), knapsack DP, assignment flows, road closure & paths, MSTs, Tarjan bridges, exchange siting, joint max-flow/min-cut, Dijkstra & A*. |
| [`geodata.py`](../geodata.py) | Geographic Demand & Brownfield | `osmnx.features_from_address()` building/land-use extraction, spatial-weighted clustering, ISP/OpenCelliD CSV parser, OpenCelliD API client, Brownfield instance assembly. |
| [`spectral.py`](../spectral.py) | Stage 3 Spectral Resilience | Unweighted graph Laplacian $L = D - A$, cyclic Jacobi eigensolver, $\lambda_2$ algebraic connectivity, Fiedler vector partition and cut seam. |
| [`resilience.py`](../resilience.py) | Stage 7 Disruption & Recovery | Immutable `NetworkState`, 8 disruption scenarios, `RecoveryAction` generator, `none`/`greedy`/`exact` recovery solvers, independent plan auditor. |
| [`spectrum.py`](../spectrum.py) | Stage 8 Channel Assignment | `geometric` & `shared_customer` interference graphs, greedy clique bound ($\omega$), Brooks' bound, first-fit, DSATUR, exact backtracking colouring, independent colouring verifier. |
| [`dispatch.py`](../dispatch.py) | Stage 9 Crew Dispatch | Closed-tour TSP and minimum-latency Travelling Repairman objectives, nearest-neighbour, 2-opt, MST-doubling 2-approximation, exact Held-Karp / repairman subset DP. |
| [`decision_support.py`](../decision_support.py) | CAPEX-vs-SLA & BOM Export | 4-component CAPEX breakdown, multi-axis Pareto sweep, chord-distance knee finder, Matplotlib frontier plot, JSON & CSV Deployment Pack builders. |
| [`simulator.py`](../simulator.py) | Break/Heal & Conduit SPOFs | Shared physical street-trench detection via `UnionFind`, live interactive disruption/recovery/re-routing simulation, Folium click tooltip parser. |
| [`bench.py`](../bench.py) | Stage 1 Scaling Benchmark | Compares naive backtracking, B&B, and greedy across candidate counts $\|C\|$, exporting CSV, Markdown, and Matplotlib figures. |
| [`experiments.py`](../experiments.py) | Statistical Evaluation (E1–E9) | Paired hypothesis tests with 95% confidence intervals across 9 algorithmic and modeling research questions. |
| [`app.py`](../app.py) | Streamlit Executive Dashboard | 4-tab UI (`Interactive Map & KPIs`, `Coverage, Capacity & Flow`, `Resilience, Recovery & Spectrum`, `Field Dispatch & Benchmarks`) + collapsed `Advanced parameters` sidebar. |

---

## 3. Data Contract & Exact Parameter Calculations (`interface.py`)

Every node $v \in V$ in the road graph $G = (V, E)$ stores projected metric coordinates $(x_v, y_v)$ in **metres** (for distance geometry) and geographic coordinates $(\text{lat}_v, \text{lon}_v)$ in **degrees** (for display and GPS manifests). Every undirected road edge $(u, v) \in E$ stores `"length"` in **metres**.

### 3.1 Calibrated Constants & Formulas

| Constant | Value | Units | Purpose & Exact Calculation |
|---|---|---|---|
| `RADIUS` | `{"mid": 800.0, "high": 1800.0}` | metres | Euclidean coverage radius: demand $d$ is covered by candidate $c$ iff $\sqrt{(x_c - x_d)^2 + (y_c - y_d)^2} \le R_{\text{tier}(c)}$. |
| `BASE_COST` | `{"mid": 10.0, "high": 28.0}` | k\$ | Greenfield tower build cost before hardware: sampled uniformly in $[0.8, 1.2] \times \text{BASE\_COST}[\text{tier}]$. Locked Brownfield towers have `cost = 0.0`. |
| `OPTIONS` | `[(2, 100), (4, 250), (7, 500), (10, 800)]` | `(k$, Mbps)` | 0/1 knapsack equipment catalogue per tower. Max single-tower spend = $2+4+7+10 = 23\text{ k\$}$ for $1{,}650\text{ Mbps}$. |
| `TIER_BONUS` | `{"mid": 0, "high": 6}` | k\$ | Effective Stage 2 budget for tower $s$: $B_s = B_{\text{base}} + \text{TIER\_BONUS}[\text{tier}(s)]$. |
| `HEADROOM` | `2.0` | multiplier | Stage 2 sizing target: $\text{target}_k = \text{provisional\_mbps}_k \times 2.0$, leaving relay capacity for neighbouring towers. |
| `LAT0, LON0` | `18.5204, 73.8567` | degrees | Pune anchor converting synthetic metric $(x, y)$ via $\text{lat} = \text{LAT0} + \frac{y}{111{,}320}$ and $\text{lon} = \text{LON0} + \frac{x}{111{,}320 \cos(\text{LAT0})}$. |
| `SHORTAGE_PENALTY_PER_MBPS` | `0.2` | k\$/Mbps | Stage 7 recovery objective exchange rate: $\text{Total Cost} = 0.2 \times \text{unserved\_mbps} + \sum \text{action\_cost}$. |
| `CABLE_COST_PER_KM` | `2.0` | k\$/km | Fiber cost formula: $\text{Fiber Cost} = \frac{\text{cable\_metres}}{1{,}000} \times 2.0$. |
| `CHANNELS_AVAILABLE` | `3` | channels | Non-overlapping 2.4 GHz channels (1, 6, 11). Plans requiring $> 3$ are flagged infeasible on 2.4 GHz. |
| `CHANNEL_LICENCE_COST` | `15.0` | k\$/channel | Spectrum cost formula: $\text{Spectrum Cost} = \chi_{\text{used}} \times 15.0$. |
| `CREW_SPEED_KMPH` | `30.0` | km/h | Van drive-time conversion: $t_{\text{drive}}(d_{\text{m}}) = \frac{d_{\text{m}}}{1{,}000 \times 30.0}$ hours. |
| `REPAIR_HOURS_PER_SITE` | `1.5` | hours | On-site inspection/repair duration added at every stop in a crew tour. |
| `MAX_EXACT_STOPS` | `15` | stops | Hard ceiling for Held-Karp & Travelling Repairman ($2^{15} \cdot 15^2 \approx 7.4\text{M}$ states); exact solvers raise `ValueError` above this limit rather than truncating. |

### 3.2 End-to-End Accounting Formulas

- **Requested Demand (Mbps):**
  $$D_{\text{req}} = \text{requested\_weight} \times \text{mbps\_per\_customer}$$
  where `requested_weight` includes demand points that fell outside every candidate site's radius (recorded in `dropped`).
- **Delivered Bandwidth % (SLA):**
  $$\text{SLA \%} = 100 \times \frac{\text{delivered\_mbps}}{\max(1, D_{\text{req}})}$$
- **Citywide Geometric Coverage % (`coverage_of_requested`):**
  $$\text{Coverage \%} = 100 \times \frac{\frac{\text{solver\_cov\_pct}}{100} \sum_{d \in D_{\text{kept}}} w_d}{\max(1, \text{requested\_weight})}$$
- **Total Project CAPEX (k\$):**
  $$\text{CAPEX}_{\text{total}} = \underbrace{\sum_{s \in \text{sites}} \text{cost}_s}_{\text{Build}} + \underbrace{\sum_{k=0}^{|\text{sites}|-1} \text{spend}_k}_{\text{Equipment}} + \underbrace{\frac{\text{cable\_m}}{1{,}000} \times 2.0}_{\text{Backbone Fiber}} + \underbrace{\text{channels} \times 15.0}_{\text{Spectrum Licence}}$$

---

## 4. Stage-by-Stage Algorithmic Methodology

### 4.1 Stage 0: Road Graph Acquisition & Geographic Demand (`planner.py`, `geodata.py`)

1. **Graph Generation & Flattening**:
   - **Synthetic Grid (`synthetic_graph`)**: Generates an $n \times n$ grid (default $25 \times 25 = 625$ nodes, spacing $150\text{ m}$), jitters coordinates by $U(-30, 30)\text{ m}$, keeps each grid edge with probability $0.92$, and assigns Euclidean edge lengths.
   - **OpenStreetMap (`osm_graph`)**: Calls `osmnx.graph_from_address(place, dist=dist, network_type="drive")` with a $45\text{ s}$ timeout and up to $3$ attempts using exponential backoff ($3\text{ s}, 6\text{ s}, 12\text{ s}$) strictly on transient network/Overpass errors (`502/503/504/429`, timeouts). Projects the graph to metric UTM (`ox.project_graph`), extracts `(lat, lon)` from the unprojected graph (`y` = lat, `x` = lon), drops self-loops, and collapses parallel edges to the minimum edge length.
2. **Connectivity Filtering (`largest_component`)**:
   - Runs iterative Breadth-First Search (`components(G)`) in $O(V+E)$ and retains the largest connected component, recording the count of dropped disconnected components (`comps_dropped`).
3. **Real Geographic Demand (`geodata.py`)**:
   - Calls `osmnx.features_from_address(place, tags=OSM_DEMAND_TAGS, dist=dist)` pulling `building=True`, `amenity` (`hospital`, `clinic`, `school`, `university`, `college`, `marketplace`), and `landuse` (`residential`, `commercial`, `retail`, `industrial`).
   - **Population Weighting (`classify_osm_feature`)**:
     - `hospital` / `clinic`: weight $18$
     - `apartments` / `dormitory`: $\min(30, 10 + 3 \times \text{levels})$ (default $14$ if `building:levels` absent)
     - `commercial` / `retail` / `office` / `supermarket` / `mall` / `marketplace`: weight $12$
     - `school` / `university` / `college`: weight $11$
     - `industrial` / `warehouse`: weight $7$
     - `residential` / `house` / `terrace`: weight $6$
     - Generic `building`: weight $4$; fallback `landuse`: weight $3$.
   - **Road Snapping & Weight-Conserving Clustering (`extract_osm_demand`)**:
     - Each geometry's `representative_point()` is snapped to the nearest node in $G$ via local equirectangular metric projection within `max_snap_m = 1500.0` m.
     - If the number of occupied nodes exceeds the slider cap `n_d`, greedy farthest-weighted-point selection picks `n_d` anchor nodes maximizing $d_{\min}(n, \text{anchors}) \cdot (0.5 + \ln(1 + w_n))$, then merges all remaining occupied nodes into their nearest anchor while summing customer weights and building counts (100% weight conservation).
4. **Brownfield Tower Ingestion (`geodata.py`)**:
   - `parse_brownfield_csv`: Accepts both custom ISP CSVs (`lat/lon` or `x/y`, `tier`, `capacity_mbps`, `tower_id`) and OpenCelliD CSV exports (`range >= 1200\text{ m} \implies \text{"high"}$). Defaults existing capacities to $250\text{ Mbps}$ (`mid`) or $500\text{ Mbps}$ (`high`).
   - `fetch_opencellid_towers`: Queries `https://opencellid.org/cell/getInArea` using a bounding box clamped to $\pm 0.0085^\circ$ latitude ($\le 3.6\text{ km}^2$, respecting OpenCelliD's $4\text{ km}^2$ API limit).

### 4.2 Stage 1: Tower Placement & Brownfield Expansion (`planner.py`)

- **Greenfield Problem (Weighted Set Cover — NP-hard)**:
  Given demand universe $U = \{0, \dots, |D|-1\}$ with weights $w_j$ and candidate bitmasks $M_i \subseteq U$ with costs $c_i$, find $S \subseteq C$ minimizing $\sum_{i \in S} c_i$ subject to $\bigcup_{i \in S} M_i = U$.
- **Greedy Set Cover (`greedy_cover`)**:
  Repeatedly selects the candidate $i$ maximizing newly covered weight per dollar:
  $$i^* = \arg\max_{i} \frac{w(M_i \cap \text{uncovered})}{c_i}$$
  Guarantees an $H(d) \le \ln(d) + 1$ approximation ratio where $d = \max_i w(M_i)$. Runs in $O(|C|^2 |D|)$ bit-visit operations.
- **Exact Branch-and-Bound (`exact_cover`)**:
  Sorts candidates by initial weight-to-cost efficiency, precomputes suffix unions $\text{suffix}[i] = \bigcup_{j \ge i} M_j$, seeds the incumbent with `greedy_cover`, and applies three pruning cuts at each search node:
  1. **Incumbent bound**: $\text{cost} \ge \text{best\_cost}$.
  2. **Suffix feasibility**: $(\text{cov} \mid \text{suffix}[i]) \neq U_{\text{full}}$.
  3. **Fractional lower bound**: $\text{cost} + \left(\min_{j \ge i,\, M_j \cap U_{\text{rem}} \neq \emptyset} \frac{c_j}{w(M_j \cap U_{\text{rem}})}\right) \cdot w(U_{\text{rem}}) \ge \text{best\_cost}$.
  4. **Redundancy cut**: Skip including $i$ if $M_i \cap U_{\text{rem}} = \emptyset$.
- **Brownfield Expansion Solver (`brownfield_cover`)**:
  1. Locks all uploaded/OpenCelliD existing sites $L = \{i : c_i.\text{locked}\}$ at `cost = 0.0` and fixed `existing_cap`.
  2. Runs bipartite max-flow (`assign_customers_flow`) using only $L$ to measure per-demand unmet bandwidth $\text{shortfall}_j = \max(0, w_j \cdot \text{mbps} - \text{delivered\_by\_locked}_j)$.
  3. Classifies every shortfall cluster as either a **coverage gap** (outside all locked radii) or a **capacity gap** (inside a locked tower's footprint, but the tower saturated its `existing_cap`).
  4. Solves `exact_cover` and `greedy_cover` over non-locked candidates $C \setminus L$ strictly on the unmet residual demand $D_{\text{res}}$.
  5. Iteratively verifies equipped capacity on $L \cup S_{\text{new}}$ via `provisional_tower_demand` (which spills excess demand from saturated locked towers onto newly added towers) and adds extra candidates if any budget-capped cluster still has unmet reachable demand.

### 4.3 Stage 2: Per-Tower Equipment Sizing (`planner.py`)

- **0/1 Knapsack Dynamic Programming (`knapsack`, `equip_towers`)**:
  For each newly built tower $s$ with effective budget $B_s = B_{\text{base}} + \text{TIER\_BONUS}[\text{tier}(s)]$:
  $$dp[i][b] = \max\Big(dp[i-1][b],\; dp[i-1][b - c_i] + \text{cap}_i\Big) \quad \text{for } c_i \le b \le B_s$$
  To prevent over-spending on lightly loaded sites while preserving transit capacity, `knapsack` reconstructs items from the **smallest** budget $b \in [\min c_i, B_s]$ satisfying $dp[n][b] \ge \text{HEADROOM} \times \text{provisional\_mbps}_k$ (falling back to $B_s$ if unreachable). Locked Brownfield towers bypass DP and keep `(0, existing_cap)` at `0.0 k$` spend.
  - **Complexity:** $O(n_{\text{opt}} \cdot B_s)$ per tower (pseudo-polynomial).

### 4.4 Stage 2b: Customer Assignment — Max-Flow vs. Min-Cost Flow (`planner.py`)

Both solvers operate on the identical bipartite capacity network:
- $\text{SRC} \to (\text{"d"}, j)$ with capacity $w_j \cdot \text{mbps}$
- $(\text{"d"}, j) \to (\text{"t"}, k)$ with capacity $w_j \cdot \text{mbps}$ for all towers $k$ covering $j$
- $(\text{"t"}, k) \to \text{SINK}$ with capacity $\text{caps}[k]$.

1. **Unweighted Max-Flow (`assign_customers_flow`)**: Uses `edmonds_karp` to maximize total served Mbps; arbitrary among tied max-flow solutions, so customers may be routed to distant towers.
2. **Distance-Priced Min-Cost Flow (`assign_customers_min_cost`)**: Uses edge-indexed residual graphs (`min_cost_flow`, reverse arc at `ei ^ 1` so antiparallel edges never collide) and successive shortest augmenting paths with **Johnson node potentials** ($\text{pot}[u] \leftarrow \text{pot}[u] + \text{dist}[u]$). Every $(\text{"d"}, j) \to (\text{"t"}, k)$ arc carries cost $\text{round}(\text{dist}(d_j, t_k))$ metres, guaranteeing **maximum served Mbps at minimum customer-distance cost** ($\text{Mbps} \times \text{metres}$).

### 4.5 Stage 3: Backbone Topology, Resilience, Conduit SPOFs & Exchange Siting (`planner.py`, `spectral.py`, `simulator.py`)

1. **Road Metric Closure & Cached Paths (`road_distance_and_paths`)**:
   Runs $k = |\text{sites}|$ single-source Dijkstra searches from each built tower, returning both the $k \times k$ road-distance matrix `dm` and cached shortest street-node paths `paths[(i, j)]` in $O(k(V+E)\log V)$.
2. **Minimum Spanning Backbone (`prim` / `kruskal`)**:
   - `prim(dm)`: $O(k^2)$ array-scan Prim over the dense closure.
   - `kruskal(dm)`: $O(k^2 \log k)$ edge sort with `UnionFind` implementing path compression and union-by-rank ($O(\alpha(k))$ per operation).
3. **Redundant Link Placement (`_redundant_links`)**:
   Adds `extra` links beyond the $k-1$ spanning tree edges under one of two strategies:
   - `"cheapest"`: Greedily adds the shortest unused tower pairs.
   - `"bridges"`: Each round selects the shortest unused link $(i, j)$ that strictly reduces the number of Tarjan bridges; falls back to cheapest once zero bridges remain.
4. **Logical Bridge Detection (`bridges`)**:
   Iterative Tarjan DFS low-link algorithm in $O(k + L)$ tracking edges by **edge ID** (so parallel fiber pairs never falsely register as bridges). Edge $(u, v)$ is a logical Single Point of Failure iff $\text{low}[v] > \text{disc}[u]$.
5. **Physical Shared-Conduit SPOF Analysis (`shared_conduit_analysis`)**:
   Projects every logical link $(i, j)$ onto its cached Dijkstra road edges $(u, v)$. Any street segment traversed by $\ge 2$ distinct logical links is flagged as a **shared conduit**. Using `UnionFind`, any shared street segment whose simultaneous cut increases the number of connected tower components is flagged as a **physical conduit SPOF** (detecting backhoe risks invisible to Tarjan).
6. **Laplacian Spectral Analysis (`spectral.py`)**:
   Constructs the unweighted Laplacian $L = D - A$ over the $k$ towers and computes the full eigensystem using a hand-written **cyclic Jacobi rotation solver** (`jacobi_eigen`, $O(k^3)$ per sweep, off-diagonal norm tolerance $10^{-12}$):
   - $\text{components} = |\{m : \lambda_m \le 10^{-9}\}|$ (cross-checked against BFS).
   - **Algebraic connectivity $\lambda_2$**: Second-smallest eigenvalue; strictly positive iff connected, bounded above by minimum tower degree $\delta(G)$.
   - **Fiedler seam**: Partition $\{i : v_2[i] \ge 0\}$ vs. $\{i : v_2[i] < 0\}$ and the set of crossing links.
7. **Exchange Placement (`choose_exchange`)**:
   Enumerates the $k$ built tower sites in $O(k^2)$:
   - `"median"` (1-median): $\arg\min_i \sum_j dm[i][j] \cdot \text{load}_j$.
   - `"center"` (1-center): $\arg\min_i \max_j dm[i][j]$.
   - `"centroid"`: Nearest tower to Euclidean centroid $(\bar{x}, \bar{y})$ (road-agnostic baseline).

### 4.6 Stage 4: Joint Access-Backbone Delivery & Min-Cut Bottlenecks (`planner.py`)

`deliver_customers_flow` builds a node-split flow network and solves it exactly via **Edmonds-Karp** ($O(V_f E_f^2)$):
- **Source**: $\text{EX} \to (\text{"out"}, \text{exchange})$ with capacity $\sum \text{caps}$ (upstream fiber bypasses the exchange's transit bottleneck, while still passing through its access limit).
- **Node splitting**: $(\text{"in"}, k) \to (\text{"out"}, k)$ with capacity $\text{caps}[k]$, forcing transit and local access to share a tower's hardware switch.
- **Backbone links**: Undirected link $(i, j)$ becomes bidirectional arcs $(\text{"out"}, i) \to (\text{"in"}, j)$ and $(\text{"out"}, j) \to (\text{"in"}, i)$ each with capacity $\min(\text{caps}[i], \text{caps}[j])$.
- **Access & Demand**: $(\text{"out"}, k) \to (\text{"access"}, k)$ (capacity $\text{caps}[k]$), $(\text{"access"}, k) \to (\text{"customer"}, j)$ (capacity $w_j \cdot \text{mbps}$ for covering towers), and $(\text{"customer"}, j) \to \text{SINK}$ (capacity $w_j \cdot \text{mbps}$).
- `describe_cut` categorizes every saturated minimum-cut arc into `backbone`, `transit equipment`, `access equipment`, `coverage`, or `fulfilled customer demand`.

### 4.7 Stage 5: Signal Road Routing — Dijkstra vs. Scaled A* (`planner.py`)

- **Binary-Heap Dijkstra (`dijkstra`)**: $O((V+E)\log V)$.
- **Consistent Scaled-Heuristic A* (`astar`)**:
  Computes scaling factor $\alpha$ in $O(E)$ per query so graph mutations cannot leave stale heuristics:
  $$\alpha = (1 - 10^{-12}) \cdot \min_{(u, v) \in E,\, d_{\text{euclid}}(u, v) > 0} \frac{\text{length}(u, v)}{\sqrt{(x_u - x_v)^2 + (y_u - y_v)^2}}$$
  With $h(n) = \alpha \cdot d_{\text{euclid}}(n, \text{dst})$, the triangle inequality guarantees $h(u) \le \text{length}(u, v) + h(v)$ (consistent/admissible even when OSM great-circle edge lengths differ from projected UTM distances).

### 4.8 Stage 7: Disruption & Recovery Optimization (`resilience.py`)

- **Immutable `NetworkState`**: Tracks `sites`, `caps`, `edges`, `exchange`, `demand_w`, pristine `base_*` snapshots (preventing compounding of repeated degradation/surge events), `failed_towers`, `failed_links`, and `added_towers`.
- **8 Named Scenarios (`SCENARIOS`)**: `normal`, `tower_failure`, `link_failure`, `capacity_reduction` (40%), `demand_surge` (+60%), `multiple_disruptions`, `recovery_after_failure`, `stress_test`.
- **Candidate Recovery Actions (`candidate_actions`)**:
  - `activate_tower(cand)`: Activates an unused candidate site $c \in C$ with knapsack-sized equipment and attaches it to the nearest original live tower (ensuring order independence of action sets).
  - `lay_link(i, j)`: Connects two live towers by road distance at `CABLE_COST_PER_KM`.
- **Strategies (`recover`)**:
  - `none`: Zero actions (baseline).
  - `greedy`: Iteratively selects the action maximizing cost reduction $\Delta(\text{Total Cost}) > 0$ until no action pays for itself.
  - `exact`: Exhaustively evaluates all $2^k$ action subsets (refuses via `ValueError` if pool $> \text{max\_actions}$ rather than silently truncating).
- **Independent Audit (`validate_recovery_plan`)**: Re-derives action legality, re-prices every action from the damaged state, re-runs `deliver()`, and verifies reported `delivered_mbps`, `unserved_mbps`, and `total_cost` within $0.01$.

### 4.9 Stage 8: Frequency Channel Assignment (`spectrum.py`)

- **Interference Graph (`interference_graph`)**:
  - `"geometric"`: Edge $(a, b)$ iff $d(a, b) < R_a + R_b$.
  - `"shared_customer"`: Edge $(a, b)$ iff $(M_a \mathbin{\&} M_b) \neq 0$ (strict subset of geometric).
- **Lower & Upper Bounds**:
  - Clique lower bound $\omega \le \chi$ (`greedy_clique`, $O(k^3)$).
  - Brooks' bound (`brooks_bound`): $\Delta$ for connected components that are neither complete nor odd cycles, else $\Delta + 1$.
- **Solvers & Verification**:
  - `greedy_colour`: First-fit in vertex index order.
  - `dsatur` (Brélaz 1979): At each step colours the uncoloured vertex with highest saturation degree (distinct colours among neighbours), tie-breaking by plain degree, in $O(k^2)$. Certified provably optimal whenever $\text{channels} = \omega$.
  - `exact_colour`: Backtracking $k$-colouring for $k = \omega, \omega+1, \dots$ in descending degree order with symmetry breaking ($\text{limit} = \min(k, \text{max\_used} + 2)$).
  - `verify_colouring`: Independent auditor verifying proper colouring.

### 4.10 Stage 9: Maintenance & Repair Crew Dispatch (`dispatch.py`)

- **Visit Modes (`visit_sites`)**: `maintenance` (all $k$ built towers) vs. `repair` (failed towers + both endpoints of failed links).
- **Two Objectives**:
  1. **Travelling Salesman (TSP — `tour_cost`)**: Closed-tour road distance $\sum_{i=0}^{n-1} dm[\pi_i][\pi_{(i+1) \bmod n}]$.
  2. **Travelling Repairman / Minimum Latency (`downtime`)**: Customer-hours lost, ignoring the return leg home:
     $$t_{\text{restore}}(\pi_i) = \text{REPAIR\_HOURS\_PER\_SITE} + \sum_{r=1}^{i}\left(\frac{dm[\pi_{r-1}][\pi_r]}{1000 \cdot 30.0} + \text{REPAIR\_HOURS\_PER\_SITE}\right), \qquad \text{Downtime} = \sum_{s \in \pi} w_s \cdot t_{\text{restore}}(s)$$
- **Solvers**:
  - `nearest_neighbour` ($O(n^2)$), `two_opt` ($O(n^2)/\text{pass}$), `mst_double` (preorder walk of `prim` MST, proven $\le 2\times\text{OPT}$ under the road-metric triangle inequality).
  - `held_karp` and `repairman_exact`: Shared subset DP `_subset_dp` in $O(2^n n^2)$ time and $O(2^n n)$ space. For Travelling Repairman, each step $(m, u \to v)$ adds $(\text{travel\_hours}(dm[u][v]) + 1.5) \times (W_{\text{total}} - W_{\text{served}}[m])$, which depends solely on the visited bitmask $m$. Refuses when $n > 15$ (`MAX_EXACT_STOPS`).

---

## 5. Decision Support, Tradeoff Analytics & Simulator Features

### 5.1 CAPEX-vs-SLA Pareto Frontier & Knee Detection (`decision_support.py`)

- **`sweep_capex_vs_sla`**: Sweeps per-tower equipment budgets (`DEFAULT_BUDGET_SWEEP = (4, 6, 8, 10, 12, 14, 16, 18, 20, 23)`) and/or redundant links (`DEFAULT_EXTRA_SWEEP = (0, 1, 2, 3, 4, 5)`), caching per-budget equipment/exchange and per-extra-link backbones while reusing Stage 1 `sites`, `dm`, and Stage 8 `licence_cost`.
- **Pareto Dominance (`pareto_frontier`)**: Sorts by ascending `total_capex_k` and retains strictly increasing `delivered_mbps` configurations, computing marginal efficiency $\frac{\Delta \text{SLA \%}}{\Delta \text{CAPEX k\$}}$ between steps.
- **Knee Detection (`find_knee`)**: Normalizes frontier CAPEX and SLA to $[0, 1]^2$ and chooses the interior frontier point maximizing $y_{\text{norm}} - x_{\text{norm}}$ (perpendicular distance $\frac{y_n - x_n}{\sqrt{2}}$ above the endpoint chord), pinpointing where additional CAPEX yields diminishing bandwidth returns.

### 5.2 Exportable Engineering Deployment Pack (`decision_support.py`)

- `build_deployment_pack(r)` compiles a schema-versioned manifest exported via one-click JSON (`deployment_pack_json`) and flat tabular CSV (`deployment_pack_csv`):
  - **CAPEX & SLA Summaries**: Build, Equipment, Fiber, Spectrum Licence, Total CAPEX, Delivered/Requested Mbps, Geometric Coverage %, Spectrum Feasibility.
  - **Tower BOM**: Tower ID, candidate/node IDs, GPS `(lat, lon)`, projected `(x, y)`, tier, coverage radius, exchange flag, build cost, itemized radio kit list, assigned DSATUR channel, interfering neighbours, saturation flag.
  - **Backbone Fiber Schedule**: Link ID, endpoints, road cable length (m and km), fiber cost (k\$), logical SPOF and min-cut saturation flags.
  - **Turn-by-Turn Travelling Repairman Dispatch Order**: Uses `min_downtime` (falling back to `two_opt` if past `MAX_EXACT_STOPS`), detailing each step's origin/destination GPS, road distance, drive hours, on-site hours, cumulative restoration time, affected customers, road intersections count, and human-readable turn-by-turn dispatch instruction.

### 5.3 Interactive Break & Self-Heal Map Simulator (`simulator.py`)

- Enables click capture (`last_object_clicked`, `last_object_clicked_tooltip`) in `st_folium` with click-signature deduplication plus synchronized multiselects (`Kill / restore towers`, `Cut / restore backbone links`), `Auto-heal strategy` selector (`greedy`, `exact`, `none`), and `Reset to healthy`.
- Renders road-snapped backbone fiber along `road_paths`, magenta shared physical conduits, crimson failed towers/links, bright-green Stage 7 activated standby towers and recovery links, and Stage 9's recalculated repairman route.

### 5.4 Executive 4-Tab Dashboard Architecture (`app.py`)

- **Sidebar**: Core controls visible upfront; secondary controls (`Seed`, `Exact solver time limit`, `Exchange placement`, `Interference model`, `Crew round`, `Redundancy placement`) collapsed in `st.expander("Advanced parameters")`.
- **Tab 1 — `1. Interactive Map & KPIs`**: 5 executive KPIs, Interactive Break & Self-Heal Simulator + road-snapped Folium map + collapsible `Map Legend`, CAPEX-vs-SLA Pareto Frontier, and Deployment Pack JSON/CSV exports.
- **Tab 2 — `2. Coverage, Capacity & Flow`**: Trimmed Stage 1 (`Solver | Cost | Coverage | Nodes | Time | Status`), Stage 2 knapsack table, Stage 2b with live **Max-Flow vs. Min-Cost Flow** toggle + E5 distance savings metrics, and Stage 4 infrastructure bottleneck table (with full customer-level cut arcs in an expander).
- **Tab 3 — `3. Resilience, Recovery & Spectrum`**: Stage 3 unified status pill (`Logical SPOFs · Conduit SPOFs · Shared Trenches`) + spectral KPI cards, exchange siting table, Stage 7 disruption & recovery table, and Stage 8 channel assignment table.
- **Tab 4 — `4. Field Dispatch & Benchmarks`**: Side-by-side Stage 5 Dijkstra vs. A* comparison, Stage 9 TSP vs. Travelling Repairman KPIs & solver table, and Stage 1 runtime scaling benchmark.

---

## 6. Algorithmic Complexity Summary

| Stage / Module | Algorithm | Time Complexity | Space Complexity |
|---|---|---|---|
| Stage 0 | BFS Connectivity | $O(V + E)$ | $O(V)$ |
| Stage 0 (`geodata`) | OSM Clustering (farthest-weighted) | $O(|V_{\text{occ}}| \cdot n_d)$ | $O(|V_{\text{occ}}|)$ |
| Stage 1 | Weighted Greedy Set Cover | $O(\|C\|^2 \|D\|)$ bit visits | $O(\|C\| + \|D\|)$ |
| Stage 1 | Exact Branch-and-Bound Set Cover | $O(2^{\|C\|})$ worst case | $O(\|C\|^2 + \|D\|)$ |
| Stage 2 | 0/1 Knapsack DP (per tower) | $O(n_{\text{opt}} B_s)$ | $O(n_{\text{opt}} B_s)$ |
| Stage 2b | Min-Cost Flow (Johnson + Dijkstra SSP) | $O(F \cdot E_b \log V_b)$ | $O(V_b + E_b)$ |
| Stage 3 | Road Metric Closure + Path Cache | $O(k(V + E)\log V)$ | $O(k^2 \cdot \text{path} + V)$ |
| Stage 3 | Prim MST / Kruskal MST | $O(k^2)$ / $O(k^2 \log k)$ | $O(k^2)$ |
| Stage 3 | Tarjan Bridges | $O(k + L)$ | $O(k + L)$ |
| Stage 3 | Cyclic Jacobi Eigensolver | $O(k^3)$ per sweep | $O(k^2)$ |
| Stage 4 | Edmonds-Karp Joint Max-Flow | $O(V_f E_f^2)$ | $O(V_f + E_f)$ |
| Stage 5 | Dijkstra & Scaled A* | $O((V + E)\log V)$ (+ $O(E)$ scale) | $O(V + E)$ |
| Stage 7 | Exact Recovery / Greedy Recovery | $O(2^p \cdot \text{Flow})$ / $O(p^2 \cdot \text{Flow})$ | $O(p)$ |
| Stage 8 | Clique Bound / DSATUR / Exact Colour | $O(k^3)$ / $O(k^2)$ / Exp. ($\ge \omega$) | $O(k^2)$ |
| Stage 9 | 2-opt / MST Doubling | $O(n^2)$ per pass / $O(n^2)$ | $O(n)$ |
| Stage 9 | Held-Karp & Travelling Repairman | $O(2^n n^2)$ ($n \le 15$) | $O(2^n n)$ |

---

## 7. Empirical Validation & Experimental Findings (E1–E11)

All empirical benchmarks run on the default synthetic road grid ($625$ nodes, $1{,}110$ edges, $60$ demand points, $20$ candidate sites, $5\text{ Mbps/customer}$, $12\text{ k\$}$ budget, $2$ bridge-targeted redundant links).

### 7.1 Default Instance Baseline (`seed = 0`)

- **Stage 1**: Exact B&B builds $6$ towers for **80.93 k\$** (456 search nodes, $0.0041\text{ s}$) vs. Greedy's **110.24 k\$** (+36.2% more expensive).
- **Stage 2 & 4**: Buys $60.0\text{ k\$}$ of radio kit (`Project cost = 140.9 k$`) and delivers **2,510 of 3,315 requested Mbps (76%)** — $0$ unreachable, $600\text{ Mbps}$ access capacity shortfall, $205\text{ Mbps}$ additional backbone shortfall.
- **Stage 2b (Max-Flow vs. Min-Cost Flow)**: Both deliver $2{,}715\text{ Mbps}$ access flow, while Min-Cost Flow cuts customer-to-tower distance from $1{,}863{,}350$ to $1{,}611{,}380\text{ customer-metres}$ (**-13.5%**).

### 7.2 Stage 1 Scaling (`bench/stage1_scaling.csv`)

| Candidates $\|C\|$ | Demand $\|D\|$ | Naive Time (s) | Naive Nodes | B&B Time (s) | B&B Nodes | Exact Build (k\$) | Greedy Build (k\$) |
|---|---|---|---|---|---|---|---|
| 8 | 44 | 0.000943 | 511 | 0.000380 | 22 | 67.26 | 67.26 |
| 12 | 60 | 0.006971 | 8,191 | 0.000599 | 38 | 76.61 | 84.72 |
| 16 | 57 | 0.087582 | 127,935 | 0.001002 | 85 | 77.40 | 91.16 |
| 20 | 60 | 1.396594 | 1,946,815 | 0.004113 | 456 | 80.93 | 110.24 |
| 24 | 60 | 17.965583 | 30,799,999 | 0.007221 | 676 | 77.31 | 85.41 |
| 28 | 60 | 20.0005 (timeout) | 25,950,527 | 0.006204 | 572 | 74.14 | 96.24 |

### 7.3 Paired Experiments (`experiments/findings.md`)

| Experiment | Question | Key Quantitative Finding |
|---|---|---|
| **E1** | Exact vs. Greedy tower selection | Exact saves **13.896 ± 7.124 k\$** over 20 paired runs (won 15, lost 0, tied 5). |
| **E2** | Stage 7 Recovery strategies | Greedy recovery beats doing nothing by **105.604 ± 19.168 k\$** (80 runs, won 63); greedy vs. exact difference is $+0.360 \pm 0.473\text{ k\$}$ (not statistically distinguishable). |
| **E3** | Bridges vs. Cheapest redundancy | Bridge-targeted removes **0.150 ± 0.091** more SPOFs (60 runs) while cheapest saves **0.063 ± 0.054 km** of cable. |
| **E4** | Exchange siting on delivery | 1-median delivers **256.250 ± 235.775 Mbps** more than geometric centroid (20 runs, won 7, lost 1, tied 12). |
| **E5** | Min-Cost vs. Max-Flow assignment | Min-Cost saves **81,158 ± 55,330 customer-metres** (20 runs, won 7, lost 0, tied 13) with **0.000 Mbps** service difference. |
| **E6** | Does $\lambda_2$ predict outage loss? | Spearman $\rho = -0.311$ (vs. bridge count $\rho = +0.329$ over 80 plans): $\lambda_2$ describes structural robustness rather than out-predicting bridge count. |
| **E7** | Channel colouring: heuristic vs. build | Clique bound certified DSATUR optimal on **20/20** plans; exact Stage 1 builds save **0.500 ± 0.284 channels** vs. greedy builds; interference model choice changed channel counts on **6/20** plans. |
| **E8** | Shortest tour vs. Min-downtime tour | TSP and Travelling Repairman agreed on **0/20** plans; shortest-distance tours added **15.0% ± 7.3%** (**359.4 ± 159.6 customer-hours**) extra downtime while saving **3.795 ± 1.231 km**. |
| **E9** | Crew tour heuristics vs. Held-Karp | Nearest-neighbour lost **0.986 ± 0.717 km**; 2-opt matched exact on **20/20** plans; MST-doubling averaged **1.146x** optimal (worst **1.311x**, well inside its 2.000 bound). |
| **E10** | Does a bridge-free backbone have no SPOF? | **No.** Tarjan cleared **37 of 100** configurations; **30 of those still carried a physical conduit SPOF**, so the logical all-clear was wrong **81%** of the time, with **2.86 ± 1.05** more physical than logical SPOFs across the bridge-free set (interval excludes 0). |
| **E11** | Is the CAPEX-vs-SLA knee a recommendation? | **Not on this evidence.** Over 20 plans it surrenders **25.2 ± 9.1** points of delivered bandwidth to save **23.2 ± 6.4 k\$** (~2.5 k\$ per point). An interior knee was found on 20/20 plans, so the frontier does bend — but the trade is unpriced. |

### 7.4 E10 in detail: redundancy makes the logical picture better and the physical picture worse

The conduit analysis of §4.5 is the one measurement in this project that **overturns a claim an
earlier stage was already making**. Stage 3 reports Tarjan's bridge count and the dashboard reads
that as "no single point of failure". E10 shows the two are not the same statement:

| Redundant links | Mean Tarjan bridges | Mean conduit SPOFs | Mean shared trench |
|---|---|---|---|
| 0 | 5.15 | 0.70 | 91 m |
| 1 | 2.65 | 3.05 | 418 m |
| 2 | 1.40 | 2.90 | 756 m |
| 3 | 0.60 | 4.45 | 1,609 m |
| 4 | **0.30** | **3.65** | **2,362 m** |

Adding redundant links drives Tarjan's count toward zero while **physical** SPOFs rise and shared
trench grows **26×**, because each new logical link is dug along streets the existing links
already use. The backbone becomes progressively safer on the logical graph and progressively
more concentrated on the ground.

E10 reports rates rather than a paired verdict on purpose: bridges and conduit SPOFs are two
*measures of one network*, not two methods competing on it, so "which wins" would be the wrong
question to ask of them.

---

## 8. Verification, Auditing & Limitations

- **Automated Test Suite**: Verified via `pytest` with **292 passed, 1 skipped** in a working
  tree where `npm install` has been run (**291 passed, 2 skipped** otherwise, the extra skip
  being the Word-export check) (where the 2 skips are conditional checks for $>15$-stop repair scenarios and Node/docx Word export availability):
  - Independent NetworkX oracles for max-flow, min-cost flow, Dijkstra/A*, and Tarjan bridges.
  - Brute-force permutation/colouring oracles for Stage 8 and Stage 9, plus empirical triangle-inequality validation on road distance matrices.
  - Dedicated coverage for CAPEX-vs-SLA Pareto sweep, JSON/CSV Deployment Pack manifests, physical conduit SPOF detection, interactive simulator click parsing, OSM GeoDataFrame feature clustering, Brownfield capacity/coverage expansion, and headless Streamlit `AppTest` UI smoke/regression tests.
- **Model Scope & Assumptions**:
  - Coverage is modeled as flat Euclidean discs ($800\text{ m}$ / $1{,}800\text{ m}$), omitting RF terrain obstruction, Fresnel fading, and SINR.
  - Stages 1–4 are solved sequentially (with feedback between Stage 2 sizing and Stage 2b/4 flow) rather than as a single monolithic MILP.
  - Integral-Mbps flow models allow splitting a single demand cluster across multiple covering towers.

---

## 9. Reproduction & Usage Guide

1. **Install dependencies**:
   ```powershell
   pip install -r requirements.txt
   ```
2. **Launch interactive executive dashboard**:
   ```powershell
   streamlit run app.py
   ```
3. **Run full automated verification**:
   ```powershell
   pytest
   ```
4. **Reproduce Stage 1 scaling benchmarks and E1–E9 experiments**:
   ```powershell
   python bench.py
   python experiments.py
   ```
