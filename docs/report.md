# ISP Network Planner Project Report

**Course:** CS3101 Design & Analysis of Algorithms

**Project:** Planning an ISP network with hand-written algorithms

**Repository:** https://github.com/rajshinde0/ISP_NP

## Abstract

We plan tower locations, equipment purchases, backbone links and bandwidth delivery using algorithms from the DAA syllabus. Every core algorithm is implemented directly; NetworkX stores graphs and provides independent reference answers in tests.

The default plan builds six towers for 80.93 k$ and buys 60 k$ of equipment. It delivers 2,510 of 3,315 requested Mbps, or 75.7%. A combined assignment and backbone flow removes an unnecessary restriction in the earlier pipeline: on seed 3, delivery increases from 2,835 to all 2,955 reachable Mbps with unchanged infrastructure. These are optima for fixed equipment, links and exchange, rather than a joint optimum over the entire planning problem.

## 1 Problem and data

The inputs are a connected road graph, weighted customer demand and candidate sites. Nodes carry projected x/y in metres and lat/lon for display; edges carry length in metres. Demand weight counts customers, and multiplying it by Mbps per customer gives requested bandwidth.

OpenStreetMap supplies real roads. Demand locations, candidate sites, tiers and costs remain synthetic in both modes. Circular coverage ignores terrain and buildings. Radio interference is modelled only as a binary overlap of coverage discs, which is what stage 8 colours; it is not a signal-to-interference ratio. Roads determine cable-distance estimates and routing; displayed backbone lines are schematic straight lines.

Candidates store graph node, tier, cost and coverage mask; demand stores graph node and weight. The written contract and calibrated constants live in `interface.py`. The delivery result contains total delivered Mbps, per-tower local delivery, per-demand delivery and minimum-cut arcs.

## 2 System pipeline

| Stage | Decision | Algorithm |
|---|---|---|
| 0 | Road connectivity | BFS and largest connected component |
| 1 | Tower set | Exact branch and bound; greedy set cover |
| 2 | Equipment | Per-tower 0/1 knapsack DP |
| 2b | Capacity-only assignment baseline | Bipartite maximum flow |
| 3 | Backbone, resilience, exchange | Prim, Kruskal, union-find, Tarjan, median/center |
| 4 | Joint assignment and delivery | Edmonds-Karp maximum flow and minimum cut |
| 5 | Road routing | Dijkstra and scaled-heuristic `A*` |
| 6 | Interactive results | Streamlit and Folium |
| 7 | Disruption and recovery | Discrete action choice (NP-hard) plus exact min-cost flow |
| 8 | Frequency channels | Interference graph colouring: first-fit, DSATUR, clique bound, exact backtracking |
| 9 | Crew dispatch | TSP and travelling repairman: nearest neighbour, 2-opt, MST doubling, Held-Karp |

Nearest-tower assignment supplies provisional loads for equipment sizing. Capacity-only flow gives an access upper bound and the loads used by the chosen exchange rule. The final delivery network then chooses assignments that respect the backbone. The exchange remains fixed during that solve.

## 3 Algorithm design

### 3.1 Connectivity and sampling

BFS finds components in O(V+E); planning uses the largest. Empty graphs and sample requests exceeding available nodes produce clear errors. Demand outside every candidate radius is removed from the cover instance, but its count and weight remain in citywide accounting. If no reachable demand remains, the dashboard stops with a warning.

Every OSM request uses `graph_from_address` with the selected distance. The application never automatically downloads an entire administrative boundary. This bounds spatial extent, not service response time.

### 3.2 Tower selection

Minimum-cost set cover chooses candidate masks covering every retained demand point, minimising build cost. This stage ignores bandwidth capacity.

Greedy chooses the largest newly covered weight per unit cost. Weighted mask sums visit bits individually; they do not sum 64 demand weights in parallel. The arithmetic-operation bound is O(C²D), with additional arbitrary-integer overhead at large sizes.

Exact search explores include/exclude subsets with three pruning mechanisms:

1. A greedy incumbent gives an initial feasible cost bound.
2. Partial-cost and suffix-union checks reject branches that cannot improve or complete a cover.
3. The cheapest remaining cost per uncovered weight, multiplied by uncovered weight, lower-bounds every completion.

There are exponentially many subsets in the worst case and polynomial work per visited node. Copied selection lists can occupy O(C²) memory along the recursion path. The time limit clocks search separately from preparation and the greedy warm start. A timeout returns a feasible incumbent with `optimal=False`; infeasible universes have `found=False`. Empty demand has a zero-cost optimum.

### 3.3 Equipment

For each tower, dp[i][b] is maximum capacity using the first i options within budget b. Purchases are reconstructed from the table. We choose the cheapest allowance meeting twice the provisional load, or the full affordable package if that target is unreachable. High-tier sites receive a 6 k$ bonus. A relay with no local demand still buys one radio when affordable.

Time and space are O(nB) per tower. General knapsack is NP-hard and this DP is pseudo-polynomial because a numeric budget needs only log B encoding bits. The catalogue and budgets here are small. Equipment sizing remains a heuristic rather than a joint optimisation with customer assignment.

### 3.4 Backbone and exchange

We run k Dijkstras to build a k by k road-distance matrix. Prim grows an MST with O(k²) array scans. Kruskal sorts O(k²) edges in O(k² log k) time and stores O(k²) candidate edges. Its union-find uses path compression and union by rank.

The MST minimises the sum of logical link lengths in this metric closure. It does not minimise shared road trench construction as a Steiner-tree model would. Redundant links can share physical road segments, so logical bridge analysis does not establish physical cable diversity.

Tarjan's iterative DFS identifies bridges in O(k+L), where L is backbone links. Redundancy adds globally cheapest links, or skips links that remove no remaining bridge. The dashboard reports actual links added if the requested number exceeds available pairs.

Exchange placement enumerates built towers: median minimises load-weighted road distance, center minimises worst distance, and centroid chooses the site nearest the geometric centroid. These optimise distance criteria, not throughput over all exchange choices.

### 3.5 Joint assignment and delivery

EX feeds the exchange's out node. Every tower has an in-to-out equipment arc. Non-exchange access and relay traffic share this capacity. Backbone arcs run out-to-in with capacity equal to the smaller endpoint capacity.

Every tower also has an out-to-access arc limiting its local radio traffic, including the exchange. Access nodes connect to all eligible demand nodes. Each demand node drains to SINK through its requested-Mbps arc. Multiple towers can serve one cluster without double counting its demand.

Edmonds-Karp uses BFS augmenting paths in O(Vf Ef²) time and O(Vf+Ef) storage. The result jointly maximises assignment and delivery for fixed sites, equipment, links and exchange. Integer Mbps can split a cluster or partially serve an individual customer; it does not guarantee whole-customer service.

Minimum-cut descriptions distinguish backbone, transit equipment, access equipment, coverage and fulfilled demand. Saturated customer sink arcs do not necessarily indicate an equipment shortage. Full service displays success even though a mathematical minimum cut always exists.

### 3.6 Routing

Dijkstra uses a binary heap. `A*` uses alpha times Euclidean distance to the target. Alpha is at most every edge's stored length divided by endpoint Euclidean distance, capped at one with a small numerical safety margin. The triangle inequality gives h(u) <= length(u,v) + h(v), establishing consistency.

Scaling handles differences between OSMnx great-circle edge lengths and projected coordinates. Without scaling, a three-node example can return a slightly longer `A*` route. Scale preparation costs O(E) per query and is repeated to support graph mutation. Without a usable ratio, the heuristic is zero. Negative and nonfinite lengths are rejected.

Both methods run in O((V+E) log V) on this simple graph. A straight-line heuristic is a lower bound, not the exact length of a multi-edge grid route. The displayed performance counter is heap pops, including stale entries, rather than unique expanded nodes.

## 4 Complexity and hardness

| Algorithm | Time | Additional space |
|---|---|---|
| BFS | O(V+E) | O(V) |
| Weighted greedy | O(C²D) bit visits | O(C+D) |
| Branch and bound | Exponential subsets, polynomial work per node | O(C²+D) |
| Knapsack | O(nB) per tower | O(nB) |
| Road metric closure | O(k(V+E) log V) | O(k²+V) |
| Prim | O(k²) | O(k) plus matrix |
| Kruskal | O(k² log k) | O(k²) |
| Tarjan | O(k+L) | O(k+L) |
| Exchange enumeration | O(k²) | O(k) |
| Edmonds-Karp | O(Vf Ef²) | O(Vf+Ef) |
| Dijkstra and `A*` | O((V+E) log V) | O(V+E) |
| Min-cost flow (Johnson potentials) | O(F k log k) per unit augmented | O(k+L) |
| Greedy clique bound | O(k³) | O(k) |
| DSATUR | O(k²) | O(k²) |
| Exact colouring | Exponential, bounded below by ω | O(k²) |
| Nearest neighbour / 2-opt | O(n²) per pass | O(n) |
| MST doubling (2-approximation) | O(n²) | O(n) |
| Held-Karp and travelling repairman | O(2ⁿ n²) | O(2ⁿ n) |

The general coverage-mask solver is NP-hard by an identity reduction from SET-COVER with unit costs. Its decision problem is in NP because mask union and cost verification are polynomial. Geometric disc coverage has separate hardness results; the arbitrary-mask reduction alone does not prove hardness of our restricted generator.

Stage 8 is graph colouring, NP-complete for three or more colours, and it stays NP-hard on the unit-disk-like interference graphs this generator produces. It is nevertheless easy here: over 20 plans the clique lower bound ω met DSATUR's answer every time, certifying optimality without search. That is a property of the instances an optimal set cover produces - few, well-separated towers - not of the problem. The measurable effect came from elsewhere: greedy's build needs 0.500 channels ± 0.284 more than the exact build, so the cheaper plan is also the one needing less spectrum.

Stage 9 is the travelling salesman problem over the road-distance closure, which is metric because the entries are shortest road distances; the triangle inequality is asserted by a test rather than assumed, which is what makes the MST-doubling 2-approximation valid. The same round scored by customer-weighted restoration time is the travelling repairman problem, equally NP-hard, and its optimum differs: over 20 plans the two never chose the same tour, and the distance-optimal tour cost 15.0% ± 7.3 more customer-downtime. Both exact solvers refuse above a stop ceiling rather than silently solving a truncated instance.

For integer demand weights, weighted greedy equals replacing a weight-w point with w copies. Chvatal's bound is H(d) times optimal, where d is the largest total demand weight in a candidate set; H(d) <= ln(d)+1. General set-cover logarithmic hardness must not be transferred directly to the geometric family. Weighted disk cover admits constant-factor approximations, including the work of Chan, Grant, Koenemann and Sharpe. Greedy is a simple educational baseline, not claimed best possible for discs.

## 5 Reproduced results

The sources are `bench/stage1_scaling.csv` and `bench/network_results.json`. The grid has 625 nodes and 1,110 edges. Network measurements use 60 requested demand points, 20 candidates, 5 Mbps/customer, a 12 k$ base budget and two redundant links with bridge-targeted placement.

### 5.1 Tower selection scaling

| Candidates | Demand | Naive seconds | B&B seconds | B&B nodes | Build k$ | Greedy k$ |
|---|---|---|---|---|---|---|
| 8 | 44 | 0.0009 | 0.000380 | 22 | 67.26 | 67.26 |
| 12 | 60 | 0.0070 | 0.000599 | 38 | 76.61 | 84.72 |
| 16 | 57 | 0.0876 | 0.001002 | 85 | 77.4 | 91.16 |
| 20 | 60 | 1.3966 | 0.004113 | 456 | 80.93 | 110.24 |
| 24 | 60 | 17.9656 | 0.007221 | 676 | 77.31 | 85.41 |
| 28 | 60 | 20.0005 (timeout) | 0.006204 | 572 | 74.14 | 96.24 |


Solvers at one size use identical input. Across sizes, the retained demand universe can change; this is a scaling experiment on the generator, not a fixed-universe study. Timings depend on the machine. A timed-out incumbent is not an optimum; greedy optimality gaps are known only when B&B completes.

### 5.2 Service accounting

| Seed | Requested Mbps | Unreachable Mbps | Fixed assignment Mbps | Combined Mbps | Served |
|---|---|---|---|---|---|
| 0 | 3315 | 0 | 2510 | 2510 | 75.7% |
| 1 | 3675 | 100 | 1900 | 1900 | 51.7% |
| 2 | 2980 | 250 | 2495 | 2495 | 83.7% |
| 3 | 3085 | 130 | 2835 | 2955 | 95.8% |
| 4 | 3105 | 55 | 2520 | 2520 | 81.2% |
| 5 | 3040 | 295 | 2745 | 2745 | 90.3% |


The default 3,315 requested Mbps partitions into 0 unreachable, 600 access-capacity shortfall, 205 additional backbone shortfall and 2,510 delivered. The previous 92% divided only by 2,715 access-accepted Mbps. The corrected headline is 75.7%, displayed as 76%.

Seed 3 has 130 Mbps outside candidate coverage. The combined flow delivers all remaining 2,955 Mbps, versus 2,835 under fixed assignment, with identical infrastructure and exchange.

### 5.3 Routing comparison

For 40 random pairs with seed 11, Dijkstra uses 12,013 heap pops and `A*` uses 3,561, a 70.4% reduction. Distances agree. The count excludes `A*`'s O(E) scale-preparation scan; fewer heap pops alone do not establish a runtime speedup for every query.

## 6 Validation and limitations

The suite contains 271 collected cases. Stages 8 and 9 add brute-force oracles over every permutation and every colouring, published chromatic numbers, and approximation bounds asserted rather than cited; each new module was mutation-tested by injecting deliberate bugs one at a time. Algorithms are checked against NetworkX, exhaustive subsets and independently built flow networks. Regressions cover seed 3, the exchange access limit, conservation, overlapping coverage, minimum-cut equality and mixed distance models. Dashboard checks cover accounting, saved parameters, small graphs, empty demand and timeout language. Export checks cover wrapped lists, numbering restarts and escaped table headers.

A bounded 1,000 m live OSM fetch was attempted, but the environment proxy refused the geocoding connection. Live fetching remains unverified here. Offline mocks and graph-conversion tests pass. The spatial radius does not guarantee a wall-clock response time. Offline tests cover request arguments, graph flattening and controlled errors. External geocoding and Overpass availability remain separate from offline algorithm correctness.

- Tower selection minimises build cost, not total cost per delivered customer. Equipment, topology and exchange are staged choices.
- Project cost includes construction and equipment; backbone cable is reported in metres without a trenching price model. Stage 7 does price cable, at `CABLE_COST_PER_KM`, but only to compare recovery actions against each other - it is not added to the project total.
- Radio propagation, real demand, physical cable diversity, upstream contracts and fairness are outside the model.
- Whole-customer assignment needs a different formulation: integral Mbps flow can still split a demand cluster across towers. Preferences among tied solutions no longer do - `min_cost_flow` prices coverage arcs by road distance and breaks those ties toward the nearer tower, measured by E5 at 81,158 +/- 55,330 customer-metres shorter at identical service.

## 7 Contributions and reproduction

The original module split assigns road data, tower selection and equipment to Person A; backbone, flow, routing and dashboard to Person B. Both own theory, benchmarks and reporting. The written data contract remains the integration reference.

```text
python -m venv venv
venv\Scripts\activate
pip install -r requirements-dev.txt
python planner.py
streamlit run app.py
python -m pytest -q -p no:cacheprovider tests
python bench.py
python tools/measure_results.py
npm ci
npm run report
python tools/make_pdf.py
```

Select the synthetic grid for an offline demo. The Node lockfile pins document dependencies. Word and PDF exports use this Markdown source. Historical mutation-testing claims are not used as current validation evidence without a retained runner.

## References

1. R. M. Karp (1972). Reducibility Among Combinatorial Problems. Complexity of Computer Computations.
2. V. Chvatal (1979). A Greedy Heuristic for the Set-Covering Problem. Mathematics of Operations Research 4(3).
3. R. J. Fowler, M. S. Paterson and S. L. Tanimoto (1981). Optimal packing and covering in the plane are NP-complete. Information Processing Letters 12(3).
4. T. M. Chan, E. Grant, J. Koenemann and M. Sharpe (2012). Weighted Capacitated, Priority, and Geometric Set Cover via Improved Quasi-Uniform Sampling. SODA. https://doi.org/10.1137/1.9781611973099.125
5. J. Edmonds and R. M. Karp (1972). Theoretical Improvements in Algorithmic Efficiency for Network Flow Problems. Journal of the ACM 19(2).
6. P. E. Hart, N. J. Nilsson and B. Raphael (1968). A Formal Basis for the Heuristic Determination of Minimum Cost Paths. IEEE Transactions on Systems Science and Cybernetics 4(2).
7. OSMnx distance.add_edge_lengths documentation. https://osmnx.readthedocs.io/en/stable/user-reference.html
