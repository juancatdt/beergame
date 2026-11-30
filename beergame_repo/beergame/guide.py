"""python3 -m beergame --guide : what the tool is, what it does and does not do, and every setting.
The settings table is generated from the code (defaults, provenance), so it cannot drift; a test checks
that every setting has a description."""
from __future__ import annotations

import textwrap

from .config import FIELD_SOURCES, mit_baseline
from .settings import CONFIG_KEYS
from .ui import ACCENT, BAD, GOOD, MUTED, TEXT, WARN, box, pad, rule

W = 100

DESCRIPTIONS = {
    "n_stages": "number of stages in the chain (retailer first, factory last)",
    "holding_cost": "cost of one case in stock for one week (a number, or one per stage)",
    "backlog_cost": "cost of one unmet case for one week (a number, or one per stage)",
    "order_delay": "weeks for an order to reach the supplier (a number, or one per link)",
    "ship_delay": "weeks for goods to travel to the next stage (a number, or one per link)",
    "production_delay": "weeks the factory needs to produce; by default the same as ship_delay",
    "horizon": "number of weeks played",
    "demand": "customer demand per week. --set demand=step:4,8,4 means 4 for 4 weeks, then 8",
    "init_inventory": "cases in stock at every stage at the start",
    "init_flow": "cases in every pipeline slot at the start",
    "integer_orders": "True: orders are whole cases. False: fractions allowed",
    "info_delay": "extra weeks of staleness in what a player sees of OTHER stages",
    "budget": "cap on the cases a stage may order in total (our reading of the paper); none = no cap",
    "names": "custom stage names, one per stage",
}
POLICY_DESCRIPTIONS = [
    ("beta", "1", "local players", "how much of the orders already on their way they count"),
    ("gamma", "1", "orchestrator", "share of the gap to the target stock closed each week"),
    ("theta_local", "0.3", "local players", "forecast smoothing: weight of this week's demand"),
    ("theta_orchestrator", "0.3", "orchestrator", "same, for the orchestrator (--set theta=0.5 sets both)"),
    ("safety_weeks", "0", "orchestrator", "extra weeks of demand held as safety stock (target = forecast x (lead time + safety_weeks))"),
    ("alpha", "1", "local players", "share of the stock gap corrected each week"),
]
DEMAND_DESCRIPTIONS = [
    ("demand_model", "step", "demand", "step (fixed path), noisy, poisson or random_step; the random ones are seeded"),
    ("demand_noise", "1", "demand", "standard deviation of the noise (used only by demand_model=noisy)"),
    ("seed", "0", "demand", "which random demand path; sweepable (--sweep seed=1:30:1)"),
]


def _tag(st, key):
    v = FIELD_SOURCES[key]
    if v.startswith("paper"): return st.fg("●", GOOD) + " " + st.dim("baseline")
    if "UNCONFIRMED" in v: return st.fg("●", BAD) + " " + st.fg("UNCONFIRMED", BAD)
    if v.startswith("convention"): return st.fg("●", WARN) + " " + st.dim("assumed")
    return st.fg("●", MUTED) + " " + st.dim("ours")


def _para(st, text, indent="  ", dim=False):
    return [(st.dim if dim else (lambda x: x))(indent + l) for l in textwrap.wrap(text, W - 2 * len(indent) - 2)]


def render(st):
    from .screen import _short
    cfg = mit_baseline()
    A = lambda x: st.fg(x, ACCENT, True)
    L = [""]
    L += [rule("GUIDE  what this is", W, st), ""]
    L += _para(st, "A simulator of the Beer Distribution Game: a supply chain of four stages (retailer, wholesaler, distributor, "
                   "factory). Customers order, each stage orders from the one behind it, and goods and orders take time to travel. "
                   "Players choose weekly orders; the cost is stock held plus demand left unmet. The classic result is the bullwhip "
                   "effect: orders swing more the further you are from the customer.")
    L += [""] + _para(st, "The baseline is the game of Long, Simchi-Levi et al. (arXiv:2605.17036), as far as the paper discloses it. "
                          "A run plays one game per team and compares their costs. Teams are automatic policies or LLM players.")
    L += ["", rule("WHAT IT DOES, AND WHAT IT DOES NOT", W, st), ""]
    does = [("H", "It does"),
            ("T", "Play the baseline game with automatic policies (local players, orchestrator) and show cost and bullwhip."),
            ("T", "Change the game: horizon, delays (also per link), costs, demand, starting stock, budget, information delay."),
            ("T", "Change policies over time and per stage (schedules). Let an LLM play, or a free mock model."),
            ("T", "Save every run so it can be repeated exactly, and write a report."),
            ("B", ""),
            ("W", "It does not (yet)"),
            ("T", "Let a human play: nothing asks you for orders. The paper's human arm is not built."),
            ("T", "Reproduce the paper's numbers. Several of its settings are undisclosed (marked UNCONFIRMED below)."),
            ("T", "Run real LLM calls with confidence: the API clients have never been run against a live service."),
            ("T", "Know the paper's exact prompts. The prompt wording is ours; the paper gives fields and reply format only."),
            ("T", "Offer a published gamma: gamma is our own rule. The Julia version is also unrun.")]
    lines = []
    for kind, text in does:
        if kind == "H": lines.append(st.fg(text, GOOD, True))
        elif kind == "W": lines.append(st.fg(text, WARN, True))
        elif kind == "B": lines.append("")
        else: lines += [("- " if i == 0 else "  ") + t for i, t in enumerate(textwrap.wrap(text, W - 10))]
    for l in box(lines, W - 2, st, color=WARN, dashed=True): L.append("  " + l)
    L += ["", rule("QUICK START", W, st), ""]
    for cmd, what in [("python3 -m beergame", "play the baseline and see the results"),
                      ("... --set horizon=45 --set ship_delay=3 --set holding_cost=3 --set backlog_cost=5", "change the game (weeks, not days)"),
                      ("... --mode orchestrator --policies", "play only the orchestrator (or --mode local); both by default"),
                      ("... --policies", "choose beta and gamma and compare with the baseline"),
                      ("... --sweep horizon=10:100:10 --sweep integer_orders=true,false --compare integer_orders", "many games at once: when does a setting matter?"),
                      ("... --explain-policies", "what beta, alpha, theta and gamma mean, in depth"),
                      ("... --schedule-builder beta", "build a value that changes during the game"),
                      ("... --show-prompt A", "see what an LLM would be told (no API call)"),
                      ("... --llm A --provider mock --save", "a free LLM-style run; saves every prompt to decisions.jsonl"),
                      ("... --save --report", "keep the run and write report.html")]:
        L += ["  " + st.fg(cmd, ACCENT), st.dim("      " + what)]
    L += ["", rule("SETTINGS  every one can be set with --set KEY=VALUE or in a --config file", W, st), ""]
    L.append(st.dim("  " + pad("setting", 18) + pad("default", 14) + pad("source", 16) + "meaning"))
    L.append("  " + st.fg("─" * (W - 4), MUTED))
    for k in CONFIG_KEYS:
        d = _short(k, getattr(cfg, k))
        desc = textwrap.wrap(DESCRIPTIONS.get(k, ""), W - 52) or [""]
        L.append("  " + A(pad(k, 18)) + pad(d, 14) + pad(_tag(st, k), 16) + desc[0])
        L += [" " * 50 + x for x in desc[1:]]
    L.append("  " + st.fg("─" * (W - 4), MUTED))
    L.append(st.dim("  ") + st.fg("●", GOOD) + st.dim(" published baseline   ") + st.fg("●", WARN) + st.dim(" assumed by us   ")
             + st.fg("●", BAD) + st.dim(" assumed, and it matters   ") + st.fg("●", MUTED) + st.dim(" our own setting"))
    L += ["", rule("POLICIES AND SCHEDULES", W, st), ""]
    L.append(st.dim("  " + pad("parameter", 20) + pad("baseline", 10) + pad("applies to", 16) + "meaning"))
    for k, base, who, desc in POLICY_DESCRIPTIONS:
        L.append("  " + A(pad(k, 20)) + pad(base, 10) + pad(who, 16) + desc)
    L += [""] + _para(st, "Each takes a number (0.5, the same every week) or a schedule: steps:0:0.34,8:1 means 0.34 from week 0 and 1 from "
                          "week 8 (typed weeks count from 0; tables show weeks from 1). Also ramp:a,b and weekly:v1,v2,... "
                          "A list gives each stage its own value. --policies asks for beta and gamma; --schedule-builder helps build one.")
    L += [""] + _para(st, "What each constant means, how it acts and where it comes from: python3 -m beergame --explain-policies", dim=False)
    L += ["", rule("MODES AND SWEEPS", W, st), ""]
    L += _para(st, "--mode local or --mode orchestrator plays only that team, with its own parameters (default both). "
                   "--sweep runs a grid of games: --sweep horizon=10:100:10 means 10, 20, ... 100 (a:b:step); --sweep integer_orders=true,false "
                   "is a list. Several --sweep options make every combination. Every game is deterministic given its settings, so a sweep is repeatable.")
    L += [""] + _para(st, "--compare KEY shows, for each combination of the other settings, the gap between the values of KEY and where it is "
                          "larger. --sql \"SELECT ...\" asks the results any question (table: results). --save keeps them in runs/sweeps/, "
                          "and --from-sweep FOLDER reloads them later.")
    L += ["", rule("CLARK-SCARF AND THE BEST BASE-STOCK BENCHMARK", W, st), ""]
    L += _para(st, "--clark-scarf MEAN compares every team on stationary demand (the same mean every week; Poisson, or the noisy model "
                   "with --set demand_model=noisy). Clark and Scarf (1960): for a chain of stages in a row with independent demand from a known "
                   "distribution, ordering up to an echelon level at every stage is optimal, and the levels come from a recursion. The "
                   "recursion is exact only when the backlog cost is charged at the customer alone and holding costs fall upstream; the "
                   "MIT game charges backlog at every stage and holds costs equal, so there the benchmark is found by simulation instead "
                   "(the best echelon levels over many paths). Either way it assumes the demand distribution is known: a benchmark, not a proof. In the game as configured it is the best base-stock rule, not the best possible: the scenario planner (--scenario known) does better there, because with backlog charged at every stage it keeps stock at the retailer only.")
    L += ["", rule("CLARK-SCARF COST MODE AND THE SHANG-SONG HEURISTIC", W, st), ""]
    L += _para(st, "--cs-costs sets the cost structure of a single owner of the whole chain: holding 2, 1.5, 1, 0.5 from retailer to factory (goods gain "
                   "value downstream) and a backlog penalty of 5 at the customer only (a shortage inside the chain is a delay, not a loss). Your own --set "
                   "holding_cost / backlog_cost win. Costs only change how games are scored: the local players' rule ignores them. In this mode, and only "
                   "if holding strictly falls upstream, the Clark-Scarf levels are exactly optimal for stationary demand with a known distribution. "
                   "--clark-scarf MEAN then also shows the Shang-Song newsvendor heuristic (Shang and Song, 2003): two newsvendor quantiles per stage, "
                   "averaged, written here from a tutorial's statement of the bounds, and checked against the exact levels (a few percent above the optimal cost in the cases tried).")
    L += ["", rule("TUNING", W, st), ""]
    L += _para(st, "--tune orchestrator (or local) searches a grid of the team's constants on the --choose-seeds (default 1001:1100), then plays the winner on "
                   "fresh --eval-seeds (default 1101:1300), next to the untuned default, so the reported cost is not flattered by the search. Default grid for "
                   "the orchestrator: gamma 0.1, 0.25, 0.5, 1; safety_weeks 0-3; theta_orchestrator 0.1, 0.3, 0.5. Change it with --tune-grid KEY=VALUES. "
                   "--tune-schedule WEEK lets every constant change at that week (the step), which uses knowledge of the step. A winner on the edge of the "
                   "grid is flagged: the grid is never extended for you. With fixed (step) demand there are no seeds and the result is in-sample. --oracle adds the floor.")
    L += ["", rule("THE SCENARIO PLANNER", W, st), ""]
    L += _para(st, "--scenario BELIEF adds a planner that, every week, imagines possible demand futures and orders what is cheapest "
                   "across them (rolling-horizon planning; a linear program over the same equations as the oracle). BELIEF is how much it "
                   "knows about demand: exact (the true future, so it plays like the oracle), known (the schedule of mean demand, the step "
                   "and its week, but not the noise), learned (no schedule: the average of the last 4 weeks held flat), fixed:M (a constant "
                   "mean M believed for ever, e.g. fixed:4 when demand steps to 8). The noise of the imagined futures follows "
                   "demand_model/demand_noise. --scenario-paths N (30), --scenario-weeks H (16), --scenario-commit K (1): orders of the first K weeks "
                   "are the same in every imagined future; later orders may differ per future, which is optimistic, so a larger K is more cautious. "
                   "It reads the live state of every stage, so it needs info_delay 0, and it needs scipy.")
    L += ["", rule("THE ORACLE", W, st), ""]
    L += _para(st, "--oracle adds a reference that knows the whole demand path in advance and plays the cheapest possible game. It is not a "
                   "competitor: no policy that learns demand as it happens can beat it, so a policy's cost minus the oracle's is the most that "
                   "policy could ever improve. It is found by linear programming over the game's own balance equations, then replayed in the "
                   "real game to check that the floor is reachable. It needs scipy (the only part of the package that does). It appears as "
                   "a reference row in the results, and as the team 'oracle' in sweeps, so you can compare it in --sql.")
    L += ["", rule("RANDOM DEMAND", W, st), ""]
    L.append(st.dim("  " + pad("setting", 16) + pad("default", 9) + "meaning"))
    for k, base, who, desc in DEMAND_DESCRIPTIONS: L.append("  " + A(pad(k, 16)) + pad(base, 9) + desc)
    L.append("")
    L += _para(st, "By default demand is the fixed path (4 for 4 weeks, then 8) and nothing is random: demand_model=step. "
                   "Pick a random model with --set demand_model=MODEL. Each random model starts from that path and is built from a seed.")
    L += [""] + _para(st, "noisy: each week's demand is the path value plus a normal random number with mean 0 and standard deviation "
                          "demand_noise, rounded to whole cases and never below 0. The size is the same at 4 and at 8; weeks are independent.")
    L += [""] + _para(st, "poisson: each week is a Poisson draw whose mean is the path value (4, then 8). The spread depends on the level "
                          "(standard deviation about 2 at 4 and 2.8 at 8) and cannot be set, so demand_noise is ignored.")
    L += [""] + _para(st, "random_step: demand stays at the first path value (4) and jumps to the last (8) at a random week between 2 and "
                          "the horizon minus 3. There is no other noise, so demand_noise is ignored.")
    L += [""] + _para(st, "seed picks which random path you get. The same seed (and settings) always gives the identical path, so a run "
                          "can be repeated; a different seed gives a different path. Seed 0 is used if you give none, and it does nothing "
                          "while demand_model=step. With the same seed, changing demand_noise keeps the same pattern of ups and downs, only larger or smaller.")
    L += [""] + _para(st, "To study the spread, sweep the seed: --set demand_model=noisy --sweep gamma=0.25,0.5,1 --sweep seed=1:30:1 "
                          "--summary gamma. --summary KEYS gives, for each value of KEYS, the mean, spread, best, median and worst cost "
                          "over the seeds. In --sql, stdev(x) and median(x) work like avg(x).")
    L += ["", rule("LLM PLAYERS AND PROMPTS", W, st), ""]
    L += _para(st, "--llm A: one agent per stage, each sees only its own data. --llm C: one agent sees all stages and orders for everyone. "
                   "--provider mock is free and orders what each stage was just asked for. A real provider needs an API key in the "
                   "environment and costs money; --runs sets how many games.")
    L += [""] + _para(st, "--show-prompt prints what the model would see. --prompt-set FIELD=VALUE switches parts of it: show_costs, "
                          "show_lead_times, show_horizon, show_pipeline, show_budget, history_weeks, persona. Prompts are saved only "
                          "when an LLM-style run is saved (--save).")
    L += ["", rule("SAVED RUNS", W, st), ""]
    L += _para(st, "Nothing is written unless you ask. --save keeps the run in runs/<date>_<hash>/ with config.json (settings, how each "
                   "was set, code version), weeks.csv, summary.json, and decisions.jsonl for LLM runs. The same settings and code give the "
                   "same folder. --report adds report.html. --prune N keeps only the newest N runs. --config FILE reruns saved settings; "
                   "--write-config FILE writes the current ones to edit.")
    L.append("")
    return "\n".join(L)
