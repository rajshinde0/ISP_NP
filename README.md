# ISP Network Planner

Plan towers, equipment, cabling, bandwidth delivery and road routes with hand-written algorithms. NetworkX stores graphs and supplies reference answers in tests.

## Run

```text
python -m venv venv
venv\Scripts\activate
pip install -r requirements-dev.txt
streamlit run app.py
```

Choose the synthetic grid for offline use. OpenStreetMap mode fetches roads within the selected radius around a geocoded place. Demand locations, candidates, tiers and costs are synthetic in both modes.

```text
python planner.py                 # console pipeline
python -m pytest -q -p no:cacheprovider tests
python bench.py                   # stage-1 CSV, PNG and Markdown
python tools/measure_results.py   # service and routing measurements
```

## Architecture

| Module | Role |
|---|---|
| `interface.py` | Shared data, DeliveryResult type and calibrated constants |
| `planner.py` | BFS, cover solvers, knapsack, Prim, Kruskal, union-find, Tarjan, exchange placement, flow, routing |
| `app.py` | Streamlit and Folium dashboard |
| `bench.py` | Exact/naive/greedy comparisons and charts |
| `tests/` | Algorithm, dashboard and report regressions |
| `tools/` | Measurements and report generation |
| `docs/` | Report source, theory and generated Word/PDF |

Tower selection minimises build cost. Nearest assignment sizes equipment; capacity-only flow supplies an access upper bound and exchange-placement weights. The final combined flow reassigns demand around backbone constraints for fixed towers, equipment, links and exchange. Exchange local radio traffic is limited even though upstream bypasses its transit arc.

## Reading results

At defaults (60 points, 20 candidates, seed 0, 5 Mbps/customer, 12 k$ equipment allowance):

| Quantity | Result |
|---|---|
| Towers | 6 |
| Build plus equipment | 80.93 + 60 = 140.93 k$ |
| Backbone cable | 14.01 km |
| Requested bandwidth | 3,315 Mbps |
| Unreachable | 0 Mbps |
| Access-capacity shortfall | 600 Mbps |
| Additional backbone shortfall | 205 Mbps |
| Delivered | 2,510 Mbps, 75.7% of requested |

The service percentage includes all requested demand. Geometric coverage describes radius coverage, not service. Flows are Mbps and can split clusters or partially serve customers. Fulfilled customer arcs in a minimum cut do not necessarily indicate a hardware bottleneck.

With seed 3, combined flow delivers all 2,955 reachable Mbps versus 2,835 from fixed assignment; another 130 Mbps is outside coverage. The infrastructure and exchange stay the same. Reproduce these figures in `bench/network_results.json`.

The exact solver reports `found`, `timed_out` and `optimal`. A timed-out incumbent is not a proven optimum; its greedy optimality gap is unknown. Skipped naive searches are explicitly skipped in tables, CSV and charts.

`A*` scales its Euclidean heuristic against every stored edge length, including OSM projection differences. Preparation costs O(E) per query. The dashboard compares heap pops, including stale entries; this is not a complete runtime measurement.

## Validation and limitations

There are 115 collected test cases, including independent flow oracles, brute-force comparisons, OSM mocks, empty inputs, invalid sample sizes, timeouts, accounting and Word list conversion. A small graph produces an actionable error; the dashboard warns when no reachable demand remains. Unexpected programming errors stay visible.

A bounded 1,000 m live OSM fetch was attempted, but the environment proxy refused the geocoding connection. Live fetching remains unverified here. Offline mocks and graph-conversion tests pass. The spatial radius does not guarantee a wall-clock response time.

The general mask solver is NP-hard set cover. Weighted greedy has an H(d) bound, where d is largest covered demand weight. General set-cover logarithmic hardness does not transfer directly to discs: weighted disk cover admits constant-factor approximations. See `docs/np-hardness.md`.

The pipeline is not a global tower/equipment/topology optimum. Cable prices, physical path diversity and realistic propagation are not modelled. Map backbone links are schematic, weighted by road distances.

## Reports

```text
npm ci
npm run report
python tools/make_pdf.py
```

Both exports use `docs/report.md`. PDF export tries Chrome first, then rebuilds a temporary Word file and exports through installed Microsoft Word on Windows if Chrome cannot run. The fallback requires Node and Word. Word list continuations stay in one item, and separate numbered lists restart. The Node lockfile is tracked. Runtime requirements are separate from `requirements-dev.txt` for testing.

`RADIUS`, `BASE_COST`, `OPTIONS`, `TIER_BONUS` and `HEADROOM` in `interface.py` are calibrated together. Regenerate measurements after changing them.
