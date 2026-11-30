"""Fidelity sweep for the scenario planner: cost against what the planner believes about demand.
Same seeds for every belief (paired). Seeds 1001-1030, noisy demand around the 4-then-8 step, three noise levels.
Run: python3 analysis/scenario_fidelity.py   (about 3 minutes)"""
import dataclasses, statistics as S, sys, time
sys.path.insert(0, ".")
from beergame import EchelonTower, mit_baseline
from beergame.config import random_demand
from beergame.control import play
from beergame.oracle import solve
from beergame.scenario import Belief, ScenarioPlanner

SEEDS = range(1001, 1031)
base = mit_baseline().demand
for sd in (0.5, 1.5, 3.0):
    rows = {}
    for seed in SEEDS:
        d = random_demand(base, "noisy", sd, seed); cfg = dataclasses.replace(mit_baseline(), demand=d)
        r = {"oracle (floor)": solve(cfg).cost, "orchestrator gamma=0.5": play(cfg, [EchelonTower(4, gamma=0.5)]).total_cost}
        for lab, b in (("planner: known", Belief("known", model="noisy", noise=sd)), ("planner: learned", Belief("learned", model="noisy", noise=sd)),
                       ("planner: fixed 4 (wrong)", Belief("fixed", 4.0, model="noisy", noise=sd))):
            r[lab] = play(cfg, [ScenarioPlanner(b, base=base, seed=seed)]).total_cost
        for k, v in r.items(): rows.setdefault(k, []).append(v)
    print(f"\nnoise sd {sd}   ({len(SEEDS)} paired seeds)   mean cost  [sd across seeds]   mean ratio to oracle")
    o = rows["oracle (floor)"]
    for k, v in rows.items():
        print(f"  {k:26s} {S.mean(v):8.1f}  [{S.stdev(v):6.1f}]   x{S.mean(a / b for a, b in zip(v, o)):.2f}")
