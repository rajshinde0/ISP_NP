"""Stage 7: break the planned network on purpose, then buy it back.

Stages 0-6 build a network assuming nothing goes wrong. This stage asks the operator's real
question: a tower goes down, a backbone link is cut, a street party triples demand - how much
service is actually lost, and what is the cheapest way to get it back?

The structure mirrors the rest of the project, and is the point of the exercise:

    the DISCRETE choice is hard, the CONTINUOUS part is solved exactly

Which recovery actions to buy is a selection problem (NP-hard, same argument as stage 1 in
docs/np-hardness.md). Once the actions are fixed, how much bandwidth flows is settled exactly by
the stage-4 maximum flow. So every strategy differs ONLY in which actions it picks, which is what
makes comparing their total cost legitimate rather than apples-to-oranges.

    total cost = unserved Mbps x SHORTAGE_PENALTY_PER_MBPS + sum of action prices

Disruptions never touch the planned network: every operation returns a new NetworkState, so the
original is always available to reset to and to measure damage against.
"""
import copy
import itertools
import math
import random
import time
from dataclasses import dataclass, field, replace

import planner as P
from interface import CABLE_COST_PER_KM, SCENARIOS, SHORTAGE_PENALTY_PER_MBPS

DISRUPTION_TYPES = ("tower_failure", "link_failure", "capacity_degraded",
                    "demand_surge", "restore_tower", "restore_link")

STRATEGIES = ("none", "greedy", "exact")


# ---------------- the state a disruption acts on ----------------
@dataclass
class NetworkState:
    """A planned network, plus whatever has since happened to it.

    `sites`, `caps` and `edges` are the stage-1/2/3 outputs; indices into `sites` identify towers
    everywhere, and `edges` holds (i, j, metres) over those indices. The `base_` fields are the
    pristine plan, kept so that capacity degradation and restoration have something to return to -
    a tower restored after a 40% degrade must come back at full strength, not at 40%.

    A failed tower is modelled by setting its capacity to zero rather than removing it from
    `sites`, which keeps every index stable: a zero-capacity tower can neither serve its own
    customers nor relay for anyone, which is exactly what a dead tower does.
    """
    sites: list
    caps: list
    edges: list
    exchange: int
    demand_w: list                      # per demand point, possibly surged
    base_caps: list = field(default_factory=list)
    base_edges: list = field(default_factory=list)
    base_demand_w: list = field(default_factory=list)
    failed_towers: set = field(default_factory=set)
    failed_links: set = field(default_factory=set)
    added_towers: list = field(default_factory=list)   # candidate ids activated by recovery

    def copy(self):
        return replace(self, sites=list(self.sites), caps=list(self.caps),
                       edges=list(self.edges), demand_w=list(self.demand_w),
                       base_caps=list(self.base_caps), base_edges=list(self.base_edges),
                       base_demand_w=list(self.base_demand_w),
                       failed_towers=set(self.failed_towers),
                       failed_links=set(self.failed_links),
                       added_towers=list(self.added_towers))


def plan_state(sites, caps, edges, exchange, D):
    """Wrap the stage-1..3 outputs as the pristine state a scenario starts from."""
    demand = [d["w"] for d in D]
    return NetworkState(sites=list(sites), caps=list(caps), edges=list(edges), exchange=exchange,
                        demand_w=list(demand), base_caps=list(caps), base_edges=list(edges),
                        base_demand_w=list(demand))


def deliver(state, G, C, D, mbps):
    """Throughput of a state, via the stage-4 joint flow. Demand comes from the STATE, not D, so
    a surge is visible; everything else is read straight off the state."""
    surged = [dict(d, w=w) for d, w in zip(D, state.demand_w)]
    return P.deliver_customers_flow(G, C, surged, state.sites, state.caps, state.edges,
                                    state.exchange, mbps)


def requested_mbps(state, mbps):
    return sum(state.demand_w) * mbps


# ---------------- disruptions ----------------
def describe(event, state=None):
    """One line for a log, a UI row or an experiment record."""
    kind, target, pct = event["type"], event.get("target"), event.get("pct")
    if kind == "tower_failure":
        return f"tower T{target} fails"
    if kind == "restore_tower":
        return f"tower T{target} is restored"
    if kind in ("link_failure", "restore_link"):
        verb = "is cut" if kind == "link_failure" else "is restored"
        i, j = sorted(target) if target is not None else ("?", "?")
        return f"backbone link T{i}-T{j} {verb}"
    if kind == "capacity_degraded":
        where = "every tower" if target is None else f"tower T{target}"
        return f"{where} drops to {pct}% capacity"
    if kind == "demand_surge":
        where = "all demand" if target is None else f"customer D{target}"
        return f"{where} rises by {pct}%"
    return str(event)


def apply_disruption(state, event, rng=None):
    """Return a NEW state with the event applied; `state` is never modified.

    Raises ValueError, leaving the state untouched, when an event cannot apply - a dead tower
    cannot die twice, a live one cannot be restored. Being strict here is what lets a scenario
    be trusted: a silently-ignored event would make two strategies look like they met the same
    disruption when they did not.
    """
    kind = event["type"]
    if kind not in DISRUPTION_TYPES:
        raise ValueError(f"unknown disruption type {kind!r}")
    rng = rng or random.Random(0)
    new = state.copy()
    target = event.get("target")

    if kind == "tower_failure":
        live = [k for k in range(len(new.sites)) if k not in new.failed_towers]
        if target is None:
            if not live:
                raise ValueError("every tower has already failed")
            target = rng.choice(live)
        if not 0 <= target < len(new.sites):
            raise ValueError(f"no tower T{target}")
        if target in new.failed_towers:
            raise ValueError(f"tower T{target} has already failed")
        new.failed_towers.add(target)
        new.caps[target] = 0
        new.edges = [e for e in new.edges if target not in (e[0], e[1])]

    elif kind == "restore_tower":
        if target is None:
            if not new.failed_towers:
                raise ValueError("no failed tower to restore")
            target = rng.choice(sorted(new.failed_towers))
        if target not in new.failed_towers:
            raise ValueError(f"tower T{target} has not failed")
        new.failed_towers.discard(target)
        new.caps[target] = new.base_caps[target]
        for e in new.base_edges:                      # links die with their endpoints; bring back
            if target in (e[0], e[1]) and frozenset(e[:2]) not in new.failed_links:
                other = e[1] if e[0] == target else e[0]
                if other not in new.failed_towers and not _has_link(new, e[0], e[1]):
                    new.edges.append(e)

    elif kind in ("link_failure", "restore_link"):
        new = _apply_link_event(new, kind, target, rng)

    elif kind == "capacity_degraded":
        pct = _pct(event)
        idx = range(len(new.caps)) if target is None else [target]
        if target is not None and not 0 <= target < len(new.caps):
            raise ValueError(f"no tower T{target}")
        for k in idx:
            if k in new.failed_towers:
                continue                               # a dead tower has nothing left to degrade
            new.caps[k] = int(new.base_caps[k] * pct / 100)

    elif kind == "demand_surge":
        pct = _pct(event)
        idx = range(len(new.demand_w)) if target is None else [target]
        if target is not None and not 0 <= target < len(new.demand_w):
            raise ValueError(f"no customer D{target}")
        for j in idx:
            new.demand_w[j] = int(math.ceil(new.base_demand_w[j] * (100 + pct) / 100))

    return new


def _pct(event):
    pct = event.get("pct")
    if pct is None or pct < 0:
        raise ValueError(f"{event['type']} needs a non-negative 'pct'")
    return pct


def _has_link(state, i, j):
    return any(frozenset(e[:2]) == frozenset((i, j)) for e in state.edges)


def _apply_link_event(new, kind, target, rng):
    if kind == "link_failure":
        live = [e for e in new.edges]
        if target is None:
            if not live:
                raise ValueError("no backbone link left to cut")
            target = tuple(rng.choice(live)[:2])
        key = frozenset(target)
        if not any(frozenset(e[:2]) == key for e in new.edges):
            raise ValueError(f"no live backbone link {tuple(sorted(target))}")
        new.failed_links.add(key)
        new.edges = [e for e in new.edges if frozenset(e[:2]) != key]
    else:
        if target is None:
            if not new.failed_links:
                raise ValueError("no failed link to restore")
            target = tuple(rng.choice(sorted(tuple(sorted(k)) for k in new.failed_links)))
        key = frozenset(target)
        if key not in new.failed_links:
            raise ValueError(f"link {tuple(sorted(target))} has not failed")
        original = next((e for e in new.base_edges if frozenset(e[:2]) == key), None)
        if original is None:
            raise ValueError(f"link {tuple(sorted(target))} was never part of the backbone")
        new.failed_links.discard(key)
        i, j = original[0], original[1]
        if i not in new.failed_towers and j not in new.failed_towers:
            new.edges.append(original)
    return new


def run_scenario(state, name, rng=None, events=None):
    """Apply a named preset (or an explicit event list) and return (state, applied events).

    The applied list has concrete targets filled in, so an experiment can replay the IDENTICAL
    disruption against every strategy - which is what makes a paired comparison valid.
    """
    if events is None:
        if name not in SCENARIOS:
            raise ValueError(f"unknown scenario {name!r}; try {sorted(SCENARIOS)}")
        events = SCENARIOS[name]
    rng = rng or random.Random(0)
    applied, current = [], state
    for event in events:
        before = current
        try:
            current = apply_disruption(current, event, rng)
        except ValueError:
            continue                      # nothing of that kind left to break; skip, do not fail
        applied.append(_resolve(before, current, event))
    return current, applied


def _resolve(before, after, event):
    """Record the concrete target a `None` event actually hit, so it can be replayed exactly."""
    out = dict(event)
    if out.get("target") is None:
        if event["type"] == "tower_failure":
            out["target"] = next(iter(after.failed_towers - before.failed_towers), None)
        elif event["type"] == "restore_tower":
            out["target"] = next(iter(before.failed_towers - after.failed_towers), None)
        elif event["type"] == "link_failure":
            gone = after.failed_links - before.failed_links
            out["target"] = tuple(sorted(next(iter(gone)))) if gone else None
        elif event["type"] == "restore_link":
            back = before.failed_links - after.failed_links
            out["target"] = tuple(sorted(next(iter(back)))) if back else None
    return out


# ---------------- recovery actions ----------------
@dataclass(frozen=True)
class RecoveryAction:
    """`kind` is "activate_tower" (target = index into C) or "lay_link" (target = (i, j) site
    indices). `cost` is the one-off price in k$, charged once however much traffic later uses it."""
    kind: str
    target: object
    cost: float

    def describe(self):
        if self.kind == "activate_tower":
            return f"activate candidate C{self.target} ({self.cost:.1f} k$)"
        i, j = self.target
        return f"lay link T{i}-T{j} ({self.cost:.1f} k$)"


def candidate_actions(state, G, C, D, mbps, dm=None, max_links=6, max_towers=None):
    """Every action legal in this state, cheapest first.

    activate_tower draws on the candidate sites stage 1 chose NOT to build - they are already in
    C, already costed, and already have coverage masks, so a standby tower costs nothing extra to
    model. Activating one also lays a link to its nearest live tower, because an unconnected tower
    receives nothing from the exchange and would restore no service at all.

    lay_link reconnects two live towers that are not currently linked, priced by road distance.
    """
    live = _original_live(state)
    actions = []

    for cand in range(len(C)):
        if cand in state.sites or cand in state.added_towers:
            continue
        if not C[cand]["mask"]:
            continue                                  # covers nobody: never worth activating
        link_cost, _ = _nearest_live_link_cost(state, G, C, cand, live)
        if link_cost is None:
            continue                                  # nothing live to attach it to
        equip = _equipment_cost(C, cand, D, mbps)
        actions.append(RecoveryAction("activate_tower", cand,
                                      round(C[cand]["cost"] + equip + link_cost, 2)))

    if dm is not None:
        pairs = [(i, j) for i in live for j in live
                 if i < j and not _has_link(state, i, j) and dm[i][j] < math.inf]
        pairs.sort(key=lambda p: dm[p[0]][p[1]])
        for i, j in pairs[:max_links]:
            actions.append(RecoveryAction("lay_link", (i, j),
                                          round(dm[i][j] / 1000 * CABLE_COST_PER_KM, 2)))

    actions.sort(key=lambda a: a.cost)
    if max_towers is not None:
        # Keep the cheapest `max_towers` activations, not an arbitrary slice: the caller is
        # shrinking the search deliberately and the exhaustive strategy will say so.
        kept, towers_seen = [], 0
        for a in actions:
            if a.kind == "activate_tower":
                if towers_seen >= max_towers:
                    continue
                towers_seen += 1
            kept.append(a)
        actions = kept
    return actions


def _original_live(state):
    """Towers that were in the plan and are still up - EXCLUDING any added by recovery.

    A new tower attaches here, so attachment depends only on the damaged network and not on what
    recovery has already bought. That matters for two reasons. It keeps the price quoted by
    candidate_actions (computed against the damaged network) consistent with what apply_action
    actually does. And it makes a set of actions determine one outcome: attaching to whichever
    tower happened to be activated first made the result depend on ORDER, so the same set cost
    different amounts for greedy and for exact - which let greedy beat an exhaustive search on
    2 of 36 measured runs, an impossibility that is really this inconsistency.
    """
    original = len(state.sites) - len(state.added_towers)
    return [k for k in range(original) if k not in state.failed_towers]


def _nearest_live_link_cost(state, G, C, cand, live):
    """Road distance from a candidate site to the closest live tower, priced as cable."""
    best, best_k = math.inf, None
    cn = G.nodes[C[cand]["node"]]
    for k in live:
        tn = G.nodes[C[state.sites[k]]["node"]]
        d = math.hypot(cn["x"] - tn["x"], cn["y"] - tn["y"])
        if d < best:
            best, best_k = d, k
    if best_k is None:
        return None, None
    return round(best / 1000 * CABLE_COST_PER_KM, 2), best_k


def _equipment_cost(C, cand, D, mbps):
    """What stage 2 would spend kitting this candidate out for the demand it covers."""
    covered = sum(D[j]["w"] for j in range(len(D)) if C[cand]["mask"] >> j & 1)
    _, _, spend = P.knapsack(target=covered * mbps * 2)
    return spend


def apply_action(state, action, G, C, D, mbps, dm=None):
    """Return a NEW state with the action carried out. Raises ValueError if it is not legal."""
    new = state.copy()
    if action.kind == "activate_tower":
        cand = action.target
        if cand in new.sites or cand in new.added_towers:
            raise ValueError(f"candidate C{cand} is already built")
        _, attach = _nearest_live_link_cost(new, G, C, cand, _original_live(new))
        if attach is None:
            raise ValueError("no live tower to attach a new site to")
        new.sites.append(cand)                        # append only: existing indices stay valid
        new.added_towers.append(cand)
        covered = sum(D[j]["w"] for j in range(len(D)) if C[cand]["mask"] >> j & 1)
        cap, _, _ = P.knapsack(target=covered * mbps * 2)
        new.caps.append(cap)
        new.base_caps.append(cap)
        k_new = len(new.sites) - 1
        cn, tn = G.nodes[C[cand]["node"]], G.nodes[C[new.sites[attach]]["node"]]
        new.edges.append((attach, k_new, math.hypot(cn["x"] - tn["x"], cn["y"] - tn["y"])))
    elif action.kind == "lay_link":
        i, j = action.target
        if i in new.failed_towers or j in new.failed_towers:
            raise ValueError(f"cannot link a failed tower (T{i}-T{j})")
        if _has_link(new, i, j):
            raise ValueError(f"link T{i}-T{j} already exists")
        if dm is None:
            raise ValueError("lay_link needs the road-distance matrix")
        new.edges.append((i, j, dm[i][j]))
    else:
        raise ValueError(f"unknown action kind {action.kind!r}")
    return new


# ---------------- scoring ----------------
def score(state, G, C, D, mbps, action_cost=0.0):
    """One number per plan, so strategies are directly comparable.

    cost = unserved Mbps x SHORTAGE_PENALTY_PER_MBPS + what the actions cost to buy.
    """
    result = deliver(state, G, C, D, mbps)
    unserved = requested_mbps(state, mbps) - result["delivered_mbps"]
    return {"delivered_mbps": result["delivered_mbps"],
            "requested_mbps": requested_mbps(state, mbps),
            "unserved_mbps": unserved,
            "shortage_cost": round(unserved * SHORTAGE_PENALTY_PER_MBPS, 2),
            "action_cost": round(action_cost, 2),
            "total_cost": round(unserved * SHORTAGE_PENALTY_PER_MBPS + action_cost, 2)}


# ---------------- strategies ----------------
def recover(state, G, C, D, mbps, strategy="greedy", dm=None, max_actions=12, budget=None,
            max_links=6, max_towers=None):
    """Choose recovery actions on a damaged network.

      none    buy nothing; the baseline every other strategy must beat
      greedy  repeatedly take the action with the best service-restored-per-k$, stopping as soon
              as no action pays for itself. O(k) flow solves per round.
      exact   every subset of the candidate actions, 2^k flow solves. The reference answer, so it
              searches the WHOLE candidate set or refuses - shrink the pool with `max_links` /
              `max_towers` rather than letting it truncate and quietly stop being exact.

    Returns a plan dict with the actions, the per-step reasoning, the score, and the number of
    flow solves it took - so strategies are compared on work done, not just wall clock.
    """
    if strategy not in STRATEGIES:
        raise ValueError(f"unknown strategy {strategy!r}; try {list(STRATEGIES)}")
    t0 = time.perf_counter()
    actions = candidate_actions(state, G, C, D, mbps, dm=dm, max_links=max_links,
                                max_towers=max_towers)
    if budget is not None:
        actions = [a for a in actions if a.cost <= budget]
    if strategy == "none":
        chosen, steps, solves = [], [], 1
    elif strategy == "greedy":
        chosen, steps, solves = _greedy(state, G, C, D, mbps, actions, dm, max_actions, budget)
    else:
        chosen, steps, solves = _exact(state, G, C, D, mbps, actions, dm, max_actions, budget)

    final = state
    for a in chosen:
        final = apply_action(final, a, G, C, D, mbps, dm)
    plan = score(final, G, C, D, mbps, sum(a.cost for a in chosen))
    plan.update(strategy=strategy, actions=list(chosen), steps=steps,
                candidate_count=len(actions), flow_solves=solves,
                runtime_s=time.perf_counter() - t0)
    return plan, final


def _greedy(state, G, C, D, mbps, actions, dm, max_actions, budget):
    chosen, steps, solves = [], [], 1
    current = state
    spent = 0.0
    base = score(current, G, C, D, mbps)["total_cost"]
    remaining = list(actions)
    while remaining and len(chosen) < max_actions:
        best = None
        for a in remaining:
            if budget is not None and spent + a.cost > budget:
                continue
            try:
                trial = apply_action(current, a, G, C, D, mbps, dm)
            except ValueError:
                continue
            solves += 1
            after = score(trial, G, C, D, mbps, spent + a.cost)["total_cost"]
            gain = base - after
            if gain > 1e-9 and (best is None or gain > best[0]):
                best = (gain, a, trial, after)
        if best is None:
            break                                     # nothing left pays for itself
        gain, a, current, base = best
        chosen.append(a)
        spent += a.cost
        remaining = [x for x in remaining if x != a]
        steps.append({"action": a.describe(), "cost_gain": round(gain, 2),
                      "total_after": round(base, 2)})
    return chosen, steps, solves


def _exact(state, G, C, D, mbps, actions, dm, max_actions, budget):
    """Exhaustive reference over EVERY candidate action, or it refuses to run.

    An earlier version capped the pool at the `max_actions` cheapest candidates. That silently
    turned the reference answer into a worse heuristic than greedy - the cheap links made the cut
    and the tower activations that actually restore service never entered the search, so "exact"
    came out 2x dearer than greedy on every scenario. A truncated exhaustive search is not an
    exhaustive search; if the pool is too big this raises instead of quietly lying.

    2^k flow solves, so k is the whole cost. Shrink the pool honestly (fewer link candidates via
    `max_links`, or a smaller |C|) rather than raising the cap past what finishes.
    """
    pool = list(actions)
    if len(pool) > max_actions:
        raise ValueError(
            f"exhaustive recovery would need 2^{len(pool)} flow solves; max_actions is "
            f"{max_actions}. Shrink the candidate set (max_links=) or raise max_actions "
            f"knowing the cost doubles per action.")
    best, best_cost, solves = [], score(state, G, C, D, mbps)["total_cost"], 1
    for r in range(1, len(pool) + 1):
        for combo in itertools.combinations(pool, r):
            if budget is not None and sum(a.cost for a in combo) > budget:
                continue
            trial, ok = state, True
            for a in combo:
                try:
                    trial = apply_action(trial, a, G, C, D, mbps, dm)
                except ValueError:
                    ok = False
                    break
            if not ok:
                continue
            solves += 1
            total = score(trial, G, C, D, mbps, sum(a.cost for a in combo))["total_cost"]
            if total < best_cost - 1e-9:
                best, best_cost = list(combo), total
    steps = [{"action": a.describe(), "cost_gain": None, "total_after": round(best_cost, 2)}
             for a in best]
    return best, steps, solves


# ---------------- independent audit ----------------
def validate_recovery_plan(state, plan, G, C, D, mbps, dm=None):
    """Re-derive the plan from scratch and report every disagreement. Empty list means valid.

    This exists because a strategy that quietly mis-scores itself would otherwise win the
    comparison. Nothing here trusts the plan's own numbers: the actions are re-checked for
    legality against the damaged network, the prices are recomputed from the network, the flow is
    re-solved, and the reported total is recomputed and compared.
    """
    problems = []
    actions = plan["actions"]

    seen = set()
    for a in actions:
        key = (a.kind, a.target if not isinstance(a.target, tuple) else tuple(sorted(a.target)))
        if key in seen:
            problems.append(f"action repeated: {a.describe()}")
        seen.add(key)

    legal = {(c.kind, c.target if not isinstance(c.target, tuple) else tuple(sorted(c.target))): c
             for c in candidate_actions(state, G, C, D, mbps, dm=dm)}
    current = state
    for a in actions:
        key = (a.kind, a.target if not isinstance(a.target, tuple) else tuple(sorted(a.target)))
        if a.kind == "activate_tower" and key not in legal:
            problems.append(f"action was not legal in the damaged network: {a.describe()}")
        elif key in legal and abs(legal[key].cost - a.cost) > 0.01:
            problems.append(f"price disagrees with the network: {a.describe()} "
                            f"should cost {legal[key].cost:.2f} k$")
        try:
            current = apply_action(current, a, G, C, D, mbps, dm)
        except ValueError as exc:
            problems.append(f"action could not be applied: {a.describe()} ({exc})")
            return problems

    fresh = score(current, G, C, D, mbps, sum(a.cost for a in actions))
    for field_name in ("delivered_mbps", "unserved_mbps", "total_cost"):
        if abs(fresh[field_name] - plan[field_name]) > 0.01:
            problems.append(f"{field_name} reported as {plan[field_name]} "
                            f"but recomputes to {fresh[field_name]}")
    if plan["delivered_mbps"] > plan["requested_mbps"]:
        problems.append("delivered more than was requested")
    if any(a.cost < 0 for a in actions):
        problems.append("an action has a negative price")
    return problems
