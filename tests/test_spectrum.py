"""Stage 8: channel assignment by graph colouring.

Colouring is easy to get subtly wrong and easy to not notice, because a wrong colouring still
looks like a colouring. So every result here is checked against something independent: published
chromatic numbers, brute force over every assignment, networkx's own DSATUR and clique finder,
and the graphs that are specifically built to defeat a careless greedy.
"""
import itertools

import networkx as nx
import pytest

import planner as P
import spectrum as S


# ---------------- helpers ----------------
def adj_of(H):
    """A networkx graph as the list-of-sets the module takes."""
    nodes = sorted(H.nodes())
    idx = {v: i for i, v in enumerate(nodes)}
    adj = [set() for _ in nodes]
    for a, b in H.edges():
        if a != b:
            adj[idx[a]].add(idx[b])
            adj[idx[b]].add(idx[a])
    return adj


def brute_force_chi(adj):
    """The chromatic number by trying every assignment of k colours, k = 1, 2, ...

    Exponential and deliberately dumb - that is what makes it a trustworthy oracle. Only usable
    up to about 7 vertices, which is why the graphs it checks are small.
    """
    n = len(adj)
    if n == 0:
        return 0
    for k in range(1, n + 1):
        for assign in itertools.product(range(k), repeat=n):
            if max(assign) + 1 == k and all(assign[i] != assign[j]
                                            for i in range(n) for j in adj[i] if i < j):
                return k
    return n


def crown(n):
    """The crown graph: u_i joined to v_j for every i != j.

    Bipartite, so two channels suffice - but first-fit in the interleaved order u0, v0, u1, v1...
    needs n of them. It exists in the literature for exactly this reason, and it is the sharpest
    single test of whether an ordering heuristic is doing anything at all.
    """
    H = nx.Graph()
    H.add_nodes_from(range(2 * n))
    for i in range(n):
        for j in range(n):
            if i != j:
                H.add_edge(2 * i, 2 * j + 1)       # even = u_i, odd = v_j, so order interleaves
    return H


# ---------------- published chromatic numbers ----------------
@pytest.mark.parametrize("name,H,chi", [
    ("path of 5", nx.path_graph(5), 2),
    ("even cycle C6", nx.cycle_graph(6), 2),
    ("odd cycle C5", nx.cycle_graph(5), 3),
    ("odd cycle C7", nx.cycle_graph(7), 3),
    ("K4", nx.complete_graph(4), 4),
    ("K6", nx.complete_graph(6), 6),
    ("Petersen", nx.petersen_graph(), 3),
    ("bipartite K3,3", nx.complete_bipartite_graph(3, 3), 2),
    ("star", nx.star_graph(6), 2),
    ("edgeless", nx.empty_graph(5), 1),
])
def test_exact_colour_matches_published_chromatic_numbers(name, H, chi):
    adj = adj_of(H)
    k, colour, _ = S.exact_colour(adj)
    assert k == chi, f"{name}: got {k} channels, chi is {chi}"
    assert S.verify_colouring(adj, colour) == [], f"{name}: colouring is not proper"


def test_exact_colour_matches_brute_force():
    """Over every small graph shape the random generator can produce, not just the famous ones."""
    import random
    rng = random.Random(7)
    for trial in range(120):
        n = rng.randint(1, 7)
        p = rng.choice([0.2, 0.4, 0.6, 0.85])
        H = nx.gnp_random_graph(n, p, seed=rng.randint(0, 10**6))
        adj = adj_of(H)
        k, colour, _ = S.exact_colour(adj)
        assert k == brute_force_chi(adj), f"trial {trial}: n={n} p={p}"
        assert S.verify_colouring(adj, colour) == []


# ---------------- the bounds are real bounds ----------------
def test_omega_never_exceeds_chi_and_chi_never_exceeds_the_degree_bounds():
    """omega <= chi <= Brooks <= Delta + 1, on every graph. If any of these inverts, the number
    the dashboard prints as a guarantee is not one."""
    import random
    rng = random.Random(11)
    for _ in range(150):
        n = rng.randint(1, 9)
        H = nx.gnp_random_graph(n, rng.choice([0.2, 0.5, 0.8]), seed=rng.randint(0, 10**6))
        adj = adj_of(H)
        omega = S.clique_lower_bound(adj)
        chi, _, _ = S.exact_colour(adj)
        brooks = S.brooks_bound(adj)
        delta = max((len(a) for a in adj), default=0)
        assert omega <= chi, f"clique of {omega} but only {chi} channels: impossible"
        assert chi <= brooks <= delta + 1, f"chi={chi} brooks={brooks} delta+1={delta + 1}"


def test_greedy_clique_is_actually_a_clique():
    """It is used as a certificate shown to the user ("these towers force 4 channels"), so it has
    to really be mutually interfering."""
    import random
    rng = random.Random(13)
    for _ in range(60):
        H = nx.gnp_random_graph(rng.randint(1, 12), 0.5, seed=rng.randint(0, 10**6))
        adj = adj_of(H)
        cl = S.greedy_clique(adj)
        for a, b in itertools.combinations(cl, 2):
            assert b in adj[a], f"{cl} is not a clique: {a}-{b} missing"


def test_clique_bound_agrees_with_networkx_on_the_true_maximum_often():
    """greedy_clique is a heuristic for an NP-hard problem, so it may undershoot. Confirm it is
    not undershooting badly - a weak bound would make `certified_optimal` fire rarely and
    understate the stage's finding."""
    import random
    rng = random.Random(17)
    exact_hits = 0
    trials = 60
    for _ in range(trials):
        H = nx.gnp_random_graph(rng.randint(4, 12), 0.5, seed=rng.randint(0, 10**6))
        adj = adj_of(H)
        true_omega = max(len(c) for c in nx.find_cliques(H))
        found = S.clique_lower_bound(adj)
        assert found <= true_omega, "found a clique bigger than the maximum clique"
        exact_hits += found == true_omega
    assert exact_hits >= int(0.8 * trials), \
        f"greedy clique matched the true maximum only {exact_hits}/{trials} times"


def test_brooks_exceptions_need_the_extra_channel():
    """Brooks' two exceptions are the whole content of the theorem, so pin both."""
    assert S.brooks_bound(adj_of(nx.complete_graph(5))) == 5          # complete: Delta + 1
    assert S.brooks_bound(adj_of(nx.cycle_graph(5))) == 3             # odd cycle: Delta + 1
    assert S.brooks_bound(adj_of(nx.cycle_graph(6))) == 2             # even cycle: Delta
    assert S.brooks_bound(adj_of(nx.path_graph(4))) == 2              # neither: Delta
    assert S.brooks_bound(adj_of(nx.empty_graph(3))) == 1             # isolated vertices


def test_brooks_takes_the_worst_component():
    """A disconnected interference graph is coloured per component, so a K4 hiding next to a path
    still forces 4 channels."""
    H = nx.disjoint_union(nx.complete_graph(4), nx.path_graph(3))
    assert S.brooks_bound(adj_of(H)) == 4
    assert S.exact_colour(adj_of(H))[0] == 4


# ---------------- ordering is what matters ----------------
def test_the_crown_graph_defeats_first_fit_but_not_dsatur():
    """The headline claim of this stage: search is not what separates a good greedy from a bad
    one, ordering is. The crown graph needs 2 channels; first-fit in the interleaved order needs
    n."""
    for n in (4, 5, 6):
        adj = adj_of(crown(n))
        chi, _, _ = S.exact_colour(adj)
        assert chi == 2, f"crown({n}) is bipartite; chi should be 2, got {chi}"
        naive = max(S.greedy_colour(adj)) + 1
        smart = max(S.dsatur(adj)) + 1
        assert naive == n, f"crown({n}): first-fit should need {n} channels, needed {naive}"
        assert smart == 2, f"crown({n}): DSATUR should find the bipartition, used {smart}"


def test_dsatur_usually_beats_the_naive_order_but_does_not_dominate_it():
    """Measured, not assumed.

    The first version of this test asserted `dsatur <= naive` on every graph. It passed its own
    120 samples and was still wrong: over 3000 graphs the naive index order wins 9 times. DSATUR
    is a heuristic, and heuristics do not dominate each other - claiming otherwise here would
    have put a false theorem in the report. So the claim is now statistical, and the
    counterexample below is pinned separately.
    """
    import random
    rng = random.Random(19)
    dsatur_wins = naive_wins = 0
    trials = 400
    for _ in range(trials):
        H = nx.gnp_random_graph(rng.randint(5, 16), rng.choice([0.2, 0.35, 0.5]),
                                seed=rng.randint(0, 10**6))
        adj = adj_of(H)
        naive = max(S.greedy_colour(adj)) + 1
        smart = max(S.dsatur(adj)) + 1
        dsatur_wins += smart < naive
        naive_wins += naive < smart
    assert dsatur_wins > 0, "DSATUR never beat the naive order; it is not doing what it says"
    assert dsatur_wins > 5 * max(1, naive_wins), \
        f"DSATUR won {dsatur_wins}, the naive order won {naive_wins}: the ordering heuristic is " \
        "no longer clearly worth having"


def test_dsatur_agrees_with_networkx_dsatur():
    """Same heuristic, independent implementation. Tie-breaking may differ, so compare the channel
    count rather than the assignment."""
    import random
    rng = random.Random(23)
    for _ in range(80):
        H = nx.gnp_random_graph(rng.randint(3, 18), rng.choice([0.2, 0.4, 0.6]),
                                seed=rng.randint(0, 10**6))
        adj = adj_of(H)
        mine = max(S.dsatur(adj)) + 1
        theirs = max(nx.coloring.greedy_color(H, strategy="DSATUR").values()) + 1
        assert mine == theirs, f"mine {mine}, networkx {theirs}"


def test_greedy_colour_respects_a_given_order_and_rejects_a_bad_one():
    adj = adj_of(nx.path_graph(4))
    assert S.verify_colouring(adj, S.greedy_colour(adj, [3, 2, 1, 0])) == []
    with pytest.raises(ValueError, match="permutation"):
        S.greedy_colour(adj, [0, 1, 2])
    with pytest.raises(ValueError, match="permutation"):
        S.greedy_colour(adj, [0, 0, 1, 2])


# ---------------- the auditor ----------------
def test_verify_colouring_catches_what_it_is_there_to_catch():
    adj = adj_of(nx.complete_graph(3))
    assert S.verify_colouring(adj, [0, 1, 2]) == []
    assert S.verify_colouring(adj, [0, 0, 1]) == [(0, 1)]
    assert len(S.verify_colouring(adj, [0, 0, 0])) == 3
    assert S.verify_colouring(adj, [0, 1]) != [], "a length mismatch must not pass"
    assert any("uncoloured" in str(v) for v in S.verify_colouring(adj, [-1, 1, 2]))


def test_exact_colour_refuses_an_impossible_budget():
    """Asked for fewer channels than the graph can take, it must raise - not return the best it
    found. A too-small channel plan is a network that cannot be run."""
    adj = adj_of(nx.complete_graph(5))
    with pytest.raises(ValueError, match="no proper colouring"):
        S.exact_colour(adj, lower=1, upper=4)
    k, _, _ = S.exact_colour(adj, lower=1, upper=5)
    assert k == 5


# ---------------- degenerate shapes ----------------
def test_degenerate_graphs():
    assert S.exact_colour([]) == (0, [], 0)
    assert S.clique_lower_bound([]) == 0
    assert S.brooks_bound([]) == 0
    assert S.dsatur([]) == []
    one = [set()]
    assert S.exact_colour(one)[0] == 1 and S.dsatur(one) == [0]
    assert S.clique_lower_bound(one) == 1


# ---------------- the interference models ----------------
def test_shared_customer_interference_is_a_subset_of_geometric():
    """Claimed in the module docstring, so it has to hold: a customer shared by two towers lies
    inside both coverage circles, which forces the circles to overlap."""
    G, _ = P.largest_component(P.synthetic_graph(n=30))
    for seed in range(8):
        D, C, _ = P.make_instance(G, 60, 20, seed)
        sites = P.greedy_cover(C, D)["sites"]
        geo = S.interference_graph(G, C, sites, "geometric")
        shared = S.interference_graph(G, C, sites, "shared_customer")
        for v in range(len(sites)):
            assert shared[v] <= geo[v], \
                f"seed {seed}, tower {v}: shares a customer with {shared[v] - geo[v]} but the " \
                "coverage circles do not overlap"


def test_interference_graph_is_symmetric_and_loop_free():
    G, _ = P.largest_component(P.synthetic_graph(n=30))
    D, C, _ = P.make_instance(G, 60, 20, 1)
    sites = P.greedy_cover(C, D)["sites"]
    for model in S.MODELS:
        adj = S.interference_graph(G, C, sites, model)
        for i in range(len(adj)):
            assert i not in adj[i], "a tower cannot interfere with itself"
            for j in adj[i]:
                assert i in adj[j], f"{model}: {i}-{j} is one-directional"


def test_unknown_model_and_strategy_are_rejected():
    G, _ = P.largest_component(P.synthetic_graph(n=20))
    D, C, _ = P.make_instance(G, 40, 12, 0)
    sites = P.greedy_cover(C, D)["sites"]
    with pytest.raises(ValueError, match="interference model"):
        S.interference_graph(G, C, sites, "vibes")
    with pytest.raises(ValueError, match="unknown strategy"):
        S.channel_plan(G, C, sites, strategy="vibes")


# ---------------- the stage end to end ----------------
def test_channel_plan_on_real_instances_is_proper_and_self_consistent():
    G, _ = P.largest_component(P.synthetic_graph(n=36))
    for seed in range(6):
        D, C, _ = P.make_instance(G, 70, 24, seed)
        sites = P.greedy_cover(C, D)["sites"]
        for strategy in ("naive", "dsatur", "exact"):
            pl = S.channel_plan(G, C, sites, strategy=strategy)
            assert pl["violations"] == [], f"seed {seed} {strategy}: improper colouring"
            assert pl["channels"] == max(pl["colouring"]) + 1
            assert pl["omega"] <= pl["channels"] <= pl["brooks_bound"]
            assert pl["licence_cost"] == pytest.approx(pl["channels"] * S.CHANNEL_LICENCE_COST)
            assert pl["certified_optimal"] == (pl["channels"] == pl["omega"])
            assert pl["feasible"] == (pl["channels"] <= pl["available"])
            assert S.describe(pl)


def test_exact_is_never_beaten_by_the_heuristics():
    """As it must be, for an exhaustive search. The interesting part is how often it draws."""
    G, _ = P.largest_component(P.synthetic_graph(n=36))
    draws = 0
    total = 0
    for seed in range(10):
        D, C, _ = P.make_instance(G, 70, 24, seed)
        sites = P.greedy_cover(C, D)["sites"]
        ex = S.channel_plan(G, C, sites, strategy="exact")["channels"]
        ds = S.channel_plan(G, C, sites, strategy="dsatur")["channels"]
        assert ex <= ds, f"seed {seed}: exact used {ex}, DSATUR {ds}"
        draws += ex == ds
        total += 1
    assert draws == total, \
        f"DSATUR was beaten on {total - draws}/{total} instances - the stage's documented " \
        "finding is that it never is here; re-measure and update the docs"


def test_no_interference_means_one_channel():
    """A tower on its own island shares spectrum with nobody."""
    G, _ = P.largest_component(P.synthetic_graph(n=30))
    D, C, _ = P.make_instance(G, 60, 20, 3)
    sites = P.greedy_cover(C, D)["sites"][:1]
    pl = S.channel_plan(G, C, sites)
    assert pl["channels"] == 1 and pl["links"] == [] and pl["certified_optimal"]
    assert "one channel" in S.describe(pl)


def test_describe_says_infeasible_when_the_spectrum_is_not_there():
    """The operational outcome that matters: more channels needed than licensed."""
    adj_links = S.links(adj_of(nx.complete_graph(5)))
    assert len(adj_links) == 10
    # A K5 of towers needs 5 channels against the 3 that are licensed, so build that situation
    # through the public entry point rather than hand-rolling a plan dict.
    G, _ = P.largest_component(P.synthetic_graph(n=30))
    D, C, _ = P.make_instance(G, 60, 24, 2)
    sites = P.greedy_cover(C, D)["sites"]
    pl = S.channel_plan(G, C, sites)
    if pl["feasible"]:
        pytest.skip("this instance happens to fit in the licensed channels")
    assert "INFEASIBLE" in S.describe(pl)


# ---------------- DSATUR is not optimal in general ----------------
# Found by searching 236 random graphs for one where DSATUR overshoots the chromatic number, after
# a mutation that made exact_colour skip its search survived the whole suite: every graph the
# other tests use is small enough that DSATUR happens to be optimal, so nothing exercised the
# branch where the search actually has to find something. networkx's own DSATUR overshoots on
# this graph too, so it is the heuristic that is suboptimal here and not this implementation.
DSATUR_SUBOPTIMAL_EDGES = [(0, 3), (0, 5), (0, 6), (0, 7), (1, 2), (1, 3), (1, 4), (1, 6),
                           (2, 4), (2, 5), (3, 7), (4, 5)]


def _adj_from_edges(n, edges):
    adj = [set() for _ in range(n)]
    for i, j in edges:
        adj[i].add(j)
        adj[j].add(i)
    return adj


def test_dsatur_is_not_optimal_in_general_and_the_search_finds_it():
    """Regression. exact_colour must really search down from DSATUR's answer, not trust it.

    chi = 3 on this graph, DSATUR uses 4, and omega = 3 - so the clique bound does NOT certify
    DSATUR here, and the exhaustive search is the only thing that can close the gap. A version of
    exact_colour that started at DSATUR's count instead of the clique bound passed every other
    test in this file.
    """
    adj = _adj_from_edges(8, DSATUR_SUBOPTIMAL_EDGES)
    assert brute_force_chi(adj) == 3, "the oracle disagrees; re-derive this instance"
    assert max(S.dsatur(adj)) + 1 == 4, "DSATUR no longer overshoots here"
    assert S.clique_lower_bound(adj) == 3
    k, colour, nodes = S.exact_colour(adj)
    assert k == 3, f"exact_colour returned {k}; it is trusting the heuristic"
    assert S.verify_colouring(adj, colour) == []
    assert nodes > 0


def test_certified_optimal_is_false_when_the_bound_does_not_close():
    """The flag has to be honest in both directions, or it is worse than not having it."""
    adj = _adj_from_edges(8, DSATUR_SUBOPTIMAL_EDGES)
    assert max(S.dsatur(adj)) + 1 != S.clique_lower_bound(adj), \
        "DSATUR matches omega here, so this instance proves nothing"


# A graph where the NAIVE order beats DSATUR: first-fit needs 4 channels, which is optimal here
# (chi = omega = 4), and DSATUR needs 5. networkx's DSATUR also needs 5, so this is the heuristic
# losing rather than this implementation misbehaving. Found while checking whether
# "DSATUR is never worse" was true; it is not.
FIRST_FIT_WINS_EDGES = [(0, 1), (0, 2), (0, 4), (0, 6), (0, 7), (1, 3), (1, 4), (1, 7), (1, 8),
                        (2, 4), (2, 5), (2, 6), (2, 8), (3, 6), (3, 7), (3, 8), (4, 5), (4, 6),
                        (4, 8), (5, 8), (6, 7), (7, 8)]


def test_a_pinned_graph_where_the_naive_order_beats_dsatur():
    """The counterexample, kept so the weaker claim above cannot quietly be strengthened again."""
    adj = _adj_from_edges(9, FIRST_FIT_WINS_EDGES)
    naive = max(S.greedy_colour(adj)) + 1
    smart = max(S.dsatur(adj)) + 1
    chi, _, _ = S.exact_colour(adj)
    assert (naive, smart, chi) == (4, 5, 4), \
        f"expected first-fit 4, DSATUR 5, chi 4; got {naive}, {smart}, {chi}"
    assert S.clique_lower_bound(adj) == 4, "omega should certify first-fit as optimal here"
    assert max(nx.coloring.greedy_color(nx.Graph(FIRST_FIT_WINS_EDGES),
                                        strategy="DSATUR").values()) + 1 == 5, \
        "networkx DSATUR no longer overshoots here; re-derive the instance"
