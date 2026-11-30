"""Tuning: find the best constants of a team on one set of demand seeds, then report how that choice does on fresh seeds.

    python3 -m beergame --tune orchestrator --set demand_model=noisy --set demand_noise=1.5
    python3 -m beergame --tune orchestrator --tune-schedule 4        # constants may change at week 4 (the step)

The grid is searched on the CHOOSE seeds only; the winner is then played on the EVALUATE seeds, which it has never seen, so the
reported cost is not flattered by the search. The untuned default of the same team is played on the same evaluation seeds.
A winner on the edge of the grid is flagged: the true best may lie beyond it (the grid is not extended automatically).
With --tune-schedule WEEK each parameter gets two values, before and after that week, so a schedule can use knowledge of the step.
With fixed (step) demand there are no seeds: the choice and the evaluation use the same single path, and the report says so.
"""
from __future__ import annotations

import itertools
import statistics

from . import settings, sweep
from .settings import SettingsError

DEFAULT_GRIDS = {
    "orchestrator": {"gamma": [0.1, 0.25, 0.5, 1.0], "safety_weeks": [0, 1, 2, 3], "theta_orchestrator": [0.1, 0.3, 0.5]},
    "local": {"beta": [0.2, 0.34, 0.6, 1.0], "alpha": [0.5, 1.0], "theta_local": [0.1, 0.3, 0.5]},
}
KEYS = {"orchestrator": sweep.TOWER_COLS, "local": sweep.LOCAL_COLS}


def seeds_of(text: str) -> list:
    a, _, b = text.partition(":")
    try: lo, hi = int(a), int(b or a)
    except ValueError: raise SettingsError(f"seeds are written A:B (e.g. 1001:1100), got '{text}'")
    if hi < lo: raise SettingsError(f"seeds {text}: the second number must not be smaller")
    return list(range(lo, hi + 1))


def _ci(xs):
    n = len(xs); m = sum(xs) / n
    return m, (1.96 * statistics.stdev(xs) / n ** 0.5 if n > 1 else 0.0)


def _fmt(v):
    return f"{v:g}" if isinstance(v, (int, float)) and not isinstance(v, bool) else str(v)


def tune(mode, grid, choose, evaluate, base, config=None, schedule_week=None, oracle=False, top=5):
    """grid: {key: [values]}. choose/evaluate: lists of seeds (or [None] for fixed demand). -> result dict."""
    if mode not in KEYS: raise SettingsError("--tune takes orchestrator or local")
    bad = [k for k in grid if k not in KEYS[mode]]
    if bad: raise SettingsError(f"cannot tune {', '.join(bad)} for the {mode} team; its constants are {', '.join(KEYS[mode])}")
    res = settings.resolve(config, base)
    random_on = res.demand_gen["demand_model"] != "step"
    if not random_on: choose = evaluate = [None]
    elif set(choose) & set(evaluate): raise SettingsError("the choose and evaluate seeds must not overlap (the evaluation has to be on fresh paths)")
    axes = {}
    for k, vals in grid.items():
        axes[k] = ([f"steps:0:{a},{schedule_week}:{b}" for a in vals for b in vals] if schedule_week else list(vals))
    keys = list(axes)
    n_combo = 1
    for v in axes.values(): n_combo *= len(v)
    seed_axis = [("seed", choose)] if random_on else []
    rows = sweep.run_grid([(k, axes[k]) for k in keys] + seed_axis, base, config, mode)
    per = len(choose) if random_on else 1
    scores = {}
    for r in rows: scores.setdefault(r["run_id"] // per, []).append(r["cost"])
    combos = list(itertools.product(*[axes[k] for k in keys]))
    ranked = sorted(((statistics.fmean(c), i) for i, c in scores.items()))
    best = dict(zip(keys, combos[ranked[0][1]]))
    def play_on(sets, seeds):
        sw = [("seed", seeds)] if random_on else []
        rr = sweep.run_grid(sw, base + [f"{k}={__import__('json').dumps(v)}" for k, v in sets.items()], config, mode)
        by = {r["seed"]: r["cost"] for r in rr} if random_on else {None: rr[0]["cost"]}
        return by
    ev_best = play_on(best, evaluate)
    ev_def = play_on({}, evaluate)
    out = {"mode": mode, "keys": keys, "axes": axes, "best": best, "random": random_on, "choose": choose, "evaluate": evaluate,
           "top": [(m, dict(zip(keys, combos[i]))) for m, i in ranked[:top]], "n_combo": n_combo, "schedule_week": schedule_week,
           "tuned": ev_best, "default": ev_def, "edges": []}
    for k in keys:
        vals = axes[k]
        if schedule_week:
            a, b = [x for x in best[k].replace("steps:0:", "").split(",")], None
            before, after = float(a[0]), float(a[1].split(":")[1])
            lo, hi = min(grid[k]), max(grid[k])
            if len(grid[k]) > 1 and (before in (lo, hi) or after in (lo, hi)): out["edges"].append(k)
        elif len(vals) > 1 and best[k] in (min(vals), max(vals)): out["edges"].append(k)
    if oracle:
        from .oracle import available
        if available():
            tot = {}
            for s in evaluate:
                sets = list(base) + ([f"seed={s}"] if random_on else [])
                tot[s] = sweep.oracle_solve(settings.resolve(config, sets).cfg).cost
            out["oracle"] = tot
    return out


def view(st, r):
    from .ui import rule, pad, ACCENT, GOOD, WARN, MUTED, BORDER
    import textwrap
    W = 100
    L = [rule(f"TUNING  {r['mode']} team", W, st), ""]
    nsd = len(r["choose"]) if r["random"] else 0
    what = (f"{r['n_combo']} combinations of {', '.join(r['keys'])}" + (f", each constant allowed to change at week {r['schedule_week']}" if r["schedule_week"] else ""))
    L += ["  " + st.dim(x) for x in textwrap.wrap(
        f"Searched {what}, each played on {nsd} choose seeds ({r['choose'][0]}-{r['choose'][-1]})." if r["random"] else
        f"Searched {what} on the single fixed demand path. There are no seeds, so the tuned cost below is measured on the same path it was tuned on (in-sample).", W - 4)]
    L += ["", "  " + st.dim("best on the choose seeds") ]
    for m, p in r["top"]:
        L.append("    " + st.fg(f"{m:9.1f}", ACCENT) + "   " + "  ".join(f"{k}={_fmt(v)}" for k, v in p.items()))
    t = list(r["tuned"].values()); d = [r["default"][s] for s in r["tuned"]]
    tm, th = _ci(t); dm, dh = _ci(d)
    L += ["", "  " + st.dim(f"played on {len(t)} fresh evaluation seeds ({r['evaluate'][0]}-{r['evaluate'][-1]})" if r["random"] else "played on the same path"),
          "  " + pad("tuned  " + "  ".join(f"{k}={_fmt(v)}" for k, v in r["best"].items()), 62) + st.fg(f"{tm:9.1f}", GOOD, True) + st.dim(f" ± {th:.1f}" if r["random"] else ""),
          "  " + pad("untuned default  " + "  ".join(f"{k}={_fmt(sweep.POLICY_DEFAULTS[k])}" for k in r["keys"]), 62) + st.fg(f"{dm:9.1f}", ACCENT, True) + st.dim(f" ± {dh:.1f}" if r["random"] else "")]
    if "oracle" in r:
        om = statistics.fmean(r["oracle"].values())
        L.append("  " + pad("oracle (a floor)", 62) + st.fg(f"{om:9.1f}", MUTED, True))
    L.append("  " + st.dim(f"tuning lowered cost by {100 * (1 - tm / dm):.0f}% against the untuned default" + (f"; it is {tm / om:.2f}× the oracle" if "oracle" in r else "")))
    if r["edges"]:
        L += ["", "  " + st.fg("!", WARN, True) + " " + st.dim(f"the winner sits on the edge of the grid for {', '.join(r['edges'])}: a better value may lie beyond it. Widen the grid with --tune-grid and run again.")]
    L += ["", "  " + st.dim("± is a 95% interval over the evaluation seeds. The tuned cost is on seeds the search never saw.")]
    return L
