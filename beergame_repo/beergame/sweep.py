"""Sweeps: play a grid of games over settings and policy parameters, show the results as a table, compare the
effect of one setting, and ask questions of the results with SQL.

    --sweep horizon=10:100:10 --sweep integer_orders=true,false        # a range a:b:step, or a list
    --compare integer_orders                                           # when does that setting matter most?
    --sql "SELECT horizon, team, AVG(cost) FROM results GROUP BY 1, 2"

Dependency-free: results live in an in-memory sqlite3 table; --save writes it (and a CSV) to runs/sweeps/.
Every game is deterministic, so a sweep is exactly repeatable. Random demand is not part of this yet."""
from __future__ import annotations

import csv, datetime, glob, hashlib, itertools, json, os, sqlite3, statistics, time

from . import EchelonTower, decentralized_team, play, settings
from .runs import code_hash
from .settings import CONFIG_KEYS, DEMAND_KEYS, POLICY_INPUT_KEYS, SettingsError
from .ui import ACCENT, BAD, BORDER, GOOD, HEAT_BG, HEAT_BG_TEXT, HEAT_FG, MUTED, TEXT, WARN, box, level, pad, rule

W = 100
NOT_SWEEPABLE = {"demand": "give the demand with --set demand=step:4,8,4 instead",
                 "names": "stage names do not change a result"}
POLICY_DEFAULTS = {"beta": 1.0, "alpha": 1.0, "theta_local": 0.3, "gamma": 1.0, "theta_orchestrator": 0.3, "safety_weeks": 0.0}
LOCAL_COLS, TOWER_COLS = ("beta", "alpha", "theta_local"), ("gamma", "theta_orchestrator", "safety_weeks")
SETTING_COLS = ["n_stages", "horizon", "order_delay", "ship_delay", "production_delay", "holding_cost", "backlog_cost",
                "init_inventory", "init_flow", "integer_orders", "info_delay", "budget"]
GEN_COLS = ["demand_model", "demand_noise", "seed"]            # how the demand path was generated (not part of GameConfig)
RESULT_COLS = ["cost", "holding_part", "backlog_part", "peak_backlog", "service_level", "bw_first", "bw_last"]
COLUMNS = ["run_id", "team"] + SETTING_COLS + GEN_COLS + list(POLICY_DEFAULTS) + RESULT_COLS
TEAMS = {"both": ("local", "orchestrator"), "local": ("local",), "orchestrator": ("orchestrator",)}


# ---------------------------------------------------------------- parsing
def _val(txt):
    try: return json.loads(txt)
    except json.JSONDecodeError: return txt


def _range(spec):
    a, b, step = (float(x) for x in spec.split(":"))
    if step <= 0 or b < a: raise SettingsError(f"range '{spec}' needs a <= b and a positive step, e.g. 10:100:10")
    n = int(round((b - a) / step)) + 1
    vals = [round(a + i * step, 10) for i in range(n)]
    whole = all(float(x).is_integer() for x in (a, b, step))
    return [int(v) if whole else v for v in vals]


def parse_sweep(items):
    """['horizon=10:100:10', 'integer_orders=true,false'] -> [('horizon', [10, 20, ...]), ('integer_orders', [True, False])]"""
    out, seen = [], set()
    for it in items or []:
        if "=" not in it: raise SettingsError(f"--sweep expects key=values, got '{it}'")
        k, spec = (x.strip() for x in it.split("=", 1))
        if k not in CONFIG_KEYS and k not in POLICY_INPUT_KEYS and k not in DEMAND_KEYS:
            raise SettingsError(f"unknown setting '{k}' in --sweep. Valid: {', '.join(CONFIG_KEYS + DEMAND_KEYS + POLICY_INPUT_KEYS)}")
        if k in NOT_SWEEPABLE: raise SettingsError(f"cannot sweep {k}: {NOT_SWEEPABLE[k]}")
        if k in seen: raise SettingsError(f"{k} appears twice in --sweep")
        seen.add(k)
        parts = spec.split(":")
        try: numeric = len(parts) == 3 and all(float(p) is not None for p in parts)
        except ValueError: numeric = False
        vals = _range(spec) if numeric else [_val(t.strip()) for t in spec.split(",") if t.strip() != ""]
        if not vals: raise SettingsError(f"--sweep {k} has no values")
        out.append((k, vals))
    return out


def games_count(sweeps, mode):
    n = 1
    for _, v in sweeps: n *= len(v)
    return n * len(TEAMS[mode])


# ---------------------------------------------------------------- running
def _cell(v):
    if v is None or isinstance(v, (int, float, str)): return int(v) if isinstance(v, bool) else v
    v = list(v)
    return v[0] if len(set(v)) == 1 else json.dumps(v)


def oracle_solve(cfg):
    from .oracle import solve
    return solve(cfg)


def _team(cfg, pol, name):
    if name == "local":
        p = {"beta": pol.get("beta", 1.0), "alpha": pol.get("alpha", 1.0), "theta": pol.get("theta_local", 0.3)}
        return decentralized_team(cfg, **p)
    return [EchelonTower(cfg.n_stages, gamma=pol.get("gamma", 1.0), theta=pol.get("theta_orchestrator", 0.3), safety_weeks=pol.get("safety_weeks", 0.0))]


def service_level(traj):
    """Share of weeks in which the retailer (stage 0) ends the week with no backlog: 1.0 = every customer order filled on time."""
    wk = traj.weeks
    return round(sum(1 for w in wk if w.backlog[0] <= 1e-9) / len(wk), 4) if wk else None


def cost_split(cfg, traj):
    """Total cost split into what was paid for stock held and for backlog (they add up to cost)."""
    h = sum(sum(c * i for c, i in zip(cfg.holding_cost, w.inventory)) for w in traj.weeks)
    b = sum(sum(c * x for c, x in zip(cfg.backlog_cost, w.backlog)) for w in traj.weeks)
    return h, b


def run_grid(sweeps, base_sets=(), config=None, mode="both", oracle=False):
    keys = [k for k, _ in sweeps]
    rows = []
    for i, combo in enumerate(itertools.product(*[v for _, v in sweeps])):
        sets = list(base_sets) + [f"{k}={json.dumps(v)}" for k, v in zip(keys, combo)]
        res = settings.resolve(config, sets)
        cfg, pol, gen = res.cfg, res.policy, res.demand_gen
        if "seed" in keys and gen["demand_model"] == "step":
            raise SettingsError("seed has no effect while demand_model is 'step' (fixed demand). Add  --set demand_model=noisy  (or poisson, random_step).")
        for team in list(TEAMS[mode]) + (["oracle"] if oracle else []):
            traj = oracle_solve(cfg).trajectory if team == "oracle" else play(cfg, _team(cfg, pol, team))
            mine = LOCAL_COLS if team == "local" else TOWER_COLS if team == "orchestrator" else ()
            bw = traj.bullwhip()
            row = {"run_id": i, "team": team}
            row.update({c: _cell(getattr(cfg, c)) for c in SETTING_COLS})
            random_on = gen["demand_model"] != "step"
            row.update(demand_model=gen["demand_model"], demand_noise=gen["demand_noise"] if gen["demand_model"] == "noisy" else None,
                       seed=gen["seed"] if random_on else None)
            row.update({c: (_cell(pol.get(c, POLICY_DEFAULTS[c])) if c in mine else None) for c in POLICY_DEFAULTS})
            hp, bp = cost_split(cfg, traj)
            row.update(cost=traj.total_cost, holding_part=hp, backlog_part=bp, peak_backlog=traj.peak_backlog, service_level=service_level(traj),
                       bw_first=bw[0] if bw else None, bw_last=bw[-1] if bw else None)
            rows.append(row)
    return rows


# ---------------------------------------------------------------- storage and SQL
class _Stdev:
    """stdev(x): sample standard deviation, for SQL (sqlite has none built in)."""
    def __init__(self): self.xs = []
    def step(self, v):
        if v is not None: self.xs.append(float(v))
    def finalize(self):
        n = len(self.xs)
        if n < 2: return None
        m = sum(self.xs) / n
        return (sum((x - m) ** 2 for x in self.xs) / (n - 1)) ** 0.5


class _Median(_Stdev):
    def finalize(self):
        s = sorted(self.xs); n = len(s)
        return None if n == 0 else (s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2)


def _register(db):
    db.create_aggregate("stdev", 1, _Stdev); db.create_aggregate("median", 1, _Median)
    return db


def summary_sql(keys, swept):
    """Mean and spread of cost over everything not in `keys` (normally the seeds), one row per combination of keys."""
    names = [k.strip() for k in keys.split(",") if k.strip()]
    bad = [k for k in names if k not in COLUMNS]
    if not names or bad: raise SettingsError(f"--summary takes setting names such as gamma or gamma,safety_weeks; unknown: {', '.join(bad) or '(none)'}")
    g = ", ".join(["team"] + names)
    return (f"SELECT {g}, COUNT(*) AS n, ROUND(AVG(cost),1) AS mean_cost, ROUND(stdev(cost),1) AS sd, "
            f"ROUND(MIN(cost),1) AS best, ROUND(median(cost),1) AS median, ROUND(MAX(cost),1) AS worst, "
            f"ROUND(AVG(service_level),2) AS service FROM results GROUP BY {g} ORDER BY team, mean_cost")

def build_db(rows, swept, mode, path=":memory:"):
    if path != ":memory:" and os.path.exists(path): os.remove(path)
    db = _register(sqlite3.connect(path))
    db.execute(f"CREATE TABLE results ({', '.join(COLUMNS)})")
    db.executemany(f"INSERT INTO results VALUES ({', '.join('?' * len(COLUMNS))})", [[r[c] for c in COLUMNS] for r in rows])
    db.execute("CREATE TABLE sweep_meta (key TEXT, value TEXT)")
    db.execute("INSERT INTO sweep_meta VALUES ('swept', ?)", (json.dumps(swept),))
    db.execute("INSERT INTO sweep_meta VALUES ('mode', ?)", (mode,))
    db.commit()
    return db


def load_db(folder):
    path = os.path.join(folder, "results.sqlite")
    if not os.path.exists(path): raise SettingsError(f"no results.sqlite in {folder}; was it saved with --sweep --save?")
    disk = sqlite3.connect(path); db = _register(sqlite3.connect(":memory:")); disk.backup(db); disk.close()
    return db


def rows_of(db):
    have = [r[1] for r in db.execute("PRAGMA table_info(results)")]          # sweeps saved before a column existed
    sel = ", ".join(c if c in have else f"NULL AS {c}" for c in COLUMNS)
    cur = db.execute(f"SELECT {sel} FROM results ORDER BY run_id, team")
    rows = [dict(zip(COLUMNS, r)) for r in cur]
    meta = dict(db.execute("SELECT key, value FROM sweep_meta"))
    return rows, json.loads(meta["swept"]), meta.get("mode", "both")


def save(rows, swept, mode, base_sets, config, root="runs", now=None, command=None, note=None):
    rec = json.dumps({"swept": swept, "base": list(base_sets), "config": config, "mode": mode, "code": code_hash()}, sort_keys=True)
    h = hashlib.sha256(rec.encode()).hexdigest()[:8]
    base = os.path.join(root, "sweeps")
    hit = glob.glob(os.path.join(base, f"*_{h}"))
    if hit: return hit[0], False
    folder = os.path.join(base, f"{(now or datetime.datetime.now()).strftime('%Y-%m-%d')}_{h}")
    os.makedirs(folder)
    with open(os.path.join(folder, "results.csv"), "w", newline="") as f:
        w = csv.writer(f); w.writerow(COLUMNS)
        for r in rows: w.writerow([r[c] for c in COLUMNS])
    build_db(rows, swept, mode, os.path.join(folder, "results.sqlite")).close()
    open(os.path.join(folder, "sweep.json"), "w").write(rec)
    write_notes(folder, swept, mode, command, note, now)
    return folder, True


def write_notes(folder, swept, mode, command=None, note=None, now=None):
    """A notes.md template next to the results; you fill in the interpretation by hand (or pass --note)."""
    grid = "\n".join(f"- {k}: {', '.join(str(x) for x in v)}" for k, v in swept)
    text = f"""# Sweep notes

Saved: {(now or datetime.datetime.now()).strftime('%Y-%m-%d %H:%M')}   ·   mode: {mode}   ·   code: {code_hash()}

## Question
{note or '(one line: what was this sweep meant to find out?)'}

## Command
    {command or '(not recorded)'}

## Grid
{grid}

## Result
(the winner, and anything that looked odd)

## Conjectures and open questions
-

## Status
exploratory   (change to: used in a post / superseded by <folder>)
"""
    open(os.path.join(folder, "notes.md"), "w").write(text)


def run_sql(db, text):
    if not text.strip().lower().startswith(("select", "with")): raise SettingsError("--sql accepts a single SELECT query")
    try:
        cur = db.execute(text)
        return [d[0] for d in cur.description], cur.fetchall()
    except sqlite3.Error as e:
        raise SettingsError(f"SQL error: {e}. Table: results({', '.join(COLUMNS)})")


# ---------------------------------------------------------------- display
def _show(key, v):
    """Display value of a setting: whole-number orders are stored as 1/0 but read as true/false."""
    if key == "integer_orders" and v in (0, 1): return "true" if v else "false"
    return _fmt(v)


def _fmt(v):
    if v is None: return "-"
    if isinstance(v, bool): return str(v).lower()
    if isinstance(v, float): return f"{v:.1f}" if abs(v) >= 100 else f"{v:.4g}"
    return str(v)


def _heat(st, text, ratio, w):
    lv = level(ratio, [1.02, 1.1, 1.25, 1.5, 2, 3, 4, 6])
    return st.bg(pad(text, w, "^"), HEAT_BG[lv], HEAT_BG_TEXT[lv])


def results_table(st, rows, swept, mode, top, seconds=None):
    keys = [k for k, _ in swept]
    teams = TEAMS[mode]
    by_run = {}
    for r in rows: by_run.setdefault(r["run_id"], {})[r["team"]] = r
    runs = [by_run[i] for i in sorted(by_run)]
    combos = [{k: next(iter(g.values()))[k] if k in SETTING_COLS else next((x[k] for x in g.values() if x.get(k) is not None), None)
               for k in keys} for g in runs]
    L = [rule("SWEEP  " + " × ".join(f"{k} ({len(v)})" for k, v in swept), W, st), ""]
    n_games = len(rows)
    L.append(st.dim(f"  {len(runs)} combinations × {len(teams)} team(s) = {n_games} games"
                    + (f", {seconds:.1f} s" if seconds is not None else "") + f"   ·   mode {mode}"))
    L.append(st.dim("  Total cost over the whole game. Shade = cost relative to the cheapest row of that team (×1.0 = cheapest)."))
    L.append("")
    kw = [max(12, len(k) + 2) for k in keys]
    L.append(st.dim("  " + "".join(pad(k, w) for k, w in zip(keys, kw)) + "".join(pad(t, 14, "^") for t in teams)))
    L.append("  " + st.fg("─" * (W - 4), BORDER))
    mins = {t: min(g[t]["cost"] for g in runs if t in g) for t in teams}
    shown = runs if top <= 0 or len(runs) <= top else runs[:top]
    for g, c in zip(shown, combos):
        L.append("  " + "".join(pad(_show(k, c[k]), w) for k, w in zip(keys, kw)) + "".join(
            _heat(st, f"{g[t]['cost']:.1f}", g[t]["cost"] / mins[t] if mins[t] > 0 else 1.0, 12) + "  " for t in teams))
    if len(shown) < len(runs):
        L.append(st.dim(f"  … {len(runs) - len(shown)} more combinations (--top 0 shows all, --save keeps them, --sql asks questions)"))
    L.append("  " + st.fg("─" * (W - 4), BORDER))
    for t in teams:
        cs = sorted(((g[t]["cost"], i) for i, g in enumerate(runs)))
        lo, hi = cs[0], cs[-1]
        mine = [k for k in keys if runs[0][t].get(k) is not None]            # only settings this team actually uses
        d = lambda i: ", ".join(f"{k}={_show(k, combos[i][k])}" for k in mine)
        L.append("  " + st.fg(pad(t, 14), ACCENT, True) + st.fg("cheapest ", GOOD) + f"{lo[0]:.1f}" + st.dim(f"  ({d(lo[1])})"))
        L.append("  " + " " * 14 + st.fg("costliest ", BAD) + f"{hi[0]:.1f}" + st.dim(f"  ({d(hi[1])})"))
    return L + [""]


def compare(rows, swept, key):
    """Paired gaps: for every combination of the OTHER swept settings, how far apart are the costs at the values of KEY?"""
    keys = [k for k, _ in swept]
    if key not in keys: raise SettingsError(f"--compare {key}: {key} is not one of the swept settings ({', '.join(keys)})")
    values = next(v for k, v in swept if k == key)
    if len(values) < 2: raise SettingsError(f"--compare {key}: it needs at least two values in the sweep")
    others = [k for k in keys if k != key]
    groups = {}
    for r in rows:
        if r.get(key) is None: continue                                  # a parameter that team does not use
        groups.setdefault((r["team"],) + tuple(r.get(o) for o in others), {})[r[key]] = r["cost"]
    out = []
    for g, costs in groups.items():
        if len(costs) < 2: continue
        lo, hi = min(costs.values()), max(costs.values())
        cheaper = min(costs, key=costs.get)
        out.append({"team": g[0], "others": dict(zip(others, g[1:])), "costs": costs, "gap": hi - lo,
                    "rel": (hi / lo - 1) if lo > 0 else 0.0, "cheaper": cheaper})
    return values, others, sorted(out, key=lambda x: -x["rel"])


def marginals(pairs, others):
    """For each other swept setting and value: mean and max relative gap, per team."""
    out = []
    for o in others:
        for team in sorted({p["team"] for p in pairs}):
            vals = {}
            for p in pairs:
                if p["team"] == team: vals.setdefault(p["others"][o], []).append(p["rel"])
            if len(vals) < 2: continue
            for v, rel in vals.items(): out.append((team, o, v, statistics.mean(rel), max(rel), len(rel)))
    return out


def _pct(st, x, w=9):
    c = HEAT_FG[min(7, level(x, [0.005, 0.02, 0.05, 0.1, 0.25, 0.5, 1.0]))]
    return st.fg(pad(f"{x * 100:.1f}%", w, ">"), c, True)


def compare_view(st, rows, swept, key, top):
    values, others, pairs = compare(rows, swept, key)
    L = [rule(f"COMPARE  {key} = " + " vs ".join(_show(key, v) for v in values), W, st), ""]
    L += [st.dim(f"  For every combination of the other swept settings, the cost under each value of {key}, and the gap between them."),
          st.dim("  Gap % = most expensive / cheapest - 1. The rows with the largest gap come first."), ""]
    if not pairs:
        return L + ["  Nothing to compare: no team uses this setting in the sweep.", ""]
    ow = [max(10, len(o) + 2) for o in others]
    many = len(values) > 3                                              # compact header: the values only, the name above them
    cw = 9 if many else max(14, len(key) + 8)
    lead = pad("team", 14) + "".join(pad(o, w) for o, w in zip(others, ow))
    if many: L.append(st.dim("  " + pad("", len(lead)) + f"cost for each {key} →"))
    head = "  " + lead + "".join(pad(_show(key, v) if many else f"{key}={_show(key, v)}", cw, ">") for v in values) + pad("gap", 10, ">") + pad("gap %", 9, ">") + "  cheaper"
    L += [st.dim(head), "  " + st.fg("─" * (W - 4), BORDER)]
    shown = pairs if top <= 0 else pairs[:top]
    for p in shown:
        L.append("  " + pad(p["team"], 14) + "".join(pad(_show(o, p["others"][o]), w) for o, w in zip(others, ow))
                 + "".join(pad(_fmt(p["costs"].get(v)), cw, ">") for v in values) + pad(f"{p['gap']:.1f}", 10, ">") + _pct(st, p["rel"]) + "  " + _show(key, p["cheaper"]))
    if len(shown) < len(pairs): L.append(st.dim(f"  … {len(pairs) - len(shown)} more (--top 0 shows all)"))
    L.append("  " + st.fg("─" * (W - 4), BORDER))
    rels = [p["rel"] for p in pairs]
    L.append(st.dim(f"  {len(pairs)} pair{'s' if len(pairs) != 1 else ''} · largest gap {max(rels) * 100:.1f}% · median {statistics.median(rels) * 100:.1f}% · smallest {min(rels) * 100:.1f}%"))
    marg = marginals(pairs, others)
    if marg:
        L += ["", st.fg("  Where is the gap larger?", TEXT, True),
              st.dim("  " + pad("team", 14) + pad("setting", 22) + pad("mean gap", 10, ">") + pad("max gap", 10, ">") + pad("pairs", 7, ">")),
              "  " + st.fg("─" * (W - 4), BORDER)]
        for team, o, v, mean, mx, n in marg:
            L.append("  " + pad(team, 14) + pad(f"{o} = {_show(o, v)}", 22) + _pct(st, mean, 10) + _pct(st, mx, 10) + pad(str(n), 7, ">"))
    return L + [""]


def sql_view(st, cols, data, text, top=40):
    import textwrap
    L = [rule("SQL", W, st), ""] + [st.dim("  " + x) for x in textwrap.wrap(text, W - 4)] + [""]
    cells = [[_fmt(v) for v in row] for row in data]
    widths = [max([len(c)] + [len(r[i]) for r in cells[:top]]) + 2 for i, c in enumerate(cols)]
    L += [st.dim("  " + "".join(pad(c, w) for c, w in zip(cols, widths))), "  " + st.fg("─" * min(W - 4, sum(widths)), BORDER)]
    for r in cells[:top]: L.append("  " + "".join(pad(x, w) for x, w in zip(r, widths)))
    if len(cells) > top: L.append(st.dim(f"  … {len(cells) - top} more rows"))
    L.append(st.dim(f"  {len(cells)} row(s)."))
    L += [st.dim("  " + x) for x in textwrap.wrap("Table: results(" + ", ".join(COLUMNS) + ")", W - 4)]
    return L + [""]
