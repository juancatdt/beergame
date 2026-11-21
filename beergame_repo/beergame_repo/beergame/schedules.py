"""Time-varying and per-role policy parameters.

A parameter (beta, gamma, theta, alpha) is given as ONE spec, or a LIST of specs, one per stage:

    0.5                          constant
    "steps:0:0.34,8:1"           0.34 from week 0, then 1 from week 8 (week:value pairs; week 0 is required)
    "weekly:1,1,0.5,0.5,..."     one value per week (at least `horizon` values)
    "ramp:0.34,1"                straight line from the first week to the last
    "noisy:0.5,0.1,7[,lo,hi]"    base, sd, seed: independent normal draw each week, clipped to [lo, hi]
    "walk:0.5,0.05,7[,lo,hi]"    random walk: start, step sd, seed, clipped
    "demand:1,0.5[,lo,hi]"       follows an external signal, the customer demand path:
                                 value_t = base + k * (d_t / d_(t-1) - 1)   (base, k), clipped.  This rule is OURS.
    [1, 1, "steps:0:1,8:0.5", 0.34]    a list gives each stage its own spec (needs one entry per stage)

A single spec for a stage-wise parameter is shared by all stages (a "noisy" one is then ONE common signal; give
a list with different seeds for independent ones). Random specs are seeded, so a run is reproducible; the weekly
values they produce are what actually gets used and what the run record stores.
"""
from __future__ import annotations

import random
from typing import Sequence

PARAM_RANGES = {"beta": (0.0, 1.5), "gamma": (0.0, 1.5), "theta": (0.0, 1.0), "theta_local": (0.0, 1.0), "theta_orchestrator": (0.0, 1.0), "alpha": (0.0, 2.0), "safety_weeks": (0.0, 6.0)}


class ScheduleError(ValueError):
    pass


class PerRole(tuple):
    """One entry per stage; each entry a number or a per-week tuple."""


def _nums(txt: str, what: str):
    try:
        return [float(x) for x in txt.split(",") if x.strip() != ""]
    except ValueError:
        raise ScheduleError(f"{what}: expected numbers, got '{txt}'")


def _clip(v, lo, hi):
    return min(hi, max(lo, v))


def series(spec, horizon: int, demand: Sequence[float] = ()) -> tuple:
    """One spec -> a tuple of `horizon` floats."""
    if isinstance(spec, bool):
        raise ScheduleError("a parameter must be a number or a schedule, not true/false")
    if isinstance(spec, (int, float)):
        return (float(spec),) * horizon
    if isinstance(spec, dict):                                  # file-friendly forms
        if set(spec) == {"steps"}:
            spec = "steps:" + ",".join(f"{k}:{v}" for k, v in spec["steps"].items())
        elif set(spec) == {"weekly"}:
            spec = "weekly:" + ",".join(str(v) for v in spec["weekly"])
        else:
            raise ScheduleError("dict specs are {'steps': {week: value}} or {'weekly': [values]}")
    if not isinstance(spec, str) or ":" not in spec:
        raise ScheduleError(f"cannot read '{spec}' as a number or schedule (see beergame/schedules.py)")
    kind, _, body = spec.partition(":")
    kind = kind.strip().lower()
    if kind == "steps":
        pairs = []
        for p in body.split(","):
            w, sep, v = p.partition(":")
            if not sep:
                raise ScheduleError(f"steps needs week:value pairs, got '{p}'")
            try:
                pairs.append((int(w), float(v)))
            except ValueError:
                raise ScheduleError(f"steps: bad pair '{p}'")
        pairs.sort()
        if not pairs or pairs[0][0] != 0:
            raise ScheduleError("steps must start at week 0, e.g. steps:0:0.34,8:1")
        out, k = [], 0
        for t in range(horizon):
            while k + 1 < len(pairs) and pairs[k + 1][0] <= t:
                k += 1
            out.append(pairs[k][1])
        return tuple(out)
    if kind == "weekly":
        v = _nums(body, "weekly")
        if len(v) < horizon:
            raise ScheduleError(f"weekly has {len(v)} values but the game has {horizon} weeks")
        return tuple(v[:horizon])
    if kind == "ramp":
        v = _nums(body, "ramp")
        if len(v) != 2:
            raise ScheduleError("ramp needs two numbers: ramp:start,end")
        a, b = v
        return tuple(a + (b - a) * (t / (horizon - 1) if horizon > 1 else 0) for t in range(horizon))
    if kind in ("noisy", "walk"):
        v = _nums(body, kind)
        if len(v) not in (3, 5):
            raise ScheduleError(f"{kind} needs base,sd,seed or base,sd,seed,lo,hi")
        base, sd, seed = v[0], v[1], int(v[2])
        lo, hi = (v[3], v[4]) if len(v) == 5 else (-1e9, 1e9)
        rng, out, x = random.Random(seed), [], base
        for _ in range(horizon):
            if kind == "noisy":
                out.append(_clip(base + rng.gauss(0, sd), lo, hi))
            else:
                out.append(_clip(x, lo, hi)); x = _clip(x + rng.gauss(0, sd), lo, hi)
        return tuple(out)
    if kind == "demand":
        v = _nums(body, "demand")
        if len(v) not in (2, 4):
            raise ScheduleError("demand needs base,k or base,k,lo,hi")
        base, k = v[0], v[1]
        lo, hi = (v[2], v[3]) if len(v) == 4 else (-1e9, 1e9)
        if len(demand) < horizon:
            raise ScheduleError("demand-linked schedules need the demand path")
        out = []
        for t in range(horizon):
            prev = demand[t - 1] if t > 0 else demand[0]
            out.append(_clip(base + k * (demand[t] / prev - 1.0 if prev else 0.0), lo, hi))
        return tuple(out)
    raise ScheduleError(f"unknown schedule kind '{kind}'. Use steps, weekly, ramp, noisy, walk, demand")


def compact(s: tuple):
    """Constant -> the number; otherwise the series. Keeps the common case a plain float."""
    return s[0] if len(set(s)) == 1 else s


def resolve(name: str, spec, n_roles: int, horizon: int, demand=(), per_role_allowed=True):
    """Spec (or list of specs) -> a float, a per-week tuple, or a PerRole of those. Range-checked."""
    lo, hi = PARAM_RANGES.get(name, (-1e9, 1e9))
    def check(s):
        if min(s) < lo or max(s) > hi:
            raise ScheduleError(f"{name} must stay within [{lo:g}, {hi:g}], got values from {min(s):g} to {max(s):g}")
        return compact(s)
    if isinstance(spec, (list, tuple)):
        if not per_role_allowed:
            raise ScheduleError(f"{name} belongs to the tower, which is a single decision-maker: give one schedule, not a list")
        if len(spec) != n_roles:
            raise ScheduleError(f"{name} needs one entry per stage ({n_roles}), got {len(spec)}")
        return PerRole(check(series(x, horizon, demand)) for x in spec)
    return check(series(spec, horizon, demand))


def at(x, role: int, t: int) -> float:
    """Value in force for `role` in week t."""
    if isinstance(x, PerRole):
        x = x[role]
    return x if isinstance(x, (int, float)) else x[min(t, len(x) - 1)]


def runs_of(x) -> str:
    """Short description of one value or per-week series, weeks counted from 1: '0.34 (weeks 1-8), 1 (weeks 9-20)'."""
    if isinstance(x, (int, float)):
        return f"{x:g}"
    out, start = [], 0
    for t in range(1, len(x) + 1):
        if t == len(x) or abs(x[t] - x[start]) > 1e-12:
            out.append(f"{x[start]:.3g} (" + (f"weeks {start + 1}-{t}" if t - 1 > start else f"week {start + 1}") + ")")
            start = t
    return ", ".join(out) if len(out) <= 4 else f"{len(out)} different values, {min(x):.3g} to {max(x):.3g}"


def describe(spec) -> str:
    """Label for the results screen."""
    if isinstance(spec, (int, float)) and not isinstance(spec, bool):
        return f"{spec:g}"
    if isinstance(spec, (list, tuple)):
        return "[" + ", ".join(describe(s) for s in spec) + "]"
    if isinstance(spec, dict):
        return "steps" if "steps" in spec else "weekly"
    return str(spec).split(",")[0] + ("..." if "," in str(spec) else "")
