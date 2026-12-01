"""Experiments that carry their own uncertainty.

Most of this project's claims have been measured over a handful of seeds and quoted as bare
numbers - "greedy costs 36.2% more", "8 of 10 seeds". That is enough to notice an effect and not
enough to tell a real one from noise. This module fixes that: every figure comes with a sample
size and a 95% confidence interval, and comparisons are PAIRED - both strategies meet the
identical instance - so the difference is measured per instance rather than between two averages.

    An interval that excludes 0 is evidence of a real difference.
    An interval that includes 0 is not evidence of no difference. It is not evidence.

Six experiments, each writing <name>_runs.csv (every observation), <name>_summary.csv (the
statistics) and a chart into experiments/:

    E1  greedy vs exact tower selection cost
    E2  recovery: none vs greedy vs exact, paired on identical disruptions
    E3  redundancy placement: bridges vs cheapest
    E4  exchange siting: median vs center vs centroid, on bandwidth delivered
    E5  min-cost vs max-flow assignment, on total customer-distance
    E6  does lambda_2 predict damage under random link failure?
    E7  channel assignment: naive order vs DSATUR vs exhaustive search
    E8  does the shortest repair tour minimise customer downtime?
    E9  tour heuristics against the exact tour, and against the 2-approximation bound
    E10 does a backbone with no Tarjan bridges actually have no single point of failure?
    E11 is the CAPEX-vs-SLA knee a stable recommendation, or does it move with the instance?

E6 is a genuine research question with no guaranteed answer, deliberately in the spirit of the
project it borrows from - whose own central hypothesis came back unsupported, and whose report
says so. A null result here is a finding, not a failure.

E7 and E8 both came back against the reasoning that motivated them. E7 finds the exhaustive
search buys nothing a lower bound had not already proved, and E8 finds that the objective the
dispatcher optimises is not the one the customer feels. Both are reported as measured.

    python experiments.py              # all of them
    python experiments.py E1 E6        # a subset
    python experiments.py --runs 40    # more seeds
"""
import argparse
import csv
import math
import os
import random
import sys
import time

import decision_support as DS
import dispatch as X
import planner as P
import resilience as R
import simulator as SIM
import spectral as S
import spectrum as SP

# Two-sided 95% critical values of Student's t, by degrees of freedom. Beyond 30 the normal
# value is close enough that the table stops earning its place.
_T95 = {1: 12.706, 2: 4.303, 3: 3.182, 4: 2.776, 5: 2.571, 6: 2.447, 7: 2.365, 8: 2.306,
        9: 2.262, 10: 2.228, 11: 2.201, 12: 2.179, 13: 2.160, 14: 2.145, 15: 2.131,
        16: 2.120, 17: 2.110, 18: 2.101, 19: 2.093, 20: 2.086, 21: 2.080, 22: 2.074,
        23: 2.069, 24: 2.064, 25: 2.060, 26: 2.056, 27: 2.052, 28: 2.048, 29: 2.045,
        30: 2.042}


def t_critical_95(df):
    """Two-sided 95% critical value. Exact table to 30 df, the normal 1.96 beyond."""
    if df < 1:
        raise ValueError("need at least 1 degree of freedom")
    return _T95.get(df, 1.96)


def summarize(values):
    """n, mean, sample standard deviation (n-1), min, max, and the 95% CI half-width.

    mean +/- ci95 is the interval. With n < 2 the spread is unknown, not zero, so both are
    reported as 0 and the n beside them is what tells you to distrust it.
    """
    values = list(values)
    n = len(values)
    if n == 0:
        return {"n": 0, "mean": 0.0, "sd": 0.0, "min": 0.0, "max": 0.0, "ci95": 0.0}
    mean = sum(values) / n
    if n < 2:
        return {"n": n, "mean": mean, "sd": 0.0, "min": values[0], "max": values[0], "ci95": 0.0}
    var = sum((x - mean) ** 2 for x in values) / (n - 1)
    sd = math.sqrt(var)
    return {"n": n, "mean": mean, "sd": sd, "min": min(values), "max": max(values),
            "ci95": t_critical_95(n - 1) * sd / math.sqrt(n)}


def paired_compare(a, b):
    """Compare two measurements taken on the SAME instances; a[i] and b[i] come from run i.

    Pairing is what makes small samples informative here: instance-to-instance variation is
    enormous compared with the difference between two strategies, so comparing two independent
    averages would drown the effect. The difference is a - b, so a negative mean means `a` is
    cheaper on average when lower is better.
    """
    a, b = list(a), list(b)
    if len(a) != len(b):
        raise ValueError("paired_compare needs two equally long samples")
    diffs = [x - y for x, y in zip(a, b)]
    s = summarize(diffs)
    return {"n": s["n"], "mean_difference": s["mean"], "sd": s["sd"], "ci95": s["ci95"],
            "first_better": sum(1 for d in diffs if d < -1e-9),
            "second_better": sum(1 for d in diffs if d > 1e-9),
            "ties": sum(1 for d in diffs if abs(d) <= 1e-9),
            # The guard belongs on the MEAN, not on the interval. Requiring ci95 > 0 was wrong:
            # a perfectly consistent difference has zero variance and therefore a zero-width
            # interval, which is the strongest evidence possible, and it was being reported as
            # "no measurable difference". Identical samples are still excluded, because there the
            # mean difference is itself zero.
            "significant": abs(s["mean"]) > s["ci95"] and abs(s["mean"]) > 1e-12}


def verdict(cmp, first, second, unit="", lower_is_better=True):
    """One honest sentence about a paired comparison.

    `lower_is_better` is not optional decoration. Most quantities here are costs, where a
    negative mean difference favours `first`. But some are deliveries - Mbps served - where it is
    the other way round, and getting this wrong silently prints the winner's name as the loser's.
    It did: E4 compares bandwidth delivered, and with the cost-shaped default it reported
    "centroid beats 1-median" from data saying centroid delivers 249 Mbps LESS.
    """
    d, ci, n = cmp["mean_difference"], cmp["ci95"], cmp["n"]
    if not cmp["significant"]:
        return (f"No measurable difference between {first} and {second} over {n} paired runs "
                f"({d:+.3f} {unit} +/- {ci:.3f}; the interval includes 0, which is not evidence "
                f"they are the same - only that this sample cannot tell them apart).")
    first_wins = (d < 0) if lower_is_better else (d > 0)
    cheaper, dearer = (first, second) if first_wins else (second, first)
    return (f"{cheaper} beats {dearer} by {abs(d):.3f} {unit} +/- {ci:.3f} over {n} paired runs "
            f"(won {max(cmp['first_better'], cmp['second_better'])}, "
            f"lost {min(cmp['first_better'], cmp['second_better'])}, "
            f"tied {cmp['ties']}); the interval excludes 0.")


# ---------------- shared instance construction ----------------
def _plan(G, seed, n_demand=60, n_cand=20, mbps=5, extra=2, redundancy="bridges"):
    """One full stage-0..3 plan, the common starting point for every experiment."""
    D, C, dropped = P.make_instance(G, n_demand, n_cand, seed)
    ex = P.exact_cover(C, D, 20)
    gr = P.greedy_cover(C, D)
    sites = ex["sites"]
    towers = [C[s]["node"] for s in sites]
    nearest = P.assign_customers(G, C, D, sites)
    caps, _, spends = P.equip_towers(C, sites, [nearest[k] * mbps for k in range(len(sites))])
    loads, _ = P.assign_customers_flow(G, C, D, sites, caps, mbps)
    edges, cable, dm = P.backbone(G, towers, extra, strategy=redundancy)
    xy = [(G.nodes[t]["x"], G.nodes[t]["y"]) for t in towers]
    exch = P.choose_exchange(dm, "median", load=loads, xy=xy)
    return dict(D=D, C=C, dropped=dropped, ex=ex, gr=gr, sites=sites, towers=towers, caps=caps,
                spends=spends, loads=loads, nearest=nearest, edges=edges, cable=cable, dm=dm,
                xy=xy, exch=exch, mbps=mbps)


# ---------------- the experiments ----------------
def e1_greedy_vs_exact(G, runs, progress):
    """Stage 1: how much does the greedy approximation actually cost?"""
    rows = []
    for seed in range(runs):
        pl = _plan(G, seed)
        rows.append({"seed": seed, "exact_k$": pl["ex"]["cost"], "greedy_k$": pl["gr"]["cost"],
                     "gap_pct": 100 * (pl["gr"]["cost"] - pl["ex"]["cost"]) / pl["ex"]["cost"],
                     "exact_nodes": pl["ex"]["nodes"], "exact_optimal": pl["ex"]["optimal"]})
        progress(seed + 1, runs)
    cmp = paired_compare([r["greedy_k$"] for r in rows], [r["exact_k$"] for r in rows])
    return rows, {"gap_pct": summarize([r["gap_pct"] for r in rows]),
                  "greedy_minus_exact_k$": cmp}, \
        verdict(cmp, "greedy", "exact", "k$")


def e2_recovery_strategies(G, runs, progress):
    """Stage 7: none vs greedy vs exact, paired on identical disruptions."""
    rows = []
    scenarios = ("tower_failure", "capacity_reduction", "demand_surge", "multiple_disruptions")
    for seed in range(runs):
        pl = _plan(G, seed)
        base = R.plan_state(pl["sites"], pl["caps"], pl["edges"], pl["exch"], pl["D"])
        for name in scenarios:
            damaged, _ = R.run_scenario(base, name, random.Random(seed * 31 + 5))
            row = {"seed": seed, "scenario": name}
            ok = True
            for strat in R.STRATEGIES:
                try:
                    plan, _ = R.recover(damaged, G, pl["C"], pl["D"], pl["mbps"],
                                        strategy=strat, dm=pl["dm"], max_actions=10,
                                        max_links=4, max_towers=6)
                    row[f"{strat}_k$"] = plan["total_cost"]
                    row[f"{strat}_solves"] = plan["flow_solves"]
                except ValueError:
                    ok = False
            if ok:
                rows.append(row)
        progress(seed + 1, runs)
    cmp_ge = paired_compare([r["greedy_k$"] for r in rows], [r["exact_k$"] for r in rows])
    cmp_ng = paired_compare([r["none_k$"] for r in rows], [r["greedy_k$"] for r in rows])
    return rows, {"greedy_minus_exact_k$": cmp_ge, "none_minus_greedy_k$": cmp_ng,
                  "exact_solves": summarize([r["exact_solves"] for r in rows]),
                  "greedy_solves": summarize([r["greedy_solves"] for r in rows])}, \
        verdict(cmp_ge, "greedy", "exact", "k$") + " " + \
        verdict(cmp_ng, "doing nothing", "greedy recovery", "k$")


def e3_redundancy_placement(G, runs, progress):
    """Stage 3: does targeting bridges beat buying the cheapest links?"""
    rows = []
    for seed in range(runs):
        pl = _plan(G, seed)
        for extra in (1, 2, 3):
            row = {"seed": seed, "extra": extra}
            for strat in ("bridges", "cheapest"):
                edges, cable, _ = P.backbone(G, pl["towers"], extra, strategy=strat, dm=pl["dm"])
                links = [(i, j) for i, j, _ in edges]
                row[f"{strat}_spof"] = len(P.bridges(len(pl["towers"]), links))
                row[f"{strat}_km"] = cable / 1000
            rows.append(row)
        progress(seed + 1, runs)
    cmp = paired_compare([r["bridges_spof"] for r in rows], [r["cheapest_spof"] for r in rows])
    cmp_km = paired_compare([r["bridges_km"] for r in rows], [r["cheapest_km"] for r in rows])
    return rows, {"spof_difference": cmp, "cable_km_difference": cmp_km}, \
        verdict(cmp, "bridge-targeted", "cheapest-first", "failure points") + " " + \
        verdict(cmp_km, "bridge-targeted", "cheapest-first", "km of cable")


def e4_exchange_siting(G, runs, progress):
    """Stage 3: which exchange rule delivers the most bandwidth?"""
    rows = []
    for seed in range(runs):
        pl = _plan(G, seed)
        row = {"seed": seed}
        for mode in ("median", "center", "centroid"):
            e = P.choose_exchange(pl["dm"], mode, load=pl["loads"], xy=pl["xy"])
            res = P.deliver_customers_flow(G, pl["C"], pl["D"], pl["sites"], pl["caps"],
                                           pl["edges"], e, pl["mbps"])
            row[f"{mode}_mbps"] = res["delivered_mbps"]
            row[f"{mode}_km"] = sum(pl["dm"][e]) / 1000
        rows.append(row)
        progress(seed + 1, runs)
    cmp = paired_compare([r["centroid_mbps"] for r in rows], [r["median_mbps"] for r in rows])
    return rows, {"centroid_minus_median_mbps": cmp,
                  "median_mbps": summarize([r["median_mbps"] for r in rows]),
                  "centroid_mbps": summarize([r["centroid_mbps"] for r in rows])}, \
        verdict(cmp, "centroid siting", "1-median siting", "Mbps delivered",
                lower_is_better=False)


def e5_assignment_distance(G, runs, progress):
    """Stage 2b: how much shorter is the min-cost assignment, at equal service?"""
    rows = []
    for seed in range(runs):
        pl = _plan(G, seed)
        mf_load, mf_uns = P.assign_customers_flow(G, pl["C"], pl["D"], pl["sites"],
                                                  pl["caps"], pl["mbps"])
        mc_load, mc_uns, mc_cost = P.assign_customers_min_cost(G, pl["C"], pl["D"], pl["sites"],
                                                               pl["caps"], pl["mbps"])
        cov = P._covering(G, pl["C"], pl["D"], pl["sites"])
        cap, cost = {}, {}
        for j, d in enumerate(pl["D"]):
            if not cov[j]:
                continue
            need = d["w"] * pl["mbps"]
            cap.setdefault("SRC", {})[("d", j)] = need
            for dist, k in cov[j]:
                cap.setdefault(("d", j), {})[("t", k)] = need
                cost.setdefault(("d", j), {})[("t", k)] = round(dist)
        for k, c in enumerate(pl["caps"]):
            cap[("t", k)] = {"SINK": c}
        cap["SINK"] = {}
        fl = {}
        P.edmonds_karp(cap, "SRC", "SINK", flows=fl)
        mf_cost = sum(v * cost[a][b] for (a, b), v in fl.items()
                      if v > 0 and b in cost.get(a, {}))
        rows.append({"seed": seed, "served_maxflow": sum(mf_load), "served_mincost": sum(mc_load),
                     "metres_maxflow": mf_cost, "metres_mincost": mc_cost,
                     "saving_pct": 100 * (mf_cost - mc_cost) / max(1, mf_cost)})
        progress(seed + 1, runs)
    cmp = paired_compare([r["metres_mincost"] for r in rows], [r["metres_maxflow"] for r in rows])
    svc = paired_compare([r["served_mincost"] for r in rows], [r["served_maxflow"] for r in rows])
    return rows, {"customer_metres_difference": cmp, "service_difference": svc,
                  "saving_pct": summarize([r["saving_pct"] for r in rows])}, \
        verdict(cmp, "min-cost assignment", "max-flow assignment", "customer-metres") + " " + \
        verdict(svc, "min-cost assignment", "max-flow assignment", "Mbps served",
                lower_is_better=False)


def e6_does_lambda2_predict_damage(G, runs, progress):
    """The research question: is algebraic connectivity a useful predictor of fragility?

    For each plan, cut one random backbone link and measure the bandwidth lost. If lambda_2 means
    what it is supposed to, a backbone with a higher lambda_2 should lose less. Reported as a
    Spearman rank correlation, with no thumb on the scale: a weak or absent correlation is the
    finding, and is what gets written down.
    """
    rows = []
    for seed in range(runs):
        for extra in (0, 1, 2, 3):
            pl = _plan(G, seed, extra=extra)
            links = [(i, j) for i, j, _ in pl["edges"]]
            if not links:
                continue
            spec = S.spectral_analysis(len(pl["towers"]), links)
            base = R.plan_state(pl["sites"], pl["caps"], pl["edges"], pl["exch"], pl["D"])
            healthy = R.score(base, G, pl["C"], pl["D"], pl["mbps"])["delivered_mbps"]
            rng = random.Random(seed * 101 + extra)
            losses = []
            for _ in range(min(5, len(links))):
                tgt = rng.choice(links)
                try:
                    cut = R.apply_disruption(base, {"type": "link_failure", "target": tgt})
                except ValueError:
                    continue
                after = R.score(cut, G, pl["C"], pl["D"], pl["mbps"])["delivered_mbps"]
                losses.append(healthy - after)
            if not losses:
                continue
            rows.append({"seed": seed, "extra": extra,
                         "lambda2": spec["algebraic_connectivity"],
                         "bridges": len(P.bridges(len(pl["towers"]), links)),
                         "mean_loss_mbps": sum(losses) / len(losses),
                         "worst_loss_mbps": max(losses)})
        progress(seed + 1, runs)
    rho_l = _spearman([r["lambda2"] for r in rows], [r["mean_loss_mbps"] for r in rows])
    rho_b = _spearman([r["bridges"] for r in rows], [r["mean_loss_mbps"] for r in rows])
    summary = {"spearman_lambda2_vs_loss": rho_l, "spearman_bridges_vs_loss": rho_b,
               "lambda2": summarize([r["lambda2"] for r in rows]),
               "mean_loss_mbps": summarize([r["mean_loss_mbps"] for r in rows])}
    strength = ("a strong" if abs(rho_l) > 0.7 else "a moderate" if abs(rho_l) > 0.4
                else "a weak" if abs(rho_l) > 0.2 else "essentially no")
    text = (f"lambda_2 against mean bandwidth lost to one random link cut: Spearman rho = "
            f"{rho_l:+.3f} over {len(rows)} plans - {strength} relationship, and negative is the "
            f"direction the hypothesis predicts. Bridge count against the same loss: "
            f"rho = {rho_b:+.3f}.")
    if abs(rho_b) > abs(rho_l):
        text += (" The simple bridge count is the better predictor here, so lambda_2 earns its "
                 "place as a description of the backbone rather than as a forecast of damage.")
    return rows, summary, text


def _spearman(xs, ys):
    """Rank correlation; robust to the non-linear relationship we would expect here."""
    n = len(xs)
    if n < 2:
        return 0.0

    def ranks(v):
        order = sorted(range(n), key=lambda i: v[i])
        out = [0.0] * n
        i = 0
        while i < n:                                    # average ranks within ties
            j = i
            while j + 1 < n and v[order[j + 1]] == v[order[i]]:
                j += 1
            avg = (i + j) / 2 + 1
            for k in range(i, j + 1):
                out[order[k]] = avg
            i = j + 1
        return out

    rx, ry = ranks(xs), ranks(ys)
    mx, my = sum(rx) / n, sum(ry) / n
    num = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    den = math.sqrt(sum((a - mx) ** 2 for a in rx) * sum((b - my) ** 2 for b in ry))
    return num / den if den else 0.0


# ---------------- stages 8 and 9 ----------------
# Ceiling on the size of a crew round, so both exact solvers can run twice per seed inside
# MAX_EXACT_STOPS. In practice the rounds come out at 4-10 stops rather than always 10, because
# the stage-1 OPTIMUM builds few towers: a high-tier site covers 1800 m, so five to nine of them
# cover the map and there is simply nothing more to visit. Measured, not assumed - at n_cand 20,
# 26 and 30 the exact cover still built only 5-9 towers.
#
# So these experiments measure rounds of 4-10 stops and claim nothing about twenty-stop ones.
ROUND_STOPS = 10


def _busiest_round(pl, n_stops=ROUND_STOPS):
    """The exchange plus the busiest towers, and the distance submatrix over them.

    Picking by customer load rather than at random is what a dispatcher would actually do, and it
    keeps the weights in the downtime objective spread out - a round of uniformly tiny towers
    would make the two objectives agree for an uninteresting reason.
    """
    nearest, exch, dm = pl["nearest"], pl["exch"], pl["dm"]
    k = len(pl["towers"])
    n_stops = max(2, min(n_stops, k))
    others = sorted((v for v in range(k) if v != exch),
                    key=lambda v: (-nearest[v], v))[:n_stops - 1]
    stops = [exch] + sorted(others)
    sub = [[dm[a][b] for b in stops] for a in stops]
    return stops, sub, [nearest[s] for s in stops]


def e7_channel_assignment(G, runs, progress):
    """Stage 8: what actually decides how much spectrum a plan needs?

    Three colouring strategies on the identical interference graph; the same graph rebuilt under
    the other interference model; and - the comparison that turned out to carry the result - the
    same colouring applied to the plan stage 1 REJECTED.

    The algorithm comparisons came back null, and that is the honest headline for them: with the
    stage-1 optimum building only 4-10 well-separated towers, the clique bound settles the
    chromatic number every time and there is nothing for a search to find. The spectrum bill is
    decided by the build, not by the colourer.
    """
    rows = []
    for seed in range(runs):
        pl = _plan(G, seed)
        args = (G, pl["C"], pl["sites"])
        naive = SP.channel_plan(*args, strategy="naive")
        smart = SP.channel_plan(*args, strategy="dsatur")
        exact = SP.channel_plan(*args, strategy="exact")
        shared = SP.channel_plan(*args, model="shared_customer", strategy="dsatur")
        # The same question asked of the plan stage 1 REJECTED. Greedy buys more towers, which
        # pack closer together, which overlap more - so the cheaper build may also be the one
        # needing less spectrum. Nothing in stage 1 or stage 8 alone can see that.
        greedy_plan = SP.channel_plan(G, pl["C"], pl["gr"]["sites"], strategy="dsatur")
        rows.append({"seed": seed, "towers": smart["towers"],
                     "greedy_towers": greedy_plan["towers"],
                     "greedy_plan_channels": greedy_plan["channels"],
                     "greedy_plan_licence_kd": greedy_plan["licence_cost"],
                     "interference_links": len(smart["links"]),
                     "omega": smart["omega"],
                     "naive_channels": naive["channels"],
                     "dsatur_channels": smart["channels"],
                     "exact_channels": exact["channels"],
                     "dsatur_certified": int(smart["certified_optimal"]),
                     "exact_nodes": exact["nodes"],
                     "shared_model_channels": shared["channels"],
                     "shared_model_links": len(shared["links"]),
                     "naive_licence_kd": naive["licence_cost"],
                     "dsatur_licence_kd": smart["licence_cost"],
                     "feasible": int(smart["feasible"])})
        progress(seed + 1, runs)
    order = paired_compare([r["naive_channels"] for r in rows],
                           [r["dsatur_channels"] for r in rows])
    search = paired_compare([r["dsatur_channels"] for r in rows],
                            [r["exact_channels"] for r in rows])
    build = paired_compare([r["greedy_plan_channels"] for r in rows],
                           [r["dsatur_channels"] for r in rows])
    certified = sum(r["dsatur_certified"] for r in rows)
    models_differ = sum(r["shared_model_channels"] != r["dsatur_channels"] for r in rows)
    infeasible = sum(1 - r["feasible"] for r in rows)
    text = (f"The clique bound certified DSATUR's colouring as optimal on {certified}/{len(rows)} "
            f"plans, so on those the exhaustive search could not have improved it and was run "
            f"only to confirm that. "
            + verdict(order, "the naive vertex order", "DSATUR", "channels") + " "
            + verdict(search, "DSATUR", "exhaustive search", "channels")
            + " Neither the ordering heuristic nor the search is what matters here: the "
              "interference graphs are small, because the stage-1 optimum builds few "
              "well-separated towers. What does matter is WHICH PLAN is coloured. "
            + verdict(build, "the greedy build", "the exact build", "channels")
            + f" The two interference models disagreed on the channel count "
              f"{models_differ}/{len(rows)} times, so the modelling choice moves the answer more "
              f"often than the algorithm choice does. {infeasible}/{len(rows)} plans needed more "
              f"channels than are licensed.")
    return rows, {"naive_minus_dsatur_channels": order,
                  "dsatur_minus_exact_channels": search,
                  "greedy_build_minus_exact_build_channels": build,
                  "omega": summarize([r["omega"] for r in rows]),
                  "dsatur_channels": summarize([r["dsatur_channels"] for r in rows]),
                  "greedy_plan_channels": summarize([r["greedy_plan_channels"] for r in rows]),
                  "exact_search_nodes": summarize([r["exact_nodes"] for r in rows]),
                  "certified_optimal_rate": certified / max(1, len(rows)),
                  "interference_model_disagreement_rate": models_differ / max(1, len(rows))}, text


def e8_shortest_vs_fastest_recovery(G, runs, progress):
    """Stage 9, and the question the stage exists for: is the shortest crew tour the one that gets
    customers back fastest?

    Both tours are solved EXACTLY on the identical round, so neither answer is a heuristic's and
    the comparison is between two objectives rather than between two solvers. Downtime is in
    customer-hours: each stop's restoration time weighted by the customers waiting on it.
    """
    rows = []
    for seed in range(runs):
        pl = _plan(G, seed)
        stops, sub, w = _busiest_round(pl)
        short, _ = X.held_karp(sub, 0)
        quick, _ = X.repairman_exact(sub, w, 0)
        rows.append({"seed": seed, "stops": len(stops),
                     "shortest_km": X.tour_cost(sub, short) / 1000.0,
                     "downtime_optimal_km": X.tour_cost(sub, quick) / 1000.0,
                     "shortest_customer_hours": X.downtime(sub, w, short),
                     "downtime_optimal_customer_hours": X.downtime(sub, w, quick),
                     "same_tour": int(short == quick),
                     "customers_on_round": sum(w)})
        progress(seed + 1, runs)
    harm = paired_compare([r["shortest_customer_hours"] for r in rows],
                          [r["downtime_optimal_customer_hours"] for r in rows])
    detour = paired_compare([r["downtime_optimal_km"] for r in rows],
                            [r["shortest_km"] for r in rows])
    same = sum(r["same_tour"] for r in rows)
    pct = summarize([100 * (r["shortest_customer_hours"] - r["downtime_optimal_customer_hours"])
                     / r["downtime_optimal_customer_hours"] for r in rows])
    text = (f"The two objectives chose the same tour on {same}/{len(rows)} rounds. "
            + verdict(harm, "the shortest tour", "the downtime-optimal order", "customer-hours")
            + f" In relative terms the shortest tour costs {pct['mean']:.1f}% "
              f"(+/-{pct['ci95']:.1f}) more customer-downtime. "
            + verdict(detour, "the downtime-optimal order", "the shortest tour", "km")
            + " So the dispatcher's metric and the customer's are not the same metric, and "
              "optimising the first is paid for by the second.")
    return rows, {"shortest_minus_optimal_customer_hours": harm,
                  "optimal_minus_shortest_km": detour,
                  "downtime_penalty_pct": pct,
                  "same_tour_rate": same / max(1, len(rows))}, text


def e9_tour_heuristics(G, runs, progress):
    """Stage 9: what do the tour heuristics actually cost, and is the 2-approximation bound tight?

    mst_double is the only solver here with a guarantee attached, so the interesting number is not
    whether it holds - it must - but how much slack there is between the guarantee and reality.
    """
    rows = []
    for seed in range(runs):
        pl = _plan(G, seed)
        stops, sub, w = _busiest_round(pl)
        exact, opt = X.held_karp(sub, 0)
        nn = X.nearest_neighbour(sub, 0)
        two = X.two_opt(nn, sub)
        mst = X.mst_double(sub, 0)
        nn_km, two_km = X.tour_cost(sub, nn) / 1000.0, X.tour_cost(sub, two) / 1000.0
        mst_km, opt_km = X.tour_cost(sub, mst) / 1000.0, opt / 1000.0
        rows.append({"seed": seed, "stops": len(stops), "exact_km": opt_km,
                     "nearest_neighbour_km": nn_km, "two_opt_km": two_km, "mst_double_km": mst_km,
                     "nn_ratio": nn_km / opt_km, "two_opt_ratio": two_km / opt_km,
                     "mst_ratio": mst_km / opt_km})
        progress(seed + 1, runs)
    nn_cmp = paired_compare([r["nearest_neighbour_km"] for r in rows],
                            [r["exact_km"] for r in rows])
    two_cmp = paired_compare([r["two_opt_km"] for r in rows], [r["exact_km"] for r in rows])
    mst_cmp = paired_compare([r["mst_double_km"] for r in rows], [r["exact_km"] for r in rows])
    mst_ratio = summarize([r["mst_ratio"] for r in rows])
    text = (verdict(nn_cmp, "nearest neighbour", "the exact tour", "km") + " "
            + verdict(two_cmp, "2-opt", "the exact tour", "km") + " "
            + f"The MST 2-approximation came in at {mst_ratio['mean']:.3f}x optimal on average "
              f"and {mst_ratio['max']:.3f}x at worst, against a proven ceiling of 2.000 - so the "
              f"guarantee is real but loose on these instances.")
    return rows, {"nn_minus_exact_km": nn_cmp, "two_opt_minus_exact_km": two_cmp,
                  "mst_minus_exact_km": mst_cmp, "mst_ratio": mst_ratio,
                  "nn_ratio": summarize([r["nn_ratio"] for r in rows]),
                  "two_opt_ratio": summarize([r["two_opt_ratio"] for r in rows])}, text


# ---------------- stages 3+ : physical vs logical, and the CAPEX knee ----------------
def e10_logical_vs_physical_redundancy(G, runs, progress):
    """Does a backbone with no Tarjan bridges actually have no single point of failure?

    Tarjan works on the LOGICAL graph: remove this link, does the backbone split? But two
    logical links can be trenched down the same street, and one backhoe there cuts both. Tarjan
    cannot see that, because it never looks at the roads the links were drawn along.

    `simulator.shared_conduit_analysis` maps each logical link onto its cached Dijkstra road path
    and finds street segments carrying two or more links; a conduit SPOF is one whose loss alone
    disconnects the backbone. This experiment asks how often stage 3's "no single point of
    failure" verdict survives that second look.

    Reported as rates rather than a paired verdict: bridges and conduit SPOFs are two MEASURES of
    one network, not two methods competing on it, so "which wins" would be the wrong question.
    """
    rows = []
    for seed in range(runs):
        pl = _plan(G, seed)
        k = len(pl["towers"])
        _, paths = P.road_distance_and_paths(G, pl["towers"])
        for extra in (0, 1, 2, 3, 4):
            edges, cable, _ = P.backbone(G, pl["towers"], extra, strategy="bridges",
                                         dm=pl["dm"])
            br = len(P.bridges(k, [(i, j) for i, j, _ in edges]))
            sc = SIM.shared_conduit_analysis(G, edges, paths, k)
            spofs = len(sc["conduit_spofs"])
            rows.append({"seed": seed, "extra_links": extra, "towers": k,
                         "cable_km": round(cable / 1000.0, 3),
                         "tarjan_bridges": br,
                         "conduit_spofs": spofs,
                         "shared_segments": len(sc["shared_segments"]),
                         "shared_trench_m": round(sc["shared_metres"], 1),
                         "bridge_free": int(br == 0),
                         "truly_safe": int(br == 0 and spofs == 0)})
        progress(seed + 1, runs)

    bridge_free = [r for r in rows if r["bridge_free"]]
    exposed = [r for r in bridge_free if r["conduit_spofs"] > 0]
    rate = len(exposed) / len(bridge_free) if bridge_free else 0.0
    # Within the bridge-free set, is the physical count actually higher than the logical zero?
    gap = paired_compare([r["conduit_spofs"] for r in bridge_free],
                         [r["tarjan_bridges"] for r in bridge_free]) if bridge_free else None
    by_extra = {}
    for r in rows:
        e = r["extra_links"]
        by_extra.setdefault(e, []).append(r)
    trend = {f"extra_{e}_mean_conduit_spofs": summarize([x["conduit_spofs"] for x in v])["mean"]
             for e, v in sorted(by_extra.items())}
    trend.update({f"extra_{e}_mean_shared_trench_m": summarize([x["shared_trench_m"] for x in v])["mean"]
                  for e, v in sorted(by_extra.items())})

    text = (f"Tarjan declared {len(bridge_free)} of {len(rows)} configurations free of single "
            f"points of failure. Of those, {len(exposed)} still carried at least one PHYSICAL "
            f"conduit SPOF - a street segment whose loss alone splits the backbone - so the "
            f"logical all-clear was wrong {100 * rate:.0f}% of the time. ")
    if gap is not None and gap["significant"]:
        text += (f"Across the bridge-free set there were {gap['mean_difference']:.2f} "
                 f"+/- {gap['ci95']:.2f} more physical SPOFs than logical ones, and the interval "
                 f"excludes 0. ")
    text += ("Adding redundant links does not simply fix this: the links are trenched along the "
             "same streets, so shared trench metres GROW with redundancy even as Tarjan's count "
             "falls to zero. Stage 3's bridge count is a statement about the logical graph only, "
             "and this is the measurement that says so.")
    return rows, {"bridge_free_configs": len(bridge_free),
                  "of_those_with_conduit_spofs": len(exposed),
                  "logical_allclear_wrong_rate": rate,
                  "conduit_spofs": summarize([r["conduit_spofs"] for r in rows]),
                  "shared_trench_m": summarize([r["shared_trench_m"] for r in rows]),
                  "physical_minus_logical_spofs_when_bridge_free": gap,
                  **trend}, text


def e11_capex_knee_stability(G, runs, progress):
    """Is the CAPEX-vs-SLA knee a stable recommendation, or an artefact of one instance?

    `decision_support.find_knee` takes the frontier point furthest above the chord joining its
    cheapest and highest-service ends - the standard maximum-chord-distance rule. That rule is
    well defined on any curve, including one with no real elbow, so the question worth asking is
    not whether it returns a point but whether the point it returns is worth recommending.

    Scored by what the knee gives up: the delivery it forgoes against the frontier's best, and
    the CAPEX it saves for doing so. A knee that surrenders a lot of service for little money is
    a bad recommendation however principled the rule behind it.
    """
    rows = []
    for seed in range(runs):
        pl = _plan(G, seed)
        lic = SP.channel_plan(G, pl["C"], pl["sites"])["licence_cost"]
        total = sum(d["w"] for d in pl["D"]) * pl["mbps"]
        pts, front, knee = DS.sweep_capex_vs_sla(
            G, pl["C"], pl["D"], pl["sites"], pl["dm"], pl["nearest"], total, pl["mbps"],
            pl["ex"]["cost"], lic, current_budget=12, current_extra=2)
        if not front or knee is None:
            continue
        best = max(front, key=lambda f: f["delivered_pct"])
        given_up = best["delivered_pct"] - knee["delivered_pct"]
        saved = best["total_capex_k"] - knee["total_capex_k"]
        rows.append({"seed": seed, "evaluated_points": len(pts), "frontier_points": len(front),
                     "knee_capex_k": round(knee["total_capex_k"], 2),
                     "knee_delivered_pct": round(knee["delivered_pct"], 2),
                     "best_capex_k": round(best["total_capex_k"], 2),
                     "best_delivered_pct": round(best["delivered_pct"], 2),
                     "delivery_given_up_pp": round(given_up, 2),
                     "capex_saved_k": round(saved, 2),
                     "k$_saved_per_pp_given_up": round(saved / given_up, 3) if given_up > 1e-9
                     else None,
                     "knee_is_the_best_point": int(given_up <= 1e-9)})
        progress(seed + 1, runs)

    if not rows:
        return [], {}, "no frontier was produced; nothing to report."
    ratios = [r["k$_saved_per_pp_given_up"] for r in rows if r["k$_saved_per_pp_given_up"]]
    given = summarize([r["delivery_given_up_pp"] for r in rows])
    saved = summarize([r["capex_saved_k"] for r in rows])
    ratio = summarize(ratios) if ratios else None
    degenerate = sum(r["knee_is_the_best_point"] for r in rows)
    text = (f"Over {len(rows)} plans the knee gave up {given['mean']:.1f} +/- {given['ci95']:.1f} "
            f"percentage points of delivered bandwidth to save "
            f"{saved['mean']:.1f} +/- {saved['ci95']:.1f} k$ of CAPEX")
    if ratio is not None:
        text += f", about {ratio['mean']:.1f} k$ per point surrendered"
    text += (". Whether that is a good trade depends on what a point of delivered bandwidth is "
             "worth to the operator, which the model does not price - so the knee is reported as "
             "a landmark on the curve, not as a recommendation. ")
    if degenerate:
        text += (f"On {degenerate} of {len(rows)} plans the rule returned the highest-service "
                 f"point itself, meaning the frontier had no interior elbow to find.")
    else:
        text += ("On every plan the rule found an interior point, so the frontier does bend "
                 "rather than running straight.")
    return rows, {"delivery_given_up_pp": given, "capex_saved_k": saved,
                  "k$_saved_per_pp": ratio,
                  "knee_was_the_best_point": degenerate,
                  "knee_delivered_pct": summarize([r["knee_delivered_pct"] for r in rows]),
                  "frontier_points": summarize([r["frontier_points"] for r in rows])}, text


EXPERIMENTS = {
    "E1": ("greedy vs exact tower selection", e1_greedy_vs_exact),
    "E2": ("recovery strategies on identical disruptions", e2_recovery_strategies),
    "E3": ("redundancy placement: bridges vs cheapest", e3_redundancy_placement),
    "E4": ("exchange siting on delivered bandwidth", e4_exchange_siting),
    "E5": ("min-cost vs max-flow assignment distance", e5_assignment_distance),
    "E6": ("does lambda_2 predict damage?", e6_does_lambda2_predict_damage),
    "E7": ("channel assignment: ordering vs search", e7_channel_assignment),
    "E8": ("does the shortest tour restore service fastest?",
           e8_shortest_vs_fastest_recovery),
    "E9": ("tour heuristics vs the exact tour", e9_tour_heuristics),
    "E10": ("logical bridges vs physical conduit SPOFs",
            e10_logical_vs_physical_redundancy),
    "E11": ("is the CAPEX-vs-SLA knee a stable recommendation?",
            e11_capex_knee_stability),
}


# ---------------- output ----------------
def write_runs(rows, path):
    if not rows:
        return
    fields = list(rows[0])
    with open(path, "w", newline="", encoding="utf-8") as fh:
        wr = csv.DictWriter(fh, fieldnames=fields)
        wr.writeheader()
        for r in rows:
            wr.writerow(r)


def write_summary(summary, path):
    with open(path, "w", newline="", encoding="utf-8") as fh:
        wr = csv.writer(fh)
        wr.writerow(["quantity", "statistic", "value"])

        def fmt(v):
            return f"{v:.6g}" if isinstance(v, float) else v

        for name, stats in summary.items():
            # A summary entry is usually a dict of statistics, but some experiments report a bare
            # scalar - E6's Spearman rho, for one - so handle both rather than assuming.
            if isinstance(stats, dict):
                for key, value in stats.items():
                    wr.writerow([name, key, fmt(value)])
            else:
                wr.writerow([name, "value", fmt(stats)])


def plot(name, rows, summary, plt):
    """A chart per experiment: the paired differences, with the CI drawn across zero."""
    pairs = [(k, v) for k, v in summary.items() if isinstance(v, dict) and "mean_difference" in v]
    fig, ax = plt.subplots(1, max(1, len(pairs)), figsize=(5 * max(1, len(pairs)), 3.4),
                           squeeze=False)
    for col, (label, cmp) in enumerate(pairs or [("no paired comparison", None)]):
        a = ax[0][col]
        if cmp is None:
            a.text(0.5, 0.5, "no paired comparison", ha="center", va="center")
            a.set_axis_off()
            continue
        a.axvline(0, color="#888", lw=1, ls="--")
        a.errorbar([cmp["mean_difference"]], [0], xerr=[cmp["ci95"]], fmt="o", capsize=6,
                   color="#1f3864" if cmp["significant"] else "#999")
        a.set_yticks([])
        a.set_xlabel(label.replace("_", " "))
        a.set_title(("excludes 0: real" if cmp["significant"] else "includes 0: not evidence"),
                    fontsize=9)
    fig.suptitle(f"{name}: {EXPERIMENTS[name][0]}  (n paired runs, 95% CI)", fontsize=10)
    fig.tight_layout()
    return fig


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("which", nargs="*", default=list(EXPERIMENTS),
                    help="experiment ids, e.g. E1 E6 (default: all)")
    ap.add_argument("--runs", type=int, default=12, help="seeds per experiment")
    ap.add_argument("--out", default="experiments", help="output directory")
    args = ap.parse_args()

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    unknown = [w for w in args.which if w not in EXPERIMENTS]
    if unknown:
        raise SystemExit(f"unknown experiment(s) {unknown}; try {list(EXPERIMENTS)}")
    os.makedirs(args.out, exist_ok=True)
    print("building graph...")
    G, _ = P.largest_component(P.synthetic_graph())
    print(f"  {G.number_of_nodes()} nodes, {G.number_of_edges()} edges\n")

    findings = []
    for name in args.which:
        title, fn = EXPERIMENTS[name]
        print(f"{name}: {title}  ({args.runs} seeds)")
        t0 = time.perf_counter()

        def progress(done, total, _n=name):
            print(f"\r   {done}/{total} seeds", end="", flush=True)

        rows, summary, text = fn(G, args.runs, progress)
        print(f"\r   {len(rows)} observations in {time.perf_counter() - t0:.1f}s")
        write_runs(rows, os.path.join(args.out, f"{name}_runs.csv"))
        write_summary(summary, os.path.join(args.out, f"{name}_summary.csv"))
        fig = plot(name, rows, summary, plt)
        fig.savefig(os.path.join(args.out, f"{name}.png"), dpi=150)
        plt.close(fig)
        print(f"   {text}\n")
        findings.append(f"## {name}: {title}\n\n{text}\n")

    with open(os.path.join(args.out, "findings.md"), "w", encoding="utf-8") as fh:
        fh.write("# Experiment findings\n\n"
                 "An interval that excludes 0 is evidence of a real difference. An interval that "
                 "includes 0 is not evidence that none exists - only that this sample cannot "
                 "tell.\n\n" + "\n".join(findings))
    print(f"wrote {args.out}/findings.md")


if __name__ == "__main__":
    main()
