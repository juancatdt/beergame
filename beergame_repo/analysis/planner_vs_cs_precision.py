"""How precise is the planner's ~9% gap to Clark-Scarf, and does it shrink with more imagined futures?
Textbook cost structure, stationary Poisson mean 4, paired paths (seeds 3001+), cost per week after a 30-week burn-in.
usage: python3 analysis/planner_vs_cs_precision.py N_PATHS N_FUTURES COMMIT"""
import dataclasses, math, sys
sys.path.insert(0, ".")
from beergame import mit_baseline
from beergame.clark_scarf import ClarkScarfTower, demand_paths, solve, poisson_pmf
from beergame.control import play
from beergame.scenario import Belief, ScenarioPlanner
NP, NF, CM = (int(x) for x in sys.argv[1:4]); W, BURN = 150, 30
cfg = mit_baseline(holding_cost=(2.0, 1.5, 1.0, 0.5), backlog_cost=(5.0, 0, 0, 0))
levels = solve(cfg, poisson_pmf(4.0)).levels
def cost(team, d):
    tr = play(dataclasses.replace(cfg, demand=d, horizon=len(d)), team); return sum(w.cost for w in tr.weeks[BURN:]) / len(tr.weeks[BURN:])
diffs, rel = [], []
for d in demand_paths(4.0, "poisson", 0, W, NP, first_seed=3001):
    a = cost([ClarkScarfTower(levels)], d); b = cost([ScenarioPlanner(Belief("known", model="poisson"), paths=NF, commit=CM, base=(4.0,) * W)], d)
    diffs.append(b - a); rel.append(b / a)
m = sum(diffs) / NP; se = (sum((x - m) ** 2 for x in diffs) / (NP - 1)) ** 0.5 / math.sqrt(NP)
print(f"paths {NP}, futures {NF}, commit {CM}: planner minus Clark-Scarf = {m:.2f} per week (95% interval {m-1.96*se:.2f} to {m+1.96*se:.2f}); mean ratio {sum(rel)/NP:.3f}")
