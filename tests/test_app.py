"""Dashboard smoke tests (stage 6).

Streamlit's own AppTest harness runs app.py headlessly - no browser, no server - so a crash in
the sidebar, the metric row, the Folium map building or the min-cut table shows up as a test
failure instead of a red box the demo audience gets to see.

These are slower than the algorithm tests (each run replans the whole network), so they live in
their own file: `pytest tests/test_planner.py` for the fast loop, plain `pytest` for everything.
"""
import pytest

from streamlit.testing.v1 import AppTest


@pytest.fixture(scope="module")
def planned():
    """Run app.py, click Plan network, return the finished app state."""
    at = AppTest.from_file("app.py", default_timeout=600)
    at.run()
    assert not at.exception, f"app.py raised on first load: {at.exception}"
    button = next(b for b in at.button if "Plan network" in str(b.label))
    button.click().run()
    assert not at.exception, f"planning raised: {at.exception}"
    return at


def test_app_loads_without_planning():
    """Before the button is pressed the app must show its prompt, not a stack trace."""
    at = AppTest.from_file("app.py", default_timeout=300)
    at.run()
    assert not at.exception
    assert any("Plan network" in str(i.value) for i in at.info)


def test_sidebar_controls_are_all_present():
    at = AppTest.from_file("app.py", default_timeout=300)
    at.run()
    labels = [str(s.label) for s in at.slider]
    for expected in ("Demand points", "Candidate towers", "Mbps per customer",
                     "Per-tower equipment budget"):
        assert any(expected in l for l in labels), f"missing slider: {expected}"
    assert any("Candidate towers" in str(s.label) and s.max >= 40 for s in at.slider), \
        "the |C| ceiling should reach 40: branch and bound handles it easily"


def test_planning_renders_the_metric_row(planned):
    values = [str(m.value) for m in planned.metric]
    labels = [str(m.label) for m in planned.metric]
    # The headline row is five tiles; later stages add their own (spectral, outage damage), so
    # assert the five are PRESENT rather than that they are all the page has.
    headline = ("Towers built", "Project cost", "Backbone cable", "Bandwidth served",
                "Customers covered")
    assert sum(any(h in l for h in headline) for l in labels) == 5,         f"expected the five headline tiles, got {labels}"
    for expected in headline:
        assert any(expected in l for l in labels), f"missing metric: {expected}"
    assert any("k$" in v for v in values)
    assert any("km" in v for v in values)
    # The tile values must stay short enough for a five-column row; "2510 / 2715 Mbps" overflowed
    # and rendered truncated as "2510 / 2715 ...". Percentages and short units only.
    for m in planned.metric:
        assert len(str(m.value)) <= 12, f"metric value too long for the row: {m.label}={m.value!r}"


def test_project_cost_tile_includes_equipment_spend(planned):
    """The baseline reported build cost only; equipment spend must be in the headline number."""
    tile = next(m for m in planned.metric if "Project cost" in str(m.label))
    assert "build" in str(tile.delta) and "equipment" in str(tile.delta)
    total = float(str(tile.value).replace(" k$", ""))
    build = float(str(tile.delta).split(" build")[0])
    assert total > build, "total must exceed build cost once equipment is counted"


def test_coverage_tile_is_the_citywide_figure(planned):
    tile = next(m for m in planned.metric if "Customers covered" in str(m.label))
    assert "unreachable" in str(tile.delta)
    pct = float(str(tile.value).rstrip("%"))
    assert 0 < pct <= 100


def test_stage_tables_all_render(planned):
    """Stage 1 comparison, stage 2 per-tower equipment, and the stage 4 min-cut."""
    assert len(planned.table) >= 2, "stage 1 and stage 2 tables must both render"
    headers = [str(h.value) for h in planned.subheader]
    for stage in ("Stage 1", "Stage 2", "Stage 4", "Stage 5"):
        assert any(stage in h for h in headers), f"missing section: {stage}"


def test_stage_2_shows_per_tower_variation(planned):
    """The whole point of the stage-2 rework: capacities must differ between towers."""
    stage2 = planned.table[1].value
    caps = list(stage2["capacity Mbps"])
    assert len(caps) >= 2
    assert len(set(caps)) > 1, "every tower got identical equipment; stage 2 is decorative again"


def test_stage_2b_shows_the_capacity_aware_assignment(planned):
    """The flow assignment must respect every capacity in the rendered table - that is the whole
    point of the feature, and it is the number a demo audience will actually look at."""
    headers = [str(h.value) for h in planned.subheader]
    assert any("Stage 2b" in h for h in headers)
    tbl = None
    for t in planned.table:
        cols = list(t.value.columns) if hasattr(t.value, "columns") else []
        if "max-flow Mbps" in cols:
            tbl = t.value
            break
    assert tbl is not None, "the stage 2b assignment table did not render"
    caps = list(tbl["capacity Mbps"])
    flow = list(tbl["max-flow Mbps"])
    for k, (c, f) in enumerate(zip(caps, flow)):
        assert f <= c, f"tower {k}: flow assignment {f} exceeds capacity {c}"
    assert sum(flow) > 0


def test_dijkstra_routing_section_reports_a_path(planned):
    assert any("Shortest road path" in str(m.value) for m in planned.markdown)


def test_stage_5_compares_dijkstra_against_astar(planned):
    """Both must appear, agree on the distance, and A* must expand fewer nodes."""
    headers = [str(h.value) for h in planned.subheader]
    assert any("Dijkstra vs A*" in h for h in headers)
    rows = None
    for t in planned.table:
        cols = list(t.value.columns) if hasattr(t.value, "columns") else []
        if "heap pops" in cols:
            rows = t.value
            break
    assert rows is not None, "the Dijkstra-vs-A* table did not render"
    algos = list(rows["algorithm"])
    assert any("Dijkstra" in a for a in algos) and any("A*" in a for a in algos)
    dists = list(rows["distance m"])
    assert dists[0] == dists[1], f"A* disagreed with Dijkstra: {dists}"
    expanded = list(rows["heap pops"])
    assert expanded[1] <= expanded[0], "A* expanded more nodes than Dijkstra"
    assert not planned.error, [str(e.value) for e in planned.error]


def test_stage_3_reports_single_points_of_failure(planned):
    """Either a warning naming them or a success saying there are none - never silence."""
    headers = [str(h.value) for h in planned.subheader]
    assert any("resilience" in h for h in headers)
    said = ([str(w.value) for w in planned.warning] + [str(x.value) for x in planned.success])
    assert any("single point" in t or "No single points" in t for t in said), said


def test_redundancy_strategy_control_exists():
    at = AppTest.from_file("app.py", default_timeout=300)
    at.run()
    labels = [str(rd.label) for rd in at.radio]
    assert any("Redundancy" in l for l in labels), labels


def test_spectral_panel_renders_beside_the_bridge_report(planned):
    """lambda_2 must appear with the bridge count, since the point is that it keeps grading
    resilience after Tarjan reports zero."""
    labels = [str(m.label) for m in planned.metric]
    assert any("Algebraic connectivity" in l for l in labels), labels
    assert any("Connected pieces" in l for l in labels)
    assert any("Fiedler seam" in l for l in labels)
    lam2 = next(m for m in planned.metric if "Algebraic connectivity" in str(m.label))
    assert float(str(lam2.value)) > 0, "a connected backbone must have lambda_2 > 0"
    pieces = next(m for m in planned.metric if "Connected pieces" in str(m.label))
    assert int(str(pieces.value)) == 1, "the planned backbone should be in one piece"


def test_no_streamlit_exceptions_anywhere(planned):
    assert not planned.exception
    assert len(planned.error) == 0, [str(e.value) for e in planned.error]


def test_stage_8_channel_panel_renders(planned):
    """Stage 8 must show the channel count, the lower bound that certifies it, and a per-tower
    assignment - and the assignment must be a proper colouring, since an improper one would still
    render perfectly happily."""
    headers = [str(h.value) for h in planned.subheader]
    assert any("Stage 8" in h for h in headers), headers
    labels = [str(m.label) for m in planned.metric]
    for expected in ("Channels needed", "Unavoidable", "Naive order", "Exhaustive search"):
        assert any(expected in l for l in labels), f"missing stage 8 metric: {expected}"
    needed = next(m for m in planned.metric if "Channels needed" in str(m.label))
    omega = next(m for m in planned.metric if "Unavoidable" in str(m.label))
    exhaustive = next(m for m in planned.metric if "Exhaustive search" in str(m.label))
    assert int(str(omega.value)) <= int(str(needed.value)), "chi below its own lower bound"
    assert int(str(exhaustive.value)) <= int(str(needed.value)), \
        "the exhaustive search returned more channels than DSATUR"


def test_stage_8_colouring_shown_is_proper(planned):
    """Read the channel assignment back out of the session and re-check it against the
    interference graph, rather than trusting the number in the metric tile."""
    import spectrum as CH
    r = planned.session_state["r"]
    plan = r["channels"]["dsatur"]
    assert CH.verify_colouring(plan["adjacency"], plan["colouring"]) == [], \
        "the dashboard is displaying an improper channel assignment"
    assert plan["channels"] == max(plan["colouring"]) + 1


def test_stage_9_crew_panel_compares_both_objectives(planned):
    """The whole point of the stage is that distance and downtime disagree, so both numbers have
    to be on screen."""
    headers = [str(h.value) for h in planned.subheader]
    assert any("Stage 9" in h for h in headers), headers
    r = planned.session_state["r"]
    crew = r["crew"]
    if crew["n_stops"] <= 1:
        import pytest
        pytest.skip("this scenario leaves nothing for the crew to visit")
    labels = [str(m.label) for m in planned.metric]
    for expected in ("Shortest tour", "Downtime-optimal", "Cost of the wrong metric"):
        assert any(expected in l for l in labels), f"missing stage 9 metric: {expected}"
    short, quick = crew["shortest"], crew["min_downtime"]
    assert short["metres"] <= quick["metres"] + 1e-6, "the exact tour is not the shortest one"
    assert quick["customer_hours"] <= short["customer_hours"] + 1e-6, \
        "the repairman order is not the lowest-downtime one"


def test_stage_8_and_9_controls_exist():
    at = AppTest.from_file("app.py", default_timeout=300)
    at.run()
    labels = [str(rd.label) for rd in at.radio]
    assert any("Interference model" in l for l in labels), labels
    assert any("Crew round" in l for l in labels), labels
