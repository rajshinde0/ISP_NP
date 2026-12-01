"""Locked data interface between Person A (stages 0-2) and Person B (stages 3-5).

Plan of action, Section 3: "Before either of you writes stage code, agree on the shared data
format - in writing, today."  This module is that agreement, plus the tunable constants both
halves depend on.  Change it at a sync, never mid-stage.

Divergence from the plan's Section 3 wording, recorded deliberately so the report matches the
code:

    plan said                    code uses    why
    -------------------------------------------------------------------------------------
    eid                          (none)       towers and demand always travel as ordered
                                              lists, so the list index *is* the id
    position (lat/lon or x/y)    node         a graph node id; read coordinates back with
                                              G.nodes[node]["x" / "y" / "lat" / "lon"]
    build_cost                   cost         same meaning (k$), shorter key
    weight                       w            same meaning, shorter key
    -                            mask         stage-1 only: coverage bitmask over D.
                                              Stages 3-5 must ignore it.

The graph object itself is the plan's third contract item and is honoured exactly: stages 3-5
read the same NetworkX graph stage 0 built, never a reconstruction of it.  Every node carries
x / y in **metres** (projected) for distance maths and lat / lon in degrees for display; every
edge carries "length" in metres.

The two-person split above is the file's original purpose and is kept as written, because the
data contract it fixed is still the one every stage obeys.  The file has since outgrown that
scope: stages 7, 8 and 9 arrived after the split and put their calibrated constants here too,
at the bottom, for the same reason the earlier ones are here - a number that two modules must
agree on does not belong inside either of them.
"""
from typing import TypedDict


class Demand(TypedDict):
    """One cluster of customers sitting on a road-network node."""
    node: int      # graph node id
    w: int         # number of customers (demand weight)


class Candidate(TypedDict):
    """One candidate tower site.  `mask` is added by make_instance, not by the caller."""
    node: int      # graph node id
    tier: str      # "mid" | "high"
    cost: float    # build cost, k$
    mask: int      # bitmask of the demand indices this site covers (stage 1 only)


class DeliveryResult(TypedDict):
    """Maximum throughput for fixed sites, equipment, backbone and exchange, in Mbps."""
    delivered_mbps: int
    tower_load_mbps: list[int]
    customer_delivered_mbps: list[int]
    cut: list[tuple[object, object, int]]


# ---------------- tunables ----------------
# Coverage radius by tower tier, metres.  Doubled from the first cut (400/900): at the old
# radii a candidate reached so little of the map that make_instance had to discard 30-60% of
# the demand as unreachable, and ~11 of 16 candidates were *forced*, leaving stage 1 with no
# real combinatorial choice to make (exact and greedy returned identical costs on 8/10 seeds).
RADIUS = {"mid": 800.0, "high": 1800.0}

# Tower build cost by tier, k$ (before equipment).
BASE_COST = {"mid": 10.0, "high": 28.0}

# Stage 2 equipment catalogue: (cost k$, capacity Mbps), one 0/1 knapsack item each.
OPTIONS = [(2, 100), (4, 250), (7, 500), (10, 800)]

# Extra stage-2 budget a high-tier tower gets: it covers 5x the area, so it carries more load.
TIER_BONUS = {"mid": 0, "high": 6}

# Backhaul headroom: provision each tower for this multiple of its own customer load, because a
# tower on the backbone also has to relay its neighbours' traffic. Sizing every tower to exactly
# its own demand (headroom 1.0) leaves zero transit capacity, which starves the whole tree - the
# first cut of stage 4 served only 19% of demand for exactly this reason.
HEADROOM = 2.0

# Anchor for turning the synthetic grid's metric x/y into plottable lat/lon (central Pune).
# Display only - the OSM path carries its own real coordinates.
LAT0, LON0 = 18.5204, 73.8567


# ---------------- stage 7: disruption and recovery ----------------
# What one Mbps of unserved demand costs the operator, k$. This is the exchange rate that lets a
# recovery action's price be compared against the service it restores, so every strategy can be
# scored by one number. Calibrated against the build side: a tower costs roughly 20-45 k$ all-in
# (build + equipment + a link), so at 0.2 it pays for itself once it restores ~110-225 Mbps.
# Too low and no action is ever worth taking; too high and every action is, and the comparison
# between strategies stops discriminating.
SHORTAGE_PENALTY_PER_MBPS = 0.2

# Laying fibre, k$ per km. Deliberately cheap next to a tower: re-linking an isolated part of the
# backbone should be the first thing a recovery strategy reaches for, building a new tower the
# last. Typical links here are 1-5 km, so 2-10 k$ against a tower's 20-45 k$.
CABLE_COST_PER_KM = 2.0

# Named disruption scenarios for the dashboard and the experiments. Each is a list of events;
# `pct` is a percentage and only applies to capacity_degraded and demand_surge. `target` of None
# means "choose at random with the scenario's seed", which is what the experiments use so that
# every strategy meets the identical disruption.
SCENARIOS = {
    "normal":                [],
    "tower_failure":         [{"type": "tower_failure", "target": None}],
    "link_failure":          [{"type": "link_failure", "target": None}],
    "capacity_reduction":    [{"type": "capacity_degraded", "target": None, "pct": 40}],
    "demand_surge":          [{"type": "demand_surge", "target": None, "pct": 60}],
    "multiple_disruptions":  [{"type": "tower_failure", "target": None},
                              {"type": "link_failure", "target": None}],
    "recovery_after_failure": [{"type": "tower_failure", "target": None},
                               {"type": "restore_tower", "target": None}],
    "stress_test":           [{"type": "tower_failure", "target": None},
                              {"type": "tower_failure", "target": None},
                              {"type": "link_failure", "target": None},
                              {"type": "demand_surge", "target": None, "pct": 50}],
}


# ---------------- stage 8: channel assignment ----------------
# Non-overlapping channels the operator actually holds. Three is the real 2.4 GHz figure: of the
# 14 numbered channels only 1, 6 and 11 are far enough apart in frequency not to bleed into each
# other, so a plan needing four is a plan the operator cannot legally run on this band. When the
# chromatic number exceeds this the dashboard says INFEASIBLE rather than quietly rounding down -
# the operator's real choices at that point are to licence 5 GHz, re-site a tower, or accept
# interference, and all three are decisions a planner should be told it has to make.
CHANNELS_AVAILABLE = 3

# Spectrum licence, k$ per channel per region. Calibrated against the build side on purpose: at
# 15 k$ a four-channel plan costs 60 k$ against a six-tower build of ~141 k$, so the channel bill
# is the same order as the equipment bill. That is what makes minimising it worth an algorithm
# rather than a footnote; set it to 0.1 and colouring becomes a decoration.
CHANNEL_LICENCE_COST = 15.0

# ---------------- stage 9: crew dispatch ----------------
# A maintenance van on mixed city roads, km/h. Converts tour metres into hours, which is what
# turns a distance into an outage duration customers actually feel.
CREW_SPEED_KMPH = 30.0

# Hours on site per tower once the crew arrives: climb, inspect or swap, test, sign off. Charged
# per stop, so it shifts every later arrival time and therefore matters to the downtime objective
# even though it is identical for every tour.
REPAIR_HOURS_PER_SITE = 1.5

# Hard ceiling on the exact (Held-Karp) tour search. 2^n * n^2 states: 15 stops is ~7.4 million
# and runs in a tenth of a second, 20 stops is 419 million and does not finish. Above this the
# exact solvers RAISE - they must never silently solve a truncated instance and report the answer
# as exact. resilience._exact already shipped that bug once, taking the first max_actions of a
# price-sorted list, which made "exhaustive" lose to greedy.
MAX_EXACT_STOPS = 15
