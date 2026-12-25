"""
An upper bound on a share, from a count, with the standard library only.

There are two families. `upper_bound` and `interval` treat every planted fault as an
independent draw (binomial, Clopper-Pearson). `hypergeom_upper` and
`hypergeom_interval` are exact for a draw WITHOUT replacement from a known number of
possible faults, which is how `--score` samples; they are what the score reports.

`--score` plants a random sample of the faults it could plant. When the tests
missed `k` of the `n` it planted, the exact one-sided Clopper-Pearson limit is
the largest share of all possible faults for which a sample like this one would
still turn up as few as `k` misses at least 5% of the time. It is a statement
about faults drawn the same way, and nothing else.

At `k = 0` it is `1 - alpha ** (1 / n)`; the rule of three, `3 / n`, is its
large-`n` approximation and is always a little higher. For `k > 0` there is no
closed form, so the limit is found by bisection on the binomial tail.
"""

import math

CONFIDENCE = 0.95


def _log_pmf(i, n, p):
    """log of the binomial probability of exactly `i` of `n` at share `p`."""
    return (
        math.lgamma(n + 1)
        - math.lgamma(i + 1)
        - math.lgamma(n - i + 1)
        + i * math.log(p)
        + (n - i) * math.log1p(-p)
    )


def _mass(first, last, n, p):
    """P(first <= X <= last) for X binomial(n, p), summed in log space so large n does not underflow."""
    if p <= 0:
        return 1.0 if first <= 0 <= last else 0.0
    if p >= 1:
        return 1.0 if first <= n <= last else 0.0
    logs = [_log_pmf(i, n, p) for i in range(first, last + 1)]
    top = max(logs)
    return min(1.0, math.exp(top) * sum(math.exp(x - top) for x in logs))


def _tail(k, n, p):
    """P(X <= k) for X binomial(n, p)."""
    return _mass(0, k, n, p)


def upper_bound(k, n, confidence=CONFIDENCE):
    """
    The exact one-sided upper confidence limit for a share, given `k` of `n`.

    Returns a number from 0 to 1. Raises ValueError for a count that is not a
    count: n below 1, or k outside 0..n.
    """
    if n < 1 or k < 0 or k > n:
        raise ValueError(f"{k} of {n} is not a count")
    alpha = 1.0 - confidence
    if k == n:
        return 1.0
    if k == 0:
        return 1.0 - alpha ** (1.0 / n)
    low, high = k / n, 1.0
    for _ in range(100):
        mid = (low + high) / 2
        if _tail(k, n, mid) > alpha:
            low = mid
        else:
            high = mid
    return high


def interval(k, n, confidence=CONFIDENCE):
    """
    The exact two-sided confidence interval for a share, given `k` of `n`,
    as (low, high) from 0 to 1. Each tail gets half of the remaining chance.
    """
    if n < 1 or k < 0 or k > n:
        raise ValueError(f"{k} of {n} is not a count")
    half = (1.0 - confidence) / 2
    if k == 0:
        low = 0.0
    else:
        # The share at which seeing k or more misses has probability `half`.
        lo, hi = 0.0, k / n
        for _ in range(100):
            mid = (lo + hi) / 2
            if _mass(k, n, n, mid) < half:
                lo = mid
            else:
                hi = mid
        low = lo
    if k == n:
        high = 1.0
    else:
        lo, hi = k / n, 1.0
        for _ in range(100):
            mid = (lo + hi) / 2
            if _tail(k, n, mid) > half:
                lo = mid
            else:
                hi = mid
        high = hi
    return low, high


def _hyper_log_pmf(i, n, big_m, big_n):
    """log P(X = i) for X hypergeometric: `n` drawn without replacement from `big_n`, of which `big_m` are marked."""
    return (
        math.lgamma(big_m + 1)
        - math.lgamma(i + 1)
        - math.lgamma(big_m - i + 1)
        + math.lgamma(big_n - big_m + 1)
        - math.lgamma(n - i + 1)
        - math.lgamma(big_n - big_m - n + i + 1)
        - (math.lgamma(big_n + 1) - math.lgamma(n + 1) - math.lgamma(big_n - n + 1))
    )


def _hyper_mass(first, last, n, big_m, big_n):
    """P(first <= X <= last) for the hypergeometric draw above, summed in log space."""
    low = max(first, 0, n - (big_n - big_m))
    high = min(last, n, big_m)
    if low > high:
        return 0.0
    logs = [_hyper_log_pmf(i, n, big_m, big_n) for i in range(low, high + 1)]
    top = max(logs)
    return min(1.0, math.exp(top) * sum(math.exp(x - top) for x in logs))


def _check_draw(k, n, big_n):
    if big_n < 1 or n < 1 or n > big_n or k < 0 or k > n:
        raise ValueError(f"{k} missed of {n} drawn from {big_n} is not a draw")


def hypergeom_upper(k, n, big_n, confidence=CONFIDENCE):
    """
    The exact one-sided upper confidence limit for the share of `big_n` faults
    that are missed, when `n` of them were drawn WITHOUT replacement and the
    tests missed `k` of those.

    `upper_bound` treats every draw as independent, which is exact only for an
    endless supply of faults. When the sample is a large part of the faults
    that could be planted, drawing without replacement leaves less room for the
    unseen ones, and this limit is the smaller, exact one. It is the largest
    number of missed faults in all `big_n` for which a sample like this still
    turns up as few as `k` at least 5% of the time, divided by `big_n`. At
    `n = big_n` it is exactly `k / big_n`. It is never more than one fault above
    `upper_bound` (a whole number of faults cannot split the difference), and it
    is lower when the sample is a large part of the possible faults.
    """
    _check_draw(k, n, big_n)
    # A tail that equals alpha exactly counts as inside, whatever float rounding says.
    alpha = (1.0 - confidence) * (1 - 1e-12)
    lo, hi = k, big_n - (n - k)  # fewest and most missed faults the draw allows
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if _hyper_mass(0, k, n, mid, big_n) > alpha:
            lo = mid
        else:
            hi = mid - 1
    return lo / big_n


def hypergeom_interval(k, n, big_n, confidence=CONFIDENCE):
    """
    The exact two-sided confidence interval for the share of `big_n` faults
    that are missed, as (low, high) from 0 to 1, for a draw without
    replacement. Each tail gets half of the remaining chance. The share counts
    the `k` already seen, so `low` is never below `k / big_n`.
    """
    _check_draw(k, n, big_n)
    half = (1.0 - confidence) / 2 * (1 - 1e-12)  # a tie counts as inside
    first, last = k, big_n - (n - k)
    # Smallest number of missed faults the sample does not rule out.
    lo, hi = first, last
    while lo < hi:
        mid = (lo + hi) // 2
        if _hyper_mass(k, n, n, mid, big_n) > half:
            hi = mid
        else:
            lo = mid + 1
    low = lo
    # Largest number of missed faults the sample does not rule out.
    lo, hi = low, last
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if _hyper_mass(0, k, n, mid, big_n) > half:
            lo = mid
        else:
            hi = mid - 1
    return low / big_n, lo / big_n


def percent_down(share):
    """A share as a percentage rounded DOWN to one decimal, for the low end of an interval."""
    return math.floor(share * 1000 + 1e-9) / 10


def percent_up(share):
    """A share as a percentage rounded UP to one decimal, so a bound is never rounded down."""
    return math.ceil(share * 1000 - 1e-9) / 10


def percent_text(share):
    """
    A bound as text: one decimal below 10%, whole percents from 10% up, always
    rounded UP so the printed number is never lower than the bound.
    """
    tenths = percent_up(share)
    if tenths < 10:
        return f"{tenths:.1f}%"
    return f"{math.ceil(share * 100 - 1e-9)}%"
