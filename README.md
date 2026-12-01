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
| `planner.py` | BFS, cover solvers, knapsack, Prim, Kruskal, union-find, Tarjan, exchange placement, max-flow, min-cost flow, routing |
| `resilience.py` | Stage 7: disruptions, recovery actions, greedy/exact strategies, plan auditor |
| `spectral.py` | Laplacian spectrum: Jacobi eigensolver, algebraic connectivity, Fiedler cut |
| `spectrum.py` | Stage 8: interference graph, DSATUR, clique bound, exact graph colouring |
| `dispatch.py` | Stage 9: crew routing - nearest neighbour, 2-opt, MST doubling, Held-Karp, travelling repairman |
| `experiments.py` | Paired experiments with 95% confidence intervals (`python experiments.py`) |
| `app.py` | Streamlit and Folium dashboard |
| `bench.py` | Exact/naive/greedy comparisons and charts |
| `tests/` | Algorithm, dashboard and report regressions |
| `tools/` | Measurements and report generation |
| `docs/` | Report source, theory and generated Word/PDF |
| `presentations/` | Slide deck, plus `slides-stages-7-9.md` — content for the stages the deck predates |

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

## Spectral resilience: what Tarjan cannot say

Stage 3 finds *discrete* single points of failure with Tarjan's bridge algorithm - cut this link
and the backbone splits. That answer is binary, and it goes quiet exactly when the question gets
interesting: a backbone with no bridges still has a weakest seam, and "no bridges" says nothing
about whether it is robust or one link from fragile.

`spectral.py` builds the Laplacian `L = D - A` over the built towers and takes its spectrum with a
hand-written cyclic Jacobi eigensolver (no library call - at a few dozen towers a dense method is
fast enough and is the one whose correctness can be shown in a viva). Three things fall out:

* **lambda_2, the algebraic connectivity** - a continuous resilience score;
* the **multiplicity of eigenvalue 0** - the number of connected pieces, cross-checked against
  stage 0's own BFS;
* the **Fiedler vector**, whose sign splits the towers into the two sides the backbone would tear
  along, and the links crossing that seam.

Measured on the default backbone, varying how many redundant links are bought:

| extra links | lambda_2 | bridges (Tarjan) |
|---|---|---|
| 0 | 0.382 | 5 |
| 1 | 0.486 | 3 |
| 2 | 0.631 | 1 |
| 3 | **1.382** | **0** |
| 4 | **1.697** | **0** |

The last two rows are the point. Tarjan reports 0 for both and can no longer tell them apart;
lambda_2 says the second is markedly more robust. They agree wherever both have something to say,
which is the cross-check that makes the new number trustworthy.

**It explains the network; it does not change any build decision.** Stated plainly because the
temptation to let an impressive-sounding number quietly drive a decision - and then claim more for
it than was measured - is the specific failure worth avoiding.

Verified against `numpy.linalg.eigvalsh` (worst eigenvalue error 5e-14), against the closed forms
for a path, a cycle and a complete graph, and against NetworkX for the component count.

## Stage 7: disruption and recovery

Stages 0-6 assume nothing goes wrong. Stage 7 breaks the network on purpose - a tower fails, a
link is cut, every tower drops to 40% capacity, demand surges - and asks what the cheapest way
back is. Eight named scenarios in `interface.py`; pick one in the sidebar.

Recovery buys **actions**: activate one of the candidate sites stage 1 chose not to build (it is
already in `C`, already costed, and gets a link to its nearest surviving tower), or lay a link
between two live towers. Every strategy is scored by one number:

    total cost = unserved Mbps x 0.2 k$ + what the actions cost

This is the project's spine restated on a damaged network: **choosing the actions is NP-hard, the
flow that follows is solved exactly**, so strategies differ only in what they buy and their totals
are directly comparable.

Measured over 36 runs (6 seeds x 6 scenarios), every strategy meeting the identical disruption:

| | |
|---|---|
| `exact` ever beaten by `greedy` | **0** - as it must be, for an exhaustive search |
| `greedy` ever worse than doing nothing | **0** |
| `greedy` matched `exact` exactly | **33 / 36** |
| mean gap of `greedy` over `exact` | **0.60%** (worst single run 12.20%) |
| flow solves: `greedy` vs `exact` | **26 vs 917** - a 35x price for that last 0.60% |
| recovery improved on doing nothing | 26 / 36 |
| disruptions that cost no bandwidth at all | 6 / 36 |

That last row is worth keeping: the redundant links mean some failures are genuinely free, and the
dashboard says so rather than implying every scenario is a crisis.

**Every plan is audited independently.** `validate_recovery_plan` re-derives the whole thing from
the damaged network - action legality, prices recomputed from the network, the flow re-solved, the
total recomputed - and trusts none of the strategy's own numbers. 0 failures across all 108 plans.

`exact` enumerates **every** subset of its candidate pool, or refuses to run. An earlier version
capped the pool at the cheapest few candidates, which quietly left out the tower activations that
actually restore service and made "exact" about twice as dear as greedy; a truncated exhaustive
search is not one.

## Stage 8: frequency channels, and what actually decides the spectrum bill

Two towers whose coverage overlaps cannot broadcast on the same channel - in the overlap a
customer hears both and gets neither. Assigning channels is therefore **graph colouring** on the
interference graph, NP-complete for three colours or more (Karp 1972), and spectrum is licensed
per channel at a price comparable to the equipment.

The interference graph is built two ways, because which one is right is a physical question and
not one this project gets to settle by assertion:

| model | an edge means |
|---|---|
| `geometric` | the coverage circles overlap at all: `dist < R_i + R_j` |
| `shared_customer` | the towers have a demand point in common (`mask_i & mask_j`) |

Three colourers run on it: first-fit in index order, **DSATUR** (colour the most constrained
vertex next), and an exhaustive backtracking search that starts from the clique lower bound.

### What E7 measured, over 20 plans

A clique of mutually-overlapping towers forces one channel each, so the largest clique omega is a
lower bound on the chromatic number; DSATUR is an upper bound. When they meet, the greedy answer
is **certified optimal with no search at all**.

| | |
|---|---|
| clique bound certified DSATUR as optimal | **20 / 20 plans** |
| DSATUR vs the exhaustive search | **+0.000 channels** - identical on every plan |
| naive order vs DSATUR | +0.100 +/- 0.144 - **not** measurable (18 of 20 tied) |
| exhaustive search cost | 7.2 nodes explored on average |

So both algorithm comparisons came back null, and the reason is stage 1: an optimal cover builds
only 4-10 well-separated towers, which makes the interference graph small and sparse enough that
a clique is the binding constraint. **This is reported as the null result it is.**

What *does* move the channel count is which plan gets coloured:

| | |
|---|---|
| greedy's build vs the exact build | **0.500 channels +/- 0.284** more (9 of 20 worse, 0 better) |
| the two interference models disagreed | **6 / 20 plans** |
| plans needing more channels than are licensed | 4 / 20 |

**The cheaper build is also the one that needs less spectrum** - about 7.5 k$ more licence on top
of greedy's larger build bill. Neither stage 1 nor stage 8 can see that alone. And the modelling
choice moves the answer more often than the algorithm choice does.

Two qualifications, both found by testing rather than by reading, and both pinned as regression
tests: DSATUR does **not** dominate first-fit (over 3000 random graphs the plain index order wins
9 times), and DSATUR is **not** optimal in general (an 8-vertex graph in the suite defeats it).
An earlier version of the test suite asserted the stronger claim and passed while being wrong.

Stage 8 changes no build decision. It prices and validates one.

## Stage 9: the shortest repair route is not the fastest recovery

Towers need people - a preventive inspection round, or a crew sent out after stage 7 breaks
something. One van, leaving the exchange, visiting every stop and returning. That is the
**travelling salesman problem** on the road-distance closure stage 3 already computes.

| solver | complexity | guarantee |
|---|---|---|
| nearest neighbour | O(n^2) | none - Theta(log n) approximate in the worst case |
| 2-opt | O(n^2) per pass | none, but 2-optimal on exit |
| MST doubling | O(n^2) | **<= 2x optimal** |
| Held-Karp | O(2^n n^2) | exact (Bellman 1962) |
| travelling repairman | O(2^n n^2) | exact, **different objective** |

MST doubling is the only one with a proof attached: a preorder walk of the MST crosses each edge
at most twice, so the tour is at most 2 x MST <= 2 x OPT. That argument needs the triangle
inequality, which holds here because the matrix holds shortest *road* distances - **measured, not
assumed** (0 violations in 125 triples), and asserted by a test.

### The finding

Minimising distance is what a dispatcher asks for, and it is the wrong question. What customers
feel is how long *they* were offline, and a tower with 380 customers waiting is not
interchangeable with one that has 34. Weighting each stop's restoration time by the customers
waiting gives the **travelling repairman** problem - also NP-hard, and with a different optimum.

E8, over 20 plans, solving both objectives exactly on the identical round:

| | |
|---|---|
| the two optima chose the same tour | **0 / 20** |
| shortest tour's extra downtime | **359.4 customer-hours +/- 159.6** (worse on 20 of 20) |
| in relative terms | **15.0% +/- 7.3** more downtime (0.4% best, 67.2% worst) |
| what that buys | the downtime-optimal order drives **3.795 km +/- 1.231** further |

**Optimising the dispatcher's metric costs the customer about 15% of their outage.** Same stops,
same roads, same graph - a different objective, and the two never once agreed.

E9 priced the heuristics on the same rounds: nearest neighbour gives up 0.986 km +/- 0.717
against the exact tour, **2-opt matched the exact tour on all 20**, and MST doubling came in at
1.146x optimal on average and 1.311x at worst against its proven ceiling of 2.000. So here too
the exponential solver is what *proves* the answer rather than what is needed to find it.

Both exact solvers refuse above `MAX_EXACT_STOPS` rather than silently solving a truncated
instance - the bug `resilience._exact` actually shipped once, which made "exhaustive" lose to
greedy.

## Experiments: claims that carry their own uncertainty

Most figures in this project started life measured over a handful of seeds and quoted bare -
"greedy costs 36.2% more", "6 of 6 seeds". Enough to notice an effect, not enough to tell one
from noise. `experiments.py` replaces that with paired comparisons and 95% confidence intervals:
both strategies meet the **identical** instance, and the difference is measured per instance
rather than between two averages.

    An interval that excludes 0 is evidence of a real difference.
    An interval that includes 0 is not evidence of no difference. It is not evidence.

`python experiments.py` writes `<id>_runs.csv`, `<id>_summary.csv`, a chart and `findings.md`.
At 20 seeds:

| | Question | Finding |
|---|---|---|
| **E1** | greedy vs exact tower selection | exact is **13.90 k$ ± 7.12** cheaper (won 15, tied 5) |
| **E2** | recovery: none vs greedy vs exact | recovery beats doing nothing by **105.6 k$ ± 19.2**; greedy vs exact **not distinguishable** (+0.36 ± 0.47 over 80 runs) |
| **E3** | redundancy: bridges vs cheapest | bridge-targeting removes **0.150 ± 0.091** more failure points, for **0.063 km ± 0.054** more cable |
| **E4** | exchange siting | 1-median delivers **256 Mbps ± 236** more than the centroid rule (won 7, lost 1, tied 12) |
| **E5** | min-cost vs max-flow assignment | **81,158 ± 55,330** customer-metres shorter, at **identical** service |
| **E6** | does λ₂ predict damage? | **λ₂ ρ = −0.311; bridge count ρ = +0.329** |
| **E7** | channel assignment: ordering vs search | both null — DSATUR **= exhaustive** on 20/20, ordering not measurable. But greedy's **build** needs **0.500 channels ± 0.284** more |
| **E8** | does the shortest tour restore service fastest? | **no** — the two optima never once agreed; the shortest tour costs **15.0% ± 7.3** more customer-downtime |
| **E9** | tour heuristics vs the exact tour | nearest neighbour gives up **0.986 km ± 0.717**; **2-opt matched exact on 20/20**; MST doubling 1.146× optimal |

Two of these are worth dwelling on.

**E2 is the most useful engineering result in the project.** Exhaustive recovery costs about 35x
the flow solves that greedy does, and over 80 paired runs the difference in what they produce is
**+0.36 k$ ± 0.47** - an interval straddling zero. We cannot measure a benefit. That does not
prove greedy is optimal; it says that at this scale, on these instances, paying 35x buys nothing
detectable, which is exactly the kind of statement the earlier bare numbers could not support.

**E6 is a null-ish result and is reported as one.** λ₂ does correlate with damage in the direction
the theory predicts, but weakly, and the far simpler bridge count predicts it slightly better. So
λ₂ earns its place as a *description* of the backbone, not a *forecast* of damage - which is
exactly what the spectral section already claimed, now with evidence rather than assertion.

## Validation and limitations

There are 271 collected test cases, including independent flow oracles, brute-force comparisons over every permutation and every colouring, published chromatic numbers, approximation bounds checked rather than cited, OSM mocks, empty inputs, invalid sample sizes, timeouts, accounting and Word list conversion. Each new module was also mutation-tested: deliberate bugs injected one at a time, with a survivor treated as a question about the test rather than a licence to change the code. A small graph produces an actionable error; the dashboard warns when no reachable demand remains. Unexpected programming errors stay visible.

A bounded 1,000 m live OSM fetch was attempted, but the environment proxy refused the geocoding connection. Live fetching remains unverified here. Offline mocks and graph-conversion tests pass. The spatial radius does not guarantee a wall-clock response time.

The general mask solver is NP-hard set cover. Weighted greedy has an H(d) bound, where d is largest covered demand weight. General set-cover logarithmic hardness does not transfer directly to discs: weighted disk cover admits constant-factor approximations. See `docs/np-hardness.md`.

The pipeline is not a global tower/equipment/topology optimum. Cable prices, physical path diversity and realistic propagation are not modelled. Map backbone links are schematic, weighted by road distances.

Stage 8 models interference as a binary overlap of coverage discs. Real spectrum planning works
with signal-to-interference ratios, adjacent-channel leakage, power control and sectored
antennas, none of which are here; one channel is assigned per tower rather than per sector. The
licence price and the three-channel ceiling are calibrated constants, not quoted tariffs.

Stage 9 routes a single crew with no shift limit and no time windows, at one average speed
rather than traffic-dependent travel times. The downtime objective assumes a tower's customers
are fully offline until that tower is visited, which overstates the loss wherever a neighbouring
tower still covers some of them. Both exact solvers are capped by stop count and refuse rather
than truncate.

## Reports

```text
npm ci
npm run report
python tools/make_pdf.py
```

Both exports use `docs/report.md`. PDF export tries Chrome first, then rebuilds a temporary Word file and exports through installed Microsoft Word on Windows if Chrome cannot run. The fallback requires Node and Word. Word list continuations stay in one item, and separate numbered lists restart. The Node lockfile is tracked. Runtime requirements are separate from `requirements-dev.txt` for testing.

`RADIUS`, `BASE_COST`, `OPTIONS`, `TIER_BONUS` and `HEADROOM` in `interface.py` are calibrated together. Regenerate measurements after changing them.
