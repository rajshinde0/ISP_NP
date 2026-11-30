"""Stage 9: routing the maintenance crew, and the tour that is not the shortest.

Towers need people. Someone drives out to inspect them on a preventive round, and someone drives
out to fix them when stage 7's disruption knocks them over. One van, starting and ending at the
exchange, visiting every site that needs work. Minimising the drive is the TRAVELLING SALESMAN
PROBLEM on the road-distance closure the backbone already computes.

Four solvers, which is the same exact-vs-approximate spine as every other stage:

    nearest_neighbour   O(n^2)        drive to the closest place you have not been
    two_opt             O(n^2)/pass   un-cross the route, repeatedly
    mst_double          O(n^2)        a PROVABLE 2-approximation, reusing planner.prim
    held_karp           O(2^n n^2)    exact, Bellman 1962

E9 measured what that costs. Nearest neighbour gives up 0.986 km +/- 0.717 against the exact tour
(worse on 9 of 20 rounds, never better). 2-opt closed the gap completely - it matched the exact
tour on all 20, so the local search is enough here and the exponential solver is what proves it
rather than what is needed. mst_double came in at 1.146x optimal on average and 1.311x at worst
against its proven ceiling of 2.000: the guarantee is real and loose.

mst_double earns its place by being the only one with a guarantee. Walk the MST in preorder and
you traverse every edge at most twice, so the tour is at most 2 x MST <= 2 x OPT - the second
step because deleting any edge from the optimal tour leaves a spanning path, which is itself a
spanning tree and so costs at least the MST. That argument needs the TRIANGLE INEQUALITY to
shortcut repeated visits, which holds here because the matrix holds shortest ROAD distances: it
was measured, not assumed (0 violations in 125 triples), and a test asserts it.

                                  * * *

The reason this stage exists, though, is the second objective.

Minimising distance is what a dispatcher asks for, and it is the wrong question. What customers
feel is not how far the van drove, it is how long THEY were offline - and a tower with 400
customers waiting is not interchangeable with one that has 12. Weighting each stop's restoration
time by the customers waiting on it gives the TRAVELLING REPAIRMAN (or minimum latency) problem,
which is also NP-hard, and whose optimum is a DIFFERENT tour.

E8 measured this over 20 plans. The two optima chose the same tour on NONE of them, and the
shortest tour cost 359.4 customer-hours +/- 159.6 more downtime - worse on 20 runs out of 20,
better on none, the interval excluding 0. In relative terms it costs 15.0% +/- 7.3 more downtime
(0.4% at best, 67.2% at worst). What it buys is real: the downtime-optimal order drives 3.795 km
+/- 1.231 further. So the stage's finding is:

    The shortest repair route is not the fastest recovery. Optimising the dispatcher's metric
    costs the customer about 15% of their outage, and the two metrics never agreed once.

Both exact solvers refuse above interface.MAX_EXACT_STOPS rather than truncating the instance.
That is not defensiveness for its own sake: resilience._exact shipped exactly that bug, taking
the first max_actions of a price-sorted list and calling the result exhaustive, which made
"exact" lose to greedy. An exact solver that quietly solves a smaller problem is just a wrong
answer wearing a strong word.
"""
import math

import planner as P
from interface import CREW_SPEED_KMPH, MAX_EXACT_STOPS, REPAIR_HOURS_PER_SITE

MODES = ("maintenance", "repair")


# ---------------- what needs visiting ----------------
def visit_sites(state, mode="maintenance"):
    """Tower indices the crew has to reach.

    maintenance  every built tower - the quarterly inspection round, and the larger of the two
                 modes. An optimal stage-1 cover builds 4-10 towers, so in practice this stays
                 inside MAX_EXACT_STOPS and the exact tour is available; the ceiling bites on
                 greedy plans and larger candidate sets, which run to 20 towers.
    repair       only what stage 7 broke: failed towers, plus both ends of every cut link, since
                 a crew splicing a cable has to get to one end of it and may need the other.

    Repair sets are smaller still - a stress_test scenario yields two dead towers and one cut
    link. Neither mode reliably reaches the exponential wall on this planner's own instances,
    which is worth saying plainly rather than implying the exact solver is heroic here: it is
    cheap, and MAX_EXACT_STOPS exists for the cases where it would not be.
    """
    if mode not in MODES:
        raise ValueError(f"unknown mode {mode!r}; expected one of {MODES}")
    k = len(state.sites)
    if mode == "maintenance":
        return sorted(range(k))
    work = set(state.failed_towers)
    for link in state.failed_links:
        work |= set(link)
    return sorted(v for v in work if 0 <= v < k)


# ---------------- the two objectives ----------------
def travel_hours(metres):
    return metres / 1000.0 / CREW_SPEED_KMPH


def tour_cost(dm, tour):
    """Total metres of a CLOSED tour: every leg, plus the drive home."""
    if len(tour) < 2:
        return 0.0
    return sum(dm[tour[i]][tour[(i + 1) % len(tour)]] for i in range(len(tour)))


def restoration_times(dm, tour):
    """When each stop is back in service, in hours from the crew leaving the depot.

    The crew drives to a stop, then spends REPAIR_HOURS_PER_SITE on it; service returns when that
    finishes. The first stop is the depot itself, reached at time 0 but still needing its work
    done - which matters, because in repair mode the exchange tower can be one of the casualties.
    """
    out = {}
    t = 0.0
    for i, stop in enumerate(tour):
        if i:
            t += travel_hours(dm[tour[i - 1]][stop])
        t += REPAIR_HOURS_PER_SITE
        out[stop] = t
    return out


def downtime(dm, weights, tour):
    """Customer-hours lost: every stop's restoration time, weighted by the customers waiting.

    This is the objective the operator is actually judged on, and it ignores the drive home -
    nobody is offline while the van returns to the depot. `tour_cost` does count that leg, which
    is why the two objectives can prefer different tours even when the ordering looks similar.
    """
    rest = restoration_times(dm, tour)
    return sum(weights[s] * rest[s] for s in tour)


# ---------------- heuristics ----------------
def nearest_neighbour(dm, depot=0):
    """Always drive to the closest place not yet visited. O(n^2).

    The obvious thing a human dispatcher does, and it is Theta(log n)-approximate in the worst
    case - it strands a far stop until the end, then pays for the whole map to reach it.
    """
    n = len(dm)
    if n == 0:
        return []
    tour, seen = [depot], {depot}
    while len(tour) < n:
        cur = tour[-1]
        nxt = min((v for v in range(n) if v not in seen), key=lambda v: (dm[cur][v], v))
        tour.append(nxt)
        seen.add(nxt)
    return tour


def two_opt(tour, dm, max_passes=100):
    """Repeatedly reverse a segment when doing so shortens the closed tour.

    A 2-opt move replaces legs (a,b) and (c,d) with (a,c) and (b,d) by flipping the stretch from
    b to c. Geometrically it un-crosses the route. The depot stays at position 0 so the tour keeps
    a fixed start; the move can never lengthen the tour, so the loop terminates.
    """
    best = list(tour)
    n = len(best)
    if n < 4:
        return best
    for _ in range(max_passes):
        improved = False
        for i in range(1, n - 1):
            for j in range(i + 1, n):
                a, b = best[i - 1], best[i]
                c, d = best[j], best[(j + 1) % n]
                if a == c or b == d:
                    continue
                delta = (dm[a][c] + dm[b][d]) - (dm[a][b] + dm[c][d])
                # The strict -1e-9 rather than +1e-9 is documentary, not load-bearing: over 9,611
                # measured deltas on random instances, none landed in (0, 1e-9), so the looser
                # test would only ever have accepted cost-neutral flips (there were 400 of those,
                # all at the depot-adjacent indices). Kept strict because "only take improving
                # moves" is the intent, and a tolerance that happens to be wider than the
                # instances' resolution does not say so.
                if delta < -1e-9:
                    best[i:j + 1] = best[i:j + 1][::-1]
                    improved = True
        if not improved:
            break
    return best


def mst_double(dm, depot=0):
    """The 2-approximation: walk planner.prim's minimum spanning tree in preorder.

    A depth-first preorder of the MST is the doubled-MST Eulerian circuit with repeat visits
    shortcut away, and under the triangle inequality shortcutting never costs more. So

        tour <= 2 x MST <= 2 x OPT

    the second inequality because removing one edge from the optimal tour leaves a spanning tree.
    The only solver here that comes with a number attached to how wrong it can be.
    """
    n = len(dm)
    if n <= 1:
        return list(range(n))
    edges, _ = P.prim(dm)
    adj = {v: [] for v in range(n)}
    for a, b, _w in edges:
        adj[a].append(b)
        adj[b].append(a)
    tour, seen, stack = [], set(), [depot]
    while stack:
        u = stack.pop()
        if u in seen:
            continue
        seen.add(u)
        tour.append(u)
        for v in sorted(adj[u], reverse=True):      # reverse so the lowest index pops first
            if v not in seen:
                stack.append(v)
    return tour


# ---------------- exact ----------------
def _check_size(n, who):
    if n > MAX_EXACT_STOPS:
        raise ValueError(
            f"{who} would need 2^{n} x {n}^2 states for {n} stops, past the MAX_EXACT_STOPS "
            f"ceiling of {MAX_EXACT_STOPS}. Use a heuristic - but do not report it as exact.")


def _subset_dp(n, depot, step_cost, close_cost):
    """Shared Held-Karp machinery for both objectives.

    dp[mask][i] is the best cost of a route that has served `depot` plus the stops in `mask` and
    is standing at others[i]. Both objectives fit this shape because the extra cost of one more
    leg depends only on (mask, last, next) - for distance that is obvious, and for downtime it
    holds because the customers still waiting are exactly those not in `mask`, so their total
    weight is a function of the mask alone. That is the whole reason the repairman problem is
    solvable by the same O(2^n n^2) recurrence rather than needing time as a state variable.

    `step_cost(mask, frm, to)` is the cost of extending, `close_cost(last)` the cost of finishing.
    Returns (tour, cost).
    """
    others = [v for v in range(n) if v != depot]
    m = len(others)
    idx = {v: i for i, v in enumerate(others)}
    dp = [[math.inf] * m for _ in range(1 << m)]
    par = [[-1] * m for _ in range(1 << m)]
    for v in others:
        dp[1 << idx[v]][idx[v]] = step_cost(0, depot, v)
    for mask in range(1 << m):
        for i in range(m):
            cur = dp[mask][i]
            if cur == math.inf or not (mask >> i) & 1:
                continue
            for j in range(m):
                if (mask >> j) & 1:
                    continue
                nm = mask | (1 << j)
                c = cur + step_cost(mask, others[i], others[j])
                if c < dp[nm][j]:
                    dp[nm][j] = c
                    par[nm][j] = i
    full = (1 << m) - 1
    best, best_i = math.inf, -1
    for i in range(m):
        c = dp[full][i] + close_cost(others[i])
        if c < best:
            best, best_i = c, i
    if best_i < 0 or best == math.inf:
        raise ValueError("no tour visits every stop: the distance matrix is not fully connected")
    tour, mask, i = [], full, best_i
    while i != -1:
        tour.append(others[i])
        nxt = par[mask][i]
        mask ^= 1 << i
        i = nxt
    return [depot] + tour[::-1], best


def held_karp(dm, depot=0):
    """Shortest closed tour, exactly. O(2^n n^2) time, O(2^n n) space (Bellman 1962).

    Returns (tour, metres). The exponent is in the number of stops, which is why
    MAX_EXACT_STOPS exists: 15 stops is 7.4 million states and a tenth of a second, 20 stops is
    419 million and never finishes.
    """
    n = len(dm)
    if n == 0:
        raise ValueError("no stops to route")
    _check_size(n, "held_karp")
    if n == 1:
        return [depot], 0.0
    tour, cost = _subset_dp(n, depot,
                            step_cost=lambda mask, frm, to: dm[frm][to],
                            close_cost=lambda last: dm[last][depot])
    return tour, cost


def repairman_exact(dm, weights, depot=0):
    """The order that minimises CUSTOMER-HOURS lost, exactly. Same recurrence, different cost.

    Each step costs (drive + on-site hours) x (customers still waiting), and the customers still
    waiting are determined by the set already served - so the subset DP applies unchanged. The
    drive home is free: no one is offline during it, which is also why the returned tour is the
    best ORDERING and is merely closed afterwards so its distance stays comparable to Held-Karp's.

    Returns (tour, customer_hours).
    """
    n = len(dm)
    if n == 0:
        raise ValueError("no stops to route")
    _check_size(n, "repairman_exact")
    total = sum(weights)
    if n == 1:
        return [depot], total * REPAIR_HOURS_PER_SITE

    # Everyone in `mask`, plus the depot, has already been restored, so the weight still waiting
    # is a function of the mask alone. Tabulated over all 2^m masks up front - recomputing it
    # inside the DP's innermost loop would add a factor of n to an already exponential routine.
    others = [v for v in range(n) if v != depot]
    served = [0.0] * (1 << len(others))
    served[0] = weights[depot]
    for mask in range(1, 1 << len(others)):
        low = mask & -mask
        served[mask] = served[mask ^ low] + weights[others[low.bit_length() - 1]]

    def step(mask, frm, to):
        waiting = total - served[mask]
        return (travel_hours(dm[frm][to]) + REPAIR_HOURS_PER_SITE) * waiting

    # The depot's own repair block is paid before anyone is restored, so it is charged at the full
    # weight and is the same for every ordering - but it must be included for the reported figure
    # to equal downtime() on the same tour.
    opening = REPAIR_HOURS_PER_SITE * total
    tour, cost = _subset_dp(n, depot, step_cost=step, close_cost=lambda last: 0.0)
    return tour, cost + opening


# ---------------- the stage ----------------
def crew_plan(state, dm, weights, mode="maintenance", depot=None):
    """Route one crew over everything `mode` says needs work, by all four solvers plus the
    repairman objective, and score every resulting tour on BOTH objectives.

    `dm` is the k x k road-distance matrix stage 3 already built; `weights` is per-tower customers
    (or Mbps) waiting on that tower. Tours come back as tower indices, so the dashboard can draw
    them against the same `towers` list everything else uses.

    `exact_available` is False when there are too many stops for Held-Karp, and then the exact
    entries are absent rather than approximated. A missing exact answer is information; a
    fabricated one is not.
    """
    work = visit_sites(state, mode)
    depot = state.exchange if depot is None else depot
    stops = [depot] + [v for v in work if v != depot]
    n = len(stops)
    sub = [[dm[a][b] for b in stops] for a in stops]
    w = [weights[s] for s in stops]

    def out(tour):
        """Local stop indices back to tower indices, with both objectives scored."""
        return {"tour": [stops[i] for i in tour],
                "metres": tour_cost(sub, tour),
                "customer_hours": downtime(sub, w, tour)}

    plan = {"mode": mode, "depot": depot, "stops": stops, "n_stops": n,
            "exact_available": n <= MAX_EXACT_STOPS, "max_exact_stops": MAX_EXACT_STOPS,
            "total_weight": sum(w)}
    if n == 0:
        plan.update({"nearest_neighbour": None, "two_opt": None, "mst_double": None,
                     "shortest": None, "min_downtime": None})
        return plan

    nn = nearest_neighbour(sub, 0)
    plan["nearest_neighbour"] = out(nn)
    plan["two_opt"] = out(two_opt(nn, sub))
    plan["mst_double"] = out(mst_double(sub, 0))
    if plan["exact_available"]:
        plan["shortest"] = out(held_karp(sub, 0)[0])
        plan["min_downtime"] = out(repairman_exact(sub, w, 0)[0])
        short, quick = plan["shortest"], plan["min_downtime"]
        plan["objectives_agree"] = short["tour"] == quick["tour"]
        plan["downtime_penalty_pct"] = (
            100 * (short["customer_hours"] - quick["customer_hours"]) / quick["customer_hours"]
            if quick["customer_hours"] else 0.0)
        plan["detour_pct"] = (100 * (quick["metres"] - short["metres"]) / short["metres"]
                              if short["metres"] else 0.0)
    else:
        plan["shortest"] = plan["min_downtime"] = None
    return plan


def describe(plan):
    """A sentence for the dashboard. Says plainly when the exact answer is unavailable, and what
    choosing the dispatcher's objective costs the customer."""
    n = plan["n_stops"]
    if n == 0:
        return "Nothing needs a visit."
    if n == 1:
        return "Only the exchange needs a visit; no routing decision to make."
    head = f"{n} stops on the {plan['mode']} round. "
    if not plan["exact_available"]:
        best = min((plan[k] for k in ("nearest_neighbour", "two_opt", "mst_double")),
                   key=lambda p: p["metres"])
        return (head + f"Too many stops for an exact tour (ceiling {plan['max_exact_stops']}), so "
                f"the best heuristic tour is {best['metres'] / 1000:.1f} km. 2-opt and the "
                f"MST 2-approximation bound it; nothing here proves it optimal.")
    short, quick = plan["shortest"], plan["min_downtime"]
    text = head + f"Shortest tour {short['metres'] / 1000:.1f} km. "
    if plan["objectives_agree"]:
        text += "It also minimises customer downtime, which does not usually happen."
    else:
        text += (f"But driving it costs {short['customer_hours']:,.0f} customer-hours against "
                 f"{quick['customer_hours']:,.0f} for the downtime-optimal order - "
                 f"{plan['downtime_penalty_pct']:.0f}% worse for customers, bought with "
                 f"{plan['detour_pct']:.0f}% less driving.")
    return text
