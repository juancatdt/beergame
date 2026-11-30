"""Scenario planner against Clark-Scarf and the oracle on stationary Poisson demand (mean 4), two cost structures.
Same demand paths for everyone; cost per week after a burn-in. Run: python3 analysis/scenario_vs_clark_scarf.py"""
import dataclasses, sys, time
sys.path.insert(0, ".")
from beergame import EchelonTower, decentralized_team, mit_baseline
from beergame.clark_scarf import ClarkScarfTower, demand_paths, mean_cost, search_levels, solve as cs_solve, poisson_pmf
from beergame.control import play
from beergame.oracle import solve as osolve
from beergame.scenario import Belief, ScenarioPlanner

WEEKS, BURN, NP = 150, 30, 6
paths = demand_paths(4.0, "poisson", 0, WEEKS, NP, first_seed=2001)
def oracle_cost(cfg):
    t = 0; c = 0
    for d in paths:
        cc = dataclasses.replace(cfg, demand=d, horizon=len(d)); tr = osolve(cc).trajectory
        t += sum(w.cost for w in tr.weeks[BURN:]); c += len(tr.weeks[BURN:])
    return t / c
for label, cfg in (("textbook cost structure (backlog at customer only, holding falls upstream)", mit_baseline(holding_cost=(2.0, 1.5, 1.0, 0.5), backlog_cost=(5.0, 0, 0, 0))),
                   ("the game as configured (equal holding 0.5, backlog 1 at every stage)", mit_baseline())):
    print(f"\n== {label}", flush=True)
    rows = []
    cs = cs_solve(cfg, poisson_pmf(4.0))
    if cs.exact: rows.append(("Clark-Scarf recursion (predicted)", cs.cost_game))
    lv, c = search_levels(cfg, demand_paths(4.0, "poisson", 0, 250, 20, first_seed=1), burn=50)
    rows.append((f"best base-stock levels {tuple(lv)} (searched on other paths)", mean_cost(cfg, lambda: [ClarkScarfTower(lv)], paths, BURN)))
    for lab, b in (("planner, known (Poisson 4)", Belief("known", model="poisson")), ("planner, learned (4-week mean)", Belief("learned", model="poisson")), ("planner, fixed:3", Belief("fixed", 3.0, model="poisson"))):
        t0 = time.time()
        rows.append((lab, mean_cost(cfg, lambda b=b: [ScenarioPlanner(b, paths=20, weeks=16, base=(4.0,) * WEEKS)], paths, BURN)))
        print(f"  ({lab} took {time.time()-t0:.0f}s)", flush=True)
    rows.append(("orchestrator gamma 0.5", mean_cost(cfg, lambda: [EchelonTower(4, gamma=0.5)], paths, BURN)))
    rows.append(("local beta 1", mean_cost(cfg, lambda: decentralized_team(cfg), paths, BURN)))
    rows.append(("oracle (floor)", oracle_cost(cfg)))
    for n, v in rows: print(f"  {n:70s} {'' if v is None else f'{v:7.2f} per week'}")
