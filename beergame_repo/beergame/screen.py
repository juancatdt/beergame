"""Results screen: colored, columnar text. Pure functions returning strings; no printing, no files."""
import datetime
from . import FIELD_SOURCES, mit_baseline, play, EchelonTower, decentralized_team
from .ui import *
from .teams import teams

W = 100
COMBOS = [(inv, integer) for inv in (4.0, 12.0) for integer in (False, True)]


def _dl(x):
    return f"{x}" if isinstance(x, (int, float)) else "/".join(str(u) for u in x)


def _short(k, val):
    if k == "demand":
        d = list(val); steps = [(d[0], 1)]
        for x in d[1:]:
            steps.append((x, 1)) if x != steps[-1][0] else steps.__setitem__(-1, (x, steps[-1][1] + 1))
        return ", ".join(f"{x:g}×{n}" for x, n in steps) if len(steps) <= 3 else f"{len(d)} weeks, varies"
    if k in ("holding_cost", "backlog_cost", "budget"):
        if val is None: return "none"
        return f"{val[0]:g} each" if len(set(val)) == 1 else "/".join(f"{x:g}" for x in val)
    if k == "production_delay": return "= ship" if val is None else str(val)
    if k == "names": return "default" if val is None else "custom"
    if k in ("order_delay", "ship_delay"): return _dl(val)
    if isinstance(val, float): return f"{val:g}"
    return str(val)


def factory_orders(traj):
    return [w.orders[-1] for w in traj.weeks]


ORACLE_NAME = "oracle, whole demand path known"


SCENARIO_PREFIX = "scenario"


def scenario_team(cfg, spec):
    """(name, factory) of the scenario planner described by spec: belief text, paths, weeks, commit, model, noise, base, seed."""
    from .scenario import Belief, ScenarioPlanner
    b = Belief.parse(spec["belief"], spec["model"], spec["noise"])
    return f"scenario, belief {b.label()}", lambda c: [ScenarioPlanner(b, spec["paths"], spec["weeks"], spec["commit"], spec["seed"], truth=c.demand, base=spec["base"], n_stages=c.n_stages)]


def run_all(cfg=None, mode="both", oracle=False, scenario=None):
    """-> (cfg, trajs by team name, sensitivity grid). cfg defaults to mit_baseline(). mode: both | local | orchestrator."""
    cfg = cfg or mit_baseline()
    mk = dict(teams(cfg, mode))
    trajs = {n: play(cfg, m()) for n, m in mk.items()}
    sname = None
    if scenario and mode != "local":
        sname, sfac = scenario_team(cfg, scenario)
        trajs[sname] = play(cfg, sfac(cfg))
    if oracle:
        from .oracle import solve
        trajs[ORACLE_NAME] = solve(cfg).trajectory
    grid = {}
    for n in trajs:
        row = []
        for inv, integer in COMBOS:
            c = cfg.with_(init_inventory=inv, integer_orders=integer)
            row.append(solve(c).cost if n == ORACLE_NAME else play(c, sfac(c) if n == sname else teams(c, mode)[n]()).total_cost)
        grid[n] = row
    return cfg, trajs, grid


_LETTERS = {
    "B": ["██████╗ ", "██╔══██╗", "██████╔╝", "██╔══██╗", "██████╔╝", "╚═════╝ "],
    "E": ["███████╗", "██╔════╝", "█████╗  ", "██╔══╝  ", "███████╗", "╚══════╝"],
    "R": ["██████╗ ", "██╔══██╗", "██████╔╝", "██╔══██╗", "██║  ██║", "╚═╝  ╚═╝"],
    "G": [" ██████╗ ", "██╔════╝ ", "██║  ███╗", "██║   ██║", "╚██████╔╝", " ╚═════╝ "],
    "A": [" █████╗ ", "██╔══██╗", "███████║", "██╔══██║", "██║  ██║", "╚═╝  ╚═╝"],
    "M": ["███╗   ███╗", "████╗ ████║", "██╔████╔██║", "██║╚██╔╝██║", "██║ ╚═╝ ██║", "╚═╝     ╚═╝"],
}
_GRADIENT = [153, 111, 111, 111, 68, 68]          # one soft blue, a touch lighter on top, darker at the base
_SHADOW = 239


def title_art(st, width=W):
    """The big BEER GAME title; falls back to one bold line in a narrow terminal."""
    words = ["BEER", "GAME"]
    rows = ["   ".join("".join(_LETTERS[ch][r] for ch in w) for w in words) for r in range(6)]
    if max(len(r) for r in rows) + 2 > width:
        return [st.fg("BEER GAME", ACCENT, True)]
    out = []
    for r, line in enumerate(rows):
        out.append("  " + "".join(st.fg(ch, _GRADIENT[r], True) if ch == "█" else (st.fg(ch, _SHADOW) if ch != " " else ch) for ch in line))
    return out


def render(st=None, now=None, extra=None, data=None, changed=(), with_next=True, mode="both", demand_gen=None):
    st = st or auto_style()
    cfg, trajs, grid = data or run_all()
    L = []
    P = L.append
    now = now or datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    unconf = [k for k, v in FIELD_SOURCES.items() if "UNCONFIRMED" in v]
    conv = [k for k, v in FIELD_SOURCES.items() if v.startswith("convention")]
    import shutil
    cols = shutil.get_terminal_size((W, 24)).columns if st.on else W
    L += [""] + title_art(st, cols)
    P("")
    P("  " + st.fg("mit_baseline", TEXT, True) + st.dim(f"  ·  {now}"))
    P(st.dim(f"  {cfg.n_stages} stages · T={cfg.horizon} · holding {cfg.h(0):g} · backlog {cfg.b(0):g} · "
             f"delays order {_dl(cfg.order_delay)} / ship {_dl(cfg.ship_delay)} · stock {cfg.init_inventory:g} · "
             f"{'whole' if cfg.integer_orders else 'real'} orders"))
    if mode != "both":
        P(st.fg(f"  mode: {mode} only", WARN) + st.dim("   (--mode both shows everything)"))
    P("")
    P(rule("RESULTS", W, st))
    import math
    costs = [t.total_cost for n, t in trajs.items() if n != ORACLE_NAME]
    lo, hi = min(costs), max(costs)
    SEP = st.fg(" │ ", BORDER)
    def head(a, b, c, d, bold):
        f = st.dim
        return "  " + pad("", 25) + SEP + pad(f(a), 19) + SEP + pad(f(b), 7, ">") + SEP + f(c)
    P(head("TOTAL COST", "PEAK", "BULLWHIP RATIO  (orders ÷ demand)", "", True))
    P("  " + pad("", 25) + SEP + pad("", 19) + SEP + pad(st.dim("backlog"), 7, ">") + SEP +
      "".join(pad(st.bold(c), 9, ">") for c in ["retail", "whole.", "distr.", "factory"]))
    P("  " + st.fg("─" * 26 + "┼" + "─" * 21 + "┼" + "─" * 9 + "┼" + "─" * 37, BORDER))
    groups = [("local", "LOCAL PLAYERS", ""), ("orchestrator", "ORCHESTRATOR", ""), ("scenario", "SCENARIO PLANNER", ""), ("oracle", "REFERENCE: ORACLE", "")]
    first = True
    for prefix, title, sub in groups:
        rows = [(n, t) for n, t in trajs.items() if n.startswith(prefix)]
        if not rows: continue
        if not first: P("  " + st.fg("┄" * 26 + "┼" + "┄" * 21 + "┼" + "┄" * 9 + "┼" + "┄" * 37, BORDER))    # dotted divider between the groups
        first = False
        P("  " + pad(st.fg(title, ACCENT, True), 25) + SEP + pad("", 19) + SEP + pad("", 7) + SEP)
        for name, t in rows:
            c = t.total_cost
            if prefix == "oracle": col, mark = MUTED, " "                       # a floor, not a competitor: no star
            elif c == hi and hi > lo: col, mark = BAD, st.fg("▲", BAD)           # most expensive: red
            elif c == lo: col, mark = GOOD, st.fg("★", GOOD)                   # cheapest: green
            else:
                k = int(6 * math.log(c / lo) / math.log(hi / lo)) if hi > lo else 0
                col, mark = HEAT_FG[min(5, k)], " "
            cost = st.fg(bar(min(1.0, c / hi), 10), col) + " " + st.fg(f"{c:7.1f}", col, True) + mark
            pb = t.peak_backlog
            pcol = HEAT_FG[min(7, level(pb, [0.5, 20, 40, 80, 160, 320, 640]))]
            row = pad("  " + name.split(", ", 1)[1], 25) + SEP + pad(cost, 19) + SEP + pad(st.fg(f"{pb:.0f}", pcol), 7, ">") + SEP
            for x in t.bullwhip():
                bc = HEAT_FG[min(7, level(x, [1.5, 5, 10, 25, 60, 200, 1000]))]
                row += pad(st.fg(f"{x:.2f}" if x < 1000 else f"{x:.0f}", bc), 9, ">")
            P("  " + row)
    P("  " + st.fg("─" * 26 + "┴" + "─" * 21 + "┴" + "─" * 9 + "┴" + "─" * 37, BORDER))
    P(st.dim("  ★ lowest cost   ▲ highest cost.  Lower is better."))
    if any(n.startswith("scenario") for n in trajs):
        P(st.dim("  The scenario planner re-plans every week from imagined demand futures; its belief sets how much it knows (--guide)."))
    if ORACLE_NAME in trajs:
        P(st.dim("  The oracle knows the whole demand path in advance: the cheapest the game can be played, a floor no policy can beat."))
    P(st.dim("  Bullwhip 1.00 = orders as steady as customer demand; larger = more amplified."))
    P("")
    # settings
    P(rule("SETTINGS", W, st))
    items = list(FIELD_SOURCES.items())
    half = (len(items) + 1) // 2

    def cell(k, v):
        if v.startswith("paper"): dot = st.fg("●", GOOD); tag = "baseline"
        elif "UNCONFIRMED" in v: dot = st.fg("●", BAD); tag = "UNCONFIRMED"
        elif v.startswith("convention"): dot = st.fg("●", WARN); tag = "assumed"
        else: dot = st.fg("●", MUTED); tag = "ours"
        val = _short(k, getattr(cfg, k))
        if k == "demand" and demand_gen and demand_gen["demand_model"] != "step":
            m = demand_gen["demand_model"]
            val = (f"noisy σ{demand_gen['demand_noise']:g} #{demand_gen['seed']}" if m == "noisy" else f"{'poisson' if m == 'poisson' else 'rnd-step'} #{demand_gen['seed']}")
        if k in changed: tag = "CHANGED"
        return f"{dot} {pad(k, 17)}{pad(val, 14)}{st.fg(tag, ACCENT, True) if tag == "CHANGED" else st.dim(tag)}"
    hdr = "  " + pad("setting", 17) + pad("value", 14) + "source"
    P(st.dim("  " + pad(hdr, 46) + " │ " + hdr))
    for i in range(half):
        a = cell(*items[i]); b = cell(*items[i + half]) if i + half < len(items) else ""
        P("  " + pad(a, 46) + st.fg(" │ ", BORDER) + b)
    P("  " + st.fg("─" * (W - 4), BORDER))
    P(st.dim("  ") + st.fg("●", GOOD) + st.dim(" published baseline   ") + st.fg("●", WARN) + st.dim(" assumed by us   ")
      + st.fg("●", BAD) + st.dim(" assumed, and it matters: unconfirmed   ") + st.fg("●", MUTED) + st.dim(" our own setting"))
    P("")
    # sensitivity
    P(rule("SENSITIVITY  total cost under two undisclosed conventions", W, st))
    import textwrap
    top_spread = max((max(r) / min(r) for n, r in grid.items() if n != ORACLE_NAME), default=1.0)
    spread_note = f" (×{top_spread:.1f} here)" if top_spread >= 1.5 else ""
    para = ("The published setup leaves some things open (the starting stock, and whether orders are whole cases), so we had to pick values. "
            "The table below reruns each team under the alternatives. If the cost barely moves (×1.0), the choice does not matter; "
            f"if it jumps{spread_note}, the result depends on a number nobody published.")
    head = st.fg("●", WARN) + " " + st.fg(f"{len(conv)} of {len(FIELD_SOURCES)} settings are conventions, "
                                         f"{len(unconf)} unconfirmed against the baseline", WARN, True)
    L += ["  " + x for x in box([head, ""] + [st.dim(x) for x in textwrap.wrap(para, W - 8)], W - 2, st, color=WARN, dashed=True)]
    P(st.dim(pad("", 28) + "".join(pad(f"stock {int(i)}", 11, "^") for i, g in COMBOS) + pad("spread", 9, ">")))
    P(st.dim(pad("", 28) + "".join(pad("int" if g else "real", 11, "^") for i, g in COMBOS) + pad("max/min", 9, ">")))
    for name, row in grid.items():
        mn = min(row); cells = ""
        for x in row:
            lv = level(x / mn, [1.02, 1.1, 1.25, 1.5, 2, 3, 4, 6])
            cells += " " + st.bg(pad(f"{x:.1f}", 9, "^"), HEAT_BG[lv], HEAT_BG_TEXT[lv]) + " "
        sp = max(row) / mn
        P("  " + pad(name, 26) + cells + pad(st.fg(f"×{sp:.1f}", HEAT_FG[min(7, level(sp, [1.02, 1.1, 1.25, 1.5, 2, 3, 4]))]), 9, ">"))
    P("  " + st.fg("─" * (W - 4), BORDER))
    P(st.dim("  Cell shade = cost relative to that row's cheapest setting. ×1.0 means the convention does not matter."))
    P("")
    if extra: L += extra; P("")
    if with_next: L += next_section(st)
    return "\n".join(L)


def next_section(st):
    L = [rule("NEXT", W, st)]
    for flag, text in [("--save", "keep this run in runs/<date>_<hash>/  (config.json, weeks.csv, summary.json)"),
                       ("--report", "write report.html for this run (also saves it)"),
                       ("--policies", "choose your own policy"),
                       ("--mode", "play only the local players or only the orchestrator"),
                       ("--sweep", "run many games over a range of settings, then compare and query"),
                       ("--guide", "what this is, what it does and does not do, every setting")]:
        L.append("  " + st.fg(pad(flag, 16), ACCENT, True) + st.dim(text))
    L.append(st.dim("  Nothing is written unless you ask."))
    return L


LOCAL_KEYS = ("beta", "alpha", "theta_local")
TOWER_KEYS = ("gamma", "theta_orchestrator", "safety_weeks")
_SHORT = {"theta_local": "theta", "theta_orchestrator": "theta"}


def _parse_raw(txt):
    import json
    try: return json.loads(txt)
    except json.JSONDecodeError: return txt


def ask_spec(st, name, cfg, per_role_ok=True):
    """Ask for a parameter: a number, or a schedule (steps:0:0.34,8:1 ...), validated; Enter keeps the baseline."""
    from . import schedules
    base = 1.0
    while True:
        try: raw = input("  " + st.fg("?", ACCENT, True) + " " + st.fg(pad(name, 6), ACCENT, True) + f"[{base:g}]  number or schedule: ").strip()
        except EOFError: return base
        if raw == "" or raw.lower() in ("reset", "baseline"): return base
        spec = _parse_raw(raw)
        try:
            schedules.resolve(name, spec, cfg.n_stages, cfg.horizon, cfg.demand, per_role_allowed=per_role_ok)
            return spec
        except schedules.ScheduleError as e:
            print(st.fg(f"    {e}", WARN)); print(st.dim("    e.g. 0.5   or   steps:0:0.34,8:1   (python3 -m beergame --schedule-builder " + name + " helps)"))


def confirm_choices(st):
    """After both answers: Enter goes on, r starts over."""
    try: return input("\n  Press Enter to compare, or type r to choose again: ").strip().lower() != "r"
    except EOFError: return True


def policy_runs(cfg, pol, groups=("local", "tower")):
    """[(label, 'baseline'|'yours', trajectory)]: each group of your parameters next to its own baseline.
    pol: resolved parameters (numbers, per-week tuples, PerRole). local = beta/alpha/theta_local, tower = gamma/theta_orchestrator."""
    from .schedules import PerRole
    n, out = cfg.n_stages, []
    if "local" in groups:
        mine = {_SHORT.get(k, k): pol[k] for k in LOCAL_KEYS if k in pol}
        lab = ", ".join(f"{k}={_lab(v)}" for k, v in mine.items()) or "beta=1"
        out += [("local, baseline (beta=1)", "baseline", play(cfg, decentralized_team(cfg))),
                (f"local, {lab}", "yours", play(cfg, decentralized_team(cfg, **mine)))]
    if "tower" in groups:
        mine = {_SHORT.get(k, k): pol[k] for k in TOWER_KEYS if k in pol and not isinstance(pol[k], PerRole)}
        lab = ", ".join(f"{k}={_lab(v)}" for k, v in mine.items()) or "gamma=1"
        out += [("orchestrator, baseline (gamma=1)", "baseline", play(cfg, [EchelonTower(n)])),
                (f"orchestrator, {lab}", "yours", play(cfg, [EchelonTower(n, **mine)]))]
    return out


def _lab(v):
    """Short form for table labels: 0.5, or 'schedule 0.34-1'."""
    from .schedules import PerRole
    if isinstance(v, PerRole): return "[" + ",".join(_lab(x) for x in v) + "]"
    if isinstance(v, (int, float)): return f"{v:g}"
    return f"schedule {min(v):.3g}-{max(v):.3g}"


def _fmt(v):
    from .schedules import PerRole
    if isinstance(v, PerRole): return "[" + ",".join(_fmt(x) for x in v) + "]"
    if isinstance(v, (int, float)): return f"{v:g}"
    from .schedules import runs_of
    return runs_of(v)


def policies_intro(st, groups=("local", "tower")):
    """The input section. Nothing here is required: Enter keeps the baseline."""
    A = lambda x: st.fg(x, ACCENT, True)
    first = "beta" if "local" in groups else "gamma"
    return [rule("POLICIES", W, st), "",
            "  Choose a value for each parameter. Press Enter to keep the baseline.",
            "",
            *(["  " + A(pad("beta", 8)) + pad("Local players: how much of the orders already on their way they count", 74) + st.dim("baseline 1")] if "local" in groups else []),
            *(["  " + A(pad("gamma", 8)) + pad("Orchestrator: how fast it closes its gap to the target stock", 74) + st.dim("baseline 1")] if "tower" in groups else []),
            "",
            "  You can type:",
            "    " + A(pad("a number", 14)) + pad("0.5", 22) + st.dim("the same value in every week"),
            "    " + A(pad("a schedule", 14)) + pad("steps:0:0.34,8:1", 22) + st.dim("a value that changes during the game"),
            "",
            *["  " + x for x in box([st.fg("How to read a schedule", WARN, True), "",
                "steps: is followed by pairs  WEEK:VALUE.  Each pair means \"from this week on, use this value\".",
                "",
                "  steps:0:0.34,8:1   =   0:0.34   from week 0, use 0.34",
                "                          8:1      from week 8, use 1",
                "",
                f"So {first} is 0.34 for the first 8 weeks and 1 from then on.",
                "Typed weeks count from 0 (week 0 is the first week); the tables below count from 1.",
                "",
                "Other kinds:  ramp:0.5,1  moves in a straight line from 0.5 to 1 over the game;",
                "              weekly:1,1,0.5,...  gives one value for every week."], W - 2, st, color=WARN, dashed=True)],
            "",
            f"  Not sure? --schedule-builder {first} walks you through it and prints the command.",
            ""]


_NICE = {"beta": "beta", "alpha": "alpha", "gamma": "gamma", "safety_weeks": "safety weeks", "theta_local": "theta (local)", "theta_orchestrator": "theta (orchestrator)"}


def choices_lines(st, pol, groups=("local", "tower")):
    """Echo what was chosen, and how to choose again."""
    keys = (["beta"] if "local" in groups else []) + (["gamma"] if "tower" in groups else [])
    keys += [k for k in ("alpha", "theta_local", "theta_orchestrator", "safety_weeks") if k in pol
             and ((k in LOCAL_KEYS and "local" in groups) or (k in TOWER_KEYS and "tower" in groups))]
    L = [st.fg("  You chose", TEXT, True)]
    for k in keys:
        v = pol.get(k, 1.0 if k in ("beta", "alpha", "gamma") else 0.3)
        base = 0.3 if k.startswith("theta") else 1.0
        L.append("    " + st.fg(pad(_NICE[k], 22), ACCENT, True) + _fmt(v) + ("   (baseline)" if v == base else ""))
    L.append(st.dim("  To choose again: run --policies, or pass the values directly, e.g. --beta 0.5 --gamma 0.7"))
    return L + [""]


def schedule_section(st, cfg, pol):
    """The weekly values of every parameter that is not a plain constant. [] when there is nothing to show."""
    from .schedules import PerRole, runs_of
    rows = []
    for k, v in pol.items():
        items = list(enumerate(v)) if isinstance(v, PerRole) else [(None, v)]
        for i, x in items:
            if isinstance(x, (int, float)): continue
            rows.append((k, None if i is None else cfg.role_name(i), x))
    if not rows: return []
    L = [rule("SCHEDULES  your parameters, week by week", W, st),
         st.dim("  The exact value each parameter takes in each week of the game (weeks counted from 1)."), ""]
    for k, who, x in rows:
        lines = [st.fg(k, ACCENT, True) + (" " + who if who else "") + st.dim("   " + runs_of(x)), ""] + table_lines(st, x, W - 8)
        L += ["  " + l for l in box(lines, W - 2, st)] + [""]
    return L


def table_lines(st, x, inner):
    """Week / value rows, ten weeks per block, blocks divided by a gray dashed line."""
    out = []
    for c in range(0, len(x), 10):
        if c: out.append(st.fg("┄" * (inner - 2), BORDER))
        wk = range(c, min(c + 10, len(x)))
        out.append(st.dim(pad("week", 7) + "".join(pad(str(t + 1), 7, ">") for t in wk)))
        out.append(pad("value", 7) + "".join(pad(f"{x[t]:.3g}", 7, ">") for t in wk))
    return out


STERMAN = "Sterman (1989), Management Science 35(3), 321-339."
STERMAN_URL = "https://doi.org/10.1287/mnsc.35.3.321"
_BOX = {
    "beta": ("Local players", "Supply line weight (beta)",
             ["How much of the orders already placed but not yet arrived a player counts when deciding.",
              "beta = 1 counts all of it: the player does not re-order what is already on its way.",
              "beta < 1 partly ignores it, so the player over-orders and the bullwhip grows.",
              "Baseline: beta = 1.",
              "", "Reference", STERMAN, STERMAN_URL]),
    "gamma": ("Orchestrator", "Adjustment speed (gamma)",
              ["The share of the gap to the target stock position that the orchestrator closes each week.",
               "gamma = 1 closes all of it at once (order-up-to).",
               "gamma < 1 closes it gradually, which smooths orders.",
               "gamma > 1 overshoots.",
               "This constant is our own, not a published parameter.",
               "Baseline: gamma = 1. 'Baseline' is a reference point, the neat value, not a good one: with this fixed demand",
               "the cost keeps falling as gamma drops. Whether that holds with random demand: --set demand_model=noisy --sweep seed=1:30:1.",
               "", "Related reading",
               "Disney & Towill (2003), Omega 31(3), 157-167. Their APIOBPCS ordering rules also correct only a fraction of the stock gap each period.",
               "https://doi.org/10.1016/S0305-0483(03)00028-8"]),
    "theta_local": ("Local players", "Forecast smoothing (theta, local)",
              ["The weight of this week's demand in the forecast: forecast = theta * demand + (1 - theta) * old forecast.",
               "A high theta reacts fast and chases noise. A low theta is smooth and slow to notice a step.",
               "Baseline: theta = 0.3 (our default).",
               "", "Reference", STERMAN, STERMAN_URL]),
    "theta_orchestrator": ("Orchestrator", "Forecast smoothing (theta, orchestrator)",
              ["The weight of this week's demand in the forecast: forecast = theta * demand + (1 - theta) * old forecast.",
               "A high theta reacts fast and chases noise. A low theta is smooth and slow to notice a step.",
               "Baseline: theta = 0.3 (our default).",
               "", "Reference", STERMAN, STERMAN_URL]),
    "safety_weeks": ("Orchestrator", "Safety stock (safety_weeks)",
              ["Extra weeks of forecast demand the orchestrator wants on hand beyond the lead time.",
               "0 means the target covers exactly the lead time: no cushion for a surprise.",
               "Each extra week adds a week of forecast demand to the target stock position.",
               "This constant is our own. Baseline: 0.",
               ]),
    "alpha": ("Local players", "Stock adjustment (alpha)",
              ["The share of the gap between the desired and the actual stock position that a player corrects each week.",
               "alpha = 1 corrects all of it at once; smaller values correct gradually.",
               "Baseline: alpha = 1 (our default).",
               "", "Reference", STERMAN, STERMAN_URL]),
}


def _wrapped(lines, st, width):
    """Wrap each line, no indentation. Everything from a 'Reference' / 'Related reading' label on is dim."""
    import textwrap
    out, dim = [], False
    for l in lines:
        if l.startswith(("Reference", "Related")): dim = True
        for piece in (textwrap.wrap(l, width, break_long_words=False, break_on_hyphens=False) or [""]):
            out.append(st.dim(piece) if dim or l.startswith("Baseline") else piece)
    return out


def policy_section(st, runs, pol=None, cfg=None, groups=("local", "tower")):
    pol = pol or {}
    names = (["beta"] if "local" in groups else []) + (["gamma"] if "tower" in groups else [])
    names += [k for k in ("alpha", "theta_local", "theta_orchestrator", "safety_weeks") if k in pol
              and ((k in LOCAL_KEYS and "local" in groups) or (k in TOWER_KEYS and "tower" in groups))]
    L = [rule("YOUR POLICY vs BASELINE", W, st), ""] + choices_lines(st, pol, groups)
    for k in names:
        h, sub, lines = _BOX[k]
        body = _wrapped(lines, st, W - 6)
        L += box([st.fg(h, ACCENT, True) + st.dim("  ·  ") + st.fg(sub, TEXT, True), ""] + body, W, st)
    if pol and cfg: L += [""] + schedule_section(st, cfg, pol)
    PRE = {"local": "local", "tower": "orchestrator"}
    base = {g: next(t.total_cost for n, w, t in runs if n.startswith(PRE[g]) and w == "baseline") for g in PRE if any(n.startswith(PRE[g]) for n, _, _ in runs)}
    L.append("")
    L.append(st.dim(pad("", 4) + pad("policy", 40) + pad("", 4) + pad("cost", 10, ">") + pad("vs baseline", 14, ">") + pad("peak bl", 9, ">") + pad("factory bullwhip", 18, ">")))
    L.append("  " + st.fg("─" * (W - 4), BORDER))
    for name, who, t in runs:
        key = "local" if name.startswith("local") else "tower"
        d = t.total_cost / base[key] - 1
        dtxt = "baseline" if who == "baseline" else f"{d:+.0%}"
        col = MUTED if who == "baseline" else HEAT_FG[0] if d < -0.02 else HEAT_FG[5] if d > 0.02 else TEXT
        L.append("    " + pad(name[:40], 40) + pad(st.fg("●", ACCENT) if who == "yours" else st.dim("○"), 4)
                 + pad(f"{t.total_cost:.1f}", 10, ">") + pad(st.fg(dtxt, col, who == "yours"), 14, ">")
                 + pad(f"{t.peak_backlog:.0f}", 9, ">") + pad(f"{t.bullwhip()[-1]:.2f}", 18, ">"))
    L.append("  " + st.fg("─" * (W - 4), BORDER))
    L.append(st.dim("    Each of your policies is compared with its own baseline."))
    L.append(st.dim("    Lower cost is better. Same rules, same demand, same starting conventions for every row."))
    return L
