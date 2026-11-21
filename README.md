# beergame

A small, dependency-free simulator of the Beer Distribution Game, built to study how ordering policies
(and LLM players) behave, and to make explicit which settings of a published experiment are
disclosed and which are assumed.

> **Unofficial.** This is an independent reproduction attempt of the game described in
> arXiv:2605.17036 (Long, Simchi-Levi et al.). It is not affiliated with the authors, and it does not
> claim to reproduce their numbers.

## Quick start

```
python3 -m beergame                      # baseline results
python3 -m beergame --guide              # what this is, what it does and does not do, every setting
python3 -m beergame --policies           # choose beta and gamma, compare with the baseline
python3 -m beergame --explain-policies   # the four policy constants in depth
python3 -m pytest -q test_beergame.py test_beer_game.py
```

Run the commands from the folder that contains `beergame/`. Python 3 only; nothing to install.

## Status (read this first)

| Part | State |
|---|---|
| Game engine, automatic policies, schedules, saved runs, report | working, tested (40 tests) |
| Baseline settings the paper states (4 stages, costs, delays, 20 weeks, demand) | as published |
| Starting stock, starting flow, whole-case orders, budget | **assumed by us, unconfirmed**; the sensitivity table shows how much they matter |
| Orchestrator constant gamma | **our own rule**, not a published parameter |
| LLM players (Anthropic / OpenAI clients) | **never run against a live service**; a free mock provider exercises the whole path |
| LLM prompt wording | **ours**; the paper discloses fields and reply format only |
| Julia / Catlab version, Haskell Clark-Scarf, human-player arm | not built or not run |

## Layout

`beergame/` is the package (`beergame/README.md` has the architecture). `SPEC.md` and `beer_game.py` are the
earlier single-file simulator, kept so the refactor is tested for exact equivalence.

## Licence

MIT.

This is an unofficial reproduction attempt of the setup in Long, Simchi-Levi et al. (arXiv:2605.17036).
It is not affiliated with the authors, and the licence covers this code only, not the paper.
