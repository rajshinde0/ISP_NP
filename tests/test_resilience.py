"""Stage 7: disruptions and recovery.

The load-bearing invariant is exact <= greedy <= none. If an exhaustive search is ever beaten by
a heuristic, one of them is wrong - and that is exactly how the first version of _exact was caught
truncating its candidate pool to the cheapest few actions.
"""
import random

import pytest

import planner as P
import resilience as R
from interface import SCENARIOS, SHORTAGE_PENALTY_PER_MBPS


@pytest.fixture(scope="module")
def world():
    """One planned network, reused by every test in the module."""
    G, _ = P.largest_component(P.synthetic_graph())
    D, C, _ = P.make_instance(G, 60, 20, 0)
    sites = P.exact_cover(C, D, 20)["sites"]
    towers = [C[s]["node"] for s in sites]
    nearest = P.assign_customers(G, C, D, sites)
    caps, _, _ = P.equip_towers(C, sites, [nearest[k] * 5 for k in range(len(sites))])
    loads, _ = P.assign_customers_flow(G, C, D, sites, caps, 5)
    edges, _, dm = P.backbone(G, towers, 2)
    xy = [(G.nodes[t]["x"], G.nodes[t]["y"]) for t in towers]
    exch = P.choose_exchange(dm, "median", load=loads, xy=xy)
    state = R.plan_state(sites, caps, edges, exch, D)
    return dict(G=G, C=C, D=D, dm=dm, state=state, mbps=5)


def _dmg(world, name, seed=7):
    return R.run_scenario(world["state"], name, random.Random(seed))


def _recover(world, damaged, strategy, **kw):
    kw.setdefault("max_actions", 10)
    kw.setdefault("max_links", 4)
    kw.setdefault("max_towers", 6)
    return R.recover(damaged, world["G"], world["C"], world["D"], world["mbps"],
                     strategy=strategy, dm=world["dm"], **kw)


# ---------------- disruptions ----------------
def test_disruptions_never_mutate_the_state_they_are_given(world):
    """The planned network must survive every scenario so damage can be measured against it."""
    base = world["state"]
    before = (list(base.caps), list(base.edges), list(base.demand_w),
              set(base.failed_towers), set(base.failed_links))
    for name in SCENARIOS:
        R.run_scenario(base, name, random.Random(3))
    after = (list(base.caps), list(base.edges), list(base.demand_w),
             set(base.failed_towers), set(base.failed_links))
    assert before == after


def test_tower_failure_removes_capacity_and_its_links(world):
    base = world["state"]
    out = R.apply_disruption(base, {"type": "tower_failure", "target": 1})
    assert out.caps[1] == 0
    assert 1 in out.failed_towers
    assert all(1 not in (e[0], e[1]) for e in out.edges), "links to a dead tower must go"
    assert base.caps[1] > 0, "the original is untouched"


def test_link_failure_removes_exactly_that_link(world):
    base = world["state"]
    i, j = base.edges[0][0], base.edges[0][1]
    out = R.apply_disruption(base, {"type": "link_failure", "target": (i, j)})
    assert len(out.edges) == len(base.edges) - 1
    assert not any(frozenset(e[:2]) == frozenset((i, j)) for e in out.edges)
    assert frozenset((i, j)) in out.failed_links


def test_capacity_degraded_scales_from_the_PRISTINE_capacity(world):
    """Degrading twice must not compound: 40% then 40% is 40% of base, not 16%."""
    base = world["state"]
    once = R.apply_disruption(base, {"type": "capacity_degraded", "target": None, "pct": 40})
    twice = R.apply_disruption(once, {"type": "capacity_degraded", "target": None, "pct": 40})
    assert once.caps == twice.caps
    assert all(c == int(b * 0.4) for c, b in zip(once.caps, base.base_caps))


def test_demand_surge_raises_demand_from_the_pristine_level(world):
    base = world["state"]
    out = R.apply_disruption(base, {"type": "demand_surge", "target": None, "pct": 50})
    assert sum(out.demand_w) > sum(base.demand_w)
    again = R.apply_disruption(out, {"type": "demand_surge", "target": None, "pct": 50})
    assert again.demand_w == out.demand_w, "surges must not compound"


def test_restore_puts_back_what_failure_took(world):
    base = world["state"]
    broken = R.apply_disruption(base, {"type": "tower_failure", "target": 1})
    fixed = R.apply_disruption(broken, {"type": "restore_tower", "target": 1})
    assert fixed.caps[1] == base.caps[1]
    assert 1 not in fixed.failed_towers
    assert {frozenset(e[:2]) for e in fixed.edges} == {frozenset(e[:2]) for e in base.edges}


def test_inapplicable_events_raise_and_change_nothing(world):
    base = world["state"]
    dead = R.apply_disruption(base, {"type": "tower_failure", "target": 0})
    for event, match in [
        ({"type": "tower_failure", "target": 0}, "already failed"),
        ({"type": "restore_tower", "target": 2}, "has not failed"),
        ({"type": "tower_failure", "target": 99}, "no tower"),
        ({"type": "nonsense", "target": 0}, "unknown disruption"),
        ({"type": "capacity_degraded", "target": None}, "non-negative"),
    ]:
        snapshot = (list(dead.caps), list(dead.edges), set(dead.failed_towers))
        with pytest.raises(ValueError, match=match):
            R.apply_disruption(dead, event)
        assert (list(dead.caps), list(dead.edges), set(dead.failed_towers)) == snapshot


def test_every_scenario_preset_runs_and_is_described(world):
    for name in SCENARIOS:
        damaged, applied = _dmg(world, name)
        assert isinstance(damaged, R.NetworkState)
        for event in applied:
            text = R.describe(event)
            assert text and "None" not in text, f"{name}: unresolved target in {text!r}"


def test_scenarios_are_replayable_so_comparisons_are_paired(world):
    """Two strategies must meet the IDENTICAL disruption, or comparing them means nothing."""
    a, events_a = _dmg(world, "stress_test", seed=11)
    b, events_b = _dmg(world, "stress_test", seed=11)
    assert events_a == events_b
    assert a.caps == b.caps and a.demand_w == b.demand_w
    assert a.failed_towers == b.failed_towers and a.failed_links == b.failed_links
    # and replaying the resolved events explicitly reproduces the same damage
    replay, _ = R.run_scenario(world["state"], None, events=events_a)
    assert replay.caps == a.caps and replay.failed_towers == a.failed_towers


# ---------------- recovery ----------------
def test_exact_is_never_beaten_by_greedy_or_by_doing_nothing(world):
    """The headline invariant. An exhaustive search that loses to a heuristic is not exhaustive -
    which is how the truncated-candidate-pool bug was found."""
    for name in ("tower_failure", "link_failure", "capacity_reduction", "multiple_disruptions"):
        damaged, _ = _dmg(world, name)
        none, _ = _recover(world, damaged, "none")
        greedy, _ = _recover(world, damaged, "greedy")
        exact, _ = _recover(world, damaged, "exact")
        assert exact["total_cost"] <= greedy["total_cost"] + 1e-6, \
            f"{name}: exact {exact['total_cost']} lost to greedy {greedy['total_cost']}"
        assert exact["total_cost"] <= none["total_cost"] + 1e-6
        assert greedy["total_cost"] <= none["total_cost"] + 1e-6, \
            f"{name}: greedy made things worse than doing nothing"


def test_exact_pays_for_its_optimality_in_flow_solves(world):
    """2^k against greedy's O(k) per round - the stage-1 trade-off, restated."""
    damaged, _ = _dmg(world, "tower_failure")
    greedy, _ = _recover(world, damaged, "greedy")
    exact, _ = _recover(world, damaged, "exact")
    assert exact["flow_solves"] > greedy["flow_solves"] * 5


def test_exact_refuses_rather_than_silently_truncating(world):
    """Regression. _exact used to take the `max_actions` CHEAPEST candidates, which are all cheap
    links, so the tower activations that actually restore service never entered the search and
    "exact" came out roughly twice as dear as greedy on every scenario. A truncated exhaustive
    search must refuse, not quietly stop being exhaustive."""
    damaged, _ = _dmg(world, "tower_failure")
    with pytest.raises(ValueError, match="exhaustive recovery would need"):
        R.recover(damaged, world["G"], world["C"], world["D"], 5, strategy="exact",
                  dm=world["dm"], max_actions=4, max_links=6, max_towers=None)


def test_a_set_of_actions_costs_the_same_in_any_order(world):
    """Regression, and the reason exact could lose to greedy.

    The total is defined as a function of the SET of actions bought - that is what makes two
    strategies comparable at all. But activation used to attach a new tower to its nearest
    CURRENTLY live tower, so a set applied in one order built a different network than the same
    set applied in another, and the same purchase cost two different amounts. Greedy stumbled
    into the better ordering and beat an exhaustive search on 2 of 36 measured runs.

    Attachment now depends only on the damaged network, so order cannot matter.
    """
    import itertools as it
    G, C, D, dm = world["G"], world["C"], world["D"], world["dm"]
    damaged, _ = _dmg(world, "tower_failure")
    pool = [a for a in R.candidate_actions(damaged, G, C, D, 5, dm=dm, max_links=3, max_towers=3)]
    trio = [a for a in pool if a.kind == "activate_tower"][:2] +            [a for a in pool if a.kind == "lay_link"][:1]
    if len(trio) < 3:
        pytest.skip("not enough candidate actions of both kinds on this instance")

    seen = set()
    for order in it.permutations(trio):
        state = damaged
        for a in order:
            state = R.apply_action(state, a, G, C, D, 5, dm)
        total = R.score(state, G, C, D, 5, sum(a.cost for a in order))["total_cost"]
        seen.add(round(total, 6))
    assert len(seen) == 1, f"the same three actions cost {sorted(seen)} depending on order"


def test_doing_nothing_buys_nothing(world):
    damaged, _ = _dmg(world, "tower_failure")
    plan, final = _recover(world, damaged, "none")
    assert plan["actions"] == [] and plan["action_cost"] == 0
    assert final.caps == damaged.caps and final.edges == damaged.edges


def test_recovery_actually_recovers_something(world):
    """If no strategy ever improves on the damaged network the feature is decorative."""
    improved = 0
    for name in ("tower_failure", "capacity_reduction", "demand_surge", "multiple_disruptions"):
        damaged, _ = _dmg(world, name)
        none, _ = _recover(world, damaged, "none")
        greedy, _ = _recover(world, damaged, "greedy")
        improved += greedy["total_cost"] < none["total_cost"] - 1e-6
        assert greedy["delivered_mbps"] >= none["delivered_mbps"]
    assert improved >= 3, "recovery almost never helps: check the cost calibration"


def test_greedy_will_not_buy_what_is_not_worth_buying(world, monkeypatch):
    """Greedy must weigh an action's PRICE against the service it restores, not just chase
    service. Drop the shortage penalty until no action can possibly pay for itself and greedy
    should decline every one of them.

    Without this, scoring each trial with a zero action cost passes every other test in this
    file - greedy still beats doing nothing, and exact still beats greedy - while quietly
    choosing an expensive tower where a cheap link would have done.
    """
    monkeypatch.setattr(R, "SHORTAGE_PENALTY_PER_MBPS", 0.00001)
    damaged, _ = _dmg(world, "tower_failure")
    none, _ = _recover(world, damaged, "none")
    greedy, _ = _recover(world, damaged, "greedy")
    assert greedy["actions"] == [], (
        "greedy bought " + ", ".join(a.describe() for a in greedy["actions"]) +
        " when restored service was worth almost nothing")
    assert greedy["total_cost"] == pytest.approx(none["total_cost"])


def test_greedy_takes_the_best_available_action_first(world, monkeypatch):
    """Cost-sensitivity, checked against a recomputation rather than greedy's own account.

    Note what is NOT asserted: that the per-step gains decrease. They do not, and that is a real
    property of this objective rather than a defect - a cheap link can be worth little on its own
    yet unlock a tower that is worth a great deal, so an observed run reads
    [12978, 10244, 10229, 982, 7243, 1482]. The objective is not submodular, which is precisely
    why greedy carries no constant-factor guarantee here, unlike the set cover in stage 1.

    What must hold is that the FIRST pick maximises gain over every candidate, scored with the
    action's price included.
    """
    monkeypatch.setattr(R, "SHORTAGE_PENALTY_PER_MBPS", 50.0)
    damaged, _ = _dmg(world, "tower_failure")
    greedy, _ = _recover(world, damaged, "greedy")
    if not greedy["actions"]:
        pytest.skip("greedy bought nothing on this instance")

    G, C, D, dm = world["G"], world["C"], world["D"], world["dm"]
    base = R.score(damaged, G, C, D, 5)["total_cost"]
    best_gain = None
    for a in R.candidate_actions(damaged, G, C, D, 5, dm=dm, max_links=4, max_towers=6):
        trial = R.apply_action(damaged, a, G, C, D, 5, dm)
        gain = base - R.score(trial, G, C, D, 5, a.cost)["total_cost"]
        best_gain = gain if best_gain is None else max(best_gain, gain)
    assert greedy["steps"][0]["cost_gain"] == pytest.approx(best_gain, rel=1e-6),         "greedy's first pick was not the best-value action available"
    assert all(s["cost_gain"] > 0 for s in greedy["steps"]),         "greedy accepted an action that did not pay for itself"


def test_score_arithmetic_is_consistent(world):
    damaged, _ = _dmg(world, "tower_failure")
    s = R.score(damaged, world["G"], world["C"], world["D"], 5, action_cost=12.5)
    assert s["unserved_mbps"] == s["requested_mbps"] - s["delivered_mbps"]
    assert s["shortage_cost"] == pytest.approx(s["unserved_mbps"] * SHORTAGE_PENALTY_PER_MBPS)
    assert s["total_cost"] == pytest.approx(s["shortage_cost"] + 12.5)
    assert 0 <= s["delivered_mbps"] <= s["requested_mbps"]


# ---------------- actions ----------------
def test_candidate_actions_are_all_legal_and_priced(world):
    damaged, _ = _dmg(world, "tower_failure")
    for a in R.candidate_actions(damaged, world["G"], world["C"], world["D"], 5, dm=world["dm"]):
        assert a.cost > 0, f"{a.describe()} is free"
        if a.kind == "activate_tower":
            assert a.target not in damaged.sites
            assert world["C"][a.target]["mask"], "a candidate covering nobody is pointless"
        else:
            i, j = a.target
            assert i not in damaged.failed_towers and j not in damaged.failed_towers
            assert not R._has_link(damaged, i, j)
        R.apply_action(damaged, a, world["G"], world["C"], world["D"], 5, world["dm"])


def test_activating_a_tower_also_connects_it(world):
    """An unconnected tower receives nothing from the exchange, so activation must lay a link or
    it restores no service at all."""
    damaged, _ = _dmg(world, "tower_failure")
    act = next(a for a in R.candidate_actions(damaged, world["G"], world["C"], world["D"], 5,
                                              dm=world["dm"]) if a.kind == "activate_tower")
    after = R.apply_action(damaged, act, world["G"], world["C"], world["D"], 5, world["dm"])
    new_k = len(after.sites) - 1
    assert after.sites[new_k] == act.target
    assert after.caps[new_k] > 0
    assert any(new_k in (e[0], e[1]) for e in after.edges), "new tower left stranded"


def test_illegal_actions_are_rejected(world):
    damaged, _ = _dmg(world, "tower_failure")
    built = damaged.sites[0]
    with pytest.raises(ValueError, match="already built"):
        R.apply_action(damaged, R.RecoveryAction("activate_tower", built, 1.0),
                       world["G"], world["C"], world["D"], 5, world["dm"])
    dead = next(iter(damaged.failed_towers))
    with pytest.raises(ValueError, match="failed tower"):
        R.apply_action(damaged, R.RecoveryAction("lay_link", (dead, 0), 1.0),
                       world["G"], world["C"], world["D"], 5, world["dm"])
    with pytest.raises(ValueError, match="unknown action kind"):
        R.apply_action(damaged, R.RecoveryAction("teleport", 0, 1.0),
                       world["G"], world["C"], world["D"], 5, world["dm"])


# ---------------- the independent auditor ----------------
def test_validator_passes_every_genuine_plan(world):
    for name in ("tower_failure", "link_failure", "capacity_reduction", "demand_surge"):
        damaged, _ = _dmg(world, name)
        for strategy in R.STRATEGIES:
            plan, _ = _recover(world, damaged, strategy)
            problems = R.validate_recovery_plan(damaged, plan, world["G"], world["C"],
                                                world["D"], 5, dm=world["dm"])
            assert problems == [], f"{name}/{strategy}: {problems}"


@pytest.mark.parametrize("field,value,match", [
    ("delivered_mbps", 10 ** 9, "delivered more than was requested"),
    ("total_cost", -5.0, "total_cost reported"),
    ("unserved_mbps", 0, "unserved_mbps reported"),
])
def test_validator_catches_a_tampered_plan(world, field, value, match):
    """The auditor must not trust any number the strategy reports about itself."""
    damaged, _ = _dmg(world, "tower_failure")
    plan, _ = _recover(world, damaged, "greedy")
    plan[field] = value
    problems = R.validate_recovery_plan(damaged, plan, world["G"], world["C"], world["D"], 5,
                                        dm=world["dm"])
    assert any(match in p for p in problems), problems


def test_validator_catches_a_repeated_or_mispriced_action(world):
    damaged, _ = _dmg(world, "tower_failure")
    plan, _ = _recover(world, damaged, "greedy")
    if not plan["actions"]:
        pytest.skip("greedy bought nothing on this instance")
    doubled = dict(plan)
    doubled["actions"] = plan["actions"] + [plan["actions"][0]]
    assert any("repeated" in p for p in R.validate_recovery_plan(
        damaged, doubled, world["G"], world["C"], world["D"], 5, dm=world["dm"]))

    cheap = dict(plan)
    first = plan["actions"][0]
    cheap["actions"] = [R.RecoveryAction(first.kind, first.target, 0.01)] + plan["actions"][1:]
    assert any("price disagrees" in p for p in R.validate_recovery_plan(
        damaged, cheap, world["G"], world["C"], world["D"], 5, dm=world["dm"]))
