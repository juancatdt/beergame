# beergame: a policy-free Beer Game environment

(Not to be confused with `beer_game.py` in the parent folder, the earlier SPEC.md simulator, which is kept as
the oracle that the equivalence test compares against.)

## Architecture

```
config.py    GameConfig (rules only) + presets mit_baseline(), legacy_spec()
env.py       BeerGame: dynamics, state, local observations, cost accounting, logging. Imports no decision code.
control.py   Controller / Agent / Decision, play(), Trajectory (metrics, CSV)
policies.py  StermanAgent, EchelonTower, OrderWhatYouReceive, ConstantOrder (all built on Controller)
```

A week has two phases because agents decide after fulfilment: `begin_week()` returns local observations,
`end_week(orders)` coerces the orders and advances. `play(cfg, controllers)` runs a whole game.

A `Controller` decides the orders of its `roles` and reads the observations of its `visible` roles, `lag`
weeks stale. One stage seeing itself is a local agent; all stages seeing all is a control tower; a stage range is
a partial orchestrator. Controllers receive `Observation` objects only, never the environment.

## Run

```
python3 -m beergame                  # rules provenance, teams on mit_baseline, sensitivity to conventions
python3 -m unittest -v test_beergame # environment tests (run from the parent folder)
```

```python
from beergame import mit_baseline, play, decentralized_team, EchelonTower
cfg = mit_baseline(init_inventory=4, integer_orders=False)      # any field can be overridden
t = play(cfg, decentralized_team(cfg, beta=0.34))               # or play(cfg, [EchelonTower(4, gamma=0.5)])
print(t.total_cost, t.bullwhip()); t.to_csv("run.csv")
```

## What mit_baseline fixes, and what it only assumes

Read from Long, Simchi-Levi et al. (arXiv:2605.17036): four echelons, holding 0.50, backlog 1.00, order delay 1,
shipping delay 2, demand 4,4,4,4 then 8, 20 weeks, orders clipped at zero.

Assumed, not confirmed (see `FIELD_SOURCES`): initial inventory 12 and 4 in every pipeline slot (classic-game
convention, from memory), whole-case orders, factory production delay equal to the shipping delay. The within-week
order of events is also a convention (documented in `env.py`). Not implemented: the paper's "budget" constraint,
because I could not find what it means.

## Tests, in one line each

Exact equivalence with the earlier simulator for the decentralized and tower policies on both scenarios;
closed-form cost at steady demand; goods conservation, non-negativity and the local `on_order` identity on 216
random configurations (2 to 6 stages, delays 1 to 4, real and integer orders); lag and visibility; coercion; the environment imports no decision code; every config field
has a provenance label.


## Running it

`python3 -m beergame --guide` prints the full guide: what this is, what it does and does not do, and every setting with its default and source (generated from the code).

    python3 -m beergame                  # results screen (colour in a terminal; NO_COLOR=1 for plain text)
    python3 -m beergame --policies       # (--policychange also works) asks for beta and gamma; compares with beta=1 and gamma=1
    python3 -m beergame --save           # keeps the run in runs/<date>_<confighash>_<codehash>/
    python3 -m beergame --report         # also writes report.html there (standard library only)
    python3 -m beergame --prune 10       # keep only the newest 10 saved runs

Nothing is written unless `--save` or `--report` is given. The same config and code is never saved twice;
`runs/last/` is a copy that is overwritten each time. `--beta` and `--gamma` skip the prompts.


## Changing the game (M1)

    python3 -m beergame --set horizon=30 --set ship_delay=[2,3,2] --set init_inventory=4
    python3 -m beergame --set budget=300 --set info_delay=1 --set beta=0.5
    python3 -m beergame --write-config my.json      # write every resolved setting; edit; then
    python3 -m beergame --config my.json --set gamma=0.7

Precedence: defaults < file < `--set`. Settings changed from the defaults are tagged CHANGED on the screen, and every
saved run records where each value came from (`config.json`, key `provenance`). Unknown keys are rejected with a
suggestion. Overriding `horizon` alone regenerates the 4-then-8 demand; `--set demand=step:4,8,6` builds a step path.

- `order_delay`, `ship_delay`: one number, or one per link (link i joins stage i and its supplier i+1).
- `info_delay`: weeks of extra staleness on what a controller sees of OTHER stages (its own books stay fresh).
- `budget`: cap on cumulative cases ordered, per stage. The paper has a fixed budget of undisclosed size ("orders
  not allowed to exceed available funds"); our reading as a cumulative cap is UNCONFIRMED. Default: none.

## LLM players

    python3 -m beergame --show-prompt A                   # what each stage would be shown (no API call)
    python3 -m beergame --show-prompt C --prompt-set show_pipeline=true --prompt-set history_weeks=5
    export ANTHROPIC_API_KEY=...                          # or OPENAI_API_KEY
    python3 -m beergame --llm A --provider anthropic --model MODEL --runs 1 --save

Arm A is one agent per stage with local information; arm C is one agent that sees every stage and orders for all.
The prompt wording is OURS (the paper discloses the fields and the reply format, not the text); the switches in
`beergame/prompt.py` let you test how much wording and information matter. A reply that cannot be parsed is retried
twice, then repeats the last order, and is counted. Every prompt and reply goes to `decisions.jsonl` in the run folder.
The API clients use only the standard library and have NOT been run live from the workspace this was built in: try one
cheap call first. Arms B' and H are not built yet.


## Time-varying and per-stage parameters (M2)

Sterman's `theta`, `alpha`, `beta` (local players) and the tower's `gamma` (and `theta`) can be a number, a schedule,
or - for the local ones - a list with one entry per stage.

    --set beta=steps:0:0.34,8:1              0.34 until week 8, then 1
    --set 'beta=[1,1,"steps:0:1,8:0.5",0.34]'   one entry per stage (needs quotes in the shell)
    --set gamma=ramp:0.5,1                   straight line over the game
    --set beta=noisy:0.5,0.1,7,0,1           random each week: base, sd, seed, lo, hi (reproducible)
    --set beta=walk:0.5,0.05,7,0,1           random walk
    --set beta=demand:1,0.5,0,1.5            follows the customer demand path: base + k*(d_t/d_(t-1) - 1)   (our rule)
    --set beta=weekly:1,1,0.5,...            one value per week

`python3 -m beergame --schedule-builder beta` asks questions, previews the result week by week, prints the exact
`--set` text, and can write it into a config file. A single random spec given for all stages is one shared signal; use a
list with different seeds for independent ones. Values are range-checked. The tower is one decision-maker, so `gamma`
takes one schedule, not a list. The screen shows every non-constant parameter in a SCHEDULES section.

## Other hosts and open models

    --provider openai --base-url https://HOST/v1/chat/completions --api-key-env MY_KEY_NAME --model NAME

works for services that speak the OpenAI chat format (many hosts of open models do).


## Modes and sweeps

- `--mode local|orchestrator|both` plays one team or both. Local players use beta, alpha and `theta_local`; the
  orchestrator uses gamma and `theta_orchestrator`. `--set theta=0.5` sets both thetas; a specific one wins.
- `--sweep KEY=a:b:step` (or `KEY=v1,v2`) runs a grid of deterministic games; repeat it for combinations.
  `--compare KEY` lists the gap between the values of KEY for each combination of the other swept settings, and
  where the gap is larger. `--sql "SELECT ..."` queries the results (table `results`). `--save` writes
  `runs/sweeps/<date>_<hash>/` (results.csv, results.sqlite, sweep.json); `--from-sweep FOLDER` reloads it.
  Random demand is not part of sweeps yet.


### Recording a sweep
`--sweep ... --save --note "the question"` writes `runs/sweeps/<date>_<hash>/` with results.csv, results.sqlite, sweep.json and a `notes.md` template (question, command, grid, result, conjectures, status) to fill in by hand. The results table includes `service_level`: the share of weeks in which the retailer ends with no backlog.
