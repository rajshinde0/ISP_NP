"""Laplacian spectrum of the backbone.

Oracles: numpy.linalg.eigvalsh for the solver, the textbook closed forms for lambda_2 on a path,
a cycle and a complete graph, and the project's own BFS for the component count.
"""
import math
import random

import networkx as nx
import numpy as np
import pytest

import planner as P
import spectral as S


# ---------------- the eigensolver ----------------
def test_jacobi_matches_numpy_on_random_symmetric_matrices():
    rng = random.Random(0)
    for _ in range(120):
        n = rng.randint(1, 9)
        m = [[0.0] * n for _ in range(n)]
        for i in range(n):
            for j in range(i, n):
                m[i][j] = m[j][i] = rng.uniform(-5, 5)
        mine, _ = S.jacobi_eigen(m)
        ref = sorted(np.linalg.eigvalsh(np.array(m))) if n else []
        assert len(mine) == n
        for a, b in zip(mine, ref):
            assert a == pytest.approx(b, abs=1e-9)


def test_jacobi_returns_genuine_eigenvectors():
    """Values alone could be right while the vectors are nonsense, and the Fiedler cut depends
    entirely on the vectors."""
    rng = random.Random(1)
    for _ in range(60):
        n = rng.randint(2, 8)
        m = [[0.0] * n for _ in range(n)]
        for i in range(n):
            for j in range(i, n):
                m[i][j] = m[j][i] = rng.uniform(-3, 3)
        vals, vecs = S.jacobi_eigen(m)
        A = np.array(m)
        for col in range(n):
            v = np.array([vecs[i][col] for i in range(n)])
            assert np.max(np.abs(A @ v - vals[col] * v)) < 1e-8
            assert abs(np.linalg.norm(v) - 1.0) < 1e-8, "eigenvectors should stay unit length"


def test_jacobi_returns_values_in_ascending_order():
    rng = random.Random(2)
    for _ in range(40):
        n = rng.randint(2, 7)
        m = [[0.0] * n for _ in range(n)]
        for i in range(n):
            for j in range(i, n):
                m[i][j] = m[j][i] = rng.uniform(-4, 4)
        vals, _ = S.jacobi_eigen(m)
        assert vals == sorted(vals)


def test_jacobi_rejects_an_asymmetric_matrix():
    """Jacobi is only valid for symmetric input; silently accepting otherwise would return
    plausible-looking nonsense."""
    with pytest.raises(ValueError, match="symmetric"):
        S.jacobi_eigen([[1.0, 2.0], [3.0, 4.0]])


def test_jacobi_handles_degenerate_sizes():
    assert S.jacobi_eigen([]) == ([], [])
    vals, vecs = S.jacobi_eigen([[7.0]])
    assert vals == [7.0] and vecs == [[1.0]]
    vals, _ = S.jacobi_eigen([[2.0, 0.0], [0.0, 2.0]])      # already diagonal, repeated value
    assert vals == pytest.approx([2.0, 2.0])


# ---------------- the Laplacian ----------------
def test_laplacian_has_the_defining_properties():
    links = [(0, 1), (1, 2), (2, 0), (2, 3)]
    L = S.laplacian(4, links)
    for i in range(4):
        assert sum(L[i]) == pytest.approx(0.0), "every Laplacian row sums to zero"
        assert L[i][i] == sum(1 for a, b in links if i in (a, b)), "diagonal is the degree"
        for j in range(4):
            assert L[i][j] == L[j][i]
    assert all(v >= -1e-9 for v in S.jacobi_eigen(L)[0]), "L is positive semi-definite"


def test_laplacian_ignores_self_loops_and_duplicate_links():
    base = S.laplacian(3, [(0, 1), (1, 2)])
    assert S.laplacian(3, [(0, 1), (1, 2), (0, 0), (0, 1), (2, 2)]) == base


def test_smallest_eigenvalue_is_always_zero():
    rng = random.Random(3)
    for _ in range(60):
        k = rng.randint(1, 8)
        links = [(i, j) for i in range(k) for j in range(i + 1, k) if rng.random() < 0.4]
        res = S.spectral_analysis(k, links)
        assert res["eigenvalues"][0] == pytest.approx(0.0, abs=1e-9)


# ---------------- lambda_2 against the closed forms ----------------
@pytest.mark.parametrize("n", [3, 4, 6, 8, 10])
def test_lambda2_of_a_path_cycle_and_complete_graph(n):
    path = S.spectral_analysis(n, [(i, i + 1) for i in range(n - 1)])
    cycle = S.spectral_analysis(n, [(i, (i + 1) % n) for i in range(n)])
    complete = S.spectral_analysis(n, [(i, j) for i in range(n) for j in range(i + 1, n)])
    assert path["algebraic_connectivity"] == pytest.approx(2 * (1 - math.cos(math.pi / n)))
    assert cycle["algebraic_connectivity"] == pytest.approx(2 * (1 - math.cos(2 * math.pi / n)))
    assert complete["algebraic_connectivity"] == pytest.approx(float(n))


def test_lambda2_respects_fiedlers_bounds():
    """Two bounds, stated carefully because the obvious one has an exception.

    lambda_2 <= vertex connectivity <= minimum degree holds for NON-COMPLETE graphs; the complete
    graph is the standard counterexample, with lambda_2(K_n) = n against a minimum degree of n-1.
    An earlier version of this test asserted the minimum-degree bound unconditionally and was
    duly failed by K_4 at lambda_2 = 4.

    The form that holds for every graph is lambda_2 <= n/(n-1) * min degree, with equality on
    K_n - so both are checked, the second only where it applies.
    """
    rng = random.Random(4)
    checked_noncomplete = 0
    for _ in range(80):
        k = rng.randint(3, 8)
        links = [(i, j) for i in range(k) for j in range(i + 1, k) if rng.random() < 0.5]
        res = S.spectral_analysis(k, links)
        if res["components"] > 1:
            continue
        lam2 = res["algebraic_connectivity"]
        degree = [sum(1 for a, b in links if i in (a, b)) for i in range(k)]
        assert lam2 <= k / (k - 1) * min(degree) + 1e-9, "the universal bound was violated"

        H = nx.Graph(); H.add_nodes_from(range(k)); H.add_edges_from(links)
        if len(links) < k * (k - 1) // 2:                    # not complete
            assert lam2 <= nx.node_connectivity(H) + 1e-9, "Fiedler's bound was violated"
            checked_noncomplete += 1
    assert checked_noncomplete > 20, "too few non-complete graphs to be meaningful"


def test_complete_graph_is_the_exception_to_the_degree_bound():
    """Pins the case that broke the first version of the bound test above."""
    res = S.spectral_analysis(4, [(i, j) for i in range(4) for j in range(i + 1, 4)])
    assert res["algebraic_connectivity"] == pytest.approx(4.0)
    assert res["algebraic_connectivity"] > 3, "K_4 should exceed its minimum degree of 3"


# ---------------- components, cross-checked against the project's own BFS ----------------
def test_zero_multiplicity_equals_the_component_count():
    rng = random.Random(5)
    for _ in range(150):
        k = rng.randint(1, 9)
        links = [(i, j) for i in range(k) for j in range(i + 1, k) if rng.random() < 0.3]
        res = S.spectral_analysis(k, links)
        H = nx.Graph()
        H.add_nodes_from(range(k))
        H.add_edges_from(links)
        assert res["components"] == nx.number_connected_components(H)


def test_lambda2_is_zero_exactly_when_disconnected():
    rng = random.Random(6)
    for _ in range(80):
        k = rng.randint(2, 8)
        links = [(i, j) for i in range(k) for j in range(i + 1, k) if rng.random() < 0.35]
        res = S.spectral_analysis(k, links)
        connected = res["components"] == 1
        assert connected == (res["algebraic_connectivity"] > 1e-9)


def test_rejects_an_empty_network():
    with pytest.raises(ValueError, match="at least one tower"):
        S.spectral_analysis(0, [])


# ---------------- the Fiedler cut ----------------
def test_fiedler_partition_covers_every_tower_exactly_once():
    rng = random.Random(7)
    for _ in range(50):
        k = rng.randint(2, 9)
        links = [(i, j) for i in range(k) for j in range(i + 1, k) if rng.random() < 0.4]
        pos, neg = S.spectral_analysis(k, links)["partition"]
        assert sorted(pos + neg) == list(range(k))
        assert not set(pos) & set(neg)


def test_fiedler_cut_finds_the_bar_of_a_barbell():
    """Two triangles joined by one link: the obvious seam, and the cut should say so."""
    links = [(0, 1), (1, 2), (2, 0), (3, 4), (4, 5), (5, 3), (2, 3)]
    res = S.spectral_analysis(6, links)
    assert res["crossing_links"] == [(2, 3)]
    assert {frozenset(p) for p in [res["partition"][0], res["partition"][1]]} == \
           {frozenset([0, 1, 2]), frozenset([3, 4, 5])}


def test_crossing_links_really_do_cross_the_partition():
    rng = random.Random(8)
    for _ in range(60):
        k = rng.randint(2, 9)
        links = [(i, j) for i in range(k) for j in range(i + 1, k) if rng.random() < 0.4]
        res = S.spectral_analysis(k, links)
        pos = set(res["partition"][0])
        for i, j in res["crossing_links"]:
            assert (i in pos) != (j in pos)
        # and no link was missed
        expected = {tuple(sorted((i, j))) for i, j in links
                    if i != j and ((i in pos) != (j in pos))}
        assert set(res["crossing_links"]) == expected


# ---------------- what it adds over Tarjan ----------------
@pytest.fixture(scope="module")
def backbone():
    G, _ = P.largest_component(P.synthetic_graph())
    D, C, _ = P.make_instance(G, 60, 20, 0)
    sites = P.exact_cover(C, D, 20)["sites"]
    towers = [C[s]["node"] for s in sites]
    return G, towers


def test_more_redundancy_never_lowers_algebraic_connectivity(backbone):
    G, towers = backbone
    last = -1.0
    for extra in range(0, 5):
        edges, _, _ = P.backbone(G, towers, extra)
        res = S.spectral_analysis(len(towers), [(i, j) for i, j, _ in edges])
        assert res["algebraic_connectivity"] >= last - 1e-9, "adding a link made it less robust"
        last = res["algebraic_connectivity"]


def test_lambda2_still_discriminates_after_tarjan_goes_silent(backbone):
    """The reason this module exists. Once redundancy removes every bridge, Tarjan reports 0 and
    stops distinguishing networks; lambda_2 keeps grading them. Measured on the real backbone:
    3 extra links gives 0 bridges and lambda_2 = 1.38, 4 gives 0 bridges and 1.70."""
    G, towers = backbone
    scores = {}
    for extra in (3, 4):
        edges, _, _ = P.backbone(G, towers, extra)
        links = [(i, j) for i, j, _ in edges]
        scores[extra] = (len(P.bridges(len(towers), links)),
                         S.spectral_analysis(len(towers), links)["algebraic_connectivity"])
    assert scores[3][0] == scores[4][0] == 0, "expected no bridges at either setting"
    assert scores[4][1] > scores[3][1], "lambda_2 failed to separate two bridge-free backbones"


def test_describe_is_honest_about_a_split_backbone():
    text = S.describe(S.spectral_analysis(4, [(0, 1), (2, 3)]))
    assert "2 pieces" in text and "0" in text
    joined = S.describe(S.spectral_analysis(4, [(0, 1), (1, 2), (2, 3)]), bridges=[1, 2, 3])
    assert "lambda_2" in joined and "Tarjan" in joined
