# Confirmation run: claims and pass/fail rules, written BEFORE the run

Date written: 2026-11-28. Fresh seeds 1001-1500 (the exploratory study used seeds 1-150; seeds 1001-1030 were also used
for the scenario-planner sweep, which is a different question). Demand: noisy, sd 1.5 unless varied, 4-then-8 step,
horizon 20 unless varied. Whole-case orders unless varied. "stock" = init_inventory. Costs are totals over the horizon,
averaged over the 500 seeds; all comparisons are paired (same seed). Local = four Sterman agents; orchestrator = the echelon tower.

C1  Starting stock matters for the local team at beta 0.34:
    mean cost(stock 12) / mean cost(stock 4) >= 1.5.
C2  The starting-stock gap does not keep growing for beta 1 and for the orchestrator, but does for beta 0.34.
    D(h) = mean cost(stock 12) - mean cost(stock 4) at horizon h. Pass if D(60)/D(20) <= 1.5 for local beta 1 and for the
    orchestrator at gamma 0.5 and at gamma 1, AND D(60)/D(20) > 1.5 for local beta 0.34. (If D(20) <= 0 the ratio is not defined: report as fail.)
C3  The beta 0.34 stock effect shrinks with noise.
    R(sd) = mean cost(stock 12) / mean cost(stock 4) for sd in 0.5, 1.5, 3, 5. Pass if R(5) < R(0.5) and R never rises
    by more than 0.02 from one level to the next.
C4  Even tuned, the orchestrator depends on the starting stock.
    For each stock in 0, 4, 8, 12, 16: choose gamma in {0.1,0.25,0.5,1}, safety_weeks in {0,1,2,3}, theta_orchestrator in
    {0.1,0.3,0.5} by lowest mean cost on seeds 1001-1100, then report that choice's mean cost on seeds 1101-1500.
    Pass if (largest / smallest evaluated cost across the five stocks) >= 1.5. Also report which winners sit on a grid edge.
C5  Whole-case rounding barely matters.
    For local beta 0.34, local beta 1, orchestrator gamma 0.5, at stock 4 and 12: |mean cost(whole) - mean cost(real)| / mean cost(real) < 2%.
    Pass only if all six are under 2%.

Anything that fails is reported as failed, not re-run with other settings. Grid-edge winners in C4 are reported, not extended.
