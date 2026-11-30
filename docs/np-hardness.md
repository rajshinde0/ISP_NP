# Why Stage 1 is Hard: NP-Hardness, Approximation, and What We Measured

*Milestone 7 writeup. Companion to `bench/stage1_scaling.csv`, which holds the measurements
quoted throughout.*

Stage 1 — choosing the cheapest set of towers that still reaches every customer — is the NP-hard
tower-selection stage; general knapsack also requires a pseudo-polynomial qualification. This document says precisely
which problem it is, proves it NP-hard, explains why we nonetheless solve it exactly at the
sizes the demo uses, and states what greedy buys and what it costs.

---

## 1. The problem Stage 1 actually solves

**MIN-COST-COVER.**

- **Instance.** A finite universe $D$ of demand points; a family $S_1,\dots,S_m \subseteq D$ of
  coverage sets, one per candidate tower site; a cost $c_i \in \mathbb{Q}_{\ge 0}$ per site.
- **Feasible solution.** A subset $X \subseteq \{1,\dots,m\}$ with
  $\bigcup_{i \in X} S_i = D$.
- **Objective.** Minimise $\sum_{i \in X} c_i$.

In the code (`planner.py`): $D$ is the demand list, $S_i$ is `C[i]["mask"]` (a bitmask over $D$),
and $c_i$ is `C[i]["cost"]`. `exact_cover` returns an optimal $X$ only when search completes; `greedy_cover` returns an
approximate one.

### A precision worth stating explicitly

Each demand point also carries an integer weight $w_d$ (how many customers sit there). **The
weights do not affect what counts as optimal.** `exact_cover` minimises cost subject to *full*
coverage; the weights appear only in three heuristic places:

| Where | Role |
|---|---|
| `greedy_cover`'s ratio | ranks candidates by weight-covered-per-cost |
| `exact_cover`'s `order` | sorts candidates to find good incumbents early |
| `exact_cover`'s fractional bound | converts remaining weight into a cost lower bound |

So this is **min-cost set cover**, not *maximum coverage under a budget* — a different, also
NP-hard, problem that a reader skimming the code could easily mistake it for. Getting this
backwards in the report would be a real error: maximum coverage has a $1 - 1/e$ greedy
guarantee, which is not the bound that applies here.

---

## 2. The decision version is in NP

**DECIDE$(D, S, c, k)$:** does a feasible $X$ with $\sum_{i \in X} c_i \le k$ exist?

A candidate $X$ is a certificate of size at most $m$. Verifying it takes $O(m \cdot |D|)$: OR the
masks together, compare against the full mask, sum the costs. Polynomial, so
DECIDE $\in$ **NP**.

---

## 3. NP-hardness, by reduction from SET-COVER

**SET-COVER** (Karp, 1972 — one of the original 21 NP-complete problems): given a universe $U$,
a family $\mathcal{F}$ of subsets of $U$, and an integer $k$, is there a subfamily of at most $k$
sets whose union is $U$?

**Reduction.** Given a SET-COVER instance $(U, \mathcal{F}, k)$, build a DECIDE instance:

$$D := U, \qquad S_i := F_i \ \text{ for each } F_i \in \mathcal{F}, \qquad c_i := 1, \qquad
\text{budget} := k.$$

This is an identity map plus assigning unit costs — clearly polynomial time.

**Correctness.** With every $c_i = 1$, the cost of $X$ is exactly $|X|$. So a feasible $X$ with
$\sum_{i\in X} c_i \le k$ exists **iff** a subfamily of at most $k$ sets covers $U$. The two
instances are yes-instances together.

Therefore SET-COVER $\le_p$ DECIDE, so DECIDE is NP-hard; combined with §2 it is **NP-complete**,
and the optimisation problem MIN-COST-COVER is **NP-hard**. $\blacksquare$

Note the direction: we reduce the *known-hard* problem **to** ours. Ours is at least as hard.
Doing it the other way round would prove nothing about our problem's difficulty — a common slip
worth being ready for in the viva.

---

## 4. But our instances are geometric — does the hardness survive?

This is the objection that actually matters, and it is easy to miss.

Our generator never produces an arbitrary set system. `make_instance` builds each $S_i$ as

$$S_i = \{\, d \in D : \operatorname{dist}(\text{site}_i, d) \le r_{\text{tier}(i)} \,\}$$

— a **disc**. Restricting the instance family can make a hard problem easy: set cover is
NP-hard in general but solvable in polynomial time when the sets are intervals on a line. So
§3 does not by itself establish that *our* instances are hard.

They are. Covering a finite set of points in the plane by discs is itself NP-hard — the
classical result is Fowler, Paterson and Tanimoto (1981), *"Optimal packing and covering in the
plane are NP-complete"*, which shows covering points by unit squares (and by unit discs) is
NP-complete. Our version is at least as general: two radii rather than one, and non-uniform
costs. So the hardness is a property of the real problem, not an artifact of letting the solver
accept arbitrary bitmasks.

**Honest caveat, and good viva material.** Geometric covering problems are *easier to
approximate* than general set cover, even though both are NP-hard. Unit-disc cover admits a
PTAS (via shifted-grid or local-search techniques), whereas general set cover does not (§7). So
"why not use a PTAS?" is a fair question. Our answers:

1. Our discs are **not unit** — two tiers with a 2.25× radius ratio — and costs are non-uniform,
   so the standard unit-disc PTAS does not apply off the shelf.
2. At the sizes the demo runs, exact branch and bound finishes in **milliseconds** (§6). The runtime of a geometric approximation algorithm would require a separate implementation and measurement.

---

## 5. Polynomial stages and the knapsack qualification

Stage 1 is the outlier, which is exactly why the plan of action made it the headline.

| Stage | Problem | Algorithm | Complexity | Class |
|---|---|---|---|---|
| 0 | Connectivity | BFS | $O(V+E)$ | P |
| **1** | **Min-cost cover** | **Backtracking + B&B** | $O(2^{m})$ worst case | **NP-hard** |
| 1 | (approximation) | Cost-weighted greedy | $O(m^2 |D|)$ weighted bit visits | P |
| 2 | 0/1 knapsack | Dynamic programming | $O(nB)$ *pseudo-polynomial* | NP-hard in general |
| 3 | Minimum spanning tree | Prim | $O(k^2)$ + $k$ Dijkstras | P |
| 4 | Max-flow / min-cut | Edmonds–Karp | $O(VE^2)$ | P |
| 5 | Shortest path | Dijkstra (binary heap) | $O((V+E)\log V)$ | P |

**Stage 2 deserves a footnote.** 0/1 knapsack is NP-hard too, but our DP runs in $O(nB)$ where
$B$ is the budget — *pseudo*-polynomial, because $B$ is a numeric value whose encoding takes
$\log B$ bits, so $O(nB)$ is exponential in the input *size*. It is fast here only because $B$ is
a small integer (≤ 29 k$). Claiming "we solve an NP-hard problem in polynomial time" in the
report would be wrong; the correct statement is that knapsack is only *weakly* NP-hard and admits
a pseudo-polynomial DP. Set cover, by contrast, is **strongly** NP-hard — no such DP exists for
it unless P = NP.

---

## 6. Why we can still solve Stage 1 exactly

Worst case is $O(2^m)$ and we do not escape it. What we do is make the *typical* case tractable
with three pruning rules in `exact_cover`, all of which only ever discard branches that cannot
contain a strictly better solution:

1. **Greedy warm start.** Seed the incumbent with `greedy_cover`'s answer, so the bound is
   already good at the root instead of $\infty$.
2. **Feasibility cuts.** Abandon a branch when its partial cost already meets the incumbent
   (`cost >= best[0]`), or when the union of all *remaining* candidates cannot finish the cover
   (`(cov | suffix[i]) != full`).
3. **Fractional lower bound.** Among candidates still available, take the best
   cost-per-weight ratio $\rho$; covering the remaining weight $W$ cannot possibly cost less
   than $\rho W$. If $\text{cost} + \rho W \ge$ incumbent, prune. This is a relaxation — it lets
   sets be taken fractionally — so it never over-estimates and never prunes a real optimum.

### What that buys, measured

Current measurements are in `bench/stage1_scaling.csv` and the main report, regenerated with `python bench.py`. At 24 candidates the completed counts are 30,799,999 naive nodes versus 676 B&B nodes, a reduction of 45,562 times. At 28 candidates B&B completes while naive search hits 20 seconds. Timing and the truncated incumbent depend on the machine. A timed-out search has `optimal=False`; its gap against the true optimum is unknown unless another completed solve establishes it.

---

## 7. What greedy gives up

**Guarantee (Chvátal, 1979).** The cost-weighted greedy heuristic returns a cover of cost at
most $H(d) \cdot \text{OPT}$, where $H(n) = \sum_{k=1}^{n} 1/k \le \ln n + 1$ and $d$ is the size
of the largest set.

*Proof sketch (charging).* When greedy selects a set of cost $c$ that newly covers $t$ elements,
charge $c/t$ to each of those $t$ elements. Greedy's total cost is the sum of all charges. Now
fix any set $S^*$ in an optimal cover and list its elements $e_1,\dots,e_p$ in the order greedy
covered them. At the moment $e_j$ was covered, $S^*$ still had at least $p-j+1$ uncovered
elements, so $S^*$ offered a ratio of at most $c(S^*)/(p-j+1)$ — and greedy chose something at
least as good. Hence $\text{charge}(e_j) \le c(S^*)/(p-j+1)$, and

$$\sum_{j=1}^{p} \text{charge}(e_j) \;\le\; c(S^*) \sum_{j=1}^{p} \frac{1}{p-j+1} \;=\; c(S^*)\,H(p).$$

Summing over the sets of the optimal cover accounts for every element at least once, giving
$\text{greedy} \le H(d) \cdot \text{OPT}$. $\blacksquare$

**The weighted form used here.** Our greedy ranks on *weight* covered per cost, not count per
cost. That is the same algorithm run on an instance where a demand point of weight $w$ is $w$
identical copies — so the bound holds with $d$ = the largest total *weight* of any single set.
`test_greedy_is_never_better_than_exact_and_honours_its_bound` checks exactly this form. (An
earlier draft of that test used $H(|D|)$, the unit-weight bound, which is not guaranteed for
weighted instances — it passed on every seed tried but was not sound.)

**The bound is essentially tight**, so this is not pessimism: there are instances forcing greedy
to $\Omega(\log n) \cdot \text{OPT}$.

**Distinguish unrestricted and geometric set cover.** Feige and Dinur-Steurer establish logarithmic approximation hardness for unrestricted set systems. This does not transfer directly to the discs generated here. Weighted disk cover admits constant-factor approximations; see Chan, Grant, Koenemann and Sharpe, *Weighted Capacitated, Priority, and Geometric Set Cover via Improved Quasi-Uniform Sampling* (SODA 2012), https://doi.org/10.1137/1.9781611973099.125. Greedy is a simple baseline with a valid H(d) bound, not the best possible geometric approximation.

### What we actually observed

Across seeds 0–9 at $m = 20$, greedy was **strictly more expensive than the optimum on 8 of 10
instances**, by up to **62%**. Comfortably inside the $H(d)$ guarantee, but far from free — and a
direct demonstration that the NP-hardness has a *price*, which is the point the plan wanted the
demo to land.

---

## 8. Stage 8: channel assignment is graph colouring

Build the **interference graph** $H$ on the towers actually built: an edge $\{i,j\}$ whenever
towers $i$ and $j$ have overlapping coverage, because then some point hears both and they cannot
share a frequency. A legal channel assignment is exactly a **proper colouring** of $H$, and the
minimum number of channels is the **chromatic number** $\chi(H)$.

Deciding $\chi(H) \le k$ is NP-complete for every fixed $k \ge 3$ (Karp 1972); for $k = 2$ it is
in P, since 2-colourability is bipartiteness and a BFS settles it.

**Does the hardness survive our geometry?** As in §4, the instances are not adversarial: the
interference graph of a set of discs in the plane is a *unit-disk-like* graph, not an arbitrary
one. Colouring remains NP-hard for unit disk graphs (Clark, Colbourn and Johnson 1990), so the
general hardness does carry over. But hardness in the worst case says nothing about our instances,
and E7 found they are easy: the clique bound $\omega(H) \le \chi(H)$ met DSATUR's answer on
20 plans out of 20, certifying optimality without any search. That is a property of networks whose
towers an optimal set cover has already spread out, not a property of the problem.

**Bounds used.** $\omega(H) \le \chi(H) \le \Delta(H) + 1$ always, and by **Brooks' theorem**
(1941) $\chi(H) \le \Delta(H)$ unless a component is complete or an odd cycle. Greedy first-fit
attains $\Delta + 1$; DSATUR usually does much better but is **not** optimal in general, and does
**not** dominate first-fit - both facts are pinned by counterexamples in `tests/test_spectrum.py`.

## 9. Stage 9: two NP-hard objectives over the same tour

The crew round is the **travelling salesman problem** over the road-distance closure. TSP is
NP-hard (Karp 1972), and metric TSP admits no polynomial approximation better than $123/122$
unless P = NP (Karpinski, Lampis and Schmied 2015).

Our distance matrix is **metric** - the entries are shortest road distances, so the triangle
inequality holds by construction and is checked by a test rather than assumed. That makes the
classical **2-approximation** valid: a preorder walk of the MST traverses each tree edge at most
twice and shortcuts legally, giving $\mathrm{tour} \le 2 \cdot \mathrm{MST} \le 2 \cdot
\mathrm{OPT}$, the last step because deleting an edge from the optimal tour leaves a spanning
tree. Christofides' $3/2$ is **out of scope**: it needs a minimum-weight perfect matching on the
odd-degree vertices, which is a project in itself.

Exactly, Held-Karp solves TSP by dynamic programming over subsets in $O(2^n n^2)$ time and
$O(2^n n)$ space - exponential, but a decisive improvement on the $O(n!)$ of enumerating tours.

**The second objective.** Minimising total distance is not what customers experience. Weighting
each stop's restoration time by the customers waiting on it gives the **travelling repairman**
(minimum latency) problem, which is also NP-hard, and which has a *different* optimum.

It yields to the same subset DP for a reason worth stating: the extra cost of one more leg is
$(\text{drive} + \text{on-site}) \times (\text{weight still waiting})$, and the weight still
waiting depends only on the *set* already served - which is the DP's mask. So time never has to
enter the state, and the recurrence stays $O(2^n n^2)$.

E8 measured the gap between the two optima on 20 plans: they never once chose the same tour, and
the distance-optimal tour cost **15.0% +/- 7.3** more customer-downtime. Optimising the wrong one
of two NP-hard objectives is not a rounding error.

---

## 10. Summary for the report

1. Stage 1 is min-cost set cover: **NP-hard** by reduction from SET-COVER, and still NP-hard
   restricted to the disc-coverage instances we actually generate.
2. Its decision version is **NP-complete**.
3. Exact solution is exponential in the worst case; branch and bound with a greedy warm start,
   feasibility cuts and a fractional lower bound makes it practical to $m = 40$ here — cutting
   the search tree by up to **45,562×** against the same recursion unpruned.
4. Greedy guarantees $H(d) \le \ln d + 1$ times optimal for integer demand weights. Geometric algorithms can improve on the general bound.
5. Stage 8 is graph colouring: **NP-complete** for $k \ge 3$ colours, and still NP-hard on
   the unit-disk-like interference graphs we generate - but easy in practice here, because the
   clique lower bound certified the greedy answer as optimal on 20 of 20 plans.
6. Stage 9 is TSP, **NP-hard**, with a metric 2-approximation available because road distances
   satisfy the triangle inequality; the same round under the customer-weighted objective is the
   equally NP-hard **travelling repairman** problem, whose optimum differs - measured at 15.0%
   +/- 7.3 more downtime for the distance-optimal tour.
7. Every other stage is genuinely polynomial, except stage 2's knapsack, which is
   *pseudo*-polynomial and fast only because the budget is a small number.

---

## References

Verify these against your course's citation requirements before submission — the arguments above
stand on their own, but page and edition details are not checked here.

- R. M. Karp (1972). *Reducibility Among Combinatorial Problems.* Complexity of Computer
  Computations. — set cover / minimum cover NP-completeness.
- V. Chvátal (1979). *A Greedy Heuristic for the Set-Covering Problem.* Mathematics of
  Operations Research 4(3). — the $H(n)$ bound for weighted set cover.
- R. J. Fowler, M. S. Paterson, S. L. Tanimoto (1981). *Optimal packing and covering in the
  plane are NP-complete.* Information Processing Letters 12(3). — geometric covering hardness.
- U. Feige (1998). *A Threshold of $\ln n$ for Approximating Set Cover.* Journal of the ACM
  45(4).
- I. Dinur, D. Steurer (2014). *Analytical Approach to Parallel Repetition.* STOC. — $\ln n$
  hardness under P ≠ NP.
- D. Brélaz (1979). *New methods to color the vertices of a graph.* Communications of the ACM
  22(4). — DSATUR.
- R. L. Brooks (1941). *On colouring the nodes of a network.* Mathematical Proceedings of the
  Cambridge Philosophical Society 37(2). — $\chi \le \Delta$ with two exceptions.
- B. N. Clark, C. J. Colbourn, D. S. Johnson (1990). *Unit disk graphs.* Discrete Mathematics
  86(1–3). — colouring unit disk graphs is NP-hard.
- R. Bellman (1962). *Dynamic Programming Treatment of the Travelling Salesman Problem.* Journal
  of the ACM 9(1). — the $O(2^n n^2)$ subset DP, independently Held and Karp (1962).
- M. Karpinski, M. Lampis, R. Schmied (2015). *New inapproximability bounds for TSP.* Journal of
  Computer and System Sciences 81(8). — the $123/122$ metric-TSP threshold.
- A. Blum, P. Chalasani, D. Coppersmith, B. Pulleyblank, P. Raghavan, M. Sudan (1994). *The
  minimum latency problem.* STOC. — the travelling repairman objective.
- T. H. Cormen, C. E. Leiserson, R. L. Rivest, C. Stein. *Introduction to Algorithms* — greedy
  set cover, Edmonds–Karp, Prim, Dijkstra, knapsack DP, MST-doubling for metric TSP.
