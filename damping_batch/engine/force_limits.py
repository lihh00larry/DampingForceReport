# -*- coding: utf-8 -*-
"""Absolute-magnitude 上限/下限 helpers (二.18 / 三.13 / 三.37).

products.json may store a compression pair in algebraic order (lsl more
negative, usl closer to 0). Display, counting, coloring and pass/fail must
not treat usl as 上限 or lsl as 下限 by name. Values themselves are not
rewritten; only the direction of Upper/Lower and the comparison rule change.
"""
from __future__ import annotations

import math


def _finite(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def force_bounds(lsl, usl):
    """Return (Upper, Lower) by absolute magnitude.

    Upper is the larger-magnitude limit (more negative on compression).
    Lower is the smaller-magnitude limit (closer to 0 on compression).
    Rebound stays Upper = larger positive, Lower = smaller positive.
    Missing either bound returns (None, None). Original objects are kept.
    """
    if lsl is None or usl is None:
        return None, None
    if not _finite(lsl) or not _finite(usl):
        return None, None
    if abs(usl) >= abs(lsl):
        return usl, lsl
    return lsl, usl


def nominal(lsl, usl):
    if lsl is None or usl is None:
        return None
    if not _finite(lsl) or not _finite(usl):
        return None
    mid = (float(lsl) + float(usl)) / 2.0
    return int(mid) if mid.is_integer() else round(mid, 1)


def abs_band(lsl, usl):
    """Return (|Lower|, |Upper|) or (None, None)."""
    upper, lower = force_bounds(lsl, usl)
    if upper is None or lower is None:
        return None, None
    lo, hi = abs(float(lower)), abs(float(upper))
    if lo > hi:
        lo, hi = hi, lo
    return lo, hi


def bandwidth(lsl, usl):
    lo, hi = abs_band(lsl, usl)
    if lo is None or hi is None:
        return None
    return hi - lo


def in_band(value, lsl, usl) -> bool:
    """True when |value| sits in [|Lower|, |Upper|] inclusive."""
    if not _finite(value):
        return False
    lo, hi = abs_band(lsl, usl)
    if lo is None or hi is None:
        return False
    force = abs(float(value))
    return lo <= force <= hi


def out_side(value, lsl, usl):
    """'high' if |value| > |Upper|, 'low' if |value| < |Lower|, 'in' if inside.

    None when the value or either bound is missing. 超上限 = high (red),
    超下限 = low (yellow).
    """
    if not _finite(value):
        return None
    lo, hi = abs_band(lsl, usl)
    if lo is None or hi is None:
        return None
    force = abs(float(value))
    if force > hi:
        return "high"
    if force < lo:
        return "low"
    return "in"


def excess(value, lsl, usl) -> float:
    """Distance of |value| outside the abs band; 0 if inside or not comparable."""
    if not _finite(value):
        return 0.0
    lo, hi = abs_band(lsl, usl)
    if lo is None or hi is None:
        return 0.0
    force = abs(float(value))
    if force > hi:
        return force - hi
    if force < lo:
        return lo - force
    return 0.0


def algebraic_store(bound_a, bound_b):
    """Keep products.json algebraic: lsl = min, usl = max. Values unchanged."""
    if bound_a is None or bound_b is None:
        return bound_a, bound_b
    if not _finite(bound_a) or not _finite(bound_b):
        return bound_a, bound_b
    if bound_a <= bound_b:
        return bound_a, bound_b
    return bound_b, bound_a


def display_pair(spec: dict | None):
    """Return (Upper, Lower) from a catalog limit item."""
    if not spec:
        return None, None
    return force_bounds(spec.get("lsl"), spec.get("usl"))
