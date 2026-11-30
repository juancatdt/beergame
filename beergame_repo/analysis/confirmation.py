"""Runs the confirmation study written down in analysis/confirmation_plan.md. Run: python3 analysis/confirmation.py"""
import os, sys, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from beergame import sweep

SEEDS = list(range(1001, 1501))
def mean(xs): xs = list(xs); return sum(xs) / len(xs)
def run(name, mode, swept, base, note):
    t0 = time.time(); rows = sweep.run_grid(swept, base, None, mode)
    folder, _ = sweep.save(rows, swept, mode, base, None, root="runs", command=f"python3 analysis/confirmation.py ({name})", note=note)
    print(f"[{name}] {len(rows)} games in {time.time()-t0:.0f}s -> {folder}", flush=True)
    return rows
def m(rows, **kw): return mean(r["cost"] for r in rows if all(r[k] == v for k, v in kw.items()))
out = {}
# C1, C3, C5: local and orchestrator, stock 4 and 12, rounding, noise
loc = run("local", "local", [("init_inventory", [4, 12]), ("integer_orders", [True, False]), ("beta", [0.34, 1.0]), ("demand_noise", [0.5, 1.5, 3.0, 5.0]), ("seed", SEEDS)],
          ["demand_model=noisy"], "confirmation C1,C3,C5: local, seeds 1001-1500 (plan: analysis/confirmation_plan.md)")
orc = run("orchestrator", "orchestrator", [("init_inventory", [4, 12]), ("integer_orders", [True, False]), ("gamma", [0.5, 1.0]), ("seed", SEEDS)],
          ["demand_model=noisy", "demand_noise=1.5"], "confirmation C5: orchestrator, seeds 1001-1500")
c1 = m(loc, beta=0.34, integer_orders=True, demand_noise=1.5, init_inventory=12) / m(loc, beta=0.34, integer_orders=True, demand_noise=1.5, init_inventory=4)
print(f"\nC1  beta 0.34, sd 1.5: cost(12)/cost(4) = {c1:.2f}   (need >= 1.5)  -> {'PASS' if c1 >= 1.5 else 'FAIL'}")
R = [m(loc, beta=0.34, integer_orders=True, demand_noise=sd, init_inventory=12) / m(loc, beta=0.34, integer_orders=True, demand_noise=sd, init_inventory=4) for sd in (0.5, 1.5, 3.0, 5.0)]
ok3 = R[-1] < R[0] and all(R[i + 1] - R[i] <= 0.02 for i in range(3))
print(f"C3  R(sd) for sd 0.5,1.5,3,5 = {[round(x, 2) for x in R]}  -> {'PASS' if ok3 else 'FAIL'}")
worst = 0; ok5 = True; lines = []
for lab, rows, kw in (("local beta 0.34", loc, dict(beta=0.34, demand_noise=1.5)), ("local beta 1", loc, dict(beta=1.0, demand_noise=1.5)), ("orchestrator gamma 0.5", orc, dict(gamma=0.5))):
    for s in (4, 12):
        a, b = m(rows, integer_orders=True, init_inventory=s, **kw), m(rows, integer_orders=False, init_inventory=s, **kw)
        d = abs(a - b) / b; worst = max(worst, d); ok5 &= d < 0.02; lines.append(f"{lab}, stock {s}: whole {a:.1f} real {b:.1f} diff {100*d:.2f}%")
print("C5  " + "\n    ".join(lines)); print(f"    largest {100*worst:.2f}%  -> {'PASS' if ok5 else 'FAIL'}")
# C2: horizon
hz = {}
for mode, key, vals in (("local", "beta", [0.34, 1.0]), ("orchestrator", "gamma", [0.5, 1.0])):
    hz[mode] = run(f"horizon-{mode}", mode, [("init_inventory", [4, 12]), ("horizon", [20, 60]), (key, vals), ("seed", SEEDS)],
                   ["demand_model=noisy", "demand_noise=1.5"], f"confirmation C2: {mode}, horizon 20 vs 60")
def D(rows, h, **kw): return m(rows, horizon=h, init_inventory=12, **kw) - m(rows, horizon=h, init_inventory=4, **kw)
ok2 = True
for lab, rows, kw, want_flat in (("local beta 1", hz["local"], dict(beta=1.0), True), ("orchestrator gamma 0.5", hz["orchestrator"], dict(gamma=0.5), True),
                                 ("orchestrator gamma 1", hz["orchestrator"], dict(gamma=1.0), True), ("local beta 0.34", hz["local"], dict(beta=0.34), False)):
    d20, d60 = D(rows, 20, **kw), D(rows, 60, **kw)
    ratio = d60 / d20 if d20 > 0 else float("nan")
    good = (ratio == ratio) and ((ratio <= 1.5) if want_flat else (ratio > 1.5)); ok2 &= good
    print(f"C2  {lab}: D(20) {d20:.1f}  D(60) {d60:.1f}  ratio {ratio:.2f}  (want {'<= 1.5' if want_flat else '> 1.5'}) -> {'ok' if good else 'FAIL'}")
print(f"C2  overall -> {'PASS' if ok2 else 'FAIL'}")
# C4: tuned orchestrator
STOCKS = [0, 4, 8, 12, 16]
grid = [("init_inventory", STOCKS), ("gamma", [0.1, 0.25, 0.5, 1.0]), ("safety_weeks", [0, 1, 2, 3]), ("theta_orchestrator", [0.1, 0.3, 0.5])]
ch = run("tune-choose", "orchestrator", grid + [("seed", SEEDS[:100])], ["demand_model=noisy", "demand_noise=1.5"], "confirmation C4: choose, seeds 1001-1100")
ev = run("tune-evaluate", "orchestrator", grid + [("seed", SEEDS[100:])], ["demand_model=noisy", "demand_noise=1.5"], "confirmation C4: evaluate, seeds 1101-1500")
best = {}
for s in STOCKS:
    cand = {}
    for r in ch:
        if r["init_inventory"] == s: cand.setdefault((r["gamma"], r["safety_weeks"], r["theta_orchestrator"]), []).append(r["cost"])
    k = min(cand, key=lambda k: mean(cand[k]))
    best[s] = (k, mean(r["cost"] for r in ev if r["init_inventory"] == s and (r["gamma"], r["safety_weeks"], r["theta_orchestrator"]) == k))
    edge = [n for n, v, lo, hi in (("gamma", k[0], .1, 1.0), ("safety_weeks", k[1], 0, 3), ("theta", k[2], .1, .5)) if v in (lo, hi)]
    print(f"C4  stock {s:2d}: best (gamma, safety_weeks, theta) = {k}  evaluated cost {best[s][1]:.1f}   grid edge: {', '.join(edge) or 'none'}")
r4 = max(v[1] for v in best.values()) / min(v[1] for v in best.values())
print(f"C4  largest / smallest = {r4:.2f}  (need >= 1.5)  -> {'PASS' if r4 >= 1.5 else 'FAIL'}")
