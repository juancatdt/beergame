"""Interactive utility: build a time-dependent (and optionally per-stage) parameter, preview it, and get the
exact text to use with --set or to store in a config file.   python3 -m beergame --schedule-builder beta"""
from __future__ import annotations

import json, os, shlex

from . import schedules
from .schedules import PARAM_RANGES, runs_of
from .ui import ACCENT, WARN, rule, spark, box

SHAPES = {
    "constant": "one value for the whole game",
    "steps": "one value, then other values from chosen weeks (e.g. 0.34 until week 8, then 1)",
    "ramp": "moves in a straight line from a start value to an end value",
    "noisy": "random each week around a base value (seeded, so reproducible)",
    "walk": "random walk: drifts week by week from a start value (seeded)",
    "demand": "follows the customer demand path: base + k * (demand change)",
    "weekly": "you type one value per week",
}


def _num(txt, default=None):
    try:
        return float(txt)
    except (TypeError, ValueError):
        return default


def _ask(inp, label, default=None):
    d = f" [{default}]" if default is not None else ""
    try:
        r = inp(f"  ? {label}{d}: ").strip()
    except EOFError:
        r = ""
    return r if r != "" else (str(default) if default is not None else "")


def build_one(param, cfg, inp, out, st, who=""):
    """Ask for one schedule; returns a spec (number or string) that passes validation."""
    lo, hi = PARAM_RANGES[param]
    while True:
        shape = _ask(inp, f"shape for {param}{who} ({'/'.join(SHAPES)})", "steps").lower()
        if shape not in SHAPES:
            out(st.fg(f"    choose one of: {', '.join(SHAPES)}", WARN)); continue
        try:
            if shape == "constant":
                spec = _num(_ask(inp, "value", 1), 1.0)
            elif shape == "steps":
                v0 = _ask(inp, "value from week 0", 1)
                pairs = [f"0:{v0}"]
                while True:
                    w = _ask(inp, "change at week (counted from 0, so 8 means the 9th week; Enter to finish)")
                    if w == "": break
                    pairs.append(f"{int(float(w))}:{_ask(inp, 'new value from that week', 1)}")
                spec = "steps:" + ",".join(pairs)
            elif shape == "ramp":
                spec = f"ramp:{_ask(inp, 'start value', 1)},{_ask(inp, 'end value', 0.5)}"
            elif shape in ("noisy", "walk"):
                a = _ask(inp, "base value" if shape == "noisy" else "start value", 1)
                sd = _ask(inp, "noise size (standard deviation)", 0.1)
                seed = _ask(inp, "random seed (same seed, same numbers)", 1)
                spec = f"{shape}:{a},{sd},{seed},{lo:g},{hi:g}"
            elif shape == "demand":
                spec = f"demand:{_ask(inp, 'base value', 1)},{_ask(inp, 'k (how strongly demand changes move it)', 0.5)},{lo:g},{hi:g}"
            else:
                spec = "weekly:" + _ask(inp, f"{cfg.horizon} values, comma separated")
            schedules.resolve(param, spec, cfg.n_stages, cfg.horizon, cfg.demand, per_role_allowed=False)
            return spec
        except (schedules.ScheduleError, ValueError) as e:
            out(st.fg(f"    {e}. Try again.", WARN))


class Built(tuple):
    """(spec, command) plus .run_now: did the user ask to run it straight away?"""
    run_now = False


def preview(param, spec, cfg, out, st, who=""):
    from .screen import table_lines
    lo, hi = PARAM_RANGES[param]
    s = schedules.series(spec, cfg.horizon, cfg.demand)
    k = -(-len(s) // 60)                      # long games: one bar covers k weeks, so the row fits the screen
    bars = [sum(s[i:i + k]) / len(s[i:i + k]) for i in range(0, len(s), k)] if k > 1 else s
    out("  " + st.fg(f"{param}{who}", ACCENT, True) + "  " + st.fg(spark(bars, lo, hi), ACCENT) + ("  " + st.dim(runs_of(s)) if k == 1 else ""))
    if k > 1:
        out(st.dim(f"  {runs_of(s)}"))
        out(st.dim(f"  (each bar averages {k} weeks, so the row fits on the screen; the table below is exact)"))
    for l in box(table_lines(st, s, 90), 96, st): out("  " + l)


def intro(param, cfg, out, st):
    lo, hi = PARAM_RANGES[param]
    lines = [st.fg("What this does", WARN, True), "",
             f"It builds the text for a {param} that changes during the game, so you do not",
             "have to remember the syntax.", "",
             "1. You pick a shape: a fixed value, steps, a straight ramp, random, ...",
             "2. It asks for the numbers that shape needs.",
             "3. It shows a preview of your schedule:",
             f"     - a row of bars: one bar per week, week 1 on the left to week {cfg.horizon} on the right;",
             f"       a taller bar is a larger value (empty = {lo:g}, full = {hi:g}, the usual range of {param})",
             "     - under it, the exact value for every week",
             "4. It prints the schedule as text. You can run it right away, or save it in a config file.", "",
             "Nothing is run or written until you say so."]
    for l in box(lines, 98, st, color=WARN, dashed=True): out("  " + l)
    out("")


def run(param, cfg, st, inp=input, out=print, config_path=None, offer_run=False):
    """Returns Built (spec, set_command_text). spec is what goes in --set / the config file."""
    if param not in PARAM_RANGES:
        raise ValueError(f"choose one of {', '.join(PARAM_RANGES)}")
    out(rule(f"SCHEDULE BUILDER  {param}", 100, st))
    out("")
    intro(param, cfg, out, st)
    out(st.dim("  Shapes you can choose:"))
    for k, v in SHAPES.items():
        out(st.dim(f"    {k:<9} {v}"))
    out("")
    per_stage = False
    if param in ("beta", "alpha", "theta_local"):
        per_stage = _ask(inp, "different for each stage? (y/N)", "n").lower().startswith("y")
    if per_stage:
        spec = []
        for i in range(cfg.n_stages):
            out(st.dim(f"  -- stage {i + 1}: {cfg.role_name(i)}"))
            spec.append(build_one(param, cfg, inp, out, st, f" for {cfg.role_name(i)}"))
    else:
        spec = build_one(param, cfg, inp, out, st)
    out("")
    out(rule("PREVIEW", 100, st))
    out("")
    if per_stage:
        for i, sp in enumerate(spec): preview(param, sp, cfg, out, st, " " + cfg.role_name(i))
    else:
        preview(param, spec, cfg, out, st)
    text = json.dumps(spec) if isinstance(spec, list) else str(spec)
    cmd = f"python3 -m beergame --set {shlex.quote(f'{param}={text}')}"
    out("")
    out("  The schedule as text:   " + st.fg(text, ACCENT))
    out("  To run it later:        " + st.fg(cmd, ACCENT))
    res = Built((spec, cmd))
    if offer_run:
        res.run_now = _ask(inp, "run it now and compare with the baseline? (y/N)", "n").lower().startswith("y")
    out("")
    out(st.dim("  A config file is a small JSON file that stores your policy, so a run can be repeated exactly with --config FILE,"))
    out(st.dim("  edited by hand, or shared. You do not need one for a single run."))
    path = config_path or _ask(inp, "save into a config file? path (Enter to skip)")
    if path:
        data = json.load(open(path)) if os.path.exists(path) else {}
        data.setdefault("policy", {})[param] = spec
        json.dump(data, open(path, "w"), indent=2)
        out(st.dim(f"  saved {param} into {path}.  Use it with:  python3 -m beergame --config {path}"))
    return res
