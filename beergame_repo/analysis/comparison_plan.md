# Comparison of planner, tuned orchestrators and benchmarks: claims and rules, written BEFORE the run

Date written: 2026-11-29. Nothing in this plan has been run on the seeds named below. (A tiny dry run on seeds 9001+ will only check
that the script works; its numbers are not used.)

## Question
At a given level of information about demand, how do the scenario planner and tuned, realistic orchestrator rules compare with
each other and with the theory's benchmarks, under two cost structures?

## Cost modes
- CS costs: holding 2, 1.5, 1, 0.5 (retailer to factory), backlog 5 at the customer only (`--cs-costs`). Clark-Scarf is exact here for stationary known demand.
- MIT costs: holding 0.5 and backlog 1 at every stage (the classic game).

## Demand scenarios (all other settings as the baseline game: delays 1/2, starting stock 12, flow 4, whole-case orders)
- A: stationary Poisson, mean 4, 100 weeks. Evaluation seeds 2101-2140 (40 paths). Tuning (choose) seeds 2001-2030. Base-stock search seeds 2201-2220.
- B: the 4-then-8 step (at week 4) with normal noise sd 1.5 (the game's `noisy` model), 20 weeks. Evaluation seeds 3101-3200 (100). Tuning seeds 3001-3100.
Every team plays the same evaluation paths. Cost = the whole game's total, including the start-up weeks, for every team.

## Teams
- Oracle (floor). Local players, beta 1 (untuned) and tuned. Orchestrator untuned (gamma 1, safety 0, theta 0.3).
- Tuned constant orchestrator: grid gamma {0.02, 0.05, 0.1, 0.25, 0.5, 1}, safety_weeks {0,1,2,3,4}, theta_orchestrator {0.1, 0.3, 0.5}; chosen on the
  tuning seeds, played on the evaluation seeds (`beergame.tune`). Local tuned with the tool's default local grid (reference only).
- Tuned scheduled orchestrator (B only): gamma and safety_weeks each take one value before week 4 and one from week 4 on, from {0.02, 0.1, 0.5, 1} and {0, 2, 4};
  theta fixed at 0.3.
- Scenario planner, 30 imagined futures, 16 weeks ahead, first week's orders shared. Its noise model is the true one (Poisson in A, normal sd 1.5 in B), which is generous.
  Beliefs: known (A: mean 4; B: the schedule), learned (4-week average), fixed:4 (B only).
- A only: the best base-stock levels (coordinate search from the default start, on the base-stock search seeds, played on the evaluation seeds);
  and in CS costs the exact Clark-Scarf levels and the Shang-Song heuristic levels (Poisson mean 4).
Note: tuning uses the true demand process, so every tuned rule carries information about the process that the planner's `learned` belief does not.

## Claims (each is pass or fail; ratios use means over the evaluation seeds)
Scenario A
- C1 (CS costs) planner-known cost / exact Clark-Scarf cost <= 1.10.
- C2 (CS costs) Shang-Song cost / exact Clark-Scarf cost <= 1.05.
- C3 (CS costs) tuned constant orchestrator cost / exact Clark-Scarf cost >= 1.10 (the orchestrator family cannot match the optimal base-stock rule).
- C4 (MIT costs) planner-known cost / best base-stock cost <= 0.80.
- C5 (both cost modes) planner-known is cheaper than the tuned constant orchestrator, the 95% interval of the paired difference excluding 0.
Scenario B
- C6 (both cost modes) mean cost ordered: oracle < planner known < planner learned < planner fixed:4.
- C7 (both cost modes) planner-learned is cheaper than the tuned constant orchestrator, 95% paired interval excluding 0. (The claim I am least sure of.)
- C8 (both cost modes) tuned scheduled orchestrator mean <= 1.02 x tuned constant mean; and planner-known is cheaper than the tuned scheduled orchestrator (95% paired interval excluding 0).
Report only (no pass/fail): winners on a grid edge, bullwhip and service level are NOT analysed here.

## Rules
Paired comparisons by seed; intervals are 1.96 x standard error of the mean paired difference. A claim that fails is reported as failed.
No settings, seeds, grids or teams are changed after the results are seen; anything additional is a labelled follow-up. If a tuned winner
is still on a grid edge, that is reported and the grid is not extended in this run. Claim C1 passes also if the planner is cheaper than
the theory's levels (a finite game starting from known stock can beat a steady-state rule); that case is flagged.
