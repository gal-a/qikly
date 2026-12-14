"""
An upper bound on a share, from a count, with the standard library only.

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
