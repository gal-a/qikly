"""The exact bounds on a share, against values worked out by hand and by simulation."""

import math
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


def test_a_single_planted_fault_is_a_count_and_gives_the_exact_limits():
    # One fault planted: not seen missed -> 1 - 0.05 = 0.95; seen missed -> 1.0.
    assert bounds.upper_bound(0, 1) == pytest.approx(0.95)
    assert bounds.upper_bound(1, 1) == 1.0


@pytest.mark.parametrize(
    "k, n, expected",
    # The value of p where P(X <= k) = 0.05 for X ~ Binomial(n, p), found by hand
    # from the binomial sum, so it does not come from the code under test:
    # (1, 2): 1 - p**2 = 0.05; (1, 3): (1 - p)**3 + 3 * p * (1 - p)**2 = 0.05.
    [
        (1, 2, 0.974679),
        (1, 3, 0.86465),
        (2, 3, 0.983048),
        (3, 4, 0.987259),
        (1, 5, 0.657408),
        (5, 6, 0.991488),
    ],
)
def test_the_one_sided_bound_is_exact_for_small_counts(k, n, expected):
    # These are the cases where the search starts from a high of 1.0 and has the
    # most room to move, so a start that is too low or a loop that stops early shows.
    assert bounds.upper_bound(k, n) == pytest.approx(expected, abs=2e-6)
    # And at the answer the lower tail is the alpha asked for, which pins the
    # direction of the comparison inside the search.
    assert bounds._tail(k, n, bounds.upper_bound(k, n)) == pytest.approx(0.05, abs=1e-9)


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


def _exact_hyper_upper(k, n, big_n, alpha=0.05):
    """Brute force from math.comb: the largest M for which P(X <= k) is still above alpha."""
    best = k
    for m in range(k, big_n - (n - k) + 1):
        tail = sum(
            math.comb(m, i) * math.comb(big_n - m, n - i) for i in range(0, k + 1)
        ) / math.comb(big_n, n)
        if tail > alpha:
            best = m
    return best / big_n


@pytest.mark.parametrize(
    "k, n, big_n",
    [
        (0, 10, 12),
        (0, 60, 180),
        (3, 60, 180),
        (21, 60, 180),
        (9, 40, 200),
        (1, 5, 9),
        (5, 5, 50),
        (0, 1, 2),
    ],
)
def test_the_hypergeometric_upper_bound_matches_a_brute_force_count(k, n, big_n):
    assert bounds.hypergeom_upper(k, n, big_n) == pytest.approx(_exact_hyper_upper(k, n, big_n))


def test_planting_every_fault_leaves_no_room_for_unseen_misses():
    assert bounds.hypergeom_upper(7, 60, 60) == pytest.approx(7 / 60)
    assert bounds.hypergeom_interval(7, 60, 60) == (pytest.approx(7 / 60), pytest.approx(7 / 60))


def test_the_published_numbers_the_change_moves():
    # 0 of 60 from 180 and 21 of 60 from 180 were 4.9% and 47% with replacement.
    assert bounds.hypergeom_upper(0, 60, 180) == pytest.approx(7 / 180)
    assert bounds.hypergeom_upper(21, 60, 180) == pytest.approx(79 / 180)


def test_the_hypergeometric_bound_is_checked_against_the_binomial_one_on_a_grid():
    """Checked, not a theorem after rounding to whole faults: allow one fault of slack."""
    for big_n in (30, 60, 180, 400):
        for n in (5, 20, big_n // 2):
            for k in range(0, n, max(1, n // 6)):
                assert bounds.hypergeom_upper(k, n, big_n) <= bounds.upper_bound(k, n) + 1 / big_n


def test_with_a_huge_supply_of_faults_it_agrees_with_the_binomial_bound():
    assert bounds.hypergeom_upper(3, 60, 200000) == pytest.approx(
        bounds.upper_bound(3, 60), abs=2e-3
    )


def test_the_hypergeometric_interval_never_starts_below_what_was_already_seen():
    low, high = bounds.hypergeom_interval(9, 40, 200)
    assert 9 / 200 <= low < 9 / 40 < high <= 1
    assert bounds.hypergeom_interval(0, 40, 200)[0] == 0.0
    assert bounds.hypergeom_interval(40, 40, 200)[1] == 1.0


@pytest.mark.parametrize("args", [(0, 0, 10), (1, 5, 3), (-1, 5, 10), (6, 5, 10), (0, 5, 0)])
def test_a_draw_that_is_not_a_draw_is_refused(args):
    with pytest.raises(ValueError):
        bounds.hypergeom_upper(*args)
    with pytest.raises(ValueError):
        bounds.hypergeom_interval(*args)


@pytest.mark.parametrize("missed_in_all", [4, 20, 60])
def test_coverage_without_replacement_is_at_least_the_stated_confidence(missed_in_all):
    """Draw 40 of 180 faults, `missed_in_all` of them missed, many times; each statement must hold at least 94% of the time."""
    rng = random.Random(20261225)
    big_n, n, runs = 180, 40, 3000
    marked = set(range(missed_in_all))
    cache = {}
    inside = under = 0
    truth = missed_in_all / big_n
    for _ in range(runs):
        k = len(marked.intersection(rng.sample(range(big_n), n)))
        if k not in cache:
            cache[k] = (bounds.hypergeom_interval(k, n, big_n), bounds.hypergeom_upper(k, n, big_n))
        (low, high), upper = cache[k]
        inside += low <= truth <= high
        under += truth <= upper
    assert inside / runs >= 0.94
    assert under / runs >= 0.94
