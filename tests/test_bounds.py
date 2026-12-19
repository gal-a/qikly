"""The exact bounds on a share, against values worked out by hand and by simulation."""

import random

import pytest

from qikly import bounds


@pytest.mark.parametrize(
    "n, expected",
    [(10, 0.2589), (20, 0.1391), (40, 0.0722), (60, 0.0487), (100, 0.0295)],
)
def test_zero_misses_gives_the_closed_form_bound(n, expected):
    assert bounds.upper_bound(0, n) == pytest.approx(1 - 0.05 ** (1 / n))
    assert bounds.upper_bound(0, n) == pytest.approx(expected, abs=5e-5)


@pytest.mark.parametrize(
    "k, n, expected",
    # scipy.stats.beta.ppf(0.95, k + 1, n - k), the exact one-sided limit.
    [(1, 40, 0.113188), (1, 60, 0.07664), (21, 60, 0.463627), (3, 60, 0.124187)],
)
def test_the_one_sided_bound_with_misses_matches_the_beta_quantile(k, n, expected):
    assert bounds.upper_bound(k, n) == pytest.approx(expected, abs=2e-6)


@pytest.mark.parametrize("n", [10, 20, 40, 60, 100, 400])
def test_the_rule_of_three_is_never_below_the_exact_bound(n):
    assert bounds.upper_bound(0, n) < 3 / n


@pytest.mark.parametrize(
    "k, n, low, high",
    [(1, 40, 0.0006, 0.1316), (21, 60, 0.2313, 0.4840), (5, 10, 0.1871, 0.8129)],
)
def test_two_sided_interval_matches_published_values(k, n, low, high):
    got_low, got_high = bounds.interval(k, n)
    assert got_low == pytest.approx(low, abs=1e-4)
    assert got_high == pytest.approx(high, abs=1e-4)


@pytest.mark.parametrize(
    "k, n, low, high",
    [
        # n = 1 with k = 0 and k = n: the exact corners of the interval.
        (0, 1, 0.0, 0.975),
        (1, 1, 0.025, 1.0),
        # k = 0 and k = n at a larger n: 1 - (0.05 / 2) ** (1 / n) and
        # (0.05 / 2) ** (1 / n).
        (0, 20, 0.0, 0.168433),
        (20, 20, 0.831567, 1.0),
        # A middle k: scipy.stats.beta.ppf(0.025, 5, 16) and
        # scipy.stats.beta.ppf(0.975, 6, 15).
        (5, 20, 0.086571, 0.491046),
    ],
)
def test_two_sided_interval_matches_the_exact_limits(k, n, low, high):
    got_low, got_high = bounds.interval(k, n)
    assert got_low == pytest.approx(low, abs=2e-6)
    assert got_high == pytest.approx(high, abs=2e-6)


@pytest.mark.parametrize(
    "p, first, last, expected",
    [(0, 0, 9, 1.0), (0, 1, 10, 0.0), (1, 1, 10, 1.0), (1, 0, 9, 0.0)],
)
def test_all_the_mass_is_at_one_end(p, first, last, expected):
    assert bounds._mass(first, last, 10, p) == expected


def test_the_edges_of_the_interval():
    low, high = bounds.interval(0, 60)
    assert low == 0.0
    assert high == pytest.approx(0.0596, abs=1e-4)
    low, high = bounds.interval(60, 60)
    assert high == 1.0
    assert low == pytest.approx(0.9404, abs=1e-4)
    assert bounds.upper_bound(60, 60) == 1.0


def test_the_upper_bound_grows_with_misses_and_shrinks_with_more_faults():
    series = [bounds.upper_bound(k, 40) for k in range(41)]
    assert series == sorted(series)
    assert bounds.upper_bound(3, 100) < bounds.upper_bound(3, 50) < bounds.upper_bound(3, 25)


def test_the_interval_contains_the_share_seen_and_the_upper_bound_sits_inside_it():
    for k in range(0, 61, 5):
        low, high = bounds.interval(k, 60)
        assert low <= k / 60 <= high
        assert bounds.upper_bound(k, 60) <= high + 1e-12 or k == 0


@pytest.mark.parametrize("k, n", [(-1, 10), (11, 10), (0, 0), (1, -3)])
def test_a_count_that_is_not_a_count_is_refused(k, n):
    with pytest.raises(ValueError):
        bounds.upper_bound(k, n)
    with pytest.raises(ValueError):
        bounds.interval(k, n)


def test_a_large_n_does_not_underflow():
    # lgamma and a log-space sum keep 5,000 faults finite and ordered.
    low, high = bounds.interval(2500, 5000)
    assert 0.48 < low < 0.5 < high < 0.52


def test_percent_down_at_a_full_share():
    assert bounds.percent_down(1.0) == 100.0


def test_rounding_never_narrows_what_is_printed():
    assert bounds.percent_up(0.0487) == 4.9
    assert bounds.percent_up(0.049) == 4.9
    assert bounds.percent_up(0.04901) == 5.0
    assert bounds.percent_down(0.2313) == 23.1
    assert bounds.percent_down(0.0006) == 0.0
    # A share that is exactly representable must not be pushed a tenth too far.
    assert bounds.percent_up(0.25) == 25.0
    assert bounds.percent_down(0.25) == 25.0


@pytest.mark.parametrize("true_share", [0.02, 0.1, 0.35])
def test_coverage_is_at_least_the_stated_confidence(true_share):
    """
    Draw many samples from a known share and count how often each statement
    holds. The exact method is conservative, so the count must not fall below
    the nominal 95% beyond simulation noise.
    """
    rng = random.Random(20261215)
    n, runs = 40, 3000
    cache = {}
    inside = under = 0
    for _ in range(runs):
        k = sum(rng.random() < true_share for _ in range(n))
        if k not in cache:
            cache[k] = (bounds.interval(k, n), bounds.upper_bound(k, n))
        (low, high), upper = cache[k]
        inside += low <= true_share <= high
        under += true_share <= upper
    assert inside / runs >= 0.94
    assert under / runs >= 0.94


def test_upper_bound_with_one_observation():
    # With no misses, the one-sided 95% Clopper-Pearson limit is 0.95.
    assert bounds.upper_bound(0, 1) == pytest.approx(0.95)
    # With every observation missed, the upper limit is the full share.
    assert bounds.upper_bound(1, 1) == 1.0


@pytest.mark.parametrize(
    "k, n, expected",
    [
        (1, 2, 0.9746794344808963),
        (2, 3, 0.9830475724915585),
        (1, 40, 0.11318836094473754),
        (3, 60, 0.12418721047743608),
    ],
)
def test_upper_bound_search_matches_clopper_pearson_reference_values(k, n, expected):
    assert bounds.upper_bound(k, n) == pytest.approx(expected, abs=2e-10)
    # At the exact upper limit, the probability of seeing at most k misses
    # is alpha (5% for the default 95% confidence level).
    assert bounds._tail(k, n, bounds.upper_bound(k, n)) == pytest.approx(0.05, abs=1e-10)


def test_upper_bound_reaches_above_99_percent_when_all_but_one_missed():
    assert bounds.upper_bound(9, 10) == pytest.approx(0.95**0.1, abs=1e-12)
