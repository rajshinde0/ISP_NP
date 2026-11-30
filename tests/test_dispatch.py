"""Stage 9: crew routing, both objectives.

A tour is the easiest thing in this project to be confidently wrong about: any permutation looks
like an answer, and a cost that is merely low looks like a cost that is optimal. So the exact
solvers are checked against brute force over every permutation, the approximation is checked
against its own proven bound, and the two objectives are checked against each other - each must
win the one it optimises, or one of them is not optimising what it claims.
"""
import itertools
import math
import random

import pytest

import dispatch as X
import planner as P
import resilience as R
from interface import MAX_EXACT_STOPS, REPAIR_HOURS_PER_SITE


# ---------------- helpers ----------------
def euclidean_matrix(points):
    """A guaranteed-metric distance matrix, so the 2-approximation's precondition holds."""
    return [[math.dist(a, b) for b in points] for a in points]


def random_points(rng, n, span=1000.0):
    return [(rng.uniform(0, span), rng.uniform(0, span)) for _ in range(n)]


def brute_force_tour(dm, depot=0):
    """Shortest closed tour by trying every order. O(n!) and deliberately so."""
    n = len(dm)
    others = [v for v in range(n) if v != depot]
    best, best_tour = math.inf, None
    for perm in itertools.permutations(others):
        tour = [depot] + list(perm)
        c = X.tour_cost(dm, tour)
        if c < best:
            best, best_tour = c, tour
    return best_tour, best


def brute_force_downtime(dm, weights, depot=0):
    n = len(dm)
    others = [v for v in range(n) if v != depot]
    best, best_tour = math.inf, None
    for perm in itertools.permutations(others):
        tour = [depot] + list(perm)
        c = X.downtime(dm, weights, tour)
        if c < best:
            best, best_tour = c, tour
    return best_tour, best


# ---------------- the exact tour is exact ----------------
def test_held_karp_matches_brute_force():
    """The whole point of having an exponential solver is that it is right."""
    rng = random.Random(1)
    for trial in range(40):
        n = rng.randint(2, 8)
        dm = euclidean_matrix(random_points(rng, n))
        _, exact = X.held_karp(dm)
        _, brute = brute_force_tour(dm)
        assert exact == pytest.approx(brute), f"trial {trial}, n={n}"


def test_held_karp_returns_a_real_tour():
    """A cost with no valid tour behind it would pass the cost test above and still be useless."""
    rng = random.Random(2)
    for _ in range(30):
        n = rng.randint(2, 9)
        dm = euclidean_matrix(random_points(rng, n))
        tour, cost = X.held_karp(dm)
        assert tour[0] == 0, "the tour must start at the depot"
        assert sorted(tour) == list(range(n)), "every stop exactly once"
        assert X.tour_cost(dm, tour) == pytest.approx(cost), "reported cost is not this tour's"


def test_known_optimal_shapes():
    """Two instances whose optimum is known without a solver."""
    # Points evenly on a circle: the optimum is to go round.
    for n in (4, 6, 8):
        pts = [(math.cos(2 * math.pi * i / n), math.sin(2 * math.pi * i / n)) for i in range(n)]
        dm = euclidean_matrix(pts)
        _, cost = X.held_karp(dm)
        chord = 2 * math.sin(math.pi / n)
        assert cost == pytest.approx(n * chord), f"circle of {n} should cost {n} chords"
    # Points on a line: the van must go out and come back, so twice the span.
    dm = euclidean_matrix([(x, 0.0) for x in (0, 1, 4, 9, 13)])
    _, cost = X.held_karp(dm)
    assert cost == pytest.approx(26.0)


# ---------------- the 2-approximation really is one ----------------
def test_mst_double_never_exceeds_twice_the_optimum():
    """The theorem, checked rather than cited. If this ever fails, either the walk is not a
    preorder of the MST or the matrix is not metric - and it names which."""
    rng = random.Random(3)
    worst = 0.0
    for _ in range(60):
        n = rng.randint(3, 10)
        dm = euclidean_matrix(random_points(rng, n))
        _, opt = X.held_karp(dm)
        approx = X.tour_cost(dm, X.mst_double(dm))
        assert opt > 0
        ratio = approx / opt
        assert ratio <= 2.0 + 1e-9, f"2-approximation gave {ratio:.3f} x optimal"
        worst = max(worst, ratio)
    assert worst > 1.0, "mst_double was optimal on every instance; it is not being exercised"


def test_mst_double_visits_everything_once_from_the_depot():
    rng = random.Random(4)
    for _ in range(30):
        n = rng.randint(1, 12)
        dm = euclidean_matrix(random_points(rng, n))
        depot = rng.randrange(n)
        tour = X.mst_double(dm, depot)
        assert tour[0] == depot and sorted(tour) == list(range(n))


def test_the_road_distance_matrix_is_metric():
    """mst_double's bound depends on the triangle inequality. It holds because these are shortest
    road distances - but 'it must hold' is how wrong assumptions get shipped, so check it."""
    G, _ = P.largest_component(P.synthetic_graph(n=30))
    D, C, _ = P.make_instance(G, 60, 20, 1)
    sites = P.greedy_cover(C, D)["sites"]
    dm = P.road_distance_matrix(G, [C[s]["node"] for s in sites])
    k = len(dm)
    for a in range(k):
        for b in range(k):
            for c in range(k):
                assert dm[a][b] <= dm[a][c] + dm[c][b] + 1e-6, \
                    f"triangle inequality fails at {a},{b} via {c}"


# ---------------- the heuristics behave ----------------
def test_nearest_neighbour_is_never_better_than_optimal_and_sometimes_much_worse():
    rng = random.Random(5)
    worst = 1.0
    for _ in range(50):
        n = rng.randint(3, 10)
        dm = euclidean_matrix(random_points(rng, n))
        _, opt = X.held_karp(dm)
        nn = X.tour_cost(dm, X.nearest_neighbour(dm))
        assert nn >= opt - 1e-9, "nearest neighbour beat the optimum"
        worst = max(worst, nn / opt)
    assert worst > 1.10, f"nearest neighbour was within {worst:.3f} of optimal every time"


def test_two_opt_never_worsens_its_input_and_usually_improves_it():
    rng = random.Random(6)
    improved = 0
    trials = 60
    for _ in range(trials):
        n = rng.randint(4, 14)
        dm = euclidean_matrix(random_points(rng, n))
        start = X.nearest_neighbour(dm)
        before = X.tour_cost(dm, start)
        after_tour = X.two_opt(start, dm)
        after = X.tour_cost(dm, after_tour)
        assert after <= before + 1e-9, "2-opt lengthened the tour"
        assert after_tour[0] == start[0], "2-opt moved the depot"
        assert sorted(after_tour) == list(range(n))
        improved += after < before - 1e-9
    assert improved > trials // 4, f"2-opt improved only {improved}/{trials} tours"


def test_tour_cost_is_invariant_under_reversal():
    """A symmetric matrix means driving the loop backwards costs the same. If this fails, a leg
    is being counted in one direction only."""
    rng = random.Random(7)
    for _ in range(30):
        n = rng.randint(3, 9)
        dm = euclidean_matrix(random_points(rng, n))
        tour = [0] + rng.sample(range(1, n), n - 1)
        back = [tour[0]] + tour[1:][::-1]
        assert X.tour_cost(dm, tour) == pytest.approx(X.tour_cost(dm, back))


# ---------------- the two objectives ----------------
def test_repairman_matches_brute_force():
    rng = random.Random(8)
    for trial in range(30):
        n = rng.randint(2, 7)
        dm = euclidean_matrix(random_points(rng, n))
        w = [rng.randint(1, 50) for _ in range(n)]
        _, exact = X.repairman_exact(dm, w)
        _, brute = brute_force_downtime(dm, w)
        assert exact == pytest.approx(brute), f"trial {trial}, n={n}"


def test_repairmans_reported_cost_equals_scoring_its_own_tour():
    """Regression shape: a solver that reports a cost its own tour does not have is the circular
    self-assessment this project has been caught by before."""
    rng = random.Random(9)
    for _ in range(30):
        n = rng.randint(1, 8)
        dm = euclidean_matrix(random_points(rng, n))
        w = [rng.randint(1, 40) for _ in range(n)]
        tour, cost = X.repairman_exact(dm, w)
        assert X.downtime(dm, w, tour) == pytest.approx(cost)


def test_each_solver_wins_its_own_objective():
    """The finding of this stage, pinned. Held-Karp must own distance and the repairman must own
    customer-hours; if either loses its own metric, it is not solving what its name says."""
    rng = random.Random(10)
    for trial in range(40):
        n = rng.randint(3, 8)
        dm = euclidean_matrix(random_points(rng, n))
        w = [rng.randint(1, 60) for _ in range(n)]
        st, _ = X.held_karp(dm)
        qt, _ = X.repairman_exact(dm, w)
        assert X.tour_cost(dm, st) <= X.tour_cost(dm, qt) + 1e-9, \
            f"trial {trial}: the repairman found a shorter tour than Held-Karp"
        assert X.downtime(dm, w, qt) <= X.downtime(dm, w, st) + 1e-9, \
            f"trial {trial}: Held-Karp found a lower-downtime order than the repairman"


def test_the_shortest_tour_is_usually_not_the_fastest_recovery():
    """The documented headline. Measured at 10/10 on real plans when the plan was written, so a
    run where they always coincide means the claim in the docs needs re-measuring, not that the
    test is wrong."""
    G, _ = P.largest_component(P.synthetic_graph(n=36))
    differ = 0
    total = 0
    for seed in range(8):
        D, C, _ = P.make_instance(G, 70, 24, seed)
        sites = P.greedy_cover(C, D)["sites"]
        dm = P.road_distance_matrix(G, [C[s]["node"] for s in sites])
        k = min(len(dm), 9)
        dm = [row[:k] for row in dm[:k]]
        w = [P.assign_customers(G, C, D, sites)[i] for i in range(k)]
        st, _ = X.held_karp(dm)
        qt, _ = X.repairman_exact(dm, w)
        total += 1
        differ += st != qt
    assert differ >= total // 2, \
        f"the two objectives agreed on {total - differ}/{total} plans; docs claim they rarely do"


def test_restoration_times_charge_the_depot_and_accumulate():
    dm = [[0.0, 30000.0], [30000.0, 0.0]]          # 30 km apart
    rest = X.restoration_times(dm, [0, 1])
    assert rest[0] == pytest.approx(REPAIR_HOURS_PER_SITE)
    assert rest[1] == pytest.approx(REPAIR_HOURS_PER_SITE + 1.0 + REPAIR_HOURS_PER_SITE)
    assert X.downtime(dm, [1, 2], [0, 1]) == pytest.approx(
        1 * rest[0] + 2 * rest[1])


def test_downtime_ignores_the_drive_home_but_tour_cost_does_not():
    """They score different things on purpose, and that is why their optima can differ."""
    dm = euclidean_matrix([(0, 0), (10, 0), (10, 10)])
    tour = [0, 1, 2]
    assert X.tour_cost(dm, tour) > X.tour_cost(dm[:2], [0, 1]) / 2    # includes the closing leg
    rest = X.restoration_times(dm, tour)
    assert max(rest.values()) == pytest.approx(rest[2]), "the last stop is restored last"
    assert 0 not in [v for v in rest.values()], "every stop takes at least its on-site hours"


# ---------------- refusing to fake an exact answer ----------------
def test_the_exact_solvers_raise_rather_than_truncate():
    """The bug resilience._exact actually shipped: silently solving a smaller instance and
    reporting the answer as exhaustive."""
    n = MAX_EXACT_STOPS + 1
    dm = [[0.0 if i == j else 1.0 for j in range(n)] for i in range(n)]
    with pytest.raises(ValueError, match="MAX_EXACT_STOPS"):
        X.held_karp(dm)
    with pytest.raises(ValueError, match="MAX_EXACT_STOPS"):
        X.repairman_exact(dm, [1.0] * n)


def test_an_unreachable_stop_is_an_error_not_a_cheap_tour():
    """An infinite leg means the road graph cannot get there. Returning a tour that skips it, or
    one costing inf, would both be worse than saying so."""
    dm = [[0.0, 1.0, math.inf], [1.0, 0.0, math.inf], [math.inf, math.inf, 0.0]]
    with pytest.raises(ValueError, match="not fully connected"):
        X.held_karp(dm)


def test_degenerate_stop_counts():
    assert X.held_karp([[0.0]]) == ([0], 0.0)
    assert X.repairman_exact([[0.0]], [5.0])[1] == pytest.approx(5.0 * REPAIR_HOURS_PER_SITE)
    assert X.nearest_neighbour([]) == []
    assert X.mst_double([]) == []
    assert X.tour_cost([[0.0]], [0]) == 0.0
    with pytest.raises(ValueError, match="no stops"):
        X.held_karp([])
    two = euclidean_matrix([(0, 0), (3, 4)])
    assert X.held_karp(two)[1] == pytest.approx(10.0), "out and back over a 5-unit gap"


# ---------------- visit sets and the stage end to end ----------------
def _planned(seed=1, scenario=None):
    G, _ = P.largest_component(P.synthetic_graph(n=36))
    D, C, _ = P.make_instance(G, 70, 24, seed)
    sites = P.greedy_cover(C, D)["sites"]
    mbps = 5
    nearest = P.assign_customers(G, C, D, sites)
    caps, _, _ = P.equip_towers(C, sites, [nearest[i] * mbps for i in range(len(sites))])
    nodes = [C[s]["node"] for s in sites]
    edges, _, dm = P.backbone(G, nodes, extra_links=2)
    exch = P.choose_exchange(dm, "median")
    state = R.plan_state(sites, caps, edges, exch, D)
    if scenario:
        state, _ = R.run_scenario(state, scenario, rng=random.Random(seed))
    return G, C, D, state, dm, nearest


def test_visit_sites_modes():
    G, C, D, state, dm, _ = _planned(seed=1)
    everything = X.visit_sites(state, "maintenance")
    assert everything == sorted(range(len(state.sites)))
    assert X.visit_sites(state, "repair") == [], "a healthy network needs no repair visit"
    broken, _ = R.run_scenario(state, "stress_test", rng=random.Random(3))
    repair = X.visit_sites(broken, "repair")
    assert repair, "a stress test should produce something to fix"
    assert set(repair) >= set(broken.failed_towers)
    for link in broken.failed_links:
        assert set(link) <= set(repair), "both ends of a cut cable must be reachable"
    with pytest.raises(ValueError, match="unknown mode"):
        X.visit_sites(state, "vibes")


def test_crew_plan_is_self_consistent_and_scores_both_objectives():
    G, C, D, state, dm, nearest = _planned(seed=2)
    plan = X.crew_plan(state, dm, nearest, mode="maintenance")
    assert plan["depot"] == state.exchange
    assert plan["stops"][0] == state.exchange, "the crew leaves from the exchange"
    assert sorted(plan["stops"]) == sorted(range(len(state.sites)))
    for key in ("nearest_neighbour", "two_opt", "mst_double"):
        entry = plan[key]
        assert sorted(entry["tour"]) == sorted(plan["stops"])
        assert entry["tour"][0] == state.exchange
        assert entry["metres"] > 0 and entry["customer_hours"] > 0
    if plan["exact_available"]:
        short, quick = plan["shortest"], plan["min_downtime"]
        for entry in (short, quick):
            assert sorted(entry["tour"]) == sorted(plan["stops"])
        assert short["metres"] <= plan["two_opt"]["metres"] + 1e-6
        assert short["metres"] <= plan["mst_double"]["metres"] + 1e-6
        assert quick["customer_hours"] <= short["customer_hours"] + 1e-6
        assert plan["downtime_penalty_pct"] >= -1e-9
    assert X.describe(plan)


def test_crew_plan_in_repair_mode_handles_a_failed_exchange():
    """The probe found this really happens: the exchange tower can itself be one of the
    casualties, so the depot is a stop needing work rather than a special case."""
    G, C, D, state, dm, nearest = _planned(seed=3)
    broken, _ = R.run_scenario(state, "stress_test", rng=random.Random(3))
    plan = X.crew_plan(broken, dm, nearest, mode="repair")
    assert plan["stops"][0] == broken.exchange
    assert len(set(plan["stops"])) == len(plan["stops"]), "no stop appears twice"
    if broken.exchange in broken.failed_towers:
        assert broken.exchange in plan["stops"]
    assert X.describe(plan)


def test_crew_plan_says_so_instead_of_faking_it_when_there_are_too_many_stops():
    G, C, D, state, dm, nearest = _planned(seed=2)
    k = len(state.sites)
    if k > MAX_EXACT_STOPS:
        plan = X.crew_plan(state, dm, nearest, mode="maintenance")
        assert plan["exact_available"] is False
        assert plan["shortest"] is None and plan["min_downtime"] is None
        assert "Too many stops" in X.describe(plan)
    else:
        pytest.skip(f"this instance has {k} towers, inside the exact ceiling")


def test_nothing_to_do_is_not_an_error():
    G, C, D, state, dm, nearest = _planned(seed=1)
    plan = X.crew_plan(state, dm, nearest, mode="repair")
    assert plan["n_stops"] <= 1
    assert X.describe(plan)


# ---------------- the heuristics are the algorithms they claim to be ----------------
# These three tests exist because mutation testing found that nothing in this file distinguished
# nearest_neighbour from FARTHEST-neighbour, or a depth-first walk of the MST from a breadth-first
# one. Both mutants passed every other test here: the bound and monotonicity checks constrain how
# GOOD a tour is, and say nothing about which algorithm produced it.
def test_nearest_neighbour_really_goes_to_the_nearest():
    """Every hop must be to the closest unvisited stop - not merely to a stop that yields a
    not-better-than-optimal tour, which farthest-neighbour also does."""
    rng = random.Random(31)
    for _ in range(40):
        n = rng.randint(3, 12)
        dm = euclidean_matrix(random_points(rng, n))
        tour = X.nearest_neighbour(dm)
        seen = {tour[0]}
        for a, b in zip(tour, tour[1:]):
            rest = [v for v in range(n) if v not in seen]
            assert dm[a][b] == pytest.approx(min(dm[a][v] for v in rest)), \
                f"hop {a}->{b} was not the nearest unvisited stop"
            seen.add(b)


def test_nearest_neighbour_on_a_hand_checked_line():
    """Stops at 0, 100, 10, 50 on a line. From the depot the nearest is the one at 10, then 50,
    then 100. Farthest-first would set off for 100 immediately."""
    dm = euclidean_matrix([(0, 0), (100, 0), (10, 0), (50, 0)])
    assert X.nearest_neighbour(dm, 0) == [0, 2, 3, 1]


def test_mst_double_walks_the_spanning_tree_depth_first():
    """The 2x guarantee comes from shortcutting a doubled-MST Eulerian circuit, and that circuit
    is a PREORDER depth-first walk. A breadth-first walk of the same tree is a different tour with
    no such proof - and on small Euclidean instances it usually still lands under 2x, so the bound
    test cannot tell them apart and this one has to.

    Four points whose MST branches at the depot: 0-1, 0-2, and 1-3. Depth-first goes 0, 1, 3 and
    only then backtracks to 2. Breadth-first would take 2 before 3.
    """
    dm = euclidean_matrix([(0, 0), (10, 0), (0, 10), (20, 0)])
    assert P.prim(dm)[0] == [(0, 1, 10.0), (0, 2, 10.0), (1, 3, 10.0)], \
        "this instance no longer produces the branching MST the test depends on"
    assert X.mst_double(dm, 0) == [0, 1, 3, 2], "the walk is not a depth-first preorder"


def test_two_opt_leaves_no_improving_move():
    """2-opt's actual postcondition: the tour it returns is 2-optimal. 'Never worsened the input'
    is satisfied by a function that returns its input unchanged."""
    rng = random.Random(33)
    for _ in range(50):
        n = rng.randint(4, 12)
        dm = euclidean_matrix(random_points(rng, n))
        t = X.two_opt(X.nearest_neighbour(dm), dm)
        for i in range(1, n - 1):
            for j in range(i + 1, n):
                a, b, c, d = t[i - 1], t[i], t[j], t[(j + 1) % n]
                delta = (dm[a][c] + dm[b][d]) - (dm[a][b] + dm[c][d])
                assert delta >= -1e-9, \
                    f"2-opt stopped with an improving move available ({delta:.6f})"
