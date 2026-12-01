# ISP Network Planner Technical Report

**Purpose:** Learn the project from first principles, understand its implementation, and prepare for a technical viva.

**Course context:** Design and Analysis of Algorithms (DAA).

**Implementation described:** The Python application, shared interface, tests, benchmark data and report tools in this directory. The explanations follow the current code, including combined customer assignment and backbone delivery.

## Contents

1. [Project overview](#1-project-overview)
2. [Networking fundamentals](#2-networking-fundamentals)
3. [Inputs outputs and assumptions](#3-inputs-outputs-and-assumptions)
4. [Architecture and data structures](#4-architecture-and-data-structures)
5. [Algorithms by stage](#5-algorithms-by-stage)
6. [Complexity and correctness](#6-complexity-and-correctness)
7. [Core implementation walkthrough](#7-core-implementation-walkthrough)
8. [Dashboard and supporting tools walkthrough](#8-dashboard-and-supporting-tools-walkthrough)
9. [End-to-end worked example](#9-end-to-end-worked-example)
10. [Results and validation](#10-results-and-validation)
11. [Running and troubleshooting](#11-running-and-troubleshooting)
12. [Theory limitations and future work](#12-theory-limitations-and-future-work)
13. [Glossary](#13-glossary)
14. [Viva questions and short answers](#14-viva-questions-and-short-answers)
15. [References and suggested reading order](#15-references-and-suggested-reading-order)

**How to read this report:** Start with Sections 1–5 for the problem and algorithm ideas. Read Sections 7–8 with the source open to follow the code. Use Sections 9–10 to interpret actual results, then revise Section 14 before a viva. Small teaching examples are labelled separately from stored measurements.

## 1 Project overview

An Internet Service Provider (ISP) entering a service area must decide where to build towers, what equipment to buy, how to connect the towers, and how much customer traffic the resulting network can deliver. These decisions interact: cheap coverage may concentrate customers at an overloaded tower, while an inexpensive cable tree can create a bandwidth bottleneck.

This project turns those decisions into a sequence of algorithmic problems. Its purpose is to demonstrate algorithms from the DAA syllabus through a working planning application. It is a simplified engineering model rather than a complete commercial radio-network design system.

The main outputs are:

- A selected set of tower sites and its build cost.
- Equipment purchases, capacity and spend for each selected tower.
- A backbone, its total estimated cable length, redundant links and bridges.
- An exchange location, maximum delivered bandwidth and a minimum cut.
- A shortest road route between a selected tower and demand point.
- Comparisons between exact and greedy tower selection, and between Dijkstra and `A*`.

The headline optimisation is minimum-cost set cover. Backtracking with branch and bound can establish the cheapest build set at the demonstrated sizes; greedy gives a fast approximation. Later stages demonstrate dynamic programming, minimum spanning trees, graph traversal, shortest paths and maximum flow.

**A useful explanation in a viva:** “We model ISP planning as several connected optimisation stages. Each stage has a defined objective. We compare algorithms and measure the effect of decisions on cost and delivered bandwidth.”

## 2 Networking fundamentals

| Term | Meaning in this project | Why it matters |
|---|---|---|
| ISP | Organisation supplying internet connectivity | The hypothetical customer for the planning tool |
| Tower/site | A selected installation location on a road-graph node | Has build cost, tier, coverage and purchased equipment |
| Demand point | A cluster of customers at one graph node | Its weight is a customer count, not already Mbps |
| Coverage | A customer lies within a tower's tier-specific radius | Determines which assignments are geometrically possible |
| Capacity | The Mbps limit provided by purchased equipment | A covered customer can still lack usable bandwidth |
| Access | Delivery from a tower to local customers | Constrained by a tower's access capacity |
| Backbone/backhaul | Links carrying traffic between towers | Connect customers to upstream connectivity |
| Exchange | The built tower where upstream traffic enters | Its position affects how much traffic must cross the backbone |
| Relay/transit | Traffic passing through a tower toward another tower | Competes with local traffic under the model's non-exchange node limit |
| Bottleneck | A constraint limiting total deliverable traffic | Identified through maximum flow and minimum cut |
| Redundancy | Extra links beyond the spanning tree | Can provide alternative logical paths |
| Bridge | A link whose removal disconnects its component | Represents a logical single point of failure |

### Coverage and service are different

A tower may cover 100 customers geographically but have insufficient equipment or backhaul to serve all their requested traffic. Therefore, geometric coverage percentage and bandwidth served percentage answer different questions.

Likewise, a demand point is a cluster: 60 demand points does not mean 60 individual customers. If a point has weight 10 and the setting is 5 Mbps/customer, it requests `10 × 5 = 50 Mbps`.

### Distance and bandwidth are different edge quantities

Road edges have **length in metres**. Shortest paths and MST selection minimise distance. Flow-network arcs have **capacity in Mbps**. Maximum flow maximises traffic. A short link is not automatically a high-capacity link: the implementation assigns backbone capacity from endpoint equipment, not from distance.

## 3 Inputs outputs and assumptions

### 3.1 Road-network choices

**Synthetic grid:** `synthetic_graph()` creates a default 25 × 25 grid with 150 m nominal spacing, coordinate jitter and randomly omitted neighbouring links. It has 625 nodes and, for graph seed 0, 1,110 edges. Euclidean endpoint distances become road-edge lengths. Approximate latitude/longitude values place the display near Pune.

**OpenStreetMap (OSM):** `osm_graph()` geocodes a place through OSMnx, fetches a spatially bounded driving network with `graph_from_address`, projects coordinates into metres and converts the result to a simple undirected graph. It does not automatically download a full city administrative boundary. The selected distance is passed to OSMnx's bounding-area download; it is not a timeout or an exact radio-service disc. See [OSMnx's user reference](https://osmnx.readthedocs.io/en/stable/user-reference.html).

Both modes then use the largest connected component. The discarded quantity is a **component count**. Demand is sampled after this step, so the “requested demand” denominator refers to the chosen component, not all people or roads in Pune.

**Important scope:** Only the roads can be real OSM data. Customer locations, weights, tower candidates, tiers and build costs are generated in both modes. There is currently no customer-dataset import workflow.

### 3.2 Demand and candidate generation

`make_instance()` samples graph nodes without replacement separately for demand and candidate lists. A node can consequently appear in both lists. Each demand point receives an integer weight from 1 to 20. Candidates near the graph's geometric centre can receive a high tier; all others receive a mid tier. Costs vary around a tier baseline by a random multiplier from 0.8 to 1.2 and are rounded to two decimals.

The generator removes demand that no candidate can cover, remaps the coverage bits, and returns `dropped` accounting. This makes the retained set-cover instance feasible without disguising unreachable demand in the citywide metrics.

### 3.3 Calibrated constants

Source: [interface.py](interface.py).

| Constant | Current value | Interpretation |
|---|---|---|
| `RADIUS` | mid: 800 m; high: 1,800 m | Circular coverage radius |
| `BASE_COST` | mid: 10 k$; high: 28 k$ | Build-cost baseline before random variation |
| `OPTIONS` | `(2,100)`, `(4,250)`, `(7,500)`, `(10,800)` | Equipment `(cost k$, capacity Mbps)` pairs |
| `TIER_BONUS` | mid: 0; high: 6 k$ | Extra equipment allowance for a high-tier tower |
| `HEADROOM` | 2.0 | Target capacity as a multiple of provisional local load |
| `LAT0`, `LON0` | 18.5204, 73.8567 | Display anchor for synthetic coordinates |

Each equipment option is available at most once **per tower**. The same catalogue can be purchased independently at another tower. Headroom is a sizing heuristic; it does not reserve guaranteed relay capacity or prove that all demand will be served.

`k$` is the model's cost unit of thousands of dollars. Costs are illustrative, not a quotation for building a real network. “Project cost” adds tower build cost and equipment spend; it does not price trenching or cable.

## 4 Architecture and data structures

### 4.1 Modules and responsibilities

| File or folder | Responsibility |
|---|---|
| [planner.py](planner.py) | Hand-written graph, cover, equipment, assignment, flow and routing algorithms |
| [interface.py](interface.py) | Shared dictionary types and calibrated constants |
| [resilience.py](resilience.py) | Stage 7: disruptions, recovery actions, greedy and exact strategies, independent plan auditor |
| [spectral.py](spectral.py) | Laplacian spectrum: cyclic Jacobi eigensolver, algebraic connectivity, Fiedler cut |
| [spectrum.py](spectrum.py) | Stage 8: interference graph, first-fit, DSATUR, clique lower bound, exact colouring, colouring auditor |
| [dispatch.py](dispatch.py) | Stage 9: crew routing - nearest neighbour, 2-opt, MST doubling, Held-Karp, travelling repairman |
| [experiments.py](experiments.py) | Paired experiments E1-E9 with Student-t 95% confidence intervals |
| [app.py](app.py) | Streamlit controls, orchestration, state, tables and Folium visualisation |
| [bench.py](bench.py) | Stage-1 benchmark CLI and shared chart/table functions |
| [tools/measure_results.py](tools/measure_results.py) | Reproduce network-service and routing comparisons |
| [tests/](tests/) | Algorithm, dashboard, regression and report-tool tests |
| [conftest.py](conftest.py) | Test discovery context and workspace scratch-directory fixture |
| [docs/report.md](docs/report.md) | Existing concise submission report source |
| [docs/np-hardness.md](docs/np-hardness.md) | Longer set-cover theory discussion |
| [tools/md2html.py](tools/md2html.py), [tools/md2docx.js](tools/md2docx.js) | Convert the report's Markdown subset to HTML or Word |
| [tools/make_pdf.py](tools/make_pdf.py), [tools/export_word_pdf.ps1](tools/export_word_pdf.ps1) | PDF export and Windows Word fallback |
| `bench/` | Stored CSV, Markdown, PNG and JSON measurement artifacts |
| `requirements.txt`, `requirements-dev.txt` | Runtime dependencies and testing dependency |
| `package.json`, `package-lock.json` | Node-based report generation and its locked dependencies |

NetworkX is the graph container in normal planning. Its built-in algorithms act as test oracles; the console demonstration also makes one reference Dijkstra call. The planner does not delegate its cover, knapsack, MST, flow or routing implementation to NetworkX.

### 4.2 Execution pipeline

```mermaid
flowchart TD
    A[Road source] --> B[BFS and largest component]
    B --> C[Demand and candidates with coverage masks]
    C --> D[Exact and greedy set cover]
    D --> E[Use exact solver's feasible incumbent]
    E --> F[Nearest-tower provisional loads]
    F --> G[Per-tower knapsack purchases]
    G --> H[Capacity-only assignment baseline]
    E --> I[Road-distance matrix and MST]
    I --> J[Redundant links and bridge detection]
    H --> K[Exchange placement weights]
    J --> K
    K --> L[Joint customer assignment and backbone flow]
    L --> M[Service accounting and minimum cut]
    J --> S[Laplacian spectrum: lambda-2 and the Fiedler cut]
    E --> T[Stage 8: interference graph and channel colouring]
    M --> R[Stage 7: disruption, then greedy and exact recovery]
    R --> U[Stage 9: crew round, shortest tour vs least downtime]
    I --> U
    M --> N[Dashboard and road-route queries]
    S --> N
    T --> N
    R --> N
    U --> N
```

Dijkstra is defined before backbone code because the latter needs it to build the road-distance matrix. File order therefore differs from the numbered planning stages. Dashboard sections also place the route visualisation before some backbone tables.

### 4.3 Shared records and index meanings

Illustrative record shapes:

```python
Demand = {"node": 42, "w": 10}
Candidate = {"node": 18, "tier": "mid", "cost": 9.75, "mask": 0b1010}
DeliveryResult = {
    "delivered_mbps": 50,
    "tower_load_mbps": [50],
    "customer_delivered_mbps": [50],
    "cut": [(('customer', 0), 'SINK', 50)],
}
```

These are dictionary shapes, not class constructors. `TypedDict` provides a static description; it does not enforce types or field validity at runtime.

There are three different identifiers to keep separate:

| Identifier | Example | Meaning |
|---|---|---|
| Road node ID | `C[s]["node"]` | A node in the original road graph |
| Candidate index | `s` in `sites` | Position in the complete candidate list `C` |
| Built-tower index | `k` in `enumerate(sites)` | Position within the selected subset; displayed as `Tk` |

For example, if `sites = [2, 5]`, then tower `T0` is candidate `C[2]`, not road node 0. Capacities, flow loads and backbone endpoints use built-tower indices.

### 4.4 Coverage bitmasks

One bit represents one retained demand point. Bit `j` is set if the candidate covers `D[j]`. Bit 0 appears at the right when written in binary.

**Teaching example:** For weights `[5, 10, 3, 2]`, mask `0b1010` covers demand indices 1 and 3, for a total customer weight of `10 + 2 = 12`.

| Operation | Python expression | Meaning |
|---|---|---|
| Full retained universe | `(1 << len(D)) - 1` | All demand bits set |
| Union | `a \| b` | Covered by either candidate |
| Newly covered | `candidate_mask & uncovered` | Gain from selecting a candidate now |
| Remove covered bits | `uncovered &= ~candidate_mask` | Update remaining demand |
| Lowest set bit | `mask & -mask` | Isolate one covered demand index |

Python integers can hold more bits than a fixed 32-bit or 64-bit word. However, `wmask()` still visits each set bit to add its weight. Bitwise intersection is compact; weighted addition is not automatically a 64-point parallel sum.

### 4.5 Other central structures

- **Road graph:** adjacency dictionaries, node attributes and `length` edge attributes.
- **BFS queue:** `collections.deque` supports efficient insertion and removal at opposite ends.
- **Priority queue:** `heapq` stores tentative shortest-path entries. Old entries can remain after an improvement.
- **DP table:** `dp[i][b]` stores the best equipment capacity for a prefix of options and budget `b`.
- **Metric closure:** `dm[i][j]` is shortest road distance between built towers, not direct Euclidean separation.
- **Union-find arrays:** `parent` represents component forests; `rank` guides merges.
- **Bridge traversal state:** discovery times `disc`, low-link values `low`, and an explicit DFS stack.
- **Capacity/residual graph:** nested dictionaries map directed arcs to remaining Mbps. Tuple tags keep transit, access and customer nodes distinct.

## 5 Algorithms by stage

Notation used below: `V,E` are road nodes and edges; `m` is the number of candidates; `n` is retained demand points; `k` is built towers; `L` is backbone links; `q` is equipment options; `B` is equipment allowance; `Vf,Ef` are vertices and arcs in a flow network. Demand weight `w[j]` counts customers, while `b` denotes Mbps per customer.

### 5.1 BFS connectivity

**Problem:** Find road components so later stages are not asked to connect unreachable road fragments.

Breadth-first search (BFS) starts from an unvisited node, discovers its neighbours using a queue, and continues until no reachable node remains. Repeating from the next unvisited node produces the complete component partition. Each node is marked when enqueued, avoiding duplicate work.

```text
for each road node not yet seen:
    start a new component and queue
    while queue is nonempty:
        remove its front node
        enqueue every unseen neighbour and mark it seen
```

Every node reachable from the start will eventually be discovered, and the traversal cannot cross a missing connection. This justifies the component partition. The code keeps the largest component; it does not add roads to connect separate components. Time is `O(V+E)`, and traversal storage is `O(V)`.

### 5.2 Weighted greedy set cover

**Problem:** Select towers of low total build cost whose coverage union contains every retained demand point.

The score for a candidate is:

```text
score = newly covered customer weight / candidate build cost
```

Select the greatest score, remove its covered demand from the uncovered mask, and repeat. The score changes after every choice, so candidates must be rescored. Already-selected candidates gain nothing and cannot be chosen again under positive costs.

**Teaching example showing a greedy gap:** Four unit-weight demands have candidates A=`0111`, cost 2; B=`1111`, cost 3; C=`1000`, cost 2. Greedy first chooses A because `3/2 > 4/3`. For the last point it chooses C because `1/2 > 1/3`. It spends 4, whereas B alone costs 3. Local gain does not establish the global optimum.

The algorithm is fast, but it may pay for overlapping coverage that an exact method would avoid. A simple bound for this implementation is `O(m²n)` weighted bit visits. Its integer-weight approximation guarantee is discussed in Section 12.

### 5.3 Naive backtracking and branch and bound

Backtracking explores two decisions per candidate: include it or exclude it. A complete cover is a feasible solution; the cheapest feasible solution becomes the incumbent. Naive search can visit exponentially many states even when the answer is easy to describe.

Branch and bound keeps the same search idea and discards branches that cannot improve the best known answer:

1. **Warm start:** initialise the incumbent with greedy's feasible answer.
2. **Cost bound:** stop if the current cost already reaches the incumbent.
3. **Feasibility bound:** stop if the current coverage plus all remaining masks cannot cover the universe.
4. **Additional cost bound:** stop if current cost plus a safe estimate of remaining cost reaches the incumbent.

For the last rule, let `rho` be the smallest cost per newly covered weight among remaining candidates and `W` the uncovered weight. Every candidate costs at least `rho` times its contribution, so any completion costs at least `rho × W`. Overlap cannot make the necessary spend smaller than this bound.

```text
search(index, covered, cost, chosen):
    enforce time limit
    if covered is full: improve incumbent and return
    if no candidates remain: return
    if pruning enabled and a safe bound fails: return
    explore inclusion, if it has useful coverage when pruning
    explore exclusion
```

Exhausting the search establishes optimality. Hitting the time limit establishes only a best feasible result if one has been found. The code reports these separately through `found`, `timed_out` and `optimal`. `prune=False` is used to demonstrate exponential growth, not as the normal dashboard solver.

### 5.4 Equipment selection using 0/1 knapsack

Each equipment option has a cost and capacity. “0/1” means buy it once or do not buy it at a particular tower. Dynamic programming avoids recomputing overlapping subproblems.

```text
dp[i][budget] = max(
    dp[i-1][budget],
    option_capacity + dp[i-1][budget-option_cost]  # if affordable
)
```

Only the previous option row is used, preventing repeated purchase of the same option. The implementation retains all rows so it can reconstruct purchases by walking backward through changed DP values.

**Teaching example:** Using only `(2,100)` and `(4,250)`:

| Options allowed | Budget 0 | Budget 2 | Budget 4 | Budget 6 |
|---|---|---|---|---|
| None | 0 | 0 | 0 | 0 |
| First option | 0 | 100 | 100 | 100 |
| Both options | 0 | 100 | 250 | 350 |

A target of 300 Mbps requires both items and costs 6 k$. With the full catalogue and budget 12, maximum capacity is 900 Mbps from the 2 k$ and 10 k$ options. A target of 500 Mbps instead needs only the 7 k$ option. The implementation finds the cheapest budget level meeting the target, then reconstructs its maximum-capacity package.

The per-tower target is `HEADROOM × provisional local demand`. Time and table space are `O(qB)` per tower. This numeric-budget dependence is pseudo-polynomial in the general knapsack problem.

### 5.5 Three forms of customer assignment

| Method | Accounts for coverage | Accounts for equipment | Accounts for backbone | Role |
|---|---|---|---|---|
| Nearest covering tower | Yes | No | No | Provisional loads for buying equipment |
| Capacity-only max flow | Yes | Yes | No | Access upper bound and exchange weights |
| Joint assignment and delivery | Yes | Yes | Yes | Final delivered-throughput result |

The nearest rule sends a cluster to its closest eligible tower. It is deterministic for the generated instance but can overload purchased equipment. It remains useful as a bootstrap because equipment must be sized before capacity-aware assignment can run.

Capacity-only assignment constructs `SRC -> demand -> eligible tower -> SINK`. Source-to-demand arcs have capacity `w[j] × b`; tower-to-sink arcs have equipment capacity. A maximum flow distributes Mbps across eligible towers without exceeding these limits. It does not prove that the backbone can transport those Mbps.

These approaches address the circular dependency between load and equipment through a staged heuristic. Buying a different equipment mix after reassignment is not part of the final flow optimisation.

### 5.6 Road distances and the metric closure

The tower backbone is not built directly from the original road adjacency list. First, Dijkstra runs from each selected tower to all road nodes. Looking up the other tower nodes produces a complete matrix of pairwise shortest road distances, called the metric closure.

An edge in this closure is a logical connection that may span many original road edges. This is why an MST on tower distances differs from an MST on every road intersection. The road component must be connected for all tower pairs to have finite distances.

The matrix costs `k` single-source shortest-path runs plus `O(k²)` lookups. A single-target heuristic offers no obvious benefit when all tower destinations must be reached from each source.

### 5.7 Prim MST

Prim starts at one tower and repeatedly adds the cheapest connection from the growing tree to a tower outside it. Arrays store whether a tower is already inside, its best connection cost, and its parent.

The correctness argument is the cut property: a minimum-weight edge crossing the current tree/outside partition can be part of an MST. Repeating this safe choice builds a minimum spanning tree.

For the dense `k × k` matrix, scanning arrays costs `O(k²)` and uses `O(k)` additional storage. This is a sensible choice for the current closure; a heap does not help this dense implementation.

**Teaching example:** Tower distances are A–B=2, B–C=3 and A–C=5. Prim selects A–B, then B–C, for total 5. It needs `k-1 = 2` edges.

### 5.8 Kruskal MST and union-find

Kruskal sorts all candidate links by length. It accepts a link only when its endpoints are currently in different components. Union-find implements that cycle check efficiently.

`find(x)` returns a component representative. Path compression makes visited nodes point to the root. `union(a,b)` merges roots using rank and returns false if they were already connected. Its amortised cost over many operations is described by the inverse Ackermann function, effectively tiny for these inputs.

On the same three-tower example, Kruskal accepts lengths 2 and 3 and rejects the cycle-forming length 5. Prim and Kruskal have the same optimal total weight; tied weights can permit different trees. The implementation's closure has `O(k²)` edges, giving `O(k² log k)` sorting time and `O(k²)` storage.

The dashboard currently calls the default Prim branch. Kruskal is available through the `mst="kruskal"` argument and is demonstrated in tests; there is no MST algorithm selector in the sidebar.

### 5.9 Tarjan bridge detection and redundant links

An MST alone is a tree, so every link is a bridge. Extra links create cycles and may remove those single points of failure.

Tarjan's DFS assigns each vertex a discovery time `disc`. A low-link value records the earliest discovery reachable from its subtree using tree edges and a back edge. For a DFS tree edge from parent `u` to child `v`, the bridge condition is:

```text
low[v] > disc[u]
```

This means the child's subtree has no alternative connection back to the parent or an ancestor. The implementation uses an explicit stack and edge IDs, so long chains avoid recursion overflow and parallel links are treated correctly. Time and space are `O(k+L)`.

**Teaching example:** A–B–C is a path, so both links are bridges. Adding A–C forms a cycle, leaving no bridge. This establishes alternative logical paths, not necessarily physically separate road trenches.

The `cheapest` redundancy strategy takes the shortest non-tree links. The `bridges` strategy chooses the cheapest remaining link that removes at least one bridge, recomputing bridges as it considers changes. It falls back to cheapest once no bridge needs removal. It is a heuristic for useful redundancy, not an optimiser for every resilience or throughput objective.

### 5.10 Exchange placement

The exchange must occupy a built tower. Enumerating the `k` choices is practical:

| Rule | Quantity minimised | Interpretation |
|---|---|---|
| `median` | `sum(dm[i][j] × load[j])` | Load-weighted distance from candidate exchange `i` |
| `center` | `max(dm[i])` | Worst road distance to another tower |
| `centroid` | Squared Euclidean distance to the average tower coordinates | Geometric baseline that ignores road distances |

Median and center examine matrix rows in `O(k²)`; centroid is `O(k)` once coordinates are available. The dashboard supplies **capacity-only assignment loads** as median weights and keeps the chosen exchange fixed for final delivery. Choosing a distance-optimal exchange is not a proof that it maximises bandwidth. Road distance also remains a proxy, not a measured latency.

### 5.11 Edmonds-Karp maximum flow and minimum cut

Maximum flow asks how much traffic can go from a source to a sink while respecting arc capacities and flow conservation at intermediate nodes.

Edmonds-Karp repeatedly uses BFS to find an augmenting path in the residual network. It adds the smallest residual capacity along that path, subtracts it from forward residuals, and adds it to reverse residuals. Reverse arcs allow an earlier choice to be undone, making room for a better allocation.

```text
flow = 0
while BFS finds a positive-residual source-to-sink path:
    amount = smallest residual capacity on the path
    subtract amount on forward arcs
    add amount on reverse arcs
    flow += amount
```

When no augmenting path remains, residual reachability from the source defines a cut. Original positive-capacity arcs leaving that reachable set form a minimum cut. Its capacity equals maximum flow, providing a useful correctness check. The bound is `O(Vf × Ef²)` time and `O(Vf+Ef)` storage; see the [NetworkX Edmonds-Karp reference](https://networkx.org/documentation/stable/reference/algorithms/generated/networkx.algorithms.flow.edmonds_karp.html) for the standard algorithm's bound.

This is the BFS-specific version of Ford–Fulkerson. Calling it Edmonds-Karp explains the polynomial bound precisely. The two flow applications below reuse this one implementation.

### 5.12 Joint assignment and backbone delivery

The final network preserves each demand point instead of freezing the capacity-only tower totals. Its paths have the following structure:

```mermaid
flowchart LR
    EX[EX upstream] --> OUT0[Exchange out]
    OUT0 --> IN1[Tower in]
    IN1 -->|Equipment limit| OUT1[Tower out]
    OUT1 -->|Access limit| A1[Tower access]
    A1 -->|Eligible coverage| D[Demand point]
    D -->|Requested Mbps| S[SINK]
    OUT0 -->|Exchange access limit| A0[Exchange access]
    A0 --> D
    OUT1 --> NEXT[Other tower in]
```

Node splitting is necessary because ordinary flow limits arcs rather than vertices. A non-exchange tower's `in -> out` equipment arc limits incoming traffic used for both local delivery and forwarding. A separate `out -> access` arc limits local radio delivery. The exchange receives upstream at `out`, bypassing its transit arc, while its local access still passes through the radio limit.

Backbone capacity is `min(capacity[i], capacity[j])`. Eligible access-to-customer arcs and customer-to-sink arcs are bounded by that customer's requested Mbps. A customer's sink arc prevents double counting across multiple towers.

**Teaching example:** A 500 Mbps cluster can use towers T1 and T2. T2 is nearer, but the only route to T2 passes through a 100 Mbps relay T3. T1 has a direct 1,000 Mbps link from the exchange. Freezing all demand at T2 delivers at most 100 Mbps; allowing reassignment to T1 delivers 500 Mbps. Equipment, links and exchange are unchanged.

Every feasible assignment and routed delivery in this model corresponds to a feasible flow, and each feasible flow respects the model's limits. Maximising flow therefore optimises throughput **for the already chosen infrastructure and exchange**. The model does not choose additional towers or equipment during this solve.

### 5.13 Dijkstra shortest paths

Dijkstra finds shortest road distances when edge lengths are nonnegative. It takes the smallest tentative distance from a min-heap, relaxes outgoing edges, and records a predecessor whenever it finds a shorter route. An entry is stale if its distance is larger than the current best value.

With a destination, the code stops when that node is settled and reconstructs the path backward through predecessors. Without a destination, it computes all reachable distances for the metric closure.

**Teaching example:** S–A=2, A–T=2 and S–T=7. From S, the tentative distance to T is first 7. Settling A improves it to 4. The returned path is S–A–T, not the direct edge.

The greedy settlement is safe because nonnegative edges cannot turn a longer unprocessed route into a shorter route to an already settled vertex. On the simple road graph the usual bound is `O((V+E) log V)`.

### 5.14 Scaled A-star routing

`A*` prioritises `f(v) = g(v) + h(v)`: distance travelled plus a lower bound on distance remaining. Dijkstra is the special case `h(v)=0`.

This implementation uses Euclidean distance to the target multiplied by a graph-specific scale:

```text
alpha <= min(1, length(u,v) / Euclidean(u,v)) over edges with separated endpoints
h(v) = alpha × Euclidean(v,target)
```

The code also applies a small safety factor `1 - 1e-12`. If no useful ratio exists, it uses zero. The triangle inequality gives `h(u) <= length(u,v) + h(v)`, the consistency condition needed to settle nodes without reopening them.

**Why scaling matters:** OSMnx initially calculates great-circle edge lengths, while projected x/y positions use a different distance model. An unscaled planar heuristic can slightly overestimate the remaining stored edge cost. See [OSMnx edge-length documentation](https://osmnx.readthedocs.io/en/stable/user-reference.html#osmnx.distance.add_edge_lengths).

**Teaching example:** Nodes have x-coordinates S=0, A=1, T=2. Stored lengths are S–A=1, A–T=0.1 and S–T=1.5. Unscaled `h(A)=1` makes the route through A appear to cost 2, so early goal settlement can return 1.5 instead of 1.1. A scale near 0.1 restores the lower bound, allowing the 1.1 route to win. The unequal units in this example deliberately model a heuristic/edge-weight mismatch.

`heuristic_scale()` scans the graph each query, avoiding a stale cached scale after edge changes. This adds `O(E)` preparation while preserving the asymptotic shortest-path bound. A lower bound is not an exact grid-route distance; missing roads and turns usually make the actual route longer.

### 5.15 Channel assignment by graph colouring

Two towers whose coverage overlaps cannot broadcast on the same frequency, so the channel plan is
a proper colouring of the **interference graph**. The graph is built either geometrically
(`dist < R_i + R_j`, the circles meet at all) or by shared customer (`mask_i & mask_j`, the clash
is audible to someone); the second is a subset of the first by construction.

Three colourers run on it. **First-fit** walks the vertices in index order and gives each the
lowest channel no neighbour holds - at most Delta+1 channels, but the order decides everything
else. **DSATUR** instead always takes the vertex with the most distinctly-coloured neighbours,
which is the one closest to running out of options. **Exact colouring** backtracks for a proper
k-colouring, trying k upward from the clique lower bound, with vertices ordered by descending
degree and symmetry broken by letting a vertex use only colours 0..(highest used so far)+1 -
without that, every renaming of the same colouring is a separate branch.

The bounds are the interesting part. A clique of mutually-overlapping towers forces one channel
each, so omega <= chi; DSATUR produces an actual colouring, so chi <= DSATUR. When the two meet
the greedy answer is **certified optimal with no search performed**, and E7 found that happens on
20 plans out of 20. Brooks' theorem tightens the upper end: chi <= Delta unless a component is
complete or an odd cycle.

Two results are pinned as regression tests because they are easy to assume wrongly: DSATUR does
not dominate first-fit, and DSATUR is not optimal in general. An earlier version of the test
suite asserted the stronger claim and passed while being wrong.

An independent `verify_colouring` re-derives the conflicts from the graph and the colouring alone,
the same discipline as stage 7's recovery auditor - a wrong colouring still looks like a
colouring.

### 5.16 Crew routing under two different objectives

The crew round is a travelling salesman instance over the road-distance closure stage 3 already
built. Four solvers: nearest neighbour (O(n^2), no guarantee), 2-opt (reverse a segment whenever
that shortens the closed tour, leaving a 2-optimal tour), MST doubling, and Held-Karp.

**MST doubling** is the only one with a proof. A preorder depth-first walk of the minimum spanning
tree is the doubled-MST Eulerian circuit with repeat visits shortcut away, so the tour costs at
most twice the MST, which in turn costs at most the optimal tour - deleting one edge from the
optimal tour leaves a spanning tree. Shortcutting is only legal under the triangle inequality,
which holds here because the matrix holds shortest *road* distances; a test asserts it rather than
assuming it. A breadth-first walk of the same tree has no such proof, and a test distinguishes the
two because on small instances the breadth-first tour usually still lands under 2x and the bound
check alone cannot tell them apart.

**Held-Karp** solves the tour exactly by dynamic programming over subsets: dp[mask][i] is the best
route serving the depot plus `mask` and standing at i, in O(2^n n^2) time and O(2^n n) space.

The second objective is the point of the stage. Distance is what a dispatcher asks for; what
customers feel is how long *they* were offline, so weighting each stop's restoration time by the
customers waiting gives the **travelling repairman** problem. It fits the same recurrence for a
reason worth stating: the extra cost of one more leg is (drive + on-site hours) x (weight still
waiting), and the weight still waiting is determined by the set already served - the DP's mask. So
elapsed time never enters the state.

Over 20 plans the two optima never once chose the same tour, and the distance-optimal tour cost
15.0% +/- 7.3 more customer-downtime, bought with 3.795 km +/- 1.231 less driving.

Both exact solvers raise above `MAX_EXACT_STOPS` rather than truncating the stop list. That is not
defensiveness for its own sake: `resilience._exact` shipped exactly that bug - it took the first
`max_actions` of a price-sorted list and reported the answer as exhaustive, which made the exact
strategy lose to greedy.

## 6 Complexity and correctness

The table counts ordinary arithmetic and graph operations. Python arbitrary-size masks introduce bit-width costs, so the cover bounds should not be read as fixed-word timing formulas. Space excludes the original input graph unless stated.

| Operation | Time | Additional working space |
|---|---|---|
| BFS components | `O(V+E)` | `O(V)` |
| Instance generation | `O(V log V + mn)` in the basic coordinate/bit model | Demand/candidates plus coverage masks and sorting storage |
| Weighted greedy cover | `O(m²n)` weighted bit visits | `O(m+n)` records/weights, plus masks |
| Exact cover | Exponential subset tree; up to `O(mn)` bound work per node | `O(m²+n)` for copied recursion lists/ratios, plus masks |
| Knapsack | `O(qB)` per tower | `O(qB)` |
| Eligibility and nearest assignment | `O(nk log k)` worst case, including sorted eligible lists | `O(nk)` |
| Road-distance matrix | `O(k(V+E) log V + k²)` | `O(k²+V+E)` including lazy-heap entries |
| Prim on the matrix | `O(k²)` | `O(k)` beyond the matrix |
| Kruskal on the matrix | `O(k² log k)` | `O(k²)` |
| One bridge analysis | `O(k+L)` | `O(k+L)` |
| Bridge-targeted redundancy | Up to `O(r k²(k+L))` bridge work plus sorting, for `r` rounds | Candidate pool plus bridge-analysis storage |
| Median/center exchange | `O(k²)` | At most `O(k)` temporary values |
| One Edmonds-Karp solve | `O(Vf Ef²)` | `O(Vf+Ef)` |
| Dijkstra or scaled `A*` | `O((V+E) log V)` on the simple road graph | `O(V+E)` with lazy heap |

The eligibility functions' short docstrings describe their pairwise distance work as `O(nk)`. The actual `_covering()` additionally sorts hits, explaining the `log k` factor above. Likewise, branch and bound's `2^m` describes the exponential search shape, not constant-time work at every node.

For the capacity-only flow graph, `Vf = n+k+2` and `Ef = O(nk+n+k)`. For combined delivery, the split, out and access tower nodes give `Vf = O(k+n)` and `Ef = O(L+nk+n+k)`. Coverage construction has its own preprocessing cost.

Theoretical correctness depends on the input contract: positive candidate costs and positive integer demand weights, nonnegative road lengths, valid masks and consistent built-tower indices. The generator provides those conditions. Public helper functions do not comprehensively validate every malformed external record. On disconnected arbitrary inputs, MST helpers can yield a forest; the normal pipeline avoids this by selecting a connected road component first.

No assertion that one observed configuration is faster or more resilient is a universal complexity theorem. Exactness, approximation bounds, runtime measurements and modelling assumptions are different kinds of claim.

## 7 Core implementation walkthrough

This section connects the algorithm ideas to every project-defined function and class in the core planner and shared interface. Read it with [planner.py](planner.py) and [interface.py](interface.py) open. Function names are more durable navigation points than line numbers after future edits.

### 7.1 Shared types

**`Demand(TypedDict)`** describes one customer cluster through `node` and integer customer weight `w`. It is produced by `make_instance()` and consumed by cover, assignment and delivery functions. The position is looked up in `G`; it is not copied into the record.

**`Candidate(TypedDict)`** describes a site using `node`, `tier`, build `cost` and coverage `mask`. `make_instance()` adds the mask after creating the site. Set-cover functions use masks; downstream assignment recalculates eligibility from coordinates and tier radii.

**`DeliveryResult(TypedDict)`** describes final throughput. `delivered_mbps` is a scalar; `tower_load_mbps` is local delivery indexed by built-tower position; `customer_delivered_mbps` follows retained demand order; `cut` contains original network arcs and capacities. Tower load here is not all transit traffic through that tower.

### 7.2 Road creation and connectivity

**`_add_latlon(G)`** mutates graph-node attributes and returns no result. It converts synthetic x/y offsets to approximate geographic positions using the Pune anchor and a cosine longitude correction. `synthetic_graph()` calls it for display; it is not a geographic survey projection for real road data.

**`synthetic_graph(n=25, spacing=150, seed=0)`** returns a NetworkX `Graph`. It uses a local random generator, adds jittered grid nodes, considers each forward horizontal/vertical neighbour once, omits some links, then calculates endpoint lengths. The application calls it without passing the sidebar seed, so the sidebar seed changes demand and candidates, not the synthetic road layout.

**`OsmFetchError(RuntimeError)`** is the domain exception used for failed OSM fetching or conversion. It has no custom methods; its value is distinguishing an expected external-data failure from an ordinary application calculation. The dashboard catches it and displays a controlled error.

**`_flatten_projected(Gp, G0)`** returns a new simple undirected graph from projected and original OSMnx graphs. It copies metric x/y from `Gp`, reads latitude from original `y` and longitude from original `x`, drops self-loops and retains the shortest parallel connection. It deliberately discards road directionality. `osm_graph()` calls it after projection.

**`osm_graph(place, dist=3000, network_type="drive")`** first rejects empty places and invalid distances. It imports OSMnx only when needed, calls the bounded `graph_from_address`, rejects an empty result, projects it and returns the flattened graph. Exceptions within fetching/conversion are wrapped as `OsmFetchError` with context. It is called by the dashboard's cached loader; it does not automatically switch to synthetic data when OSM fails.

**`components(G)`** returns a list of node sets. A global `seen` set prevents repeated BFS discoveries; each new unvisited start creates a separate queue and component. It is used by `largest_component()` and checked directly against NetworkX's component partition in tests.

**`largest_component(G)`** returns `(connected_graph_copy, excluded_component_count)`. It rejects an empty graph, selects the largest set from `components()`, and copies the corresponding subgraph. The copy retains the node/edge attributes needed later. Dashboard, console, benchmark and measurement entry points use it before generating an instance.

### 7.3 Instance and coverage helpers

**`make_instance(G, n_demand, n_cand, seed=0)`** returns `(D, C, dropped)`. It validates sample sizes, computes a central region, samples weighted demand and candidates, assigns tiers/costs, and builds Euclidean coverage masks. If demand is unreachable, it filters `D` and rebuilds masks against the new indices. `dropped` includes requested and excluded counts and customer weights. Most orchestration paths call it once per instance; `benchmark()` calls it per candidate count.

**`wmask(m, w)`** returns the weight represented by mask `m`. It repeatedly isolates the lowest set bit, converts its position using `bit_length()-1`, adds the corresponding weight and clears that bit. Cover scoring, branch bounds and result coverage all reuse it. Valid mask bits must refer to positions present in `w`.

**`coverage_of_requested(r, D, dropped)`** returns geometric coverage percentage against originally requested customer weight. It converts the solver's retained-demand coverage percentage to weight and divides by `dropped["requested_weight"]`. It uses the rounded percentage in the solver result, so partial-coverage results can inherit rounding. In the normal feasible complete-cover path, retained coverage is 100%.

**`_result(name, C, D, chosen, t0, extra=None)`** returns a shared solver result dictionary. It unions chosen masks, sums build costs, sorts selected candidate indices, calculates coverage and records elapsed time from `t0`. An empty demand universe has 100% solver coverage. Optional metadata supplies exact-search fields. This helper does not add equipment cost; that happens in dashboard reporting.

### 7.4 Cover solvers

**`greedy_cover(C, D)`** returns the common solver dictionary with `solver`, `sites`, `cost`, `coverage_pct` and `runtime_s`. It starts from a full uncovered mask and scans all candidates for the highest positive gain/cost. A strict `>` retains the first candidate when scores tie. If no positive gain exists, it returns the partial result rather than looping. The generated nonempty universe is coverable; the exact solver also validates that premise.

**`exact_cover(C, D, time_limit=30.0, prune=True)`** returns the common fields plus `nodes`, `timed_out`, `pruned`, `found`, `optimal` and `warmstart_s`. It orders candidates by cost per covered weight and creates suffix-union masks. An infeasible union returns `found=False`; empty demand returns a zero-cost optimum. Pruned mode obtains a greedy incumbent before starting the search timer. Naive mode starts with infinite incumbent cost.

The nested **`rec(i, cov, cost, chosen)`** captures the search state and mutates the best-known solution. It checks timeout, recognises completed covers, applies bounds in pruned mode, and explores inclusion followed by exclusion. `chosen` contains positions in the reordered arrays; successful solutions are translated back to original candidate indices. On timeout, a shared flag prevents more exploration. Search-node counts include visited states, not just leaf subsets.

The final `optimal` flag is true only when a feasible solution exists and the search did not time out. A `found=False` result can have reported build cost 0 because `sites` is empty; that numeric cost must not be interpreted as a feasible free network. Callers should read the flags.

### 7.5 Equipment functions

**`knapsack(options=OPTIONS, budget=12, target=None)`** returns `(capacity, purchased_options, actual_spend)`. It constructs the two-dimensional DP table. With no target, it uses the full allowed budget column. With a target, it scans budget columns from the cheapest item cost to find the first sufficient capacity; otherwise it retains the full budget. The backward pass compares successive rows to decide which options were selected.

The scan begins above zero so a zero-target relay still gets equipment if affordable. The function assumes an appropriate nonempty catalogue and integer nonnegative cost/budget inputs; it is not a general validator for arbitrary external catalogues.

**`equip_towers(C, sites, demand_mbps, base_budget=12)`** returns parallel lists `(caps, picks, spends)` indexed by built-tower order. For each selected candidate, it adds the tier allowance bonus and calls `knapsack()` with `target = demand_mbps[k] × HEADROOM`. Dashboard and console feed nearest-assignment Mbps here. Different loads and tiers can produce different purchases.

### 7.6 Routing functions

**`dijkstra(G, src, dst=None, stats=None)`** has two return shapes. Without `dst`, it returns `(distance_dictionary, predecessor_dictionary)` over reachable nodes. With `dst`, it returns `(distance, path)` or `(math.inf, [])` if unreachable. The optional mutable `stats` dictionary receives `popped`, counting every heap removal, including stale entries. `road_distance_matrix()` needs the first form; route queries use the second.

The heap contains `(distance, node)` pairs. Distances are updated only on strict improvement. Inputs are the simple graph with comparable integer node IDs supplied by this project, not a general multigraph interface. The function assumes valid nonnegative lengths; the separate `A*` scaling pass performs explicit finite/nonnegative validation.

**`heuristic_scale(G)`** returns a conservative numeric scale. It scans edges, rejects negative/nonfinite lengths or nonfinite endpoint separation, and updates the minimum length/separation ratio for noncoincident endpoints. It caps the scale at one, applies a safety margin and returns zero if there is no useful ratio. `astar()` calls it on every query so mutated weights are reconsidered.

**`astar(G, src, dst, stats=None)`** returns the same destination-specific `(distance, path)` form as Dijkstra. Its heap entries are `(estimated_total, distance_so_far, node)`; `done` records settled vertices. The nested **`h(n)`** reads node coordinates and returns the scaled target distance. Relaxation records `g` and `prev`, while the consistency guarantee supports skipping nodes already in `done`. Optional statistics include `heuristic_scale`, `popped`, `expansions` and `settled`.

### 7.7 Backbone and resilience functions

**`road_distance_matrix(G, tower_nodes)`** returns a dense list-of-lists `dm`. It runs full-source `dijkstra()` for each road node in `tower_nodes` and stores distances to every tower node. Unreachable pairs become infinity. Both the backbone and exchange selection reuse the matrix, avoiding repeated shortest-path work during comparisons.

**`bridges(k, links)`** returns a set of unordered endpoint `frozenset`s. It builds an adjacency structure with a unique edge ID for every input link, skips self-loops, then traverses each component using explicit frames containing node, incoming edge ID and neighbour iterator. On returning from a child, it propagates the child's low-link value and checks the bridge condition. The parent-edge check ignores only the edge used to enter, preserving the effect of a parallel alternative edge.

**`prim(dm)`** returns `(tree_edges, total_length)`. It maintains `in_t`, `key` and `par` arrays, starts at matrix index 0, scans for the next minimum key, and relaxes all outside vertices. Each edge is `(parent_index, child_index, distance)`. Empty input returns an empty tree and zero length. The pipeline expects a connected finite closure.

**`backbone(G, tower_nodes, extra_links=0, strategy="bridges", dm=None, mst="prim")`** returns `(edges, total_length, dm)`. It computes the matrix only if one was not supplied, dispatches to Prim or Kruskal, appends redundant links and totals all selected link distances. Unknown MST names raise `ValueError`. The default dashboard call uses Prim with the selected redundancy strategy.

**`UnionFind`** stores the component structure for Kruskal. Its methods are:

| Method | Inputs and return | Important behaviour |
|---|---|---|
| `__init__(k)` | Component count; no explicit return | Each vertex starts as its own parent with rank 0 |
| `find(x)` | Vertex; returns its root | First finds the root, then compresses the traversed chain |
| `union(a,b)` | Two vertices; returns a Boolean | Returns false for an existing component; otherwise joins roots by rank and decrements `components` |

**`kruskal(dm)`** returns the same shape as `prim()`. It materialises finite upper-triangle candidate links, sorts them, and accepts links for which `UnionFind.union()` succeeds. It stops after `k-1` accepted edges when connected. Tests compare total MST weight, not necessarily the edge identities.

**`choose_exchange(dm, mode="median", load=None, xy=None)`** returns a built-tower index. Median uses supplied loads or unit weights; center minimises row maximum; centroid requires coordinates and minimises squared distance to their mean. It rejects an empty tower set, unknown modes and missing centroid coordinates. The dashboard's comparison table evaluates the three choices but does not run three separate delivery solves in that table.

**`_redundant_links(dm, k, tree_edges, extra_links, strategy)`** returns extra edge tuples. It excludes tree pairs, sorts remaining finite links and either slices the cheapest list or tests links against the current bridge set. In bridge mode, `new_bridges < current_bridges` is a strict set reduction, not just a numeric comparison. It stops when no candidate remains, so actual added links may be fewer than requested. `backbone()` is its caller.

### 7.8 Flow engine and network construction

**`edmonds_karp(cap, s, t, flows=None)`** returns `(maximum_flow_value, cut_arcs)`. `cap` maps each node to its outgoing capacities. The function copies it to `res`, inserts missing source/sink entries and reverse residual arcs, then repeats BFS augmentation. A final BFS finds source-reachable residual nodes; cut arcs are selected from the original capacities. Identical source and sink raises `ValueError`.

If `flows` is provided, the function fills it using `original_capacity - residual_capacity`. For a generic graph with original arcs in both directions between the same two node objects, this is a net-flow quantity rather than an independent nonnegative flow on each direction. The bipartite assignment and current tagged joint-delivery network avoid those original antiparallel pairs on the arcs read for loads. Two physical backbone directions use different `out`/`in` endpoints, so they are not themselves an original reverse-arc pair after node splitting.

**`build_flow_network(tower_caps, edges, demand_mbps, exchange)`** returns a capacity dictionary. It creates `("in",k) -> ("out",k)` equipment arcs, both directions of each logical backbone connection, and fixed tower-demand arcs to `SINK`. `EX` enters the exchange out node with capacity `sum(tower_caps) or 1`.

Its nested **`arc(u,v,c)`** initialises the source dictionary if needed and assigns the arc capacity. It overwrites an existing arc rather than summing duplicates, so callers supply unique backbone pairs. This builder supports the older fixed-assignment comparison and supplies the backbone skeleton for combined delivery, where its fixed-demand arcs have zero capacity.

**`describe_cut(cut)`** returns `(readable_rows, saturated_backbone_pairs, equipment_limited_towers)`. The nested **`name(x)`** formats string nodes unchanged, customer tuples as `Dj` and tower tuples as `Tk.tag`. Classification checks tuple tags so a customer index is not mistaken for a tower index. Equipment classifications distinguish transit and access in the readable rows; the returned tower set combines both for map markers.

### 7.9 Assignment and final delivery functions

**`_covering(G, C, D, sites)`** returns, for each retained demand point, sorted `(Euclidean_distance, built_tower_index)` pairs within coverage radius. Assignment and delivery call it to share eligibility rules. Generation independently uses the same radius formula when creating masks; the assignment methods do not consume candidate masks. Sorting explains the worst-case `O(nk log k)` work.

**`assign_customers(G, C, D, sites)`** returns a dictionary of customer **weights** per built-tower index. It chooses the first hit in each sorted eligibility list and adds the entire cluster weight. Callers multiply by Mbps/customer before buying equipment. Uncovered clusters contribute no load, and capacities are not consulted.

**`assign_customers_flow(G, C, D, sites, caps, mbps)`** returns `(load_mbps_per_tower, unserved_mbps)`. It constructs the source-demand-tower-sink graph, invokes Edmonds-Karp with a `flows` output dictionary, and reads the tower-to-sink flows. Its nested **`arc(u,v,c)`** is a local dictionary insertion helper like the builder's. Empty/isolated demand is handled by the flow engine's source/sink initialisation. This function is an access-only upper bound; its docstring's broad wording about network delivery must be read in that limited context.

**`deliver_customers_flow(G, C, D, sites, caps, edges, exchange, mbps)`** returns `DeliveryResult`. It validates capacity-list length, nonnegative capacities and positive Mbps, returns zero delivery for no selected sites, and validates the exchange index. It obtains a skeleton using zero tower demands, adds local access arcs and customer nodes, then solves the joint graph.

The function reads out-to-access flows for local tower delivery and customer-to-sink flows for delivered demand. Those totals agree with `delivered_mbps`. No-site delivery can report zero without requiring road coordinates; otherwise eligibility requires valid graph-node references. Like the other helpers, this is not comprehensive validation for malformed external types, NaNs or invalid edges.

### 7.10 Benchmark function and console entry point

**`benchmark(G, sizes=(8,12,16,20,24,28), n_demand=60, seed=1, limit=20, naive=True, progress=None)`** returns a list of dictionaries containing candidate count, retained demand count and `bb`, `greedy`, `naive` solver results. The naive entry is `None` when skipped. A supplied progress callback receives completion fraction and the finished candidate count. The CLI overrides the function's seed default with its own default of 0.

**The `if __name__ == "__main__"` block** runs the console demonstration when executing `python planner.py`. It builds the synthetic graph, uses **60 requested demand points and 16 candidates**, solves cover, buys equipment, selects an exchange from access-only loads, runs combined delivery, prints cuts and compares one road path against NetworkX. It is top-level orchestration, not an additional function. Its inputs differ from the dashboard's 20-candidate default, so its results should not be compared as if the instances were identical.

## 8 Dashboard and supporting tools walkthrough

### 8.1 Dashboard execution model

Streamlit reruns [app.py](app.py) on widget interactions. The expensive planning block runs when “Plan network” is clicked. The completed result lives in `st.session_state["r"]`, allowing route selections to rerender the map without buying equipment or solving cover again.

**`load(src, place, osm_dist)`** is decorated with `st.cache_resource`. It selects OSM when `src.startswith("Open")`, otherwise builds the synthetic graph, and returns `largest_component()`'s graph/count pair. The source is part of the cache key and is actively used in the selection; a comment calling it unused is outdated. Cached graphs are shared resources, so downstream code should treat them as read-only.

**`ll(n)`** returns `(latitude, longitude)` from the current graph `G`. Folium expects that order, which differs from common x/y longitude/latitude storage. It is used for customer markers, tower circles, backbone endpoints and the routed path.

The main planning block executes these calls in order:

```text
load -> make_instance -> exact_cover and greedy_cover
     -> assign_customers -> equip_towers -> assign_customers_flow
     -> backbone -> choose_exchange -> bridges
     -> deliver_customers_flow -> describe_cut -> save result
```

Known graph/input errors display a message and stop the current render. No reachable demand produces a warning. A feasible but timed-out exact result is allowed, with a best-found label and unknown optimality gap. Unexpected calculation errors are not covered by a generic catch around the entire planning pipeline.

The result dictionary stores the graph and records, cover results, selected sites, equipment, baseline loads, delivery result, cut descriptions, accounting, topology, exchange choices and a snapshot of planning parameters. Changing controls without clicking the button leaves the previous completed plan on screen; its caption uses that saved snapshot.

### 8.2 Controls and their effects

| Sidebar control | Range/default | Effect after planning |
|---|---|---|
| Road network | Synthetic default, or OSM | Selects the graph-loading path |
| Place | `Pune, India` in OSM mode | Geocoding query |
| OSM radius | 1,000–8,000 m; default 3,000 | Spatial download extent passed to OSMnx |
| Demand points | 20–150; default 60 | Number of sampled clusters before filtering |
| Candidate towers | 8–40; default 20 | Cover search universe; affects exponential search difficulty |
| Seed | 0–999; default 0 | Reproducible demand/candidate generation |
| Exact solver limit | 5–60 s; default 20 | B&B search time limit, excluding preparation/warm start |
| Redundant links | 0–5; default 2 | Maximum extra logical backbone links |
| Exchange placement | `median` default, `center`, `centroid` | Distance criterion for the head-end tower |
| Redundancy placement | `bridges` default, `cheapest` | Rule for adding extra links |
| Mbps per customer | 1–20; default 5 | Converts customer weights to requested traffic |
| Equipment budget | 4–23 k$; default 12 | Base per-tower allowance before tier bonus |

The map's radio coverage radius depends on tower tier, not the OSM download-radius control. The candidate slider does not directly specify the number of towers ultimately built.

### 8.3 Metrics, tables and map

| Output | Exact meaning |
|---|---|
| Towers built | Number selected by the exact solver or its feasible timeout incumbent; optimality refers to build cost |
| Project cost | Selected tower build cost plus actual equipment spend |
| Backbone cable | Sum of chosen logical links' road-distance weights, including redundancy |
| Bandwidth served | Final flow divided by all originally requested customer weight times Mbps/customer |
| Customers covered (geometric) | Weighted radius coverage against originally requested customer weight |

The assignment table distinguishes nearest Mbps, access-only maximum-flow Mbps and final delivered Mbps. Its `flow util` column uses **access-only loads**, not final combined-flow loads; read the separate delivered column when discussing final delivery. The “covers its load” equipment column compares purchased capacity against provisional nearest demand, not the larger headroom target.

The exchange table shows each rule's chosen tower, **unweighted** total road distance and worst road distance. Median selection itself uses load weights. Also, the table does not show shortest paths along the constructed backbone or measured network delay.

Map encodings are grey demand dots sized by weight; green/purple mid/high coverage circles; blue backbone links; thick red cut links; dashed orange bridges; and a solid orange selected road route. A link in both the cut and bridge sets is drawn red with cut priority. Tower tooltips report capacity, local delivery, exchange status and equipment-cut membership. Backbone lines connect endpoint coordinates directly even though their labelled length comes from road paths.

Routing controls allow **any built tower and any retained demand point**. They do not restrict selection to that customer's covering or final serving tower. The route section is a road shortest-path demonstration, not a simulation of the wireless signal's propagation path.

The runtime benchmark button uses the completed plan's graph and saved demand/seed/limit settings. It runs the supported candidate sizes that fit the graph, not just the current candidate count, and may take substantial time because it includes naive search. Charts use the same plotting function as the CLI.

### 8.4 Benchmark CLI functions

Source: [bench.py](bench.py).

| Function | Inputs and outputs | Implementation and callers |
|---|---|---|
| `plot_benchmark(rows, plt)` | Solver rows and caller-provided plotting module; returns a figure | Plots log runtime and cost; marks timeouts and unproven B&B incumbents; skipped results become missing points. Used by CLI and app |
| `table_rows(rows)` | Solver rows; returns display dictionaries | Reports B&B status, skipped naive runs, node reductions and greedy gap only against a proven optimum |
| `write_csv(rows, path)` | Solver rows and destination; writes CSV | Exports numeric fields plus status/optimality; skipped searches have blank measurements and explicit status |
| `write_markdown(rows, path, meta)` | Rows, destination, experiment metadata; writes Markdown | Calls `table_rows()`, escapes pipe characters in headers and includes an experiment description |
| `main()` | CLI arguments; writes artifacts and prints summary | Parses sizes/demand/seed/limit/output/skip options, selects a headless plotting backend, generates data and calls the writers |

`SOLVERS` defines result keys, labels and plotting styles. Normal CLI output is `bench/stage1_scaling.csv`, `.png` and `.md`. `--no-naive` changes the experiment; it does not create pretend zero-runtime naive measurements.

### 8.5 Measurement script

**`measure()`** in [tools/measure_results.py](tools/measure_results.py) returns a nested dictionary of network and routing measurements. It uses one synthetic graph, loops through instance seeds 0–5, builds the same infrastructure as the dashboard default pipeline, and evaluates all three exchange rules. For each rule it records fixed-assignment and combined delivery.

After that loop, it runs 40 random road-node queries with query seed 11, compares Dijkstra and `A*` distances, and sums heap pops. The script's top-level main block writes `bench/network_results.json` and prints it. It does not regenerate the stage-1 CSV or edit report prose automatically. Its network rows retain costs and throughput, rather than all solver proof-status fields; interpret them as measurements of these demonstrated completed instances.

### 8.6 Markdown-to-HTML converter

Source: [tools/md2html.py](tools/md2html.py). It implements a specific Markdown subset, not a general standards-complete parser.

| Function | Role and return |
|---|---|
| `_unesc(s)` | Removes recognised Markdown backslash escapes from ordinary text; returns a string |
| `inline(text)` | Escapes HTML and recognises code, bold, italic and links; returns HTML fragments. Code contents preserve literal backslashes |
| `split_cells(line)` | Splits table rows while preserving escaped pipes inside cells; returns cell strings |
| `convert(md_text)` | Parses block structures, calls the helpers, applies print CSS and returns a complete HTML document |

The nested **`block_start(s)`** inside `convert()` recognises actual block boundaries so inline-code paragraphs are not mistaken for fenced blocks. The main loop handles headings, lists, tables, code fences and rules, and guarantees forward progress on unhandled lines. The top-level CLI reads source and destination paths and writes converted HTML.

The converter does not execute Mermaid or typeset arbitrary mathematical markup. This technical report is intended for a Markdown viewer; the existing report-export workflow continues to use `docs/report.md` by default.

### 8.7 Markdown-to-Word converter

Source: [tools/md2docx.js](tools/md2docx.js). Its CLI reads a Markdown source and destination and uses the `docx` package to build a Word document.

**`unesc(s)`** removes recognised escapes in prose. **`inlineRuns(text, base={})`** returns formatted Word runs or hyperlinks, recognising code, bold and italic text. Nested **`push(t,opts)`** applies unescaping, while **`pushRaw(t,opts)`** preserves literal code text. This distinction keeps Windows paths intact.

**`splitCells(line)`** handles escaped table pipes and trims outside empty cells. **`buildTable(rows)`** calculates column widths and creates the table. Its nested **`mkRow(cells,isHeader,last=false)`** pads/truncates cells, repeats header rows, avoids row splitting and uses paragraph `keepNext` to keep rows together where possible. A separate nested **`cell(text,isHeader)`** factory remains in the source but is unused by the active `mkRow` path.

Top-level block parsing builds the `children` list. It joins wrapped list continuations before creating a single list paragraph and assigns separate numbering references to independent numbered lists. Fenced code paragraphs stay together where possible. A local **`isBlockStart(s)`** predicate guides ordinary paragraph joining and avoids getting stuck on an unconsumed line.

Finally, document styles, A4 margins, numbering definitions and content are passed to `Document`. The callback supplied to `Packer.toBuffer()` writes the file and prints its size. This is report tooling, not part of network optimisation. It supports a limited Markdown subset and does not render Mermaid diagrams.

### 8.8 PDF generation and Windows fallback

**`find_browser()`** in [tools/make_pdf.py](tools/make_pdf.py) searches a fixed list of common Chrome/Edge/Chromium executable paths and returns the first existing one. If none exists, it raises `SystemExit` with guidance. `main()` catches that condition to allow the Windows fallback.

**`main()`** reads the supplied/default Markdown source, uses `md2html.convert()`, and writes HTML into a UUID-named directory under `tmp/`. It attempts headless browser PDF export with a dedicated profile and a 90-second process deadline. A failed, missing or empty browser result triggers Word fallback on Windows; other platforms receive a clear failure.

The fallback rebuilds a temporary `.docx` from the **same supplied source**, rather than trusting an old report export. It invokes [tools/export_word_pdf.ps1](tools/export_word_pdf.ps1) with a 120-second process deadline. A successful temporary PDF replaces the destination, preventing an old existing destination from being mistaken for a new success.

The PowerShell script has top-level `Source` and `Destination` parameters, not a user-defined function. It creates an invisible Word COM application, disables alerts/macros, opens the source read-only, exports PDF and checks for a nonempty result. Its `finally` block attempts document/application cleanup; COM-disconnect warnings after a successful export do not invalidate the produced PDF. The fallback requires installed Word and Node.

### 8.9 Test support

**`artifact_dir()`** in [conftest.py](conftest.py) is a pytest fixture yielding a unique workspace scratch directory. After the test, it verifies the resolved path is within the intended `tmp` root before deleting it. It avoids restrictive temporary-directory permissions encountered in the Windows environment. The root conftest location also supports direct imports of `planner` from tests.

Test fixtures such as **`graph()`**, **`instance()`** and **`planned()`** produce a connected graph, a generated instance and a headlessly planned dashboard. Reference helpers such as `_brute_cover`, `_brute_knapsack`, `_to_digraph`, `_bipartite_ref` and `reference()` supply independent expected answers. Section 10 explains test coverage by behavior rather than repeating every assertion as a separate walkthrough.

## 9 End-to-end worked example

This section uses the **actual dashboard default instance**, not the small teaching examples in Section 5. The totals are stored in [bench/network_results.json](bench/network_results.json); the per-tower details below were recalculated in memory from the current source while preparing this report. A different seed, graph or calibration can change the result.

### 9.1 Configuration and generated instance

Use the synthetic grid, 60 demand points, 20 candidates, instance seed 0, 20-second exact-search limit, two redundant links, median exchange, bridge-targeted redundancy, 5 Mbps/customer and a 12 k$ base equipment allowance.

The road graph has 625 nodes and 1,110 edges. All 60 sampled demand points remain reachable by at least one candidate. Their weights sum to **663 customers**, so requested bandwidth is `663 × 5 = 3,315 Mbps`.

### 9.2 Tower selection

Exact search selects candidate indices `[3, 4, 5, 7, 16, 18]` at **80.93 k$** build cost. Greedy's build cost is **110.24 k$**, about **36.2% higher**. The exact solve completes for this instance, making the gap a valid comparison against a proven build-cost optimum.

Only the exact result's selected sites feed equipment and backbone planning. The dashboard does not construct a second complete greedy-built network or compare both networks' delivered bandwidth. Consequently, the 36.2% figure compares **build cost**, not total project cost or cost per delivered Mbps.

### 9.3 Provisional loads and purchases

| Tower | Candidate index | Road node | Tier | Build k$ | Nearest Mbps | Equipment capacity Mbps | Equipment spend k$ |
|---|---|---|---|---|---|---|---|
| T0 | 3 | 436 | high | 33.27 | 1,900 | 1,300 | 17 |
| T1 | 4 | 63 | mid | 10.87 | 250 | 500 | 7 |
| T2 | 5 | 103 | mid | 9.92 | 295 | 600 | 9 |
| T3 | 7 | 224 | mid | 8.24 | 170 | 350 | 6 |
| T4 | 16 | 620 | mid | 8.24 | 415 | 900 | 12 |
| T5 | 18 | 122 | mid | 10.39 | 285 | 600 | 9 |

For example, T1's provisional load is 250 Mbps. Headroom gives a 500 Mbps purchase target; the 7 k$ item meets it. T2 targets 590 Mbps and buys `(2,100)` plus `(7,500)`, giving 600 Mbps for 9 k$.

T0 has an 18 k$ allowance: base 12 plus high-tier bonus 6. Its 3,800 Mbps headroom target is infeasible, so the DP buys the greatest affordable capacity: 1,300 Mbps from the 7 k$ and 10 k$ options. This is less than even its provisional 1,900 Mbps local load. Raising the target alone cannot create more equipment capacity; allowance, catalogue or coverage decisions would need to change.

Equipment spend is **60 k$** in total. Project cost is therefore `80.93 + 60 = 140.93 k$`, displayed to one decimal as 140.9 k$. This excludes a monetary cable/trenching estimate.

### 9.4 Capacity-only baseline

The access-only solver assigns `[1300, 250, 295, 170, 415, 285]` Mbps to T0–T5, a total of **2,715 Mbps**. Its shortfall is `3315 - 2715 = 600 Mbps`.

This is the best total assignment under the purchased access capacities and coverage eligibility, **before** backbone restrictions. It gives the median exchange its weights. It should not be labelled actual end-to-end delivered bandwidth.

### 9.5 Backbone and exchange

The default Prim tree has five links and approximately 8,825.58 m of total logical cable length. Two redundant links bring the total to seven links and **14,011.03 m**, displayed as 14.0 km.

| Link | Approximate road-distance length m | Selected as |
|---|---|---|
| T0–T4 | 2,190.92 | Tree |
| T0–T1 | 2,463.11 | Tree |
| T1–T5 | 1,575.84 | Tree |
| T5–T3 | 843.34 | Tree |
| T1–T2 | 1,752.37 | Tree |
| T1–T3 | 2,360.51 | Redundant |
| T0–T2 | 2,824.94 | Redundant |

The load-weighted median rule selects **T0** as the exchange. Tarjan analysis finds one remaining bridge, **T0–T4**. Redundancy improves logical connectivity but does not remove every single point of failure at this budget.

### 9.6 Combined flow and service accounting

The joint solver delivers **2,510 Mbps**. One maximum-flow allocation returned by the current implementation is:

| Tower | Access-only assigned Mbps | Final local delivery Mbps |
|---|---|---|
| T0 | 1,300 | 1,300 |
| T1 | 250 | 285 |
| T2 | 295 | 295 |
| T3 | 170 | 0 |
| T4 | 415 | 415 |
| T5 | 285 | 215 |

The final solver is free to move eligible demand between towers or leave some demand unserved to maximise aggregate throughput. It does not promise equal service or local fairness. T3's zero local delivery is therefore possible even though it was selected and equipped. Per-tower allocations can differ across tied maximum-flow solutions; the proven objective is the total value for this fixed network.

Accounting uses the following partition:

```text
requested bandwidth
  = unreachable demand
  + access-only capacity shortfall
  + additional backbone shortfall
  + delivered bandwidth

3,315 = 0 + 600 + 205 + 2,510 Mbps
```

The headline is `2510 / 3315 × 100 = 75.716...%`, displayed as **76%**. Dividing by only 2,715 gives 92.45%, which excludes the access-stage rejection and overstates service against the original request.

“Additional backbone shortfall” is the difference between an access-only upper bound and the combined optimum. It is an aggregate attribution, not a unique identification of which particular customers were lost at each stage.

### 9.7 A route query

With the first built tower and first retained demand selected, the query runs from road node **436** to demand node **394**. Both Dijkstra and scaled `A*` return approximately **1,450.93 m** and a path with **11 intersections**, including endpoints. For this query the counters are 209 Dijkstra heap pops and 20 `A*` heap pops.

These figures describe one road query; they are not the benchmark's 40-query totals or a measured wireless latency. `A*` also performs its scale-preparation scan, so the heap-pop reduction alone is not an end-to-end timing result.

## 10 Results and validation

### 10.1 Stored tower-selection scaling

Source: [bench/stage1_scaling.csv](bench/stage1_scaling.csv). Configuration: 60 requested demand points, instance seed 0, synthetic graph and a 20-second per-search limit.

| Candidates | Retained demand | Naive nodes | Naive seconds | B&B nodes | B&B seconds | Exact build k$ | Greedy build k$ |
|---|---|---|---|---|---|---|---|
| 8 | 44 | 511 | 0.000943 | 22 | 0.000380 | 67.26 | 67.26 |
| 12 | 60 | 8,191 | 0.006971 | 38 | 0.000599 | 76.61 | 84.72 |
| 16 | 57 | 127,935 | 0.087582 | 85 | 0.001002 | 77.40 | 91.16 |
| 20 | 60 | 1,946,815 | 1.396594 | 456 | 0.004113 | 80.93 | 110.24 |
| 24 | 60 | 30,799,999 | 17.965583 | 676 | 0.007221 | 77.31 | 85.41 |
| 28 | 60 | 25,950,527; timed out | 20.000473 | 572 | 0.006204 | 74.14 | 96.24 |

At 24 candidates, pruning reduces visited nodes by about **45,562 times**. At 28, naive search times out with a stored feasible incumbent of **86.32 k$**, whereas completed B&B establishes **74.14 k$**. A time-limited search's incumbent is not automatically optimal.

This is evidence of strong pruning on this generator, not a polynomial worst-case guarantee. Timings depend on hardware and environment. The retained demand universe can change across candidate counts, so compare solvers within each row and avoid treating cross-row costs as a fixed-universe experiment. B&B time excludes its greedy warm start and other preparation.

![Stored runtime and solution-quality comparison](bench/stage1_scaling.png)

### 10.2 Combined-flow measurements across seeds

Source: [bench/network_results.json](bench/network_results.json). All rows use the dashboard default settings except the instance seed; exchange placement is median.

| Seed | Requested Mbps | Unreachable Mbps | Fixed-assignment delivery Mbps | Combined delivery Mbps | Combined service of requested |
|---|---|---|---|---|---|
| 0 | 3,315 | 0 | 2,510 | 2,510 | 75.7% |
| 1 | 3,675 | 100 | 1,900 | 1,900 | 51.7% |
| 2 | 2,980 | 250 | 2,495 | 2,495 | 83.7% |
| 3 | 3,085 | 130 | 2,835 | 2,955 | 95.8% |
| 4 | 3,105 | 55 | 2,520 | 2,520 | 81.2% |
| 5 | 3,040 | 295 | 2,745 | 2,745 | 90.3% |

Seed 3 demonstrates the combined model's value: delivery improves by **120 Mbps** without changing equipment, links or exchange. It serves all **2,955 reachable Mbps**, not all 3,085 originally requested Mbps; 130 Mbps remains outside candidate coverage. At some other seeds the earlier assignment already permits the same total, so improvement is not guaranteed for every instance.

The JSON also stores comparisons for center and centroid exchange choices. On seed 0, median/center deliver 2,510 Mbps while centroid delivers 1,705 Mbps. This demonstrates a consequence of placement, not a universal claim that median always maximises throughput.

### 10.3 Routing measurements

The stored 40-pair experiment uses random-query seed 11 on the default synthetic graph. Dijkstra records **12,013 heap pops** and scaled `A*` records **3,561**, a reduction of approximately **70.4%**. The measurement script asserts matching distances for each query.

Heap pops include stale queue entries. `A*` separately records actual expansions and settled-node count; the dashboard compares the common heap-pop counter. Different query distributions can change the saving, and scale preparation is additional work.

### 10.4 Test organisation and reference answers

The current suite has **271 collected cases**, including parameterised inputs. The most recent implementation validation in this project session ran 270 passed and 1 skipped (the Word-export test, which skips when the Node `docx` dependency has not been installed). This technical-report task does not claim a new full application-suite run; its checks focus on document consistency and the calculations described here.

| Test area | Representative check | What it establishes |
|---|---|---|
| Connectivity | Partition equals `nx.connected_components` | Correct components, not just a matching count |
| Dijkstra | Distances equal NetworkX and path-edge sums | Correct value and a real route |
| `A*` | Matches Dijkstra, including mixed metrics and edge mutation | Corrected heuristic behavior |
| Cover | Matches exhaustive subsets on small instances | Correct build optimum when search completes |
| Pruning | Pruned and naive searches have equal completed optimum | Bounds preserve the answer on tested instances |
| Knapsack | DP equals exhaustive subset capacity; purchases re-sum correctly | Value and reconstruction agree |
| Prim/Kruskal | MST weight equals NetworkX; output spans and has no cycle | Correct minimum spanning objective |
| Union-find | Compared with a simple component reference | Correct merges and representative membership |
| Bridges | Matches NetworkX on random graphs and textbook structures | Correct bridge detection, including edge cases |
| Edmonds-Karp | Matches NetworkX; flow equals cut capacity | Correct maximum-flow value on tested networks |
| Capacity assignment | Compared with an independent bipartite reference | Capacity-feasible access optimum |
| Joint delivery | Separately built NetworkX model; conservation and capacity assertions | Final formulation and solver behave as intended |
| Dashboard | AppTest clicks controls and reads metrics/tables/errors | App runs and reports checked values |
| Report conversion | Inspect generated Word XML and HTML | Wrapped lists, restarts and escaped headers |

In [tests/test_planner.py](tests/test_planner.py), `_brute_cover()` and `_brute_knapsack()` enumerate tiny cases. `_to_digraph()` turns capacity dictionaries into reference graphs; `_bipartite_ref()` builds the access reference. `_planned()` prepares assignment fixtures and `_fake_osm_pair()` supplies projected/unprojected mock graphs.

In [tests/test_regressions.py](tests/test_regressions.py), `plan(seed)` prepares a fixed infrastructure and `reference()` builds the combined flow independently rather than calling the production network builder. Random small networks test overlapping coverage, disconnected links and capacity limits. Specific tests pin seed 3 and the exchange's local-radio restriction.

[tests/test_app.py](tests/test_app.py) uses a shared `planned()` fixture and Streamlit's headless [AppTest API](https://docs.streamlit.io/develop/api-reference/app-testing/st.testing.v1.apptest). It checks metric presence, equipment variation, routing comparisons and resilience reporting. Regression tests also exercise saved parameters, small graphs, empty reachable demand, timeout language and success when all demand is served.

[tests/test_reports.py](tests/test_reports.py) validates HTML list/table handling and invokes Node to inspect generated `.docx` list structure. The Word test is skipped when Node is unavailable. Structural XML assertions do not replace visual inspection of a final export.

Tests provide strong evidence on their covered cases. They do not prove that real customer data is accurate, that live OSM services are reachable, or that real radio propagation follows circular discs.

### 10.5 Fixes and their lessons

| Earlier issue | Implemented correction | Lesson |
|---|---|---|
| Service percentage excluded access-rejected demand | Divide by all requested bandwidth and show a four-part breakdown | Denominator choice is part of correctness |
| Access assignment froze loads before backbone constraints | Keep customer nodes in the final flow | Locally optimal stages can restrict downstream choices |
| Unscaled planar `A*` heuristic could overestimate stored OSM distances | Compute a consistent graph-specific scale | Matching units in labels does not prove matching metrics |
| Small graphs and empty demand could crash | Validate sampling and define useful empty cases | Edge cases should have explicit semantics |
| Timeout rows could still be described as optimum | Track/report proof status and unknown gaps | A feasible incumbent is not an optimality certificate |
| City queries could trigger unbounded boundary fetches | Use the selected bounded-address extent | Spatial controls must affect the actual request |
| Theory and dependency instructions were stale | Update geometric claims, complexity and development requirements | Documentation must follow the implementation |
| Wrapped Word lists became extra list items | Join continuations and restart separate numbered lists | Generated artifacts need structural and visual checks |

## 11 Running and troubleshooting

### 11.1 Local setup on Windows

Use a regular PowerShell terminal. From this project's parent location, enter:

```powershell
cd "C:\Users\User\Desktop\VIT\TY\Sem 5\DAA\CP\isp_planner"
python -m venv venv
.\venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\venv\Scripts\python.exe -m streamlit run app.py --server.address 127.0.0.1 --server.port 8501
```

If the environment already exists with dependencies installed, only the final command is needed. Explicitly invoking its Python avoids needing PowerShell environment activation. Open `http://localhost:8501`, select the synthetic grid and click **Plan network**.

For runtime-only installation, `requirements.txt` contains NetworkX, Streamlit, Matplotlib, OSMnx, Folium and streamlit-folium. `requirements-dev.txt` includes runtime requirements and pytest. The checked pins include NetworkX 3.6.1, Streamlit 1.57.0 and Matplotlib 3.10.8; other runtime packages use compatible ranges. Follow the manifest rather than assuming every installed version is fully locked.

### 11.2 Other entry points

Run these from the project root:

```powershell
# Console demonstration: 16 candidates, unlike the dashboard's default 20
.\venv\Scripts\python.exe planner.py

# Application validation
.\venv\Scripts\python.exe -m pytest -q -p no:cacheprovider tests

# Reproduce stage-1 artifacts; naive search can take tens of seconds
.\venv\Scripts\python.exe bench.py

# Example: custom benchmark with naive search skipped
.\venv\Scripts\python.exe bench.py --sizes 8,12,16 --seed 0 --no-naive --out tmp/quick-bench

# Reproduce service and routing JSON
.\venv\Scripts\python.exe tools/measure_results.py

# Existing submission-report exports; Node/npm are separate requirements
npm ci
npm run report
.\venv\Scripts\python.exe tools/make_pdf.py
```

Benchmark and measurement commands overwrite their designated artifacts. Report exports default to the existing submission report, not this technical guide. `npm ci` uses the tracked lockfile and generally needs package access or an adequate local cache. Chrome/Edge is the preferred PDF engine; installed Word and Node are needed for the Windows fallback.

### 11.3 Common failures and interpretation

| Symptom | Likely explanation | Practical response |
|---|---|---|
| No dashboard results yet | Initial page waits for the button | Select settings and click Plan network |
| `ModuleNotFoundError` | Wrong interpreter or missing requirements | Install using the same `venv` Python used to run Streamlit |
| Port 8501 is occupied | Another local server is already listening | Open that instance if appropriate, or run with port 8502 and open its URL |
| OSM `ProxyError` mentioning `127.0.0.1:9` | The agent-launched process inherited a restricted proxy | Start the app from a regular terminal outside the restricted agent environment |
| OSM timeout or service error | Geocoding/Overpass may be unavailable or slow | Retry a smaller spatial extent or use synthetic data; keep the failure explicit |
| Requested samples exceed graph nodes | Small bounded road graph | Reduce demand/candidate counts or enlarge the OSM extent |
| No reachable demand remains | Candidates cover none of the sampled clusters | Increase candidate count or revise the selected service area |
| “Best found” instead of optimal | Exact search reached its deadline | Use the feasible plan with its status, or increase the limit/reduce problem size |
| 100% geometric coverage but less bandwidth | Capacity or backbone limits still bind | Inspect assignment, delivered flow and cut categories |
| Some tower delivers zero locally | Aggregate throughput has no fairness objective | Read the total and actual assignment; do not assume every selected site serves local traffic |
| Metrics stay the same after a sidebar edit | Previous plan is preserved in session state | Click Plan network; read the completed-run caption |
| Fewer extra links than requested | Complete tower graph has too few unused pairs | Read actual link count; a single tower has no backbone links |
| Test success followed by Windows temp cleanup error | Observed environment permission problem at interpreter shutdown | Separate the pytest result from cleanup diagnostics and inspect local temp permissions |
| Browser PDF creation fails | Browser executable/process permissions or installation issue | On Windows the exporter attempts Word; inspect logs and the generated PDF |

The OSM error observed in this project session was a refused proxy connection before geocoding completed. It does not establish that the requested place was invalid. No successful live OSM graph fetch has been established in this environment; mocked fetching and offline graph-conversion tests are separate evidence.

The synthetic calculations need no external road download. Folium's default background map tiles can still require internet; computed results and overlays do not guarantee an offline basemap is cached.

## 12 Theory limitations and future work

### 12.1 What problem is NP-hard?

The general solver accepts arbitrary coverage masks. Its decision problem asks whether a cover of cost at most a given budget exists. A proposed subset is a polynomial-size certificate: union its masks, check full coverage and sum costs.

To reduce ordinary SET-COVER to this problem, map the universe to demand indices, each input set to a candidate mask, and assign all build costs to one. A cover of cost at most `K` then exists exactly when at most `K` original sets cover the universe. This proves NP-hardness of the general formulation and, together with verification, NP-completeness of its decision form.

This reduction does **not** produce geometric coordinates for arbitrary sets. The disc-restricted model needs a separate geometric hardness argument; it is not justified simply by pointing to the mask interface. The project deliberately uses generic set-cover solvers on geometrically generated instances.

### 12.2 Greedy guarantees and their scope

For positive integer demand weights, duplicating a demand point `w` times gives the same greedy gain/cost choices as summing its weight. The standard bound applies with `d` equal to the largest total customer weight covered by any candidate:

```text
greedy build cost <= H(d) × optimum build cost
H(d) = 1 + 1/2 + ... + 1/d <= 1 + ln(d)
```

This bound concerns full retained-universe build coverage under the stated assumptions, not delivered Mbps or combined project cost. General set-cover logarithmic approximation hardness does not automatically carry over to discs. Geometric disk-cover algorithms can achieve constant approximation factors, including the weighted result in [Faster Approximation Algorithms for Geometric Set Cover](https://drops.dagstuhl.de/entities/document/10.4230/LIPIcs.SoCG.2020.27). The project uses greedy for its simplicity and educational contrast, not because better geometric approximations are impossible.

### 12.3 Why knapsack DP does not contradict NP-hardness

`O(qB)` depends on the numeric budget, while encoding that budget takes only about `log2(B)` bits. A very large numeric budget can therefore make the table exponential in its encoding length. This is called pseudo-polynomial time. In this project there are only four catalogue options and small allowances, so the DP is practical.

### 12.4 What each “optimal” result means

| Result | Optimised quantity | Conditions and exclusions |
|---|---|---|
| Completed exact cover | Tower build cost | Retained coverable demand, fixed candidates and coverage masks |
| Knapsack table | Capacity within an allowance | Fixed 0/1 catalogue; target trimming chooses the least sufficient budget level |
| Capacity-only flow | Access-assigned Mbps | Fixed sites/equipment and eligibility; ignores backbone |
| Prim/Kruskal | Sum of tree edge weights | Tower road-distance closure, before redundant links |
| Median/center | Their respective distance objective | Exchange restricted to built towers |
| Combined flow | End-to-end Mbps | Fixed sites, purchases, topology and exchange under the model |
| Dijkstra/scaled `A*` | Stored road-path length | Valid nonnegative lengths and, for `A*`, its consistent heuristic |

These objectives do not combine into a proof of a globally cheapest, fully served ISP network. For example, a slightly costlier tower set could allow much cheaper equipment or substantially better delivery. The current pipeline does not search that combined decision space.

### 12.5 Modelling limits

- Circular coverage ignores buildings, terrain and antenna orientation. Interference and frequency planning are no longer ignored outright - stage 8 assigns channels so that no two overlapping towers share one - but the model is a binary overlap test, not a signal-to-interference ratio, and it has no adjacent-channel leakage, power control or sectored antennas. One channel is assigned per tower rather than per sector.
- OSM mode uses real roads but generated demand and costs; it is not a validated Pune demand study.
- Converting driving roads to an undirected graph removes one-way restrictions; this is a planning simplification, not a driving-navigation guarantee.
- Road distance is neither radio distance nor measured packet latency.
- Cable totals sum logical connections. Shared road segments may be counted more than once; physical trench reuse and disjoint failure domains are not optimised.
- Node splitting uses purchased tower capacity as a shared transit/local limit at non-exchange towers, while the exchange's upstream entry bypasses that transit arc. Real access radios and backbone switches can have separate specifications.
- Upstream supply is modelled as sufficiently large (`sum(caps)`), not as a purchased external contract.
- Integral Mbps may split customer clusters or partially serve customers; throughput maximisation has no fairness, priority or minimum-service guarantee.
- The model plans one traffic snapshot with one exchange. Stage 7 applies discrete outages and demand surges to that snapshot and prices the recovery, but it does not simulate traffic growth or time-varying congestion, and it advances no clock: a scenario is a changed network, not a timeline. Stage 9's crew round is the one place duration appears, and only as the order stops are reached.
- Geometric coverage metrics use weights for sampled demand on the selected road component. They do not measure coverage of every resident in an administrative city boundary.
- Some source comments describe older behavior. The walkthrough follows executable code and records important discrepancies rather than treating every comment as authoritative.

### 12.6 Possible extensions

| Extension | Benefit | Required modelling/algorithm change |
|---|---|---|
| Import real demand and candidate costs | More meaningful local plans | Input schema, coordinate checks, provenance and validation |
| Joint tower/equipment design | Optimise investment against service targets | A combined optimisation formulation rather than independent stages |
| Whole-customer service | Avoid fractional customer Mbps allocations | Discrete assignment constraints; ordinary integral Mbps flow is insufficient |
| Multiple exchanges | Reduce dependency on one head-end | Multi-source capacity and a revised placement objective |
| Physical cable diversity | Model real common failures | Expand logical links to road paths and track shared segments |
| Fairness or priorities | Protect important/underserved demand | Service constraints or a weighted/multiobjective flow formulation |
| Real radio propagation | Improve eligibility estimates | Terrain/building data and a validated propagation model |

These are future capabilities, not current implemented features.

Two entries were removed from this table because they have since shipped, and leaving them here
would have understated the project rather than overstating it. **Cost-aware customer allocation**
is implemented: `planner.min_cost_flow` prices every coverage arc by road distance, and E5
measures it at 81,158 +/- 55,330 customer-metres shorter than plain max-flow at identical
service. **Outage modelling** is implemented as stage 7. The limits that remain are recorded in
12.5 above.

## 13 Glossary

| Term | Short definition |
|---|---|
| Approximation algorithm | A fast algorithm with a bound on solution quality under stated assumptions |
| Backtracking | Recursively exploring choices and returning to try alternatives |
| Branch and bound | Search that rejects branches unable to improve a known feasible answer |
| Incumbent | Best feasible solution found so far |
| Certificate | Proposed answer that can be checked efficiently |
| Bitmask | Integer whose bits represent membership in a set |
| Metric closure | Complete distance graph over selected vertices, using shortest paths in another graph |
| MST | Minimum spanning tree connecting all vertices with minimum total edge weight |
| Union-find | Data structure supporting component membership and merging |
| DFS | Depth-first search, following a branch before returning to alternatives |
| Low-link value | Earliest discovery reachable from a DFS subtree with the permitted back-edge step |
| Residual network | Remaining capacity plus opportunities to cancel previously sent flow |
| Augmenting path | Source-to-sink path with positive residual capacity |
| Minimum cut | A least-capacity source/sink separation; its capacity equals maximum flow |
| Node splitting | Replacing a capacity-limited vertex with an in/out arc |
| Relaxation in shortest paths | Improving a tentative distance using an edge |
| Admissible heuristic | A remaining-cost estimate that never overestimates |
| Consistent heuristic | An estimate satisfying `h(u) <= edge_cost + h(v)` for every edge |
| Pseudo-polynomial | Polynomial in numeric magnitudes, potentially exponential in their encoding length |
| Oracle in testing | An independent method used to obtain an expected answer |
| Mbps | Megabits per second; the project's traffic/capacity unit |
| k$ | Thousands of dollars in the illustrative cost model |

## 14 Viva questions and short answers

### 1. What does the project do?

It plans tower selection, equipment, a connecting backbone, exchange placement, bandwidth delivery and road routes. Different DAA algorithms solve the different stages.

### 2. Why is tower selection set cover rather than an MST problem?

Tower selection must cover all retained demand using candidate coverage sets at minimum build cost. MST connects an already chosen tower set. Coverage choice and connection choice are different objectives.

### 3. Which parts of the data are real?

OSM mode supplies real roads. Demand points, customer weights, candidate locations, tiers and costs are generated in both modes. Synthetic mode also generates the roads.

### 4. How are coverage sets stored, and why?

Each candidate has an integer bitmask over retained demand indices. Union/intersection are compact bit operations, while a helper sums selected demand weights. Python masks are not limited to 64 points.

### 5. Why can greedy be more expensive than exact search?

It chooses the greatest immediate uncovered weight per cost, without considering all later overlap and forced choices. A cheap-looking early choice can require an expensive completion. Exact search considers alternatives and proves optimality only when completed.

### 6. How does branch and bound improve backtracking?

It keeps a greedy incumbent and prunes on accumulated cost, remaining coverage feasibility and a lower bound on completion cost. It reduces work on tested instances while retaining exponential worst-case search.

### 7. What should you say if the exact solver times out?

Report the best feasible plan found and state that optimality is unproven. Use `found`, `timed_out` and `optimal`; do not present an incumbent as the true optimum or claim a known greedy optimality gap.

### 8. Why use knapsack, and why is its DP pseudo-polynomial?

Equipment choices have cost and capacity, and each can be purchased once per tower. DP maximises capacity under the allowance. Its runtime depends on numeric budget B, which can be exponentially large relative to the bits encoding B.

### 9. Why use headroom and a nearest assignment first?

Equipment needs a provisional load before capacities exist. Nearest assignment supplies it; headroom targets extra capacity for transit. This breaks the circular dependency heuristically and does not establish a joint sizing optimum.

### 10. How do Prim and Kruskal differ here?

Prim grows one tree through cheapest outgoing connections; Kruskal sorts all links and merges components without cycles. Both optimise the same metric closure. Prim's array-based quadratic implementation suits the dense matrix; Kruskal uses union-find.

### 11. Why is every link in a spanning tree a bridge?

A tree has exactly one path between any pair. Removing any tree edge separates that path and disconnects the tree. Redundant links create cycles and can remove bridges.

### 12. What is the difference between median, center and centroid exchange placement?

Median minimises total load-weighted road distance; center minimises worst road distance; centroid uses Euclidean closeness to the average tower position. None is defined as exhaustive throughput maximisation over exchanges.

### 13. Why Edmonds-Karp rather than just saying Ford–Fulkerson?

Edmonds-Karp specifies BFS for augmenting paths, giving the `O(Vf Ef²)` bound. Ford–Fulkerson without a path-selection rule does not specify that same polynomial guarantee.

### 14. Why are reverse residual arcs necessary?

They allow earlier routing choices to be cancelled and reassigned. Without them, an algorithm can get stuck with a feasible flow below the true maximum.

### 15. Why split tower nodes, and why add a separate exchange access arc?

An in/out arc turns a vertex throughput limit into an ordinary arc capacity. Upstream enters the exchange out node so it can supply the backbone, but a separate access arc still limits delivery through that tower's local radio.

### 16. Why combine assignment with backbone delivery?

An access-only optimum can place demand behind a poor backbone route. Keeping customer nodes in the final flow lets the solver choose eligible towers while respecting transport constraints. On seed 3 this adds 120 Mbps with identical infrastructure.

### 17. What does the minimum cut tell you, and can full service still have a cut?

Its capacity equals maximum flow and identifies a limiting separation in the model. Full service still has a minimum cut, often involving fulfilled demand arcs. Such a cut does not prove that more equipment is needed.

### 18. Why does the default dashboard show 76% when coverage is 100%?

All sampled customer weight is geometrically covered, but only 2,510 of 3,315 requested Mbps is delivered. The 600 Mbps access shortfall and 205 Mbps additional backbone shortfall remain in the service denominator.

### 19. How does the scaled `A*` heuristic preserve shortest-path optimality?

The scale makes every edge length at least the scaled Euclidean separation. Triangle inequality then establishes consistency. This matters when projected coordinates and OSM edge lengths use slightly different metrics. Fewer heap pops alone do not establish a universal timing improvement.

### 20. Is the final plan globally optimal, and can it be used directly to build a real ISP?

No global optimality claim is made. Cover, purchases, topology, exchange and flow have separate fixed-input objectives. Generated demand, simplified radio coverage, unpriced trenches and logical resilience also require substantial validation before real deployment.

## 15 References and suggested reading order

### Project sources

The executable code is the source of truth for behavior; stored data supplies measurement values. The concise [submission report](docs/report.md) gives a shorter academic account, and [NP-hardness notes](docs/np-hardness.md) provide additional theory. This file is the learning and code-walkthrough guide.

For a first code-reading pass, use this order:

1. `interface.py` for units, types, radii and catalogue.
2. `planner.py`: generation, cover, equipment, `_covering()` and assignment.
3. `planner.py`: Dijkstra, distance matrix, MST, bridges and exchange.
4. `planner.py`: Edmonds-Karp, builders and joint delivery.
5. `app.py` for orchestration and how results are presented.
6. Tests for reference answers, then `bench.py` and the measurement script.
7. Report tools only when maintaining exported submission artifacts.

### External primary sources and documentation

- [OSMnx user reference](https://osmnx.readthedocs.io/en/stable/user-reference.html): road downloading, projection and edge-length conventions. Linked sections support the discussion of bounded requests and differing distance models.
- [NetworkX Edmonds-Karp documentation](https://networkx.org/documentation/stable/reference/algorithms/generated/networkx.algorithms.flow.edmonds_karp.html): standard flow algorithm and complexity. The project implements its own version and uses NetworkX for comparison.
- [Streamlit AppTest documentation](https://docs.streamlit.io/develop/api-reference/app-testing/st.testing.v1.apptest): headless app execution and inspection of widgets, state and outputs.
- [Faster Approximation Algorithms for Geometric Set Cover, SoCG 2020](https://drops.dagstuhl.de/entities/document/10.4230/LIPIcs.SoCG.2020.27): primary research supporting constant-factor approximation results for geometric covering, including weighted cases.

The mathematical background also includes Karp's *Reducibility Among Combinatorial Problems* (1972), Chvatal's *A Greedy Heuristic for the Set-Covering Problem* (1979), Edmonds and Karp's *Theoretical Improvements in Algorithmic Efficiency for Network Flow Problems* (1972), and Hart, Nilsson and Raphael's *A Formal Basis for the Heuristic Determination of Minimum Cost Paths* (1968). These are background references; the worked code descriptions and measurements above are grounded in this repository rather than quotations from those papers.

External “stable” documentation can show a newer package version than this project's requirements. Use the repository's dependency manifests and current tests for version-specific execution behavior.
