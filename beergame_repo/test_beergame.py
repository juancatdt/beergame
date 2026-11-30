"""Tests for the policy-free environment (package `beergame`).

Run from /home/claude:  python3 -m unittest -v test_beergame
"""
import ast
import itertools
import os
import random
import unittest

import beer_game as legacy                       # the earlier simulator, used as an oracle
import beergame
from beergame import (Agent, BeerGame, Controller, Decision, EchelonTower, FIELD_SOURCES, GameConfig,
                      OrderWhatYouReceive, StermanAgent, decentralized_team, legacy_spec, mit_baseline, play)

TOL = 1e-9


class LegacyEquivalence(unittest.TestCase):
    """The refactor must reproduce the earlier simulator exactly, for all three policies and both scenarios."""

    def test_trajectories_match(self):
        makers = {
            "decentralized": lambda cfg: decentralized_team(cfg),
            "tower": lambda cfg: [EchelonTower(cfg.n_stages, gamma=1.0)],
            "tower_smooth": lambda cfg: [EchelonTower(cfg.n_stages, gamma=0.5)],
        }
        for sname, demand in legacy.scenarios().items():
            cfg = legacy_spec(demand)
            for pname, make in makers.items():
                old = legacy.simulate(legacy.POLICIES[pname](), demand)
                new = play(cfg, make(cfg)).weeks
                self.assertEqual(len(old), len(new))
                for a, b in zip(old, new):
                    tag = f"{sname}/{pname}/week {a['t']}"
                    for i in range(4):
                        self.assertAlmostEqual(a["orders"][i], b.orders[i], delta=TOL, msg=tag)
                        self.assertAlmostEqual(a["inv"][i], b.inventory[i], delta=TOL, msg=tag)
                        self.assertAlmostEqual(a["bl"][i], b.backlog[i], delta=TOL, msg=tag)
                    self.assertAlmostEqual(a["cost"], b.cost, delta=TOL, msg=tag)


class ClosedForm(unittest.TestCase):
    def test_steady_demand_cost(self):
        """Constant demand 4 and order-what-you-receive: stock never moves, so cost is known exactly."""
        for inv0 in (4.0, 12.0):
            cfg = mit_baseline(demand=(4.0,) * 20, init_inventory=inv0)
            traj = play(cfg, [OrderWhatYouReceive(i) for i in range(4)])
            self.assertAlmostEqual(traj.total_cost, 20 * 4 * 0.5 * inv0, delta=TOL)
            self.assertEqual(traj.peak_backlog, 0.0)


class Invariants(unittest.TestCase):
    def test_random_play_on_many_configs(self):
        grid = itertools.product((2, 3, 4, 6), (1, 2, 3), (1, 2, 3), (None, 1, 4), (True, False))
        for k, (n, od, sd, pd, integer) in enumerate(grid):
            rng = random.Random(k)                  # deterministic: the same games every run
            demand = tuple(float(rng.randint(0, 12)) for _ in range(30))
            cfg = GameConfig(n_stages=n, order_delay=od, ship_delay=sd, production_delay=pd, horizon=30,
                             demand=demand, integer_orders=integer)
            env = BeerGame(cfg)
            tag = f"n={n} od={od} sd={sd} pd={pd} int={integer}"

            def goods():
                return sum(env.inv) + sum(sum(q) for q in env.ship)

            g_prev = goods()
            for t in range(cfg.horizon):
                obs = env.begin_week()
                for i in range(n):          # the locally computed on_order equals the structural quantity
                    struct = sum(env.ship[i]) + ((sum(env.order_pipe[i]) + env.bl[i + 1]) if i < n - 1 else 0.0)
                    self.assertAlmostEqual(obs[i].on_order, struct, delta=TOL, msg=f"{tag} week {t} stage {i}")
                rec = env.end_week([rng.uniform(-2, 20) for _ in range(n)])
                for i in range(n):
                    self.assertGreaterEqual(rec.inventory[i], -TOL, tag)
                    self.assertGreaterEqual(rec.backlog[i], -TOL, tag)
                    self.assertTrue(rec.inventory[i] < TOL or rec.backlog[i] < TOL, tag)
                    self.assertGreaterEqual(rec.orders[i], 0.0, tag)
                    if integer:
                        self.assertEqual(rec.orders[i], round(rec.orders[i]), tag)
                        self.assertEqual(rec.inventory[i], round(rec.inventory[i]), tag)
                g_now = goods()
                self.assertAlmostEqual(g_now - g_prev, rec.orders[n - 1] - rec.shipped[0], delta=TOL,
                                       msg=f"goods conservation, {tag} week {t}")
                g_prev = g_now

    def test_misuse_is_rejected(self):
        env = BeerGame(mit_baseline())
        with self.assertRaises(RuntimeError):
            env.end_week([4] * 4)
        with self.assertRaises(RuntimeError):
            env.observations()
        env.begin_week()
        with self.assertRaises(RuntimeError):
            env.begin_week()
        with self.assertRaises(ValueError):
            env.end_week([4, 4, float("nan"), 4])


class Coercion(unittest.TestCase):
    def test_clip_and_round_half_up(self):
        env = BeerGame(mit_baseline())
        env.begin_week()
        rec = env.end_week([3.5, -2.0, 3.49, 0.5])
        self.assertEqual(rec.raw_orders, (3.5, -2.0, 3.49, 0.5))
        self.assertEqual(rec.orders, (4.0, 0.0, 3.0, 1.0))

    def test_real_valued_mode_keeps_fractions(self):
        env = BeerGame(mit_baseline(integer_orders=False))
        env.begin_week()
        rec = env.end_week([3.5, 2.25, 3.49, 0.5])
        self.assertEqual(rec.orders, (3.5, 2.25, 3.49, 0.5))


class Interface(unittest.TestCase):
    def test_lag_gives_stale_views(self):
        seen = []

        class Spy(Controller):
            def decide(self, week, views):
                seen.append((week, views[0].week))
                return Decision({i: 4.0 for i in self.roles})

        cfg = mit_baseline()
        play(cfg, [Spy(roles=range(4), lag=2)])
        self.assertEqual(seen, [(t, max(0, t - 2)) for t in range(cfg.horizon)])

    def test_agent_cannot_see_other_stages(self):
        views_seen = []

        class Spy(Agent):
            def decide(self, week, views):
                views_seen.append(set(views))
                return Decision({self.roles[0]: 4.0})

        play(mit_baseline(), [Spy(i) for i in range(4)])
        self.assertTrue(all(len(v) == 1 for v in views_seen))

    def test_roles_must_be_covered_exactly_once(self):
        cfg = mit_baseline()
        with self.assertRaises(ValueError):
            play(cfg, [OrderWhatYouReceive(i) for i in range(3)])
        with self.assertRaises(ValueError):
            play(cfg, [OrderWhatYouReceive(i) for i in range(4)] + [OrderWhatYouReceive(0)])

    def test_mixed_team_local_and_orchestrator(self):
        """An orchestrator over stages 0-1 next to local agents at 2-3: the shape milestone M7 needs."""
        class Segment(Controller):
            def decide(self, week, views):
                return Decision({r: views[r].incoming_order for r in self.roles})

        cfg = mit_baseline()
        traj = play(cfg, [Segment(roles=(0, 1)), OrderWhatYouReceive(2), OrderWhatYouReceive(3)])
        self.assertEqual(len(traj.weeks), cfg.horizon)


class Hollow(unittest.TestCase):
    def test_core_modules_import_no_decision_code(self):
        pkg = os.path.dirname(beergame.__file__)
        for fname in ("env.py", "config.py"):
            with open(os.path.join(pkg, fname)) as fh:
                tree = ast.parse(fh.read())
            names = set()
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom):
                    names.add(node.module or "")
                    names.update(a.name for a in node.names)
                elif isinstance(node, ast.Import):
                    names.update(a.name for a in node.names)
            self.assertFalse({"policies", "control"} & {n.split(".")[-1] for n in names}, f"{fname}: {names}")

    def test_every_config_field_has_a_source_label(self):
        fields = set(GameConfig.__dataclass_fields__)
        self.assertEqual(fields, set(FIELD_SOURCES), "every config field needs a provenance label")


class SensitiveDefaults(unittest.TestCase):
    def test_mit_baseline_matches_disclosed_parameters(self):
        cfg = mit_baseline()
        self.assertEqual(cfg.n_stages, 4)
        self.assertEqual(cfg.holding_cost, (0.5,) * 4)
        self.assertEqual(cfg.backlog_cost, (1.0,) * 4)
        self.assertEqual((cfg.order_delay, cfg.ship_delay, cfg.horizon), (1, 2, 20))
        self.assertEqual(cfg.demand, (4.0,) * 4 + (8.0,) * 16)
        self.assertEqual([cfg.lead_time(i) for i in range(4)], [3, 3, 3, 2])

    def test_horizon_override_regenerates_demand(self):
        cfg = mit_baseline(horizon=30)
        self.assertEqual(cfg.demand, (4.0,) * 4 + (8.0,) * 26)


if __name__ == "__main__":
    unittest.main()


# ---- results screen, saving, report (no optional dependencies) ----
def test_screen_runs_without_color_and_says_baseline():
    import os
    from beergame import screen
    from beergame.ui import Style
    out = screen.render(Style(False))
    assert "\x1b" not in out and "baseline" in out and "paper" not in out.lower()
    assert "--save" in out and "--report" in out and "--policies" in out


def test_save_is_deduplicated_and_prunable(tmp_path):
    from beergame import screen, runs
    cfg, trajs, grid = screen.run_all()
    f1, c1 = runs.save(cfg, trajs, grid, root=str(tmp_path))
    f2, c2 = runs.save(cfg, trajs, grid, root=str(tmp_path))
    assert c1 and not c2 and f1 == f2
    assert (tmp_path / "last" / "weeks.csv").exists()
    runs.save(cfg, trajs, grid, params={"beta": 0.5}, root=str(tmp_path))
    assert len(runs.prune(str(tmp_path), keep=1)) == 1


def test_report_is_self_contained(tmp_path):
    from beergame import screen, report
    cfg, trajs, grid = screen.run_all()
    p = report.write(str(tmp_path), cfg, trajs, grid, screen.COMBOS, today="x")
    s = open(p, encoding="utf-8").read()
    assert "<svg" in s and "http://" not in s.replace("http://www.w3.org", "") and "paper" not in s.split("<h2>Settings")[0].lower()


def test_policychange_baselines():
    from beergame import screen
    rows = screen.policy_runs(mit_baseline(), {"beta": 1.0, "gamma": 1.0})
    assert abs(rows[0][2].total_cost - rows[1][2].total_cost) < 1e-9 and abs(rows[2][2].total_cost - rows[3][2].total_cost) < 1e-9


# ---- M1 remainder: per-link delays, info delay, budget, settings, prompts, LLM runner ----
def test_per_link_delays_keep_every_invariant():
    rng = random.Random(7)
    for k in range(60):
        n = rng.choice((2, 3, 4, 5))
        od = tuple(rng.randint(1, 3) for _ in range(n - 1)); sd = tuple(rng.randint(1, 3) for _ in range(n - 1))
        cfg = GameConfig(n_stages=n, order_delay=od, ship_delay=sd, production_delay=rng.choice((None, 1, 3)),
                         horizon=25, demand=tuple(float(rng.randint(0, 12)) for _ in range(25)),
                         integer_orders=rng.choice((True, False)), budget=rng.choice((None, 150.0)))
        env = BeerGame(cfg)
        goods = lambda: sum(env.inv) + sum(sum(q) for q in env.ship)
        g_prev = goods(); spent = [0.0] * n
        for t in range(cfg.horizon):
            obs = env.begin_week()
            for i in range(n):
                struct = sum(env.ship[i]) + ((sum(env.order_pipe[i]) + env.bl[i + 1]) if i < n - 1 else 0.0)
                assert abs(obs[i].on_order - struct) < 1e-9, (k, t, i)
            rec = env.end_week([rng.uniform(-2, 25) for _ in range(n)])
            for i in range(n):
                spent[i] += rec.orders[i]
                if cfg.budget is not None:
                    assert spent[i] <= cfg.budget[i] + 1e-9
            g_now = goods()
            assert abs((g_now - g_prev) - (rec.orders[n - 1] - rec.shipped[0])) < 1e-9, (k, t)
            g_prev = g_now


def test_scalar_and_vector_delays_agree_and_lead_times_follow_links():
    a = GameConfig(order_delay=2, ship_delay=3)
    b = GameConfig(order_delay=(2, 2, 2), ship_delay=(3, 3, 3))
    assert [a.lead_time(i) for i in range(4)] == [b.lead_time(i) for i in range(4)] == [5, 5, 5, 3]
    c = GameConfig(order_delay=(1, 2, 3), ship_delay=(1, 1, 4), production_delay=2)
    assert [c.lead_time(i) for i in range(4)] == [2, 3, 7, 2]
    try:
        GameConfig(ship_delay=(1, 2))
        assert False
    except ValueError:
        pass


def test_budget_clips_and_is_visible_to_the_player():
    cfg = mit_baseline(budget=10.0)
    env = BeerGame(cfg)
    assert env.begin_week()[0].budget_left == 10.0
    rec = env.end_week([7, 7, 7, 7])
    assert rec.orders == (7.0, 7.0, 7.0, 7.0)
    assert env.begin_week()[0].budget_left == 3.0
    rec = env.end_week([7, 7, 7, 7])
    assert rec.raw_orders == (7.0,) * 4 and rec.orders == (3.0,) * 4
    assert mit_baseline().budget is None and BeerGame(mit_baseline()).begin_week()[0].budget_left is None


def test_info_delay_staleness_applies_to_other_stages_only():
    seen = {}

    class Spy(Controller):
        def decide(self, week, views):
            seen[week] = {r: v.week for r, v in views.items()}
            return Decision({r: 4 for r in self.roles})

    play(mit_baseline(info_delay=2), [Spy(roles=(0,), visible=(0, 1), name="spy"),
                                      Agent_const(1), Agent_const(2), Agent_const(3)])
    assert seen[5] == {0: 5, 1: 3}                      # own books fresh, the other stage 2 weeks old
    assert seen[1] == {0: 1, 1: 0}


def Agent_const(role):
    class C(beergame.Agent):
        def act(self, obs): return 4
    return C(role)


def test_settings_set_file_and_errors(tmp_path):
    from beergame import settings as S
    r = S.resolve(None, ["horizon=30", "ship_delay=[2,3,2]", "beta=0.5", "demand=step:4,8,6"])
    assert r.cfg.horizon == 30 and r.cfg.ship_delay == (2, 3, 2) and r.params == {"beta": 0.5}
    assert r.cfg.demand[5] == 4.0 and r.cfg.demand[6] == 8.0 and len(r.cfg.demand) == 30
    assert r.provenance["horizon"] == "--set" and r.provenance["init_flow"] == "default"
    r2 = S.resolve(None, ["horizon=30"]); assert len(r2.cfg.demand) == 30 and "derived" in r2.provenance["demand"]
    for bad in (["ship_dely=3"], ["horizon"], ["init_inventory=-1"], ["beta=x"]):
        try:
            S.resolve(None, bad); assert False, bad
        except S.SettingsError:
            pass
    import json
    path = tmp_path / "c.json"; path.write_text(json.dumps(S.to_file_dict(r)))
    r3 = S.resolve(str(path)); assert r3.cfg == r.cfg and r3.provenance["horizon"] == "file"


def test_cli_error_exit_code_and_write_config(tmp_path, capsys):
    from beergame.__main__ import main
    assert main(["--set", "nope=1"]) == 2
    assert main(["--set", "horizon=12", "--write-config", str(tmp_path / "x.json")]) == 0
    assert main(["--config", str(tmp_path / "x.json"), "--save", "--runs-dir", str(tmp_path / "runs")]) == 0
    import json, glob
    rec = json.load(open(glob.glob(str(tmp_path / "runs" / "2*" / "config.json"))[0]))
    assert rec["config"]["horizon"] == 12 and rec["provenance"]["horizon"] == "file"


def test_prompt_switches_and_parsing():
    from beergame.prompt import PromptSpec, render_local, render_tower, parse_local, parse_tower
    cfg = mit_baseline(budget=100.0)
    obs = BeerGame(cfg); o = obs.begin_week()
    s0, u0 = render_local(o[0], cfg, PromptSpec())
    assert "Remaining order budget: 100" in u0 and "in transit" not in u0 and "order_quantity" in s0
    s1, u1 = render_local(o[0], cfg, PromptSpec(show_pipeline=True, show_budget=False, show_costs=False))
    assert "in transit" in u1 and "budget" not in u1 and "costs" not in s1
    assert "[1] Retailer" in render_tower(o, cfg, PromptSpec())[1]
    assert parse_local('{"order_quantity": 12}\nthanks') == 12.0 and parse_local("about 12") is None
    assert parse_tower('{"orders": [1, 2.5, 3, 4]}', 4) == [1, 2.5, 3, 4] and parse_tower('{"orders": [1, 2]}', 4) is None


def test_llm_agents_with_a_scripted_model_and_fallback():
    from beergame.llm import ScriptedClient, arm_controllers
    cfg = mit_baseline()
    c = ScriptedClient(lambda s, u, i: '{"order_quantity": 5}')
    t = play(cfg, arm_controllers("A", cfg, c))
    assert c.calls == 4 * cfg.horizon and t.weeks[3].orders == (5.0,) * 4
    assert t.weeks[0].decisions["LLM[0]"]["parsed"] == 5.0 and "prompt" in t.weeks[0].decisions["LLM[0]"]
    c = ScriptedClient(lambda s, u, i: "I refuse")
    t = play(cfg, arm_controllers("C", cfg, c))
    assert all(w.decisions["LLMTower"]["fallback"] for w in t.weeks) and c.calls == 3 * cfg.horizon   # 1 try + 2 retries
    assert all(w.orders == (4.0,) * 4 for w in t.weeks)      # unparseable replies repeat the last order (4 at the start)
    c = ScriptedClient(lambda s, u, i: "bad" if i % 3 == 0 else '{"orders": [4, 4, 4, 4]}')
    t = play(cfg, arm_controllers("C", cfg, c))
    assert not any(w.decisions["LLMTower"]["fallback"] for w in t.weeks)               # a retry recovers


def test_http_clients_build_the_documented_requests():
    from beergame.llm import AnthropicClient, OpenAIClient
    got = {}
    def post(url, headers, body, timeout):
        got.update(url=url, headers=headers, body=body)
        return {"content": [{"type": "text", "text": '{"order_quantity": 4}'}]} if "anthropic" in url else \
               {"choices": [{"message": {"content": '{"order_quantity": 6}'}}]}
    a = AnthropicClient("m", temperature=0.5, api_key="k", post=post)
    assert a.complete("sys", "usr") == '{"order_quantity": 4}'
    assert got["body"]["system"] == "sys" and got["body"]["messages"][0]["content"] == "usr" and got["headers"]["x-api-key"] == "k"
    o = OpenAIClient("m", api_key="k", post=post)
    assert o.complete("sys", "usr") == '{"order_quantity": 6}' and "temperature" not in got["body"]
    assert got["body"]["messages"][0] == {"role": "system", "content": "sys"}


# ---- schedules, per-stage parameters, builder ----
def test_schedule_kinds():
    from beergame import schedules as S
    assert S.series("steps:0:0.34,8:1", 12) == (0.34,) * 8 + (1.0,) * 4
    assert S.series({"steps": {"0": 1, "3": 2}}, 5) == (1.0, 1.0, 1.0, 2.0, 2.0)
    assert S.series("weekly:1,2,3,4", 3) == (1.0, 2.0, 3.0)
    r = S.series("ramp:0,1", 5); assert r[0] == 0.0 and r[-1] == 1.0 and abs(r[2] - 0.5) < 1e-12
    n1, n2 = S.series("noisy:0.5,0.1,7,0,1", 20), S.series("noisy:0.5,0.1,7,0,1", 20)
    assert n1 == n2 and n1 != S.series("noisy:0.5,0.1,8,0,1", 20) and min(n1) >= 0 and max(n1) <= 1
    w = S.series("walk:0.5,0.05,3,0,1", 20); assert w[0] == 0.5 and all(0 <= x <= 1 for x in w)
    d = S.series("demand:1,0.5,0,2", 6, (4, 4, 4, 8, 8, 8))
    assert d[:3] == (1.0, 1.0, 1.0) and abs(d[3] - 1.5) < 1e-12 and d[4] == 1.0     # base + k * (d_t/d_(t-1) - 1)
    for bad in ("steps:1:0.5", "steps:0:x", "weekly:1,2", "ramp:1", "noisy:1,2", "bogus:1", True):
        try:
            S.series(bad, 10); assert False, bad
        except S.ScheduleError:
            pass


def test_constant_schedule_equals_plain_number_and_steps_switch_correctly():
    cfg = mit_baseline()
    base = play(cfg, beergame.decentralized_team(cfg, beta=0.5)).total_cost
    const = play(cfg, beergame.decentralized_team(cfg, beta=(0.5,) * cfg.horizon)).total_cost
    assert base == const
    never = play(cfg, beergame.decentralized_team(cfg, beta=beergame.schedules.series("steps:0:0.5,99:1", cfg.horizon))).total_cost
    assert never == base                                          # the switch week lies beyond the game
    sw = play(cfg, beergame.decentralized_team(cfg, beta=beergame.schedules.series("steps:0:0.5,8:1", cfg.horizon))).total_cost
    assert sw != base
    g = play(cfg, [EchelonTower(4, gamma=(0.5,) * 20)]).total_cost
    assert g == play(cfg, [EchelonTower(4, gamma=0.5)]).total_cost


def test_per_stage_parameters_match_a_hand_built_team():
    from beergame import settings as S
    cfg = mit_baseline()
    r = S.resolve(None, ['beta=[1,1,0.5,0.34]'])
    team = beergame.decentralized_team(cfg, **r.policy)
    hand = [beergame.StermanAgent(i, beta=b) for i, b in enumerate([1.0, 1.0, 0.5, 0.34])]
    assert play(cfg, team).total_cost == play(cfg, hand).total_cost
    for bad in (['beta=[1,1]'], ['gamma=[1,1,1,1]'], ['beta=2'], ['theta=1.5'], ['beta=steps:3:1'], ['gamma=bogus:1']):
        try:
            S.resolve(None, bad); assert False, bad
        except S.SettingsError:
            pass


def test_cli_schedules_end_to_end(capsys):
    from beergame.__main__ import main
    assert main(["--set", 'beta=[1,1,"steps:0:1,8:0.5",0.34]', "--set", "gamma=steps:0:0.5,10:1"]) == 0
    out = capsys.readouterr().out
    assert "SCHEDULES" in out and "0.5 (weeks 9-20)" in out and "orchestrator, gamma=" in out and "local, beta=" in out
    assert main(["--set", "gamma=[1,1,1,1]"]) == 2


def test_builder_scripted_session(tmp_path):
    from beergame import builder
    from beergame.ui import Style
    answers = iter(["n", "steps", "0.34", "8", "1", "", ""])
    lines = []
    spec, cmd = builder.run("beta", mit_baseline(), Style(False), inp=lambda p: next(answers), out=lines.append)
    assert spec == "steps:0:0.34,8:1" and "--set beta=steps:0:0.34,8:1" in cmd
    assert any("0.34 (weeks 1-8), 1 (weeks 9-20)" in l for l in lines)
    path = tmp_path / "p.json"
    answers = iter(["y"] + ["constant", "1"] * 3 + ["steps", "1", "8", "0.5", "", ""])
    spec, _ = builder.run("beta", mit_baseline(), Style(False), inp=lambda p: next(answers), out=lambda *_: None, config_path=str(path))
    import json
    assert json.load(open(path))["policy"]["beta"] == [1.0, 1.0, 1.0, "steps:0:1,8:0.5"]
    from beergame import settings as S
    assert S.resolve(str(path)).policy["beta"][3][-1] == 0.5


def test_openai_compatible_base_url():
    from beergame.llm import OpenAIClient
    got = {}
    c = OpenAIClient("m", api_key="k", base_url="https://host.example/v1/chat/completions",
                     post=lambda url, h, b, t: got.update(url=url) or {"choices": [{"message": {"content": "x"}}]})
    c.complete("s", "u")
    assert got["url"] == "https://host.example/v1/chat/completions" and c.meta["provider"] == "openai-compatible"


def test_mock_llm_arm_a_equals_order_what_you_receive_and_missing_key_fails_fast(tmp_path, monkeypatch):
    from beergame.llm import MockClient, arm_controllers, LLMConfigError, AnthropicClient
    cfg = mit_baseline()
    t = play(cfg, arm_controllers("A", cfg, MockClient()))
    assert t.total_cost == play(cfg, [beergame.OrderWhatYouReceive(i) for i in range(4)]).total_cost == 178.0
    assert play(cfg, arm_controllers("C", cfg, MockClient())).total_cost == 178.0
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    from beergame.__main__ import main
    assert main(["--llm", "C", "--model", "x"]) == 2                    # no key: stops before spending anything
    import urllib.error, io
    def post(url, h, b, timeout):
        raise urllib.error.HTTPError(url, 401, "unauthorized", {}, io.BytesIO(b"bad key"))
    c = AnthropicClient("m", api_key="k", post=post)
    try:
        play(cfg, arm_controllers("C", cfg, c)); assert False
    except LLMConfigError as e:
        assert "401" in str(e)                                          # a bad key stops the run, no silent fallbacks
    assert main(["--llm", "A", "--provider", "mock", "--runs", "2", "--yes", "--save", "--runs-dir", str(tmp_path)]) == 0
    import glob
    assert len(open(glob.glob(str(tmp_path / "2*" / "decisions.jsonl"))[0]).readlines()) == 2 * 4 * cfg.horizon


def test_guide_covers_every_setting():
    from beergame import guide
    from beergame.settings import CONFIG_KEYS
    from beergame.ui import Style
    assert set(CONFIG_KEYS) <= set(guide.DESCRIPTIONS), "a setting has no description in the guide"
    out = guide.render(Style(False))
    for k in CONFIG_KEYS: assert k in out
    assert "does not" in out.lower()


def test_policy_guide_renders_and_names_all_constants():
    from beergame import policy_guide
    from beergame.ui import Style
    out = policy_guide.render(Style(False))
    for k in ("beta", "alpha", "theta", "gamma"): assert k in out
    assert "10.1287/mnsc.35.3.321" in out and "our own constant" in out
    assert max(len(l) for l in out.split("\n")) <= 102


# ---- mode, separate thetas, sweeps ----
def test_theta_shortcut_and_specific_keys():
    from beergame import settings
    r = settings.resolve(None, ["theta=0.5"])
    assert r.policy["theta_local"] == 0.5 and r.policy["theta_orchestrator"] == 0.5
    r = settings.resolve(None, ["theta=0.5", "theta_local=0.2"])
    assert r.policy["theta_local"] == 0.2 and r.policy["theta_orchestrator"] == 0.5


def test_mode_filters_teams_and_results():
    from beergame import screen, teams
    from beergame.config import mit_baseline
    cfg = mit_baseline()
    assert all(n.startswith("orchestrator") for n in teams.teams(cfg, "orchestrator"))
    assert all(n.startswith("local") for n in teams.teams(cfg, "local"))
    _, trajs, grid = screen.run_all(cfg, "orchestrator")
    assert set(trajs) == set(grid) and all(n.startswith("orchestrator") for n in trajs)


def test_separate_thetas_change_only_their_team():
    from beergame import screen, settings
    from beergame.config import mit_baseline
    cfg = mit_baseline()
    rows = screen.policy_runs(cfg, {"theta_orchestrator": 0.6}, ["local", "tower"])
    local = [t.total_cost for n, w, t in rows if n.startswith("local")]
    assert local[0] == local[1]                      # theta_orchestrator leaves the local team untouched
    orch = [t.total_cost for n, w, t in rows if n.startswith("orchestrator")]
    assert orch[0] != orch[1]


def test_sweep_parsing():
    import pytest
    from beergame import sweep
    from beergame.settings import SettingsError
    assert sweep.parse_sweep(["horizon=10:40:10"]) == [("horizon", [10, 20, 30, 40])]
    assert sweep.parse_sweep(["beta=0:1:0.25"])[0][1] == [0.0, 0.25, 0.5, 0.75, 1.0]
    assert sweep.parse_sweep(["integer_orders=true,false"]) == [("integer_orders", [True, False])]
    for bad in ("nonsense=1,2", "demand=1,2", "horizon=40:10:10", "horizon"):
        with pytest.raises(SettingsError): sweep.parse_sweep([bad])
    with pytest.raises(SettingsError): sweep.parse_sweep(["horizon=10,20", "horizon=30,40"])


def test_sweep_matches_a_single_game_and_is_repeatable():
    from beergame import sweep, play, decentralized_team
    from beergame.config import mit_baseline
    sw = sweep.parse_sweep(["horizon=10,20", "integer_orders=true,false"])
    rows = sweep.run_grid(sw, [], None, "both")
    assert len(rows) == 2 * 2 * 2
    assert rows == sweep.run_grid(sw, [], None, "both")
    one = [r for r in rows if r["team"] == "local" and r["horizon"] == 20 and r["integer_orders"] == 1][0]
    cfg = mit_baseline()
    assert abs(one["cost"] - play(cfg, decentralized_team(cfg)).total_cost) < 1e-9
    assert one["gamma"] is None and one["beta"] == 1.0          # a team's unused parameters are NULL


def test_compare_pairs_and_sql_and_save(tmp_path):
    import pytest
    from beergame import sweep
    from beergame.settings import SettingsError
    sw = sweep.parse_sweep(["horizon=10:30:10", "integer_orders=true,false"])
    rows = sweep.run_grid(sw, [], None, "both")
    values, others, pairs = sweep.compare(rows, sw, "integer_orders")
    assert others == ["horizon"] and len(pairs) == 3 * 2 and pairs[0]["rel"] >= pairs[-1]["rel"]
    for p in pairs:
        assert abs(p["gap"] - (max(p["costs"].values()) - min(p["costs"].values()))) < 1e-9
    db = sweep.build_db(rows, sw, "both")
    cols, data = sweep.run_sql(db, "SELECT team, COUNT(*) FROM results GROUP BY team ORDER BY team")
    assert data == [("local", 6), ("orchestrator", 6)]
    with pytest.raises(SettingsError): sweep.run_sql(db, "DROP TABLE results")
    folder, created = sweep.save(rows, sw, "both", [], None, root=str(tmp_path))
    assert created and sweep.save(rows, sw, "both", [], None, root=str(tmp_path))[1] is False
    rows2, swept2, mode2 = sweep.rows_of(sweep.load_db(folder))
    assert rows2 == rows and [k for k, _ in swept2] == ["horizon", "integer_orders"] and mode2 == "both"


def test_sweep_cli_end_to_end(tmp_path, capsys):
    from beergame.__main__ import main
    assert main(["--sweep", "horizon=10:20:10", "--sweep", "integer_orders=true,false", "--compare", "integer_orders", "--runs-dir", str(tmp_path), "--save"]) == 0
    out = capsys.readouterr().out
    assert "SWEEP" in out and "COMPARE" in out and "saved ->" in out
    assert main(["--compare", "horizon"]) == 2


def test_safety_weeks_default_is_unchanged_and_affects_only_the_orchestrator():
    from beergame import mit_baseline, play, EchelonTower
    from beergame.sweep import parse_sweep, run_grid
    cfg = mit_baseline()
    assert abs(play(cfg, [EchelonTower(4)]).total_cost - 404.0) < 1e-9          # the number before safety_weeks existed
    assert abs(play(cfg, [EchelonTower(4, safety_weeks=0)]).total_cost - 404.0) < 1e-9
    assert play(cfg, [EchelonTower(4, safety_weeks=2)]).total_cost > 404.0     # more cushion, more holding cost on fixed demand


def test_service_level_and_notes(tmp_path):
    import os, sqlite3
    from beergame import sweep
    rows = sweep.run_grid([("gamma", [0.1, 1.0])], mode="orchestrator")
    assert all(0.0 <= r["service_level"] <= 1.0 for r in rows)
    folder, created = sweep.save(rows, [("gamma", [0.1, 1.0])], "orchestrator", [], None, root=str(tmp_path),
                                 command="python3 -m beergame --sweep gamma=0.1,1", note="does gamma matter?")
    text = open(os.path.join(folder, "notes.md")).read()
    assert "does gamma matter?" in text and "--sweep gamma=0.1,1" in text and "## Conjectures" in text
    db = sweep.load_db(folder)
    assert sweep.rows_of(db)[0][0]["service_level"] == rows[0]["service_level"]
    old = sqlite3.connect(":memory:")                      # a sweep saved before service_level existed still loads
    cols = [c for c in sweep.COLUMNS if c != "service_level"]
    old.execute(f"CREATE TABLE results ({', '.join(cols)})"); old.execute("CREATE TABLE sweep_meta (key TEXT, value TEXT)")
    old.execute("INSERT INTO sweep_meta VALUES ('swept', '[]')")
    old.execute(f"INSERT INTO results VALUES ({', '.join('0' for _ in cols)})")
    assert sweep.rows_of(old)[0][0]["service_level"] is None


def test_random_demand_is_seeded_and_changes_nothing_by_default():
    from beergame import settings, sweep
    from beergame.config import random_demand, mit_baseline
    base = mit_baseline().demand
    assert settings.resolve(None, []).cfg.demand == base                                       # default untouched
    for model in ("noisy", "poisson", "random_step"):
        a = random_demand(base, model, 1.5, 7); b = random_demand(base, model, 1.5, 7); c = random_demand(base, model, 1.5, 8)
        assert a == b and a != c and len(a) == 20 and min(a) >= 0                              # same seed, same path
    steps = random_demand(base, "random_step", 0, 5)
    assert set(steps) == {4.0, 8.0} and steps[0] == 4.0 and steps[-1] == 8.0                  # one jump, same size
    r = settings.resolve(None, ["demand_model=noisy", "seed=3"])
    assert r.cfg.demand == random_demand(base, "noisy", 1.0, 3) and r.provenance["demand"].startswith("generated")
    for bad in (["demand_model=cubic"], ["seed=1.5"], ["demand_noise=-1"]):
        try: settings.resolve(None, bad); raise AssertionError(bad)
        except settings.SettingsError: pass


def test_seed_sweep_summary_and_guard():
    from beergame import sweep, settings
    sw = sweep.parse_sweep(["gamma=0.25,1", "seed=1:30:1"])
    rows = sweep.run_grid(sw, ["demand_model=noisy"], None, "orchestrator")
    assert len(rows) == 60 and {r["seed"] for r in rows} == set(range(1, 31))
    assert rows == sweep.run_grid(sw, ["demand_model=noisy"], None, "orchestrator")             # repeatable
    db = sweep.build_db(rows, sw, "orchestrator")
    cols, data = sweep.run_sql(db, sweep.summary_sql("gamma", sw))
    assert cols[:3] == ["team", "gamma", "n"] and all(r[2] == 30 for r in data) and all(r[4] > 0 for r in data)   # n=30, sd>0
    try: sweep.run_grid(sw, [], None, "orchestrator"); raise AssertionError("seed on fixed demand should be refused")
    except settings.SettingsError as e: assert "demand_model" in str(e)
