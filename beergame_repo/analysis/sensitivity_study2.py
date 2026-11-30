"""Sensitivity study, part 2: mechanism, horizon, noise level, and a tuned benchmark.
Run from the project folder:  python3 analysis/sensitivity_study2.py
Everything uses seeded noisy demand (sd 1.5 unless varied) and baseline whole-case orders."""
import itertools, math, os, sys, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from beergame import sweep, play, mit_baseline, settings

EXPLORE = list(range(1, 101))          # seeds we looked at while exploring
CHOOSE, EVALUATE = list(range(1, 51)), list(range(51, 151))     # tuned benchmark: pick constants on one set, score on the other
STOCKS = [0, 2, 4, 6, 8, 10, 12, 14, 16]
NOISY = ["demand_model=noisy", "demand_noise=1.5"]


def run(name, mode, swept, base, note):
    t0 = time.time(); rows = sweep.run_grid(swept, base, None, mode)
    folder, _ = sweep.save(rows, swept, mode, base, None, root="runs", command=f"python3 analysis/sensitivity_study2.py ({name})", note=note)
    print(f"  [{name}] {len(rows)} games, {time.time() - t0:.1f}s -> {folder}")
    return rows


def avg(xs): xs = list(xs); return sum(xs) / len(xs)


def ci(xs):
    xs = list(xs); n = len(xs); m = avg(xs); sd = (sum((x - m) ** 2 for x in xs) / (n - 1)) ** 0.5
    return m, 1.96 * sd / math.sqrt(n)


def by(rows, key_fn, val="cost"):
    g = {}
    for r in rows: g.setdefault(key_fn(r), []).append(r[val])
    return g


# ---------------------------------------------------------------- A. mechanism
def mechanism():
    print("\nA. MECHANISM  local, beta 0.34, noisy sd 1.5, 100 seeds: where does the cost come from?")
    rows = run("A-local", "local", [("init_inventory", STOCKS), ("beta", [0.34]), ("seed", EXPLORE)], NOISY, "mechanism: split of cost into holding and backlog by starting stock, local beta 0.34")
    print("  stock   holding   backlog     total   service level")
    for s in STOCKS:
        sel = [r for r in rows if r["init_inventory"] == s]
        print(f"  {s:>5}  {avg(r['holding_part'] for r in sel):8.0f}  {avg(r['backlog_part'] for r in sel):8.0f}  {avg(r['cost'] for r in sel):8.0f}   {avg(r['service_level'] for r in sel):.2f}")
    print("  average inventory and backlog (all stages) by week, stock 4 vs stock 12:")
    for s in (4, 12):
        inv = [0.0] * 20; bk = [0.0] * 20
        for seed in EXPLORE[:50]:
            res = settings.resolve(None, NOISY + [f"seed={seed}", f"init_inventory={s}", "beta=0.34"])
            tr = play(res.cfg, sweep._team(res.cfg, res.policy, "local"))
            for t, w in enumerate(tr.weeks): inv[t] += sum(w.inventory) / 50; bk[t] += sum(w.backlog) / 50
        print(f"   stock {s:>2} inventory " + " ".join(f"{x:5.0f}" for x in inv[::2]))
        print(f"   stock {s:>2} backlog   " + " ".join(f"{x:5.0f}" for x in bk[::2]) + "   (weeks 1,3,5,...)")


# ---------------------------------------------------------------- B. horizon
def horizon():
    print("\nB. HORIZON  does the stock-12-minus-stock-4 gap grow with the game length?  (mean over 100 seeds, ±95%)")
    for name, mode, kv in (("local beta 0.34", "local", ("beta", 0.34)), ("local beta 1", "local", ("beta", 1.0)),
                           ("orchestrator gamma 0.1", "orchestrator", ("gamma", 0.1)), ("orchestrator gamma 1", "orchestrator", ("gamma", 1.0))):
        rows = run("B-" + name, mode, [("horizon", [20, 40, 80, 160]), ("init_inventory", [4, 12]), (kv[0], [kv[1]]), ("seed", EXPLORE)], NOISY, f"horizon: stock 4 vs 12, {name}")
        print(f"  {name}:  horizon   cost@4     cost@12    gap (12-4, paired)    gap per week     ratio")
        for h in (20, 40, 80, 160):
            a = {r["seed"]: r["cost"] for r in rows if r["horizon"] == h and r["init_inventory"] == 4}
            b = {r["seed"]: r["cost"] for r in rows if r["horizon"] == h and r["init_inventory"] == 12}
            m, half = ci([b[s] - a[s] for s in a])
            print(f"            {h:>5}  {avg(a.values()):8.0f}  {avg(b.values()):8.0f}   {m:8.0f} ± {half:<6.0f}   {m / h:8.2f}        {avg(b.values()) / avg(a.values()):.2f}")


# ---------------------------------------------------------------- C. noise level
def noise():
    print("\nC. NOISE LEVEL  stock-12 over stock-4 cost ratio as the demand noise grows (mean over 100 seeds)")
    sds = [0, 0.5, 1.5, 3, 5]
    for name, mode, kv in (("local beta 0.34", "local", ("beta", 0.34)), ("orchestrator gamma 0.1", "orchestrator", ("gamma", 0.1))):
        rows = run("C-" + name, mode, [("demand_noise", sds), ("init_inventory", [4, 12]), (kv[0], [kv[1]]), ("seed", EXPLORE)], ["demand_model=noisy"], f"noise level: stock 4 vs 12, {name}")
        cells = []
        for sd in sds:
            a = avg(r["cost"] for r in rows if r["demand_noise"] == sd and r["init_inventory"] == 4); b = avg(r["cost"] for r in rows if r["demand_noise"] == sd and r["init_inventory"] == 12)
            cells.append(f"sd {sd}: {a:.0f}→{b:.0f} (x{b / a:.2f})")
        print(f"  {name}:  " + "   ".join(cells))


# ---------------------------------------------------------------- D. tuned benchmark
def tuned():
    print("\nD. TUNED BENCHMARK  best constants for each starting stock, chosen on seeds 1-50 and scored on fresh seeds 51-150")
    grids = {"local": ("local", [("beta", [0.1, 0.34, 0.6, 1.0, 1.5]), ("alpha", [0.25, 0.5, 1.0, 1.5]), ("theta_local", [0.1, 0.3, 0.6])], ("beta", "alpha", "theta_local"), (0.34, 1.0, 0.3)),
             "orchestrator": ("orchestrator", [("gamma", [0.05, 0.1, 0.25, 0.5, 1.0]), ("theta_orchestrator", [0.1, 0.3, 0.6]), ("safety_weeks", [0, 1, 2, 3])], ("gamma", "theta_orchestrator", "safety_weeks"), (1.0, 0.3, 0))}
    for name, (mode, axes, keys, ref) in grids.items():
        pick = run("D-" + name + "-choose", mode, [("init_inventory", STOCKS)] + axes + [("seed", CHOOSE)], NOISY, f"tuned benchmark: choose constants, {name}")
        score = run("D-" + name + "-score", mode, [("init_inventory", STOCKS)] + axes + [("seed", EVALUATE)], NOISY, f"tuned benchmark: score on fresh seeds, {name}")
        print(f"  {name}: stock | best constants {keys} | cost with them | cost with the reference {ref}")
        best_costs = []
        for s in STOCKS:
            g = by([r for r in pick if r["init_inventory"] == s], lambda r: tuple(r[k] for k in keys))
            best = min(g, key=lambda k: avg(g[k]))
            c = avg(r["cost"] for r in score if r["init_inventory"] == s and tuple(r[k] for k in keys) == best)
            c0 = avg(r["cost"] for r in score if r["init_inventory"] == s and tuple(r[k] for k in keys) == ref)
            best_costs.append(c)
            print(f"      {s:>3} | {str(best):28s} | {c:7.0f} | {c0:7.0f}")
        print(f"   tuned cost range over stocks: {min(best_costs):.0f} to {max(best_costs):.0f}  (spread x{max(best_costs) / min(best_costs):.2f})")


if __name__ == "__main__":
    for part in (sys.argv[1:] or ["A", "B", "C", "D"]):
        {"A": mechanism, "B": horizon, "C": noise, "D": tuned}[part]()
