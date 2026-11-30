"""python3 -m beergame [options]   (python3 -m beergame --help)
Prints the results screen. Writes nothing unless asked. Nothing here is a result about the paper's LLM agents
unless you run --llm, and then it is a result under OUR prompt wording (see beergame/prompt.py)."""
import argparse, datetime, json, shlex, statistics, sys
from .teams import teams  # noqa: F401  (still importable from here for older scripts)
from . import screen, runs, report, settings
from .ui import auto_style, rule, ACCENT, BORDER, pad
from .llm import LLMConfigError


EPILOG = """\
examples
  python3 -m beergame                                   results screen for the baseline game (writes nothing)
  python3 -m beergame --save                            ... and keep it in runs/
  python3 -m beergame --report                          ... and write report.html next to it
  python3 -m beergame --set horizon=30 --set ship_delay=[2,3,2] --set init_inventory=4
  python3 -m beergame --write-config my.json            write every setting to a file, edit it, then
  python3 -m beergame --config my.json                  use it
  python3 -m beergame --policies                         asks for beta and gamma (number or schedule), compares with baseline
  python3 -m beergame --set beta=steps:0:0.34,8:1       beta 0.34 until week 8, then 1
  python3 -m beergame --set 'beta=[1,1,0.5,0.34]'       one beta per stage (quotes needed in the shell)
  python3 -m beergame --schedule-builder beta           interactive builder for a time-dependent parameter
  python3 -m beergame --mode orchestrator --policies      play only one team (local | orchestrator | both)
  python3 -m beergame --sweep horizon=10:100:10 --sweep integer_orders=true,false --compare integer_orders
  python3 -m beergame --show-prompt C                   what an LLM would be shown (no API call)
  python3 -m beergame --llm A --provider mock --runs 3 --yes     free dry run of the whole LLM path
  python3 -m beergame --llm C --model NAME --runs 1 --save       real run (needs ANTHROPIC_API_KEY or OPENAI_API_KEY)
  python3 -m beergame --prune 10                        keep only the newest 10 saved runs

settings you can --set (game):    n_stages holding_cost backlog_cost order_delay ship_delay production_delay horizon
                                  demand init_inventory init_flow integer_orders info_delay budget names
                                  (order_delay and ship_delay: one number or one per link; demand=step:PRE,POST,N_PRE)
settings you can --set (policy):  beta alpha theta_local (local players)   gamma theta_orchestrator (orchestrator)   theta (both)
schedule forms for policy values: 0.5 | steps:0:0.34,8:1 | ramp:0.34,1 | weekly:v1,v2,... | noisy:base,sd,seed[,lo,hi]
                                  walk:start,sd,seed[,lo,hi] | demand:base,k[,lo,hi] | a list with one entry per stage
prompt fields (--prompt-set):     show_costs show_lead_times show_horizon show_pipeline show_budget history_weeks persona

Nothing is written unless you pass --save, --report or --write-config. Details: beergame/README.md
"""


def build_parser():
    ap = argparse.ArgumentParser(prog="python3 -m beergame", description=__doc__.splitlines()[0], epilog=EPILOG,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    g = ap.add_argument_group("what to keep")
    g.add_argument("--save", action="store_true", help="keep this run in runs/<date>_<hash>/")
    g.add_argument("--report", action="store_true", help="write report.html for this run (saves the run too)")
    g.add_argument("--prune", type=int, metavar="N", help="delete all but the newest N saved runs, then exit")
    g.add_argument("--runs-dir", default="runs")
    g = ap.add_argument_group("changing the game")
    g.add_argument("--config", metavar="FILE", help="JSON (or TOML) file with the settings; see --write-config")
    g.add_argument("--set", action="append", default=[], metavar="KEY=VALUE",
                   help="override one setting, repeatable: --set horizon=30 --set ship_delay=[2,3,2] --set beta=0.5")
    g.add_argument("--write-config", metavar="FILE", help="write the resolved settings to FILE (edit it, pass it to --config), then exit")
    g = ap.add_argument_group("policies")
    g.add_argument("--policies", "--policychange", dest="policychange", action="store_true",
                   help="choose your own policy parameters (number or schedule), compared with the baseline")
    g.add_argument("--beta", help="skip the beta prompt: a number or a schedule such as steps:0:0.34,8:1")
    g.add_argument("--gamma", help="skip the gamma prompt (number or schedule)")
    g.add_argument("--schedule-builder", metavar="PARAM", choices=["beta", "gamma", "alpha", "theta", "theta_local", "theta_orchestrator"],
                   help="interactive utility: build a time-dependent and/or per-stage value for PARAM, preview it, get the --set text")
    g = ap.add_argument_group("LLM players (arm A = one agent per stage with local info, arm C = one agent sees all)")
    g.add_argument("--guide", action="store_true", help="print the guide: what this is, what it does and does not do, every setting")
    g.add_argument("--mode", choices=["both", "local", "orchestrator"], default="both",
                   help="play both teams (default), only the local players, or only the orchestrator")
    g.add_argument("--sweep", action="append", default=[], metavar="KEY=VALUES",
                   help="run a grid of games: --sweep horizon=10:100:10 (a:b:step) or --sweep integer_orders=true,false; repeat for a grid")
    g.add_argument("--compare", metavar="KEY", help="with --sweep: for each combination of the other settings, the gap between the values of KEY")
    g.add_argument("--sql", metavar="SELECT", help="with --sweep or --from-sweep: ask the results a question in SQL (table: results)")
    g.add_argument("--summary", metavar="KEYS", help="after a sweep over seeds: mean, spread, best, median, worst cost for each value of KEYS (e.g. gamma)")
    g.add_argument("--scenario", metavar="BELIEF", help="add the scenario planner: exact | known | learned | fixed:M (what it believes about future demand; needs scipy)")
    g.add_argument("--scenario-paths", type=int, default=30, metavar="N", help="demand futures the planner imagines each week (default 30)")
    g.add_argument("--scenario-weeks", type=int, default=16, metavar="H", help="weeks the planner looks ahead (default 16)")
    g.add_argument("--scenario-commit", type=int, default=1, metavar="K", help="weeks of orders that must be the same in every imagined future (default 1)")
    g.add_argument("--tune", choices=["orchestrator", "local"], help="find the best constants of that team on the --choose-seeds, then report them on fresh --eval-seeds")
    g.add_argument("--tune-grid", action="append", default=[], metavar="KEY=VALUES", help="with --tune: values to try, e.g. gamma=0.1,0.5,1 (repeat per constant; default grid shown in --guide)")
    g.add_argument("--tune-schedule", type=int, metavar="WEEK", help="with --tune: each constant may take one value before this week and another from it on (e.g. the step week)")
    g.add_argument("--choose-seeds", default="1001:1100", metavar="A:B", help="seeds the grid is searched on (default 1001:1100)")
    g.add_argument("--eval-seeds", default="1101:1300", metavar="A:B", help="fresh seeds the winner is played on (default 1101:1300)")
    g.add_argument("--oracle", action="store_true", help="add the oracle (knows the whole demand path; needs scipy) as a reference to the results and sweeps")
    g.add_argument("--cs-costs", action="store_true", help="Clark-Scarf cost mode: holding 2, 1.5, 1, 0.5 (retail to factory), backlog 5 at the customer only; your own --set holding_cost/backlog_cost win")
    g.add_argument("--clark-scarf", type=float, metavar="MEAN", help="benchmark for stationary demand with this weekly mean (distribution from --set demand_model=poisson|noisy, noise from demand_noise)")
    g.add_argument("--note", metavar="TEXT", help="with --sweep --save: the question this sweep asks, written into notes.md")
    g.add_argument("--top", type=int, default=20, help="rows to show in sweep tables (0 = all)")
    g.add_argument("--from-sweep", metavar="FOLDER", help="reload a sweep saved with --save instead of running it again")
    g.add_argument("--explain-policies", action="store_true", help="explain the policy constants beta, alpha, theta and gamma in depth")
    g.add_argument("--show-prompt", choices=["A", "C"], help="print what the model would be shown, no API call, then exit")
    g.add_argument("--llm", choices=["A", "C"], help="play with LLM players. Costs money: needs an API key in the environment")
    g.add_argument("--provider", choices=["anthropic", "openai", "mock"], default="anthropic",
                   help="mock = a fake model for trying the whole pipeline at no cost")
    g.add_argument("--model", help="model name for --llm")
    g.add_argument("--runs", type=int, default=1, help="number of games for --llm (the paper used 30)")
    g.add_argument("--temperature", type=float, help="sampling temperature (the paper does not state it; default: provider's)")
    g.add_argument("--prompt-set", action="append", default=[], metavar="FIELD=VALUE",
                   help="switch a prompt field, e.g. show_pipeline=true history_weeks=5 show_costs=false")
    g.add_argument("--base-url", help="OpenAI-compatible endpoint (other hosts of open models), e.g. https://host/v1/chat/completions")
    g.add_argument("--api-key-env", help="name of the environment variable that holds the key (default: the provider's usual one)")
    g.add_argument("--yes", action="store_true", help="do not ask before spending API calls")
    return ap


def _prompt_spec(items):
    from .prompt import PromptSpec
    from dataclasses import fields
    names = {f.name for f in fields(PromptSpec)}
    kw = {}
    for it in items:
        k, _, v = it.partition("=")
        if k not in names: raise settings.SettingsError(f"unknown prompt field '{k}'. Valid: {', '.join(sorted(names))}")
        try: kw[k] = json.loads(v)
        except json.JSONDecodeError: kw[k] = v
    return PromptSpec(**kw)


def show_prompt(arm, cfg, spec, st):
    from . import play
    from .llm import ScriptedClient, arm_controllers
    seen = []
    def fn(system, user, i):
        seen.append((system, user)); return '{"order_quantity": 4}' if arm == "A" else '{"orders": [4, 4, 4, 4]}'
    client = ScriptedClient(fn)
    play(cfg, arm_controllers(arm, cfg, client, spec))
    picks = [seen[4 * 4 + 0], seen[4 * 4 + cfg.n_stages - 1]] if arm == "A" else [seen[4]]
    labels = ["Retailer, week 5", f"{cfg.role_name(cfg.n_stages - 1)}, week 5"] if arm == "A" else ["orchestrator, week 5"]
    for lab, (sy, us) in zip(labels, picks):
        print(rule(f"PROMPT  {lab}", screen.W, st)); print(st.dim("system:")); print(sy); print(st.dim("\nuser:")); print(us); print()
    print(st.dim("  This wording is ours: the paper discloses the fields and the reply format, not the text."))
    print(st.dim(f"  Switches: {json.dumps(spec.to_dict())}"))


def run_llm(a, res, spec, st):
    from . import play
    from .llm import make_client, arm_controllers, calls_estimate
    if not a.model and a.provider != "mock": raise settings.SettingsError("--llm needs --model NAME")
    a.model = a.model or "mock"
    cfg = res.cfg
    n = calls_estimate(a.llm, cfg, a.runs)
    client = make_client(a.provider, a.model, a.temperature, base_url=a.base_url, api_key_env=a.api_key_env)
    client.check()                                   # no key, no spend
    print(rule("LLM RUN", screen.W, st))
    print(f"  arm {a.llm} · {a.provider}/{a.model} · {a.runs} game(s) · about {n} API calls (more if replies fail to parse)")
    if not a.yes and sys.stdin.isatty():
        if input("  Go ahead? [y/N] ").strip().lower() != "y": print("  cancelled"); return None
    trajs = {}
    for k in range(a.runs):
        trajs[f"LLM arm {a.llm}, game {k + 1}"] = play(cfg, arm_controllers(a.llm, cfg, client, spec))
        t = list(trajs.values())[-1]
        print(st.dim(f"  game {k + 1}/{a.runs}: cost {t.total_cost:.1f}"))
    costs = [t.total_cost for t in trajs.values()]
    fb = sum(1 for t in trajs.values() for w in t.weeks for i in w.decisions.values() if i.get("fallback"))
    print(f"\n  cost  mean {statistics.mean(costs):.1f}" + (f"  sd {statistics.stdev(costs):.1f}" if len(costs) > 1 else "") + f"  min {min(costs):.1f}  max {max(costs):.1f}")
    bws = [t.bullwhip() for t in trajs.values()]
    print("  bullwhip (mean)  " + "  ".join(f"{statistics.mean(b[i] for b in bws):.2f}" for i in range(cfg.n_stages)))
    print(f"  unparseable replies that fell back to repeating the last order: {fb}")
    return trajs, {**client.meta, "arm": a.llm, "prompt": spec.to_dict(), "runs": a.runs}


from .settings import resolve_policy


def run_sweep(a, st):
    from . import sweep
    base = list(a.set) + [f"{k}={v}" for k, v in (("beta", a.beta), ("gamma", a.gamma)) if v is not None]
    seconds = None
    if a.from_sweep:
        rows, swept, mode = sweep.rows_of(sweep.load_db(a.from_sweep)); db = sweep.build_db(rows, swept, mode)
    else:
        swept, mode = sweep.parse_sweep(a.sweep), a.mode
        n = sweep.games_count(swept, mode)
        if n > 2000 and not a.yes:
            if input(f"  {n} games (about {n // 600 + 1} s). Run them? (y/N) ").strip().lower() != "y": return 0
        import time; t0 = time.time()
        rows = sweep.run_grid(swept, base, a.config, mode, oracle=a.oracle); seconds = time.time() - t0
        db = sweep.build_db(rows, swept, mode)
    print()
    for line in sweep.results_table(st, rows, swept, mode, (3 if a.summary and a.top == 20 else a.top), seconds): print(line)
    if a.compare:
        for line in sweep.compare_view(st, rows, swept, a.compare, a.top): print(line)
    if a.summary:
        text = sweep.summary_sql(a.summary, swept)
        cols, data = sweep.run_sql(db, text)
        for line in sweep.sql_view(st, cols, data, f"Summary over the other swept values (seeds): {text}"): print(line)
    if a.sql:
        cols, data = sweep.run_sql(db, a.sql)
        for line in sweep.sql_view(st, cols, data, a.sql): print(line)
    if a.save and not a.from_sweep:
        folder, created = sweep.save(rows, swept, mode, base, a.config, root=a.runs_dir, command="python3 -m beergame " + shlex.join(sys.argv[1:]), note=a.note)
        print(st.dim(f"  saved -> {folder}/  (results.csv, results.sqlite, sweep.json, notes.md)" if created else f"  already saved -> {folder}/"))
        print(st.dim(f"  ask it again later: python3 -m beergame --from-sweep {folder} --sql \"SELECT ...\""))
    elif not a.save or a.from_sweep:
        multi = [k for k, v in swept if len(v) > 1][:2]
        print(st.fg("── NEXT ", BORDER) + st.fg("─" * 90, BORDER))
        rows_ = [(f"--compare {k}", f"the gap between the values of {k}, and where it is larger") for k in multi]
        rows_.append(('--sql "SELECT ..."', "ask your own question of the results (table: results)"))
        if not a.from_sweep: rows_.append(("--save", "keep the results in runs/sweeps/ to query later with --from-sweep"))
        for flag, text in rows_:
            print("  " + st.fg(pad(flag, 26), ACCENT, True) + st.dim(text))
        print(st.dim("  Nothing is written unless you ask."))
    return 0


def main(argv=None):
    a = build_parser().parse_args(argv); st = auto_style()
    if a.cs_costs:
        from .clark_scarf import CS_COSTS
        mine = {s.split("=", 1)[0].strip() for s in a.set}
        a.set = list(a.set) + [f"{k}={json.dumps(v)}" for k, v in CS_COSTS.items() if k not in mine]
    try:
        if a.explain_policies:
            from . import policy_guide
            print(policy_guide.render(st)); return 0
        if a.guide:
            from . import guide
            print(guide.render(st)); return 0
        if a.prune is not None:
            gone = runs.prune(a.runs_dir, a.prune)
            print(f"removed {len(gone)} saved run(s); kept the newest {a.prune}"); return 0
        res = settings.resolve(a.config, a.set, a.beta, a.gamma)
        spec = _prompt_spec(a.prompt_set)
        if a.schedule_builder:
            from . import builder
            built = builder.run(a.schedule_builder, res.cfg, st, config_path=None, offer_run=True)
            if built.run_now:
                text = json.dumps(built[0]) if isinstance(built[0], list) else str(built[0])
                again = ["--set", f"{a.schedule_builder}={text}"] + (["--config", a.config] if a.config else [])
                for x in a.set: again += ["--set", x]
                print(); return main(again)
            return 0
        if a.write_config:
            json.dump(settings.to_file_dict(res), open(a.write_config, "w"), indent=2)
            print(f"wrote {a.write_config}. Edit it, then: python3 -m beergame --config {a.write_config}"); return 0
        if a.show_prompt:
            show_prompt(a.show_prompt, res.cfg, spec, st); return 0
        if a.llm:
            out = run_llm(a, res, spec, st)
            if out and (a.save or a.report):
                trajs, meta = out
                folder, created = runs.save(res.cfg, trajs, None, {**res.params, "llm": meta}, root=a.runs_dir, provenance=res.provenance, meta=meta)
                print(st.dim(f"  saved -> {folder}/ (decisions.jsonl holds every prompt and reply)"))
            return 0
        if a.tune:
            from . import tune as _tune, sweep as _sweep
            grid = dict(_tune.DEFAULT_GRIDS[a.tune]); parsed = dict(_sweep.parse_sweep(a.tune_grid))
            grid.update(parsed)
            if a.tune_grid and not a.tune_schedule: grid = {k: v for k, v in grid.items() if k in parsed}
            r = _tune.tune(a.tune, grid, _tune.seeds_of(a.choose_seeds), _tune.seeds_of(a.eval_seeds), list(a.set), a.config, a.tune_schedule, a.oracle)
            for line in _tune.view(st, r): print(line)
            return 0
        if a.clark_scarf is not None:
            from . import clark_scarf
            model = res.demand_gen["demand_model"] if res.demand_gen["demand_model"] in ("poisson", "noisy") else "poisson"
            for line in clark_scarf.view(st, res.cfg, a.clark_scarf, model, res.demand_gen["demand_noise"]): print(line)
            return 0
        if a.sweep or a.from_sweep:
            return run_sweep(a, st)
        if a.compare or a.sql:
            raise settings.SettingsError("--compare and --sql need --sweep (to run one) or --from-sweep FOLDER (to reload one)")
    except (settings.SettingsError, LLMConfigError) as e:
        print(f"error: {e}", file=sys.stderr); return 2
    cfg = res.cfg
    if a.cs_costs:
        from .clark_scarf import mode_status
        ok, why = mode_status(cfg)
        print(st.fg("  Clark-Scarf cost mode", ACCENT, True) + st.dim(": backlog is charged at the customer only and holding falls upstream, as a single owner of the whole chain would count it. "
              + ("The Clark-Scarf levels are exactly optimal for stationary, known demand: try --clark-scarf 4." if ok else "Not exact here: " + "; ".join(why) + ".")))
    extra, prow, params = None, None, dict(res.params)
    pol = dict(res.policy)
    scen = None
    if a.scenario:
        from . import scenario as _sc
        gen = res.demand_gen
        try:
            _sc.Belief.parse(a.scenario)
            if a.scenario.startswith("known") and gen["demand_model"] == "random_step":
                raise ValueError("with demand_model=random_step the step week is random, so there is no schedule to know; use learned, fixed:M or exact")
        except ValueError as e:
            print(f"error: {e}", file=sys.stderr); return 2
        scen = {"belief": a.scenario, "paths": a.scenario_paths, "weeks": a.scenario_weeks, "commit": a.scenario_commit,
                "model": gen["demand_model"], "noise": gen["demand_noise"], "base": res.base_demand, "seed": gen["seed"]}
    data = screen.run_all(cfg, a.mode, oracle=a.oracle, scenario=scen)
    if a.mode != "both":
        theirs = set(screen.TOWER_KEYS if a.mode == "local" else screen.LOCAL_KEYS) & set(pol)
        for k in sorted(theirs):
            if not k.startswith("theta"): print(st.dim(f"  note: {k} belongs to the other mode and is ignored with --mode {a.mode}"))
            pol.pop(k)
    if a.policychange or pol:
        if a.mode == "local": groups = ["local"]
        elif a.mode == "orchestrator": groups = ["tower"]
        else:
            groups = ["local"] if set(pol) & set(screen.LOCAL_KEYS) and not set(pol) & set(screen.TOWER_KEYS) and not a.policychange else \
                     ["tower"] if set(pol) and set(pol) <= set(screen.TOWER_KEYS) and not a.policychange else ["local", "tower"]
        # the main page first, so the questions sit at the bottom of the screen, right under the cursor
        print(screen.render(st, data=data, changed=res.changed, with_next=False, mode=a.mode, demand_gen=res.demand_gen))
        print()
        if a.policychange:
            for line in screen.policies_intro(st, groups): print(line)
            asked = [k for k in (("beta",) if "local" in groups else ()) + (("gamma",) if "tower" in groups else ()) if k not in pol]
            while True:
                for k in asked:
                    v = screen.ask_spec(st, k, cfg, per_role_ok=(k != "gamma"))
                    params.pop(k, None)
                    if v != 1.0: params[k] = v
                    pol.update(resolve_policy({k: v}, cfg))
                if screen.confirm_choices(st): break
            print()
        prow = screen.policy_runs(cfg, pol, groups)
        for line in screen.policy_section(st, prow, pol, cfg, groups): print(line)
        print()
        for line in screen.next_section(st): print(line)
    else:
        print(screen.render(st, data=data, changed=res.changed, mode=a.mode, demand_gen=res.demand_gen))
    if a.save or a.report:
        cfg, trajs, grid = data
        all_trajs = dict(trajs)
        for name, who, t in (prow or []):
            if who == "yours": all_trajs[f"policies: {name}"] = t
        if a.mode != "both": params["mode"] = a.mode
        folder, created = runs.save(cfg, all_trajs, grid, params, root=a.runs_dir, provenance=res.provenance)
        print()
        print(st.dim(f"  saved -> {folder}/" if created else f"  already saved (same config and code) -> {folder}/"))
        if a.report:
            path = report.write(folder, cfg, trajs, grid, screen.COMBOS, policy_rows=prow, today=datetime.date.today().isoformat())
            print(st.dim(f"  report -> {path}"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
