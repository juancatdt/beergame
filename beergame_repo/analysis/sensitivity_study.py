"""Sensitivity study: how much does the starting stock (and whole-case rounding) change cost once demand is random?
Run from the project folder:  python3 analysis/sensitivity_study.py
Saves two sweeps under runs/sweeps/ (with notes.md) and prints paired comparisons (same seed, different setting)."""
import itertools, json, math, os, shlex, sys, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from beergame import sweep

SEEDS = list(range(1, 101))
STOCKS = [0, 2, 4, 6, 8, 10, 12, 14, 16]
DEMANDS = ["noisy", "poisson"]


def study(name, mode, extra, note):
    swept = [("init_inventory", STOCKS), ("integer_orders", [True, False]), ("demand_model", DEMANDS)] + extra + [("seed", SEEDS)]
    base = ["demand_noise=1.5"]
    t0 = time.time(); rows = sweep.run_grid(swept, base, None, mode)
    folder, _ = sweep.save(rows, swept, mode, base, None, root="runs",
                           command=f"python3 analysis/sensitivity_study.py  ({name})", note=note)
    print(f"\n== {name}: {len(rows)} games in {time.time() - t0:.1f}s -> {folder}")
    return rows


def mean_ci(xs):
    n = len(xs); m = sum(xs) / n
    sd = (sum((x - m) ** 2 for x in xs) / (n - 1)) ** 0.5
    return m, 1.96 * sd / math.sqrt(n), sd


def table(rows, group_keys):
    """mean cost over the seeds, with a 95% interval, for every combination of group_keys"""
    g = {}
    for r in rows:
        g.setdefault(tuple(r[k] for k in group_keys), {})[r["seed"]] = r["cost"]
    return g


def paired(g, a, b):
    """cost(a) - cost(b) on the same seeds: mean difference and its 95% interval"""
    d = [g[a][s] - g[b][s] for s in g[a]]
    m, h, _ = mean_ci(d)
    return m, h


def report(rows, label, other_keys):
    print(f"\n{label}: mean cost over {len(SEEDS)} seeds  (± 95% interval of the mean)")
    for dm in DEMANDS:
        for combo in itertools.product(*[sorted({r[k] for r in rows}) for k in other_keys]):
            sel = [r for r in rows if r["demand_model"] == dm and all(r[k] == v for k, v in zip(other_keys, combo))]
            g = table(sel, ["init_inventory"])
            cells = "  ".join(f"{s}:{mean_ci(list(g[(s,)].values()))[0]:7.0f}±{mean_ci(list(g[(s,)].values()))[1]:<4.0f}" for s in STOCKS)
            print(f"  {dm:8s} {dict(zip(other_keys, combo))}  {cells}")
    return


if __name__ == "__main__":
    loc = study("local", "local", [("beta", [0.34, 1.0])],
                "sensitivity study: does the starting stock matter once demand is random? local players, 100 seeds, noisy sd 1.5 and poisson")
    orc = study("orchestrator", "orchestrator", [("gamma", [0.1, 0.25, 0.5, 1.0])],
                "sensitivity study: the same question for the orchestrator, 100 seeds, noisy sd 1.5 and poisson")
    json.dump({"local": loc, "orchestrator": orc}, open("analysis/last_study_rows.json", "w"))
    report(loc, "LOCAL (integer_orders, beta)", ["integer_orders", "beta"])
    report(orc, "ORCHESTRATOR (integer_orders, gamma)", ["integer_orders", "gamma"])
