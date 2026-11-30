"""The statistics the experiment harness reports.

These numbers are the evidence the report rests on, so they are checked against Python's own
`statistics` module, against published Student-t values, and against cases with a known answer.
"""
import math
import random
import statistics

import pytest

import experiments as E


# ---------------- Student's t ----------------
def test_t_critical_matches_the_published_table():
    """Two-sided 95% values, the ones printed in the back of every statistics textbook."""
    for df, expected in [(1, 12.706), (2, 4.303), (5, 2.571), (10, 2.228),
                         (20, 2.086), (30, 2.042)]:
        assert E.t_critical_95(df) == pytest.approx(expected, abs=0.001)


def test_t_critical_falls_back_to_the_normal_value_beyond_the_table():
    assert E.t_critical_95(31) == pytest.approx(1.96)
    assert E.t_critical_95(1000) == pytest.approx(1.96)


def test_t_critical_decreases_with_more_data():
    values = [E.t_critical_95(df) for df in range(1, 31)]
    assert values == sorted(values, reverse=True)
    assert all(v >= 1.96 for v in values), "t is never tighter than the normal value"


def test_t_critical_rejects_nonsense():
    with pytest.raises(ValueError, match="degree of freedom"):
        E.t_critical_95(0)


# ---------------- summarize ----------------
def test_summarize_matches_the_statistics_module():
    rng = random.Random(0)
    for _ in range(60):
        data = [rng.uniform(-50, 50) for _ in range(rng.randint(2, 30))]
        s = E.summarize(data)
        assert s["n"] == len(data)
        assert s["mean"] == pytest.approx(statistics.mean(data))
        assert s["sd"] == pytest.approx(statistics.stdev(data)), "must be the SAMPLE sd (n-1)"
        assert s["min"] == min(data) and s["max"] == max(data)


def test_summarize_ci_is_t_times_standard_error():
    data = [2.0, 4.0, 4.0, 4.0, 5.0, 5.0, 7.0, 9.0]
    s = E.summarize(data)
    expected = E.t_critical_95(len(data) - 1) * statistics.stdev(data) / math.sqrt(len(data))
    assert s["ci95"] == pytest.approx(expected)


def test_summarize_ci_shrinks_as_the_sample_grows():
    """The whole reason for reporting it: more evidence, a tighter claim."""
    rng = random.Random(1)
    widths = []
    for n in (4, 16, 64, 256):
        data = [rng.gauss(10, 3) for _ in range(n)]
        widths.append(E.summarize(data)["ci95"])
    assert widths == sorted(widths, reverse=True)


def test_summarize_handles_degenerate_samples():
    assert E.summarize([])["n"] == 0
    one = E.summarize([5.0])
    assert one["n"] == 1 and one["mean"] == 5.0 and one["sd"] == 0.0 and one["ci95"] == 0.0
    same = E.summarize([3.0] * 10)
    assert same["sd"] == pytest.approx(0.0) and same["ci95"] == pytest.approx(0.0)


# ---------------- paired comparison ----------------
def test_paired_compare_finds_a_real_difference():
    a = [10, 12, 11, 13, 10]
    b = [8, 11, 9, 12, 9]
    c = E.paired_compare(a, b)
    assert c["mean_difference"] == pytest.approx(statistics.mean([x - y for x, y in zip(a, b)]))
    assert c["second_better"] == 5 and c["first_better"] == 0 and c["ties"] == 0
    assert c["significant"], "a consistent 1-2 unit gap should clear the interval"


def test_paired_compare_does_not_cry_wolf_on_noise():
    """An interval that includes 0 must not be reported as a difference."""
    rng = random.Random(3)
    cried = 0
    for _ in range(40):
        x = [rng.gauss(0, 1) for _ in range(20)]
        y = [v + rng.gauss(0, 1) for v in x]          # same mean, pure noise added
        cried += E.paired_compare(x, y)["significant"]
    assert cried <= 6, f"flagged {cried}/40 noise comparisons as real; expected roughly 5%"


def test_a_perfectly_consistent_difference_is_the_strongest_evidence():
    """Regression. A difference with zero variance gives a zero-width interval, which is as
    conclusive as a paired comparison gets - but the significance rule required the interval to
    be strictly positive, so it reported the cleanest possible result as "no measurable
    difference". Every perfectly consistent experiment result would have been understated."""
    c = E.paired_compare([10, 11, 12, 13], [5, 6, 7, 8])
    assert c["mean_difference"] == pytest.approx(5.0)
    assert c["ci95"] == pytest.approx(0.0)
    assert c["significant"], "a zero-variance difference must count as evidence"
    assert "beats" in E.verdict(c, "expensive", "cheap", "k$")


def test_paired_compare_on_identical_samples():
    c = E.paired_compare([1, 2, 3], [1, 2, 3])
    assert c["mean_difference"] == 0 and c["ties"] == 3
    assert not c["significant"]


def test_paired_compare_is_antisymmetric():
    rng = random.Random(4)
    a = [rng.uniform(0, 10) for _ in range(15)]
    b = [rng.uniform(0, 10) for _ in range(15)]
    ab, ba = E.paired_compare(a, b), E.paired_compare(b, a)
    assert ab["mean_difference"] == pytest.approx(-ba["mean_difference"])
    assert ab["ci95"] == pytest.approx(ba["ci95"])
    assert ab["first_better"] == ba["second_better"]


def test_paired_compare_requires_equal_lengths():
    with pytest.raises(ValueError, match="equally long"):
        E.paired_compare([1, 2, 3], [1, 2])


def test_pairing_beats_comparing_two_independent_averages():
    """Why the comparisons are paired at all: instance-to-instance spread is far larger than the
    effect, so unpaired averages drown a difference that pairing finds easily."""
    rng = random.Random(5)
    base = [rng.uniform(0, 1000) for _ in range(20)]     # huge spread between instances
    a = base
    b = [v - 3 for v in base]                            # tiny but perfectly consistent effect
    paired = E.paired_compare(a, b)
    assert paired["significant"], "pairing should see a consistent 3-unit effect"
    unpaired_gap = abs(E.summarize(a)["mean"] - E.summarize(b)["mean"])
    assert unpaired_gap < E.summarize(a)["ci95"], \
        "the unpaired comparison should NOT be able to see it"


# ---------------- the verdict sentence ----------------
def test_verdict_refuses_to_claim_equivalence():
    """An interval covering 0 means the sample cannot tell, not that the two are the same -
    the single most common way to overstate a null result."""
    c = E.paired_compare([1.0, 2.0, 3.0], [1.1, 1.9, 3.05])
    text = E.verdict(c, "A", "B")
    assert "not evidence" in text
    assert "no difference" not in text.lower().replace("no measurable difference", "")


def test_verdict_names_the_winner_when_there_is_one():
    c = E.paired_compare([10, 11, 12, 13], [5, 6, 7, 8])
    text = E.verdict(c, "expensive", "cheap", "k$")
    assert "cheap beats expensive" in text and "excludes 0" in text


def test_verdict_respects_whether_higher_or_lower_is_better():
    """Regression. verdict() was written for costs, where a negative difference favours the first
    name. E4 measures bandwidth DELIVERED, where it is the other way round - and with the
    cost-shaped default it printed "centroid beats 1-median" from data showing centroid delivers
    249 Mbps less. The direction has to be stated, not assumed."""
    c = E.paired_compare([100, 110, 120], [150, 160, 170])     # `first` is lower on every run
    cost_framing = E.verdict(c, "A", "B", "k$")
    delivery_framing = E.verdict(c, "A", "B", "Mbps", lower_is_better=False)
    assert "A beats B" in cost_framing, "cheaper should win when lower is better"
    assert "B beats A" in delivery_framing, "more delivered should win when higher is better"


def test_every_experiment_states_its_direction():
    """A delivery-shaped quantity reported with the cost-shaped default is a silent inversion, so
    make sure the two experiments that measure delivery pass the flag."""
    import inspect
    src = inspect.getsource(E.e4_exchange_siting) + inspect.getsource(E.e5_assignment_distance)
    for metric in ("Mbps delivered", "Mbps served"):
        idx = src.index(metric)
        window = src[idx:idx + 160]
        assert "lower_is_better=False" in window,             f"{metric!r} is a delivery, but its verdict uses the cost-shaped default"


# ---------------- Spearman ----------------
def test_spearman_on_known_relationships():
    assert E._spearman([1, 2, 3, 4, 5], [10, 20, 30, 40, 50]) == pytest.approx(1.0)
    assert E._spearman([1, 2, 3, 4, 5], [50, 40, 30, 20, 10]) == pytest.approx(-1.0)
    assert E._spearman([1, 2, 3], [1, 1, 1]) == pytest.approx(0.0), "no variance, no correlation"


def test_spearman_is_rank_based_not_value_based():
    """It must see a monotone but wildly non-linear relationship as perfect."""
    xs = [1, 2, 3, 4, 5]
    assert E._spearman(xs, [1, 4, 9, 16, 25]) == pytest.approx(1.0)
    assert E._spearman(xs, [math.exp(x) for x in xs]) == pytest.approx(1.0)


def test_spearman_handles_ties_and_short_input():
    assert E._spearman([1, 1, 2, 2, 3], [1, 1, 2, 2, 3]) == pytest.approx(1.0)
    assert E._spearman([1], [1]) == 0.0
    assert E._spearman([], []) == 0.0


# ---------------- the experiments themselves ----------------
def test_every_experiment_is_registered_and_callable():
    for name, (title, fn) in E.EXPERIMENTS.items():
        assert name.startswith("E") and title and callable(fn)


def test_an_experiment_produces_rows_and_a_readable_finding():
    """Smoke test on the smallest experiment, so the plumbing is exercised by the suite."""
    import planner as P
    G, _ = P.largest_component(P.synthetic_graph())
    rows, summary, text = E.e1_greedy_vs_exact(G, 3, lambda a, b: None)
    assert len(rows) == 3
    assert all(r["greedy_k$"] >= r["exact_k$"] - 1e-9 for r in rows), \
        "greedy beat the optimum: one of them is wrong"
    assert "greedy" in text and "exact" in text
    cmp = summary["greedy_minus_exact_k$"]
    assert cmp["n"] == 3 and cmp["mean_difference"] >= -1e-9
