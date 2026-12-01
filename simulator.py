"""Interactive Break & Self-Heal Simulator + Physical Conduit SPOF analysis.

Supports two capabilities on top of the planned network:
1. Physical conduit risk analysis (`shared_conduit_analysis`): maps each logical backbone link
   onto its cached Dijkstra road path and detects physical street segments shared by two or more
   logical links. Even when Tarjan's logical bridge finder reports zero bridges, a single shared
   street trench can be a physical Single Point of Failure (backhoe risk).
2. Live Break & Self-Heal simulation (`simulate_break_and_heal`): applies interactive tower/link
   failures to a copy of the planned `NetworkState`, runs Stage 7 recovery (`resilience.recover`),
   and recomputes Stage 9's Travelling Repairman dispatch route (`dispatch.crew_plan`) over the
   casualties.
"""
import re

import dispatch as CR
import planner as P
import resilience as R

_TOWER_CLICK_RE = re.compile(r"^(?:FAILED\s+|EXISTING\s+)?Tower\s+(\d+)\b")
_LINK_CLICK_RE = re.compile(r"^(?:CUT\s+)?Link\s+T(\d+)-T(\d+)\b")


def _component_count(k, link_pairs):
    if k <= 0:
        return 0
    uf = P.UnionFind(k)
    for i, j in link_pairs:
        if 0 <= i < k and 0 <= j < k:
            uf.union(i, j)
    return uf.components


def shared_conduit_analysis(G, edges, road_paths, k):
    """Identify physical road edges traversed by >= 2 distinct logical backbone links.

    Returns a dict with:
      - `shared_segments`: list of dicts (`segment`, `edge_key`, `length_m`, `logical_links`,
        `is_physical_spof`)
      - `conduit_spofs`: subset where cutting that single street segment disconnects the backbone
      - `shared_metres`: total physical street metres carrying >= 2 logical links
      - `shared_edge_keys`: set of `frozenset((u, v))` road edges in shared conduits
    """
    if not edges or k <= 1:
        return {
            "shared_segments": [],
            "conduit_spofs": [],
            "shared_metres": 0.0,
            "shared_edge_keys": set(),
        }

    all_links = [tuple(sorted((i, j))) for i, j, _ in edges]
    seg_links = {}
    seg_nodes = {}

    for link_key in all_links:
        i, j = link_key
        path = road_paths.get((i, j)) or road_paths.get((j, i)) or []
        for u, v in zip(path, path[1:]):
            if u == v:
                continue
            ek = frozenset((u, v))
            seg_links.setdefault(ek, set()).add(link_key)
            if ek not in seg_nodes:
                seg_nodes[ek] = (u, v)

    base_comps = _component_count(k, all_links)
    shared_segments = []
    for ek, using in seg_links.items():
        if len(using) < 2:
            continue
        u, v = seg_nodes[ek]
        length_m = float(G[u][v]["length"]) if G.has_edge(u, v) else 0.0
        remaining = [lk for lk in all_links if lk not in using]
        is_spof = _component_count(k, remaining) > base_comps
        shared_segments.append({
            "segment": (u, v),
            "edge_key": ek,
            "length_m": round(length_m, 2),
            "logical_links": sorted(using),
            "is_physical_spof": is_spof,
        })

    shared_segments.sort(
        key=lambda s: (not s["is_physical_spof"], -len(s["logical_links"]), -s["length_m"])
    )
    conduit_spofs = [s for s in shared_segments if s["is_physical_spof"]]
    return {
        "shared_segments": shared_segments,
        "conduit_spofs": conduit_spofs,
        "shared_metres": round(sum(s["length_m"] for s in shared_segments), 1),
        "shared_edge_keys": {s["edge_key"] for s in shared_segments},
    }


def simulate_break_and_heal(
    G,
    C,
    D,
    base_state,
    dm,
    cust,
    mbps,
    failed_towers=(),
    failed_links=(),
    heal_strategy="greedy",
):
    """Apply live failures to a copy of `base_state`, run Stage 7 recovery and Stage 9 repair routing."""
    state = base_state.copy()
    for t in sorted(set(failed_towers)):
        try:
            state = R.apply_disruption(state, {"type": "tower_failure", "target": t})
        except ValueError:
            continue
    for lk in sorted(tuple(sorted(e)) for e in failed_links):
        try:
            state = R.apply_disruption(state, {"type": "link_failure", "target": lk})
        except ValueError:
            continue

    damaged_score = R.score(state, G, C, D, mbps)
    has_damage = bool(state.failed_towers or state.failed_links)

    if not has_damage or heal_strategy == "none":
        plan = dict(damaged_score)
        plan.update(
            strategy=heal_strategy,
            actions=[],
            steps=[],
            candidate_count=0,
            flow_solves=1,
            runtime_s=0.0,
        )
        healed = state
    else:
        try:
            plan, healed = R.recover(
                state, G, C, D, mbps, strategy=heal_strategy, dm=dm,
                max_actions=10, max_links=4, max_towers=6,
            )
        except ValueError as exc:
            plan = dict(damaged_score)
            plan.update(
                strategy=heal_strategy,
                actions=[],
                steps=[],
                candidate_count=0,
                flow_solves=0,
                runtime_s=0.0,
                error=str(exc),
            )
            healed = state

    sim_crew = CR.crew_plan(state, dm, cust, mode="repair") if has_damage else None
    return {
        "damaged": state,
        "healed": healed,
        "damaged_score": damaged_score,
        "recovery_plan": plan,
        "crew": sim_crew,
    }


def parse_map_click(tooltip, n_towers):
    """Parse a Folium marker/polyline tooltip into ('tower', k) or ('link', (i, j)), else None."""
    if not tooltip or not isinstance(tooltip, str):
        return None
    text = tooltip.strip()
    m_tower = _TOWER_CLICK_RE.match(text)
    if m_tower:
        k = int(m_tower.group(1))
        if 0 <= k < n_towers:
            return ("tower", k)
        return None
    m_link = _LINK_CLICK_RE.match(text)
    if m_link:
        i, j = int(m_link.group(1)), int(m_link.group(2))
        if 0 <= i < n_towers and 0 <= j < n_towers and i != j:
            return ("link", tuple(sorted((i, j))))
    return None
