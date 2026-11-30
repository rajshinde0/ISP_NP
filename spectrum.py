"""Stage 8: which frequency channel does each tower broadcast on?

Two towers whose coverage areas overlap cannot share a channel. Where the areas meet, a customer
hears both transmitters on the same frequency and gets neither - so the planner has to hand out
channels such that no two interfering towers get the same one, using as few as possible, because
spectrum is licensed per channel and the licence is the same order of cost as the equipment.

That is **graph colouring** on the interference graph, and it is NP-complete for three colours or
more (Karp 1972). So this stage is the same exact-vs-approximate story as stage 1, with one twist
that the measurements turned up and that is worth stating before any of the code:

    On these instances the approximation is almost always already optimal, and we can PROVE it
    without searching.

A clique of towers that all overlap each other needs one channel per member, so the largest clique
omega is a lower bound on the chromatic number chi. DSATUR is an upper bound, since it produces an
actual colouring. When the two meet, omega == chi == DSATUR, and the greedy answer is certified
optimal with no search at all.

E7 measured that over 20 plans and it happened 20 times out of 20. So on this planner's instances
the exhaustive search finds nothing, the ordering heuristic makes no measurable difference either
(+0.100 channels +/- 0.144, 18 of 20 runs tied), and the whole exact-vs-approximate question is
settled before it is asked. The reason is stage 1: an optimal cover builds only 4-10 towers, and
high-tier sites reach 1800 m, so the interference graph is small and sparse enough that a clique
is the binding constraint.

The exhaustive solver stays anyway, because it is what turns "DSATUR is probably fine" into a
measurement, and because the certification is a claim about these instances rather than about the
algorithm - see the qualifications below.

What DOES move the channel count is which plan gets coloured. E7 found the GREEDY build needs
0.500 channels +/- 0.284 more than the exact build (9 of 20 runs worse, none better, interval
excludes 0) - about 7.5 k$ more licence at CHANNEL_LICENCE_COST, on top of greedy's larger build
bill. Greedy buys more towers, they sit closer together, they overlap more, and the spectrum
costs more. Neither stage 1 nor stage 8 can see that on its own.

The choice of interference MODEL also moves the answer more often than the choice of algorithm
does: the two models below disagreed on 6 of 20 plans.

Two honest qualifications, both found by testing rather than by reading:

  * DSATUR does not DOMINATE first-fit. It wins far more often than it loses on random graphs,
    but over 3000 of them the plain index order wins 9 times, and tests/test_spectrum.py pins a
    9-vertex graph where first-fit is optimal and DSATUR needs an extra channel. Heuristics beat
    each other on average, not everywhere, and an earlier version of the test suite asserted the
    stronger claim and passed while being wrong. (On the crown graph, which is bipartite, the
    ordering gap is unbounded: first-fit in the interleaved order needs n channels where two
    suffice. So ordering CAN matter enormously - it just does not on these instances.)
  * DSATUR is not optimal in general either - the same file pins an 8-vertex graph where it
    overshoots the chromatic number. The certification above is a statement about THESE
    instances, not a property of the algorithm.

Nothing in this stage changes a build decision: it prices and validates a plan stage 1 already
chose. Said out loud because quietly letting it drive a decision, then claiming more for it than
was measured, is the trap this project keeps trying not to fall into.
"""
import math
from collections import deque

from interface import CHANNEL_LICENCE_COST, CHANNELS_AVAILABLE, RADIUS

MODELS = ("geometric", "shared_customer")


# ---------------- the interference graph ----------------
def interference_graph(G, C, sites, model="geometric"):
    """Adjacency over the built towers: an edge means "these two cannot share a channel".

    Two models, because which one is right is a physical question and not one this project gets
    to settle by assertion. Both are implemented and E7 measures whether they ever disagree.

      geometric        the coverage circles overlap: dist < R_i + R_j. What interference IS -
                       two transmitters whose footprints intersect contend in the overlap,
                       whether or not anyone happens to live there.
      shared_customer  the towers have a demand point in common: mask_i & mask_j. Interference
                       only where it can actually be heard. Reuses the stage-1 bitmasks directly,
                       and is a subset of the geometric model by construction - a shared customer
                       lies inside both circles, so the circles necessarily overlap.

    Returns a list of sets, indexed by position in `sites` (so tower k here is tower k everywhere
    else in the project).
    """
    if model not in MODELS:
        raise ValueError(f"unknown interference model {model!r}; expected one of {MODELS}")
    k = len(sites)
    adj = [set() for _ in range(k)]
    for a in range(k):
        for b in range(a + 1, k):
            i, j = sites[a], sites[b]
            if model == "geometric":
                ni, nj = G.nodes[C[i]["node"]], G.nodes[C[j]["node"]]
                reach = RADIUS[C[i]["tier"]] + RADIUS[C[j]["tier"]]
                touching = math.hypot(ni["x"] - nj["x"], ni["y"] - nj["y"]) < reach
            else:
                touching = bool(C[i]["mask"] & C[j]["mask"])
            if touching:
                adj[a].add(b)
                adj[b].add(a)
    return adj


def links(adj):
    """The interference edges as sorted (i, j) pairs, for drawing and for reporting."""
    return sorted((i, j) for i in range(len(adj)) for j in adj[i] if i < j)


def _components(adj):
    """Connected components of the interference graph, as lists of vertices. Needed by Brooks'
    bound, which is a statement about connected graphs."""
    seen, out = set(), []
    for s in range(len(adj)):
        if s in seen:
            continue
        comp, q = [], deque([s])
        seen.add(s)
        while q:
            u = q.popleft()
            comp.append(u)
            for v in adj[u]:
                if v not in seen:
                    seen.add(v)
                    q.append(v)
        out.append(sorted(comp))
    return out


# ---------------- bounds ----------------
def greedy_clique(adj):
    """A large clique, found greedily from each vertex in turn and the best kept.

    Every member of a clique interferes with every other, so they need pairwise different
    channels: |clique| <= chi. Finding the LARGEST clique is itself NP-hard, so this is a lower
    bound on a lower bound - which is fine, because any clique it finds is a genuine certificate.
    O(k^3) worst case over the dozens of towers here.
    """
    k = len(adj)
    best = []
    for v in sorted(range(k), key=lambda u: -len(adj[u])):
        clique, cand = [v], set(adj[v])
        while cand:
            # Extend by the candidate best connected to the rest of the candidate set: it keeps
            # the most room to grow afterwards. -w only makes ties deterministic.
            u = max(cand, key=lambda w: (len(adj[w] & cand), -w))
            clique.append(u)
            cand &= adj[u]
        if len(clique) > len(best):
            best = clique
    return sorted(best)


def clique_lower_bound(adj):
    """omega <= chi: this many channels are unavoidable, and `greedy_clique` names the towers that
    force it - which is the explanation a planner can act on."""
    return len(greedy_clique(adj))


def brooks_bound(adj):
    """Brooks 1941: for a CONNECTED graph that is neither complete nor an odd cycle, chi <= Delta.
    Those two exceptions need Delta + 1. A disconnected graph's chromatic number is the worst of
    its components, so take the maximum.

    Tighter than the trivial Delta + 1 that plain greedy guarantees, and it is the bound worth
    quoting: it says one badly placed tower with many overlaps caps the whole plan.
    """
    best = 0
    for comp in _components(adj):
        n = len(comp)
        degs = [len(adj[v]) for v in comp]
        d = max(degs)
        complete = all(x == n - 1 for x in degs)
        odd_cycle = n >= 3 and n % 2 == 1 and all(x == 2 for x in degs)
        best = max(best, d + 1 if (complete or odd_cycle) else max(d, 1))
    return best


# ---------------- colouring ----------------
def greedy_colour(adj, order=None):
    """First-fit: walk the vertices in `order` and give each the lowest channel no neighbour has.

    Uses at most Delta + 1 channels, always. But the order decides everything else: on the crown
    graph, which is bipartite and so needs 2, an adversarial order makes this use n/2. `order`
    defaults to 0..k-1, which is the naive choice E7 measures against DSATUR.
    """
    k = len(adj)
    if order is None:
        order = range(k)
    order = list(order)
    if sorted(order) != list(range(k)):
        raise ValueError("order must be a permutation of all vertices")
    colour = [-1] * k
    for v in order:
        used = {colour[u] for u in adj[v] if colour[u] >= 0}
        c = 0
        while c in used:
            c += 1
        colour[v] = c
    return colour


def dsatur(adj):
    """DSATUR (Brelaz 1979): colour the most constrained vertex next.

    Saturation degree = how many DISTINCT channels a vertex's neighbours already use. Taking the
    highest first means always working on the vertex closest to running out of options, which is
    what the naive index order fails to do. Ties go to the higher plain degree.

    O(k^2). Exact on interval graphs and on bipartite graphs, and on the instances measured here
    it hits the clique bound - and so is provably optimal - 35 times in 36.
    """
    k = len(adj)
    colour = [-1] * k
    sat = [set() for _ in range(k)]           # distinct channels adjacent to each vertex
    for _ in range(k):
        v = max((u for u in range(k) if colour[u] < 0),
                key=lambda u: (len(sat[u]), len(adj[u]), -u))
        c = 0
        while c in sat[v]:
            c += 1
        colour[v] = c
        for u in adj[v]:
            sat[u].add(c)
    return colour


def _try_k(adj, k, order):
    """Backtrack for a proper k-colouring in a fixed vertex order. Returns (colouring or None,
    nodes explored)."""
    n = len(adj)
    colour = [-1] * n
    nodes = [0]

    def bt(idx):
        nodes[0] += 1
        if idx == n:
            return True
        v = order[idx]
        # Symmetry breaking, and the reason this finishes at all: channels are interchangeable
        # names, so a colouring using channel 4 before channels 0-3 have appeared is just a
        # renaming of one already tried. Allowing only up to (highest used so far) + 1 collapses
        # every such permutation to one branch.
        used_so_far = max((colour[u] for u in order[:idx]), default=-1)
        limit = min(k, used_so_far + 2)
        blocked = {colour[u] for u in adj[v] if colour[u] >= 0}
        for c in range(limit):
            if c in blocked:
                continue
            colour[v] = c
            if bt(idx + 1):
                return True
            colour[v] = -1
        return False

    return (colour if bt(0) else None), nodes[0]


def exact_colour(adj, lower=None, upper=None):
    """The chromatic number, by trying k = omega, omega + 1, ... until one works.

    Returns (channels, colouring, nodes). Vertices are tried in descending degree order, which
    fails fast: the hardest vertices get committed while the search tree is still shallow.

    Exponential in the worst case - that is the point of having it next to DSATUR - but bounded
    hard in practice by starting at the clique bound. When omega already equals DSATUR's answer
    the first k tried is the last, so the "exhaustive" search verifies the greedy one for about
    the price of a single colouring.
    """
    n = len(adj)
    if n == 0:
        return 0, [], 0
    if lower is None:
        lower = clique_lower_bound(adj)
    if upper is None:
        upper = max(dsatur(adj)) + 1
    order = sorted(range(n), key=lambda v: -len(adj[v]))
    total = 0
    for k in range(max(1, lower), upper + 1):
        colour, nodes = _try_k(adj, k, order)
        total += nodes
        if colour is not None:
            return k, colour, total
    # Only reachable if a caller passed an `upper` below the true chromatic number. Refuse rather
    # than returning the best found: a too-small channel plan is an unrunnable network.
    raise ValueError(f"no proper colouring with at most {upper} channels")


def verify_colouring(adj, colour):
    """Independent auditor: re-derive the violations from the graph and the colouring alone,
    trusting nothing either solver reported. Returns a list of offending (i, j) pairs - empty
    means proper. The same discipline as resilience.validate_recovery_plan."""
    if len(colour) != len(adj):
        return [("length", len(colour), len(adj))]
    bad = []
    for i in range(len(adj)):
        if colour[i] < 0:
            bad.append(("uncoloured", i))
        for j in adj[i]:
            if i < j and colour[i] == colour[j]:
                bad.append((i, j))
    return bad


# ---------------- the stage ----------------
def channel_plan(G, C, sites, model="geometric", strategy="dsatur"):
    """Assign a channel to every built tower and price the licence.

    strategy: "dsatur" (default), "naive" (first-fit in index order) or "exact".

    `certified_optimal` is the field worth reading: True when the colouring uses exactly omega
    channels, so the clique lower bound proves no colouring can do better and the exponential
    search was unnecessary. It is reported for every strategy, including the greedy ones - that
    is the whole finding of this stage.
    """
    adj = interference_graph(G, C, sites, model)
    k = len(adj)
    omega = clique_lower_bound(adj)
    nodes = 0
    if strategy == "dsatur":
        colour = dsatur(adj)
    elif strategy == "naive":
        colour = greedy_colour(adj)
    elif strategy == "exact":
        _, colour, nodes = exact_colour(adj, lower=omega)
    else:
        raise ValueError(f"unknown strategy {strategy!r}")
    channels = (max(colour) + 1) if colour else 0
    return {"model": model, "strategy": strategy,
            "adjacency": adj, "links": links(adj),
            "colouring": colour, "channels": channels,
            "omega": omega, "clique": greedy_clique(adj),
            "max_degree": max((len(a) for a in adj), default=0),
            "brooks_bound": brooks_bound(adj),
            "certified_optimal": channels == omega,
            "licence_cost": round(channels * CHANNEL_LICENCE_COST, 2),
            "available": CHANNELS_AVAILABLE,
            "feasible": channels <= CHANNELS_AVAILABLE,
            "nodes": nodes,
            "violations": verify_colouring(adj, colour),
            "towers": k}


def describe(plan):
    """A sentence for the dashboard, honest about which claims are proved and which are merely
    the best found."""
    ch, om = plan["channels"], plan["omega"]
    if plan["towers"] == 0:
        return "No towers built, so no spectrum needed."
    if not plan["links"]:
        return (f"No two towers overlap, so all {plan['towers']} can share one channel "
                f"({plan['licence_cost']:.0f} k$).")
    text = (f"{ch} channel(s) for {plan['towers']} towers, {plan['licence_cost']:.0f} k$ of "
            f"licence. ")
    if plan["certified_optimal"]:
        text += (f"Towers {', '.join('T%d' % t for t in plan['clique'])} all overlap each other, "
                 f"so {om} channels are unavoidable - this plan uses {ch}, so it is provably "
                 f"optimal and no search could improve it.")
    else:
        text += (f"The largest clique found needs {om}, so this plan is within "
                 f"{ch - om} channel(s) of a bound that may itself be loose.")
    if not plan["feasible"]:
        text += (f" INFEASIBLE: only {plan['available']} non-overlapping channels are licensed. "
                 f"Re-site a tower, licence more spectrum, or accept interference.")
    return text
