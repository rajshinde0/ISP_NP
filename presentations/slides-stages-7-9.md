# Slide content for stages 7, 8 and 9

**Status: applied.** The deck now carries the VIT template and three new slides (15, 16, 17),
built from the content below. What remains manual is noted at the end of this file.

The deck originally stopped at stage 6. Slides A/B/E below were merged into the three that were
built; C, D and F are kept here as the fuller versions, in case the presentation is ever given
with more time than the current slot allows.

Each entry below is written to the deck's own pattern: a title, a one-line claim underneath it,
four to five bullets, a speaker note and a source line. Keeping them here means the wording is
version-controlled and reviewable, which a binary .pptx is not.

Every figure below is reproducible: `python experiments.py --runs 20` writes `experiments/`,
and the worked-example numbers come from technical_report.md sections 9.8 to 9.11.

---

## Slide A — after slide 11 (Network resilience)

**Title:** Resilience as a number, not a yes or no

**Claim line:** Tarjan answers whether a bridge exists; the Laplacian grades how close the
backbone is to splitting

**Bullets**
- Tarjan's bridge count is binary, and it reaches zero once redundancy is added — then it stops
  discriminating between a robust backbone and a barely-connected one
- The Laplacian `L = D − A` has eigenvalue 0 with multiplicity equal to the number of components,
  so `λ₂ > 0` is exactly "the backbone is connected"
- `λ₂` — the algebraic connectivity — keeps grading after Tarjan goes quiet; its eigenvector, the
  Fiedler vector, names the seam the backbone would tear along
- Default instance: `λ₂ = 0.631`, one piece, seam at T0–T1 and T1–T2
- Hand-written cyclic Jacobi eigensolver, `O(k³)` per sweep, under ten sweeps for k towers

**Speaker note:** Be explicit that this *explains* the backbone and changes no build decision.
If asked whether λ₂ is better than counting bridges — it is not, and experiment E6 says so.

**Source:** technical_report.md 5.x, spectral.py

---

## Slide B — after Slide A

**Title:** Stage 7 — breaking the network on purpose

**Claim line:** Six disruption types, two recovery strategies, and an auditor that trusts neither

**Bullets**
- Disruptions apply to a *copy* of the planned state: tower failure, link cut, capacity
  degradation, demand surge, and restorations
- Recovery buys discrete actions — activate a candidate tower stage 1 rejected, or lay an
  emergency link — then the flow is solved exactly. Choosing the actions is the NP-hard half
- `greedy` takes the best service-restored-per-cost action repeatedly; `exact` enumerates every
  subset and **refuses to run rather than truncate its candidate pool**
- `validate_recovery_plan` re-derives every plan from the damaged network, trusting none of the
  strategy's own reported numbers
- Worked instance: tower T3 fails and delivered bandwidth does **not** move — 2,510 Mbps before
  and after. The redundancy absorbed it, so the disruption cost 0 k$, and the panel reports the
  increment rather than the pre-existing 161 k$ shortfall

**Speaker note:** The last bullet is the one to dwell on — it was a real dashboard defect. The
total shortfall made a scenario that broke nothing look expensive.

**Source:** technical_report.md 9.9, resilience.py

---

## Slide C — after Slide B

**Title:** Stage 8 — frequency channels as graph colouring

**Claim line:** Overlapping towers cannot share a channel, so the channel plan is a proper
colouring — NP-complete for three colours or more

**Bullets**
- Radio is a shared medium: where two footprints meet on one frequency, a receiver hears both and
  decodes neither. 2.4 GHz has only three non-overlapping channels — 1, 6 and 11
- Interference graph → first-fit, DSATUR (Brélaz 1979), and exhaustive backtracking from the
  clique lower bound
- A clique of mutually overlapping towers forces one channel each, so `ω ≤ χ ≤ DSATUR`.
  **When the bounds meet, the greedy answer is certified optimal with nothing searched**
- Worked instance: T0, T1 and T2 all overlap → 3 channels unavoidable, 3 used, 45 k$ licence,
  proved in 7 explored nodes
- Measured over 20 plans: certified optimal **20/20**, and the exhaustive search never improved
  on DSATUR once

**Speaker note:** If asked whether DSATUR is always optimal or always beats first-fit — neither,
and the test suite pins counterexamples for both.

**Source:** technical_report.md 9.10, spectrum.py, experiments E7

---

## Slide D — after Slide C

**Title:** Stage 9 — the shortest tour is not the fastest recovery

**Claim line:** Same stops, same roads, two NP-hard objectives, and they never agree

**Bullets**
- One van leaves the exchange and visits the towers needing work. Minimising distance is the
  travelling salesman problem
- But customers feel *how long they were offline*, and T0 carries 380 of 663 customers while T3
  carries 34. Weighting arrival times by who is waiting is the **travelling repairman** problem
- Worked instance: shortest tour **12.12 km / 2,274 customer-hours**; downtime-optimal order
  **15.72 km / 2,175** — 29.7% more driving for 4.6% less downtime
- Over 20 plans the two optima chose the same tour **0 times**, and the shortest route cost
  **15.0% ± 7.3** more customer-downtime
- Solvers: nearest neighbour, 2-opt, MST doubling (a **provable 2-approximation**, valid because
  road distances satisfy the triangle inequality — asserted by a test, not assumed), Held-Karp

**Speaker note:** This is the strongest single result in the project. The headline is that
optimising the dispatcher's metric is paid for by the customer.

**Source:** technical_report.md 9.11, dispatch.py, experiments E8 and E9

---

## Slide E — replaces or follows slide 17 (Algorithm performance)

**Title:** Claims that carry their own uncertainty

**Claim line:** Nine experiments, paired on identical instances, each with a 95% confidence
interval

**Bullets**
- Paired design: both methods meet the **same** instance, so the difference is measured per
  instance rather than between two averages
- *An interval that excludes 0 is evidence of a real difference. An interval that includes 0 is
  not evidence of no difference — it is not evidence.*
- Significant: exact siting saves **13.90 k$ ± 7.12**; 1-median delivers **256 Mbps ± 236** more;
  min-cost flow is **81,158 ± 55,330** customer-metres shorter at identical service
- Null: exhaustive recovery costs ~35× the computation for **+0.36 k$ ± 0.47** — a difference we
  cannot measure; `λ₂` predicts damage **worse** than counting bridges (ρ = −0.311 vs +0.329)
- Mutation tested — deliberate bugs injected one at a time — at 9/9 and 8/9; the survivor was
  verified to be a genuine no-op rather than patched

**Speaker note:** The null results are the credibility argument. They were defined before the
answer was known, and reporting them is what makes the significant ones worth believing.

**Source:** experiments/findings.md, technical_report.md 10.4 and 10.5

---

## Slide F — replaces slide 20 (Project outcomes)

**Title:** What this project actually contributes

**Claim line:** The algorithms are textbook; the comparison is not

**Bullets**
- Ten stages, each posing a hard **discrete** choice followed by a part solved exactly — the same
  exact-versus-approximate question asked ten times over
- Every stage ships both methods and **measures what the approximation costs**, with sample sizes
  and confidence intervals rather than bare numbers
- Cross-stage effects that no single stage can see: the cheaper stage-1 build also needs
  **0.500 ± 0.284 fewer channels**, and min-cost flow shortens customer distance at no loss of
  service
- Three results contradict the reasoning that motivated the work, and are reported anyway
- 271 tests with brute-force oracles over every permutation and every colouring; three defects
  found by mutation testing and one by looking at a screenshot

**Speaker note:** If asked "what is novel?" — say the algorithms are standard and the comparison
is what is new, then give the stage 9 result. That is defensible from the data; a bigger claim
would not be.

**Source:** README.md, technical_report.md 1 and 14

---

## Slides that need a small edit rather than replacing

| Slide | What is now out of date |
|---|---|
| 4 — System architecture | Add `resilience.py`, `spectral.py`, `spectrum.py`, `dispatch.py`, `experiments.py` |
| 9 — Customer assignment | Max-flow is no longer the only assignment; min-cost flow breaks ties toward the nearer tower |
| 18 — Validation | Test count 115 → 271; add mutation testing |
| 19 — Limitations | "ignores interference" and "does not simulate outages" are both now false — the honest limits are narrower, see technical_report.md 12.5 |
| 21 — Backup: complexity map | Add min-cost flow, Jacobi, DSATUR, exact colouring, Held-Karp and the travelling repairman |


---

## What was applied, and what is still manual

Built by `scratchpad/build_deck.py` and verified by exporting slides to PNG through PowerPoint:

| | |
|---|---|
| VIT logo | top-left on all 27 slides, extracted from the WT deck's own template |
| Blue footer bar | `25A2FF`, "Department of Computer Engineering, VIT, Pune-37", on all 27 |
| Footer rework | the old "ISP Network Planner" label removed; the source line and slide number moved onto the bar |
| Titles | shifted right to 1.45 in so they clear the logo |
| Renumbering | every footer now reads `N / 27` |
| Title slide | college line and all four names with roll numbers filled in |
| New slide 15 | Stages 7 and 8 — recovery and spectrum |
| New slide 16 | Stage 9 — the shortest tour is not the fastest recovery |
| New slide 17 | Claims that carry their own uncertainty |
| Corrected | test count 115 → 271; mutation testing added; the interference, tie-breaking and outage claims that had become false |

**Still manual, and worth doing before submission:**

1. **Speaker notes** for slides 15 to 17. The notes in this file are written for that purpose.
2. Slide 4's architecture diagram still shows six pipeline boxes; the later-stage modules are
   named in the technical report but not drawn here.

Done since: the title slide carries the guide's name, and slide 16 now has a chart. The chart
plots each tour's **penalty on both objectives** rather than raw customer-hours. Two bars at
2,274 and 2,175 are a 4.6% gap that reads as "no difference" against a true zero baseline, and
cropping the axis to make it look bigger would overstate the result. Plotting 0% / 4.6% against
29.7% / 0% keeps an honest zero and makes the trade-off cross, which is the finding itself.
