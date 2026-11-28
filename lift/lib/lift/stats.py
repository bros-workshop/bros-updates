"""Statistics for paired A/B rounds. Stdlib only.

A round = one baseline window (A) and one effect window (B) back to back; the order alternates
(AB, BA, AB, ...) so a slow drift (temperature, battery, background) cancels out of the mean.
The estimate is the mean of the per-round differences d = B - A with a Student-t 95% interval.

Verdicts (one per metric):
  measured     the interval excludes 0 and |mean| is at least the noise floor -> "+0.31 W ± 0.08"
  below-noise  the interval includes 0, or |mean| is under the noise floor -> "< 0.12 W" (upper bound)
  saving       the interval is entirely below 0 and beyond the floor -> the effect saved power
  unstable     too few usable rounds, or the rounds disagree wildly (spread > 4x the mean)
"""
import math

# two-sided 95% Student t quantiles, df 1..30
_T95 = [12.706, 4.303, 3.182, 2.776, 2.571, 2.447, 2.365, 2.306, 2.262, 2.228, 2.201, 2.179, 2.160, 2.145,
        2.131, 2.120, 2.110, 2.101, 2.093, 2.086, 2.080, 2.074, 2.069, 2.064, 2.060, 2.056, 2.052, 2.048,
        2.045, 2.042]


def t95(df: int) -> float:
    if df < 1:
        return float("inf")
    if df <= 30:
        return _T95[df - 1]
    # Cornish-Fisher style correction of the normal quantile; < 0.1% off for df > 30
    z = 1.959964
    return z + (z ** 3 + z) / (4 * df) + (5 * z ** 5 + 16 * z ** 3 + 3 * z) / (96 * df ** 2)


def mean(xs):
    xs = list(xs)
    return sum(xs) / len(xs) if xs else float("nan")


def sd(xs):
    xs = list(xs)
    n = len(xs)
    if n < 2:
        return float("nan")
    m = mean(xs)
    return math.sqrt(sum((x - m) ** 2 for x in xs) / (n - 1))


def median(xs):
    s = sorted(xs)
    n = len(s)
    if not n:
        return float("nan")
    return s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2


def ci95(xs):
    """(mean, half-width) of a sample; half-width inf with fewer than 2 values."""
    xs = [x for x in xs if x is not None and not math.isnan(x)]
    n = len(xs)
    if n == 0:
        return float("nan"), float("inf")
    if n == 1:
        return xs[0], float("inf")
    return mean(xs), t95(n - 1) * sd(xs) / math.sqrt(n)


def paired(a, b):
    """Per-round differences b - a for rounds where both exist."""
    return [y - x for x, y in zip(a, b) if x is not None and y is not None]


def noise_floor(null_diffs, min_floor=0.0):
    """Smallest effect the session can resolve, from A/A rounds (both windows baseline): the upper
    end of the |mean| + CI of the null differences. A real effect must clear this as well as its own CI."""
    m, h = ci95(null_diffs)
    if math.isnan(m):
        return None
    if math.isinf(h):
        h = abs(m) * 2
    return max(min_floor, abs(m) + h)


def verdict(diffs, floor=None, min_rounds=2):
    """Summarize per-round differences of one metric."""
    xs = [d for d in diffs if d is not None and not math.isnan(d)]
    n = len(xs)
    res = {"n": n, "mean": None, "ci95": None, "median": None, "lo": None, "hi": None,
           "verdict": "unstable", "floor": floor}
    if n == 0:
        res["why"] = "no usable rounds"
        return res
    m, h = ci95(xs)
    res.update(mean=m, ci95=h if not math.isinf(h) else None, median=median(xs), lo=min(xs), hi=max(xs))
    if n < min_rounds:
        res["why"] = f"only {n} usable round(s)"
        return res
    fl = floor or 0.0
    spread = max(xs) - min(xs)
    if abs(m) > fl and spread > 4 * abs(m) and m - h <= 0 <= m + h:
        res["verdict"] = "unstable"
        res["why"] = "rounds disagree (spread more than 4x the mean)"
    elif m - h > 0 and m >= fl:
        res["verdict"] = "measured"
    elif m + h < 0 and -m >= fl:
        res["verdict"] = "saving"
    else:
        res["verdict"] = "below-noise"
    res["bound"] = max(abs(m) + h, fl)  # "at most this much" for below-noise
    return res


def precise_enough(diffs, rel=0.15, absolute=0.05):
    """Stop adding rounds once the CI half-width is under rel*|mean| or under `absolute`."""
    m, h = ci95(diffs)
    if math.isnan(m) or math.isinf(h):
        return False
    return h <= max(rel * abs(m), absolute)


def combine(a_mean, a_ci, b_mean, b_ci):
    """Difference of two independent estimates (compare A B): mean and a conservative 95% half-width."""
    if a_mean is None or b_mean is None:
        return None, None
    if a_ci is None or b_ci is None:
        return b_mean - a_mean, None
    return b_mean - a_mean, math.sqrt(a_ci ** 2 + b_ci ** 2)


def fmt_w(res, unit="W", digits=2):
    """Human text for a verdict dict."""
    if not res or res.get("mean") is None:
        return "n/a"
    v = res["verdict"]
    if v == "measured":
        return f"+{res['mean']:.{digits}f} {unit} ± {res['ci95']:.{digits}f}"
    if v == "saving":
        return f"{res['mean']:.{digits}f} {unit} ± {res['ci95']:.{digits}f} (saves)"
    if v == "below-noise":
        return f"< {res['bound']:.{digits}f} {unit} (noise)"
    ci = f" ± {res['ci95']:.{digits}f}" if res.get("ci95") is not None else ""
    return f"{res['mean']:+.{digits}f} {unit}{ci} (unstable)"
