"""Runs the comparison written down in analysis/comparison_plan.md.  usage: python3 analysis/comparison.py A|B [--dry]"""
import dataclasses, math, statistics as S, sys, time
sys.path.insert(0, ".")
from beergame import EchelonTower, decentralized_team, mit_baseline, shang_song, tune
from beergame.clark_scarf import ClarkScarfTower, poisson_pmf, search_levels, solve as cs_solve
from beergame.config import random_demand, step_demand
from beergame.control import play
from beergame.oracle import solve as osolve
from beergame.scenario import Belief, ScenarioPlanner

PART = sys.argv[1]; DRY = "--dry" in sys.argv
COSTS = {"CS costs": dict(holding_cost=(2.0, 1.5, 1.0, 0.5), backlog_cost=(5.0, 0.0, 0.0, 0.0)), "MIT costs": {}}
COST_SETS = {"CS costs": ["holding_cost=[2,1.5,1,0.5]", "backlog_cost=[5,0,0,0]"], "MIT costs": []}
if PART == "A":
    H, BASE, MODEL, NOISE = 100, step_demand(4, 4, 4, 100), "poisson", 1.0
    SETS = ["horizon=100", "demand=step:4,4,4", "demand_model=poisson"]
    CH, EV, BS = ("2001:2030", "2101:2140", "2201:2220") if not DRY else ("9001:9004", "9101:9103", "9201:9203")
else:
    H, BASE, MODEL, NOISE = 20, step_demand(4, 8, 4, 20), "noisy", 1.5
    SETS = ["demand_model=noisy", "demand_noise=1.5"]
    CH, EV, BS = ("3001:3100", "3101:3200", None) if not DRY else ("9001:9004", "9101:9103", None)
CHOOSE, EVAL = tune.seeds_of(CH), tune.seeds_of(EV)
ORCH_GRID = {"gamma": [0.02, 0.05, 0.1, 0.25, 0.5, 1.0], "safety_weeks": [0, 1, 2, 3, 4], "theta_orchestrator": [0.1, 0.3, 0.5]}
SCHED_GRID = {"gamma": [0.02, 0.1, 0.5, 1.0], "safety_weeks": [0, 2, 4]}

def cfg_for(cost, seed):
    c = mit_baseline(horizon=H, demand=BASE, **COSTS[cost])
    return dataclasses.replace(c, demand=random_demand(BASE, MODEL, NOISE, seed))
def total(cfg, team): return play(cfg, team).total_cost
def ci(d):
    m = S.fmean(d); h = 1.96 * S.stdev(d) / len(d) ** 0.5 if len(d) > 1 else 0.0
    return m, h
def paired(a, b):
    m, h = ci([a[s] - b[s] for s in a]); return m, h
def cheaper(a, b): m, h = paired(a, b); return m + h < 0

print(f"part {PART}{' (DRY RUN)' if DRY else ''}: choose {CH}, evaluate {EV}", flush=True)
for cost in COSTS:
    t0 = time.time(); base = SETS + COST_SETS[cost]; R = {}
    T = tune.tune("orchestrator", ORCH_GRID, CHOOSE, EVAL, base)
    R["orchestrator untuned (gamma 1)"] = T["default"]; R["orchestrator tuned (constants)"] = T["tuned"]
    edges = {"constants": (T["best"], T["edges"])}
    if PART == "B":
        Ts = tune.tune("orchestrator", SCHED_GRID, CHOOSE, EVAL, base, schedule_week=4)
        R["orchestrator tuned (scheduled at week 4)"] = Ts["tuned"]; edges["scheduled"] = (Ts["best"], Ts["edges"])
    Tl = tune.tune("local", tune.DEFAULT_GRIDS["local"], CHOOSE, EVAL, base)
    R["local untuned (beta 1)"] = Tl["default"]; R["local tuned"] = Tl["tuned"]; edges["local"] = (Tl["best"], Tl["edges"])
    R["oracle (floor)"] = {s: osolve(cfg_for(cost, s)).cost for s in EVAL}
    for lab, b in (("planner, known", Belief("known", model=MODEL, noise=NOISE)), ("planner, learned", Belief("learned", model=MODEL, noise=NOISE)))  + \
                  ((("planner, fixed:4", Belief("fixed", 4.0, model=MODEL, noise=NOISE)),) if PART == "B" else ()):
        R[lab] = {s: total(cfg_for(cost, s), [ScenarioPlanner(b, base=BASE, seed=s)]) for s in EVAL}
    if PART == "A":
        paths = [cfg_for(cost, s).demand for s in tune.seeds_of(BS)]
        lv, _ = search_levels(cfg_for(cost, 0), paths, burn=20)
        R[f"best base-stock {lv}"] = {s: total(cfg_for(cost, s), [ClarkScarfTower(lv)]) for s in EVAL}
        if cost == "CS costs":
            ex = cs_solve(cfg_for(cost, 0), poisson_pmf(4.0)).levels; ss = shang_song.levels(cfg_for(cost, 0), poisson_pmf(4.0))
            R[f"Clark-Scarf exact {ex}"] = {s: total(cfg_for(cost, s), [ClarkScarfTower(ex)]) for s in EVAL}
            R[f"Shang-Song {ss}"] = {s: total(cfg_for(cost, s), [ClarkScarfTower(ss)]) for s in EVAL}
    print(f"\n=== {cost}, scenario {PART}  ({len(EVAL)} evaluation paths, {time.time() - t0:.0f}s)")
    o = R["oracle (floor)"]
    for name, d in sorted(R.items(), key=lambda kv: S.fmean(kv[1].values())):
        m, h = ci(list(d.values())); print(f"  {name:48s} {m:9.1f} ± {h:6.1f}   ×{S.fmean(d[s] / o[s] for s in d):.2f} oracle")
    for k, (best, e) in edges.items(): print(f"  winner ({k}): {best}   grid edge: {', '.join(e) or 'none'}")
    key = lambda p: next(n for n in R if n.startswith(p))
    verdict = []
    if PART == "A":
        pk, tc = R["planner, known"], R["orchestrator tuned (constants)"]
        if cost == "CS costs":
            ex, ss = R[key("Clark-Scarf exact")], R[key("Shang-Song")]
            r1 = S.fmean(pk.values()) / S.fmean(ex.values()); verdict.append(("C1 planner-known / exact C-S <= 1.10", r1, r1 <= 1.10 + 1e-12))
            r2 = S.fmean(ss.values()) / S.fmean(ex.values()); verdict.append(("C2 Shang-Song / exact C-S <= 1.05", r2, r2 <= 1.05 + 1e-12))
            r3 = S.fmean(tc.values()) / S.fmean(ex.values()); verdict.append(("C3 tuned orchestrator / exact C-S >= 1.10", r3, r3 >= 1.10))
        else:
            bb = R[key("best base-stock")]; r4 = S.fmean(pk.values()) / S.fmean(bb.values()); verdict.append(("C4 planner-known / best base-stock <= 0.80", r4, r4 <= 0.80))
        verdict.append(("C5 planner-known cheaper than tuned orchestrator (interval excludes 0)", paired(pk, tc)[0], cheaper(pk, tc)))
    else:
        mean = lambda n: S.fmean(R[n].values())
        order = ["oracle (floor)", "planner, known", "planner, learned", "planner, fixed:4"]
        verdict.append(("C6 oracle < known < learned < fixed:4", [round(mean(n), 1) for n in order], all(mean(a) < mean(b) for a, b in zip(order, order[1:]))))
        tc, sc = R["orchestrator tuned (constants)"], R["orchestrator tuned (scheduled at week 4)"]
        verdict.append(("C7 planner-learned cheaper than tuned orchestrator (interval excludes 0)", paired(R["planner, learned"], tc)[0], cheaper(R["planner, learned"], tc)))
        verdict.append(("C8a scheduled <= 1.02 x constant", S.fmean(sc.values()) / S.fmean(tc.values()), S.fmean(sc.values()) <= 1.02 * S.fmean(tc.values())))
        verdict.append(("C8b planner-known cheaper than scheduled (interval excludes 0)", paired(R["planner, known"], sc)[0], cheaper(R["planner, known"], sc)))
    print("  claims:")
    for text, val, ok in verdict: print(f"    {'PASS' if ok else 'FAIL'}  {text}   [{val if isinstance(val, list) else round(val, 3)}]")
