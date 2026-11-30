"""Spectral analysis of the backbone: how close is it to falling apart?

Stage 3 already finds *discrete* single points of failure with Tarjan's bridge algorithm: cut
this one link and the backbone splits in two. That answer is binary, and it goes quiet exactly
when the network is interesting - a backbone with no bridges at all still has a weakest seam, and
"no bridges" says nothing about whether it is robust or one link away from fragile.

The Laplacian spectrum fills that gap with a continuous measure.

    L = D - A        degree matrix minus adjacency, over the k built towers

L is symmetric and positive semi-definite, so every eigenvalue is real and non-negative, and the
smallest is always 0. Two facts make the rest useful:

  * the multiplicity of eigenvalue 0 equals the number of connected components, so lambda_2 > 0
    is exactly the statement "the backbone is connected";
  * lambda_2 itself - the ALGEBRAIC CONNECTIVITY, Fiedler's term - grows with how hard the graph
    is to disconnect. It is bounded above by the minimum degree, so one poorly-attached tower
    caps the whole network's score.

Its eigenvector, the FIEDLER VECTOR, assigns every tower a number. Splitting at zero gives a
partition that tends to cut few links, so the links crossing it are the seam the backbone would
tear along under stress.

This EXPLAINS the network; it does not change any build decision. Said plainly here because the
temptation to quietly let it drive a decision - and then claim more for it than was measured - is
exactly the trap worth avoiding.

The eigensolver is a hand-written cyclic Jacobi, not a library call: the backbone has at most a
few dozen towers, so a dense O(n^3)-per-sweep method is both fast enough and the one whose
correctness can be demonstrated in a viva.
"""
import math

TOL = 1e-9


def laplacian(k, links):
    """L = D - A for the unweighted undirected graph on k towers. Self-loops and repeated links
    are ignored: a tower is not its own neighbour, and a doubled link does not double a degree
    for connectivity purposes."""
    seen = set()
    L = [[0.0] * k for _ in range(k)]
    for i, j in links:
        # The i == j half of this guard is documentary, not load-bearing: a self-loop's four
        # updates all land on L[i][i] as -1, -1, +1, +1 and cancel exactly (verified over 20k
        # random graphs). It stays because "a tower is not its own neighbour" is the intent, and
        # relying on an arithmetic coincidence to express it would not say so.
        if i == j or not (0 <= i < k and 0 <= j < k):
            continue
        key = frozenset((i, j))
        if key in seen:
            continue
        seen.add(key)
        L[i][j] -= 1.0
        L[j][i] -= 1.0
        L[i][i] += 1.0
        L[j][j] += 1.0
    return L


def jacobi_eigen(matrix, tol=1e-12, max_sweeps=100):
    """Eigenvalues and eigenvectors of a SYMMETRIC matrix by cyclic Jacobi rotations.

    Each rotation zeroes one off-diagonal pair (p, q) while preserving the spectrum; sweeping
    over all pairs repeatedly drives the off-diagonal norm to zero, leaving the eigenvalues on
    the diagonal. The accumulated rotations are the eigenvectors.

    Returns (values ascending, vectors) where vectors[i][m] is component i of eigenvector m - so
    column m matches values[m].

    O(n^3) per sweep and typically under ten sweeps; for k towers in the dozens that is
    microseconds, and unlike a power iteration it returns the WHOLE spectrum, which is what the
    component count needs.
    """
    n = len(matrix)
    if n == 0:
        return [], []
    for i in range(n):
        for j in range(i + 1, n):
            if abs(matrix[i][j] - matrix[j][i]) > 1e-9:
                raise ValueError("jacobi_eigen needs a symmetric matrix")
    a = [row[:] for row in matrix]
    v = [[1.0 if i == j else 0.0 for j in range(n)] for i in range(n)]

    for _ in range(max_sweeps):
        off = math.sqrt(sum(a[i][j] ** 2 for i in range(n) for j in range(n) if i != j))
        if off <= tol:
            break
        for p in range(n - 1):
            for q in range(p + 1, n):
                if abs(a[p][q]) <= tol:
                    continue
                # The rotation angle that annihilates a[p][q]; the numerically stable form of
                # t = tan(theta), which avoids cancellation when the diagonal entries are close.
                theta = (a[q][q] - a[p][p]) / (2.0 * a[p][q])
                t = (1.0 if theta >= 0 else -1.0) / (abs(theta) + math.sqrt(theta * theta + 1.0))
                c = 1.0 / math.sqrt(t * t + 1.0)
                s = t * c
                for m in range(n):                      # columns
                    amp, amq = a[m][p], a[m][q]
                    a[m][p] = c * amp - s * amq
                    a[m][q] = s * amp + c * amq
                for m in range(n):                      # rows
                    apm, aqm = a[p][m], a[q][m]
                    a[p][m] = c * apm - s * aqm
                    a[q][m] = s * apm + c * aqm
                for m in range(n):                      # accumulate the eigenvectors
                    vmp, vmq = v[m][p], v[m][q]
                    v[m][p] = c * vmp - s * vmq
                    v[m][q] = s * vmp + c * vmq

    order = sorted(range(n), key=lambda m: a[m][m])
    values = [a[m][m] for m in order]
    vectors = [[v[i][m] for m in order] for i in range(n)]
    return values, vectors


def spectral_analysis(k, links):
    """Algebraic connectivity, the Fiedler partition, and the links that cross it.

    Returns a dict with:
      eigenvalues             the whole spectrum, ascending
      algebraic_connectivity  lambda_2; 0 (to tolerance) exactly when the backbone is split
      components              multiplicity of eigenvalue 0 - cross-checkable against stage 0's BFS
      fiedler                 the lambda_2 eigenvector, one entry per tower
      partition               ([towers with fiedler >= 0], [the rest])
      crossing_links          links joining the two sides: the seam it would tear along
    """
    if k <= 0:
        raise ValueError("need at least one tower")
    values, vectors = jacobi_eigen(laplacian(k, links))
    values = [0.0 if abs(x) < TOL else x for x in values]     # tidy -1e-16 into a clean zero
    components = sum(1 for x in values if x <= TOL)
    lam2 = values[1] if k >= 2 else 0.0
    fiedler = [vectors[i][1] for i in range(k)] if k >= 2 else [0.0]
    pos = [i for i in range(k) if fiedler[i] >= 0]
    neg = [i for i in range(k) if fiedler[i] < 0]
    side = {i: (i in set(pos)) for i in range(k)}
    crossing = sorted({tuple(sorted((i, j))) for i, j in links
                       if i != j and 0 <= i < k and 0 <= j < k and side[i] != side[j]})
    return {"eigenvalues": values,
            "algebraic_connectivity": lam2,
            "components": components,
            "fiedler": fiedler,
            "partition": (pos, neg),
            "crossing_links": crossing}


def describe(result, bridges=None):
    """A sentence for the dashboard, honest about what the number does and does not mean."""
    lam2 = result["algebraic_connectivity"]
    if result["components"] > 1:
        return (f"The backbone is in {result['components']} pieces, so its algebraic connectivity "
                f"is 0. Nothing can route between the pieces.")
    seam = result["crossing_links"]
    text = (f"Algebraic connectivity lambda_2 = {lam2:.3f}. Higher is harder to split; it can "
            f"never exceed the least-connected tower's degree.")
    if seam:
        text += (" The Fiedler cut suggests the backbone would tear along "
                 + ", ".join(f"T{i}-T{j}" for i, j in seam) + ".")
    if bridges is not None:
        n = len(bridges)
        text += (f" Tarjan finds {n} link(s) whose loss alone splits the backbone"
                 + ("." if n else ", so no single cut disconnects it - which is what lambda_2 "
                               "grades on a scale rather than a yes/no."))
    return text
