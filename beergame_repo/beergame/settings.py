"""Reading a config file and --set key=value overrides into one resolved configuration.

File format (JSON; TOML too when the Python version has tomllib):
    {"preset": "mit_baseline",
     "config": {"horizon": 30, "ship_delay": [2, 3, 2], "init_inventory": 4},
     "policy": {"beta": 0.5, "gamma": 0.7}}
Every key is optional. --set takes the same keys without nesting, e.g.  --set horizon=30 --set beta=0.5
Values are JSON ("[2,3,2]", "true", "null", "0.5"); demand also accepts  step:PRE,POST,N_PRE .
"""
from __future__ import annotations

import difflib, json, os
from dataclasses import dataclass, fields

from . import mit_baseline, GameConfig
from .config import step_demand, random_demand, DEMAND_MODELS
from . import schedules

CONFIG_KEYS = [f.name for f in fields(GameConfig)]
DEMAND_KEYS = ["demand_model", "demand_noise", "seed"]       # how the demand path is generated; the game itself only sees the path
DEMAND_DEFAULTS = {"demand_model": "step", "demand_noise": 1.0, "seed": 0}
POLICY_KEYS = ["beta", "alpha", "theta_local", "gamma", "theta_orchestrator", "safety_weeks"]   # local: beta, alpha, theta_local; orchestrator: gamma, theta_orchestrator, safety_weeks
POLICY_ALIASES = {"theta": ("theta_local", "theta_orchestrator")}               # --set theta=0.5 sets both
POLICY_INPUT_KEYS = POLICY_KEYS + list(POLICY_ALIASES)
LOCAL_POLICY = ("beta", "alpha", "theta_local")
PER_STAGE_OK = LOCAL_POLICY                                                      # the orchestrator is a single decision-maker
BASELINE = {"beta": 1.0, "gamma": 1.0}


class SettingsError(ValueError):
    pass


@dataclass
class Resolved:
    cfg: GameConfig
    params: dict          # policy parameters the user set, exactly as given, e.g. {"beta": "steps:0:0.34,8:1"}
    provenance: dict      # key -> "default" | "file" | "--set" | "derived from horizon"
    policy: dict = None   # the same parameters resolved: a number, a per-week tuple, or a PerRole of those
    demand_gen: dict = None   # {'demand_model', 'demand_noise', 'seed'}: how cfg.demand was generated
    base_demand: tuple = None # the mean path the random demand is built around (the step path unless demand= was set)

    @property
    def changed(self):
        return {k for k, v in self.provenance.items() if v != "default"}


def _parse_value(key: str, raw: str):
    if key == "demand" and raw.startswith("step:"):
        try:
            pre, post, n_pre = raw[5:].split(",")
            return ("step", float(pre), float(post), int(n_pre))
        except ValueError:
            raise SettingsError("demand=step:PRE,POST,N_PRE needs three numbers, e.g. step:4,8,4")
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return raw


def _check_key(key: str):
    if key in CONFIG_KEYS or key in POLICY_INPUT_KEYS or key in DEMAND_KEYS:
        return
    near = difflib.get_close_matches(key, CONFIG_KEYS + DEMAND_KEYS + POLICY_INPUT_KEYS, n=1)
    hint = f" Did you mean '{near[0]}'?" if near else ""
    raise SettingsError(f"unknown setting '{key}'.{hint} Valid: {', '.join(CONFIG_KEYS + DEMAND_KEYS + POLICY_INPUT_KEYS)}")


def load_file(path: str) -> dict:
    if not os.path.exists(path):
        raise SettingsError(f"config file not found: {path}")
    raw = open(path, "rb").read()
    try:
        if path.endswith(".toml"):
            import tomllib
            data = tomllib.loads(raw.decode())
        else:
            data = json.loads(raw.decode())
    except Exception as e:
        raise SettingsError(f"could not read {path}: {e}")
    if not isinstance(data, dict):
        raise SettingsError(f"{path} must contain an object")
    extra = set(data) - {"preset", "config", "policy"}
    if extra:
        raise SettingsError(f"{path}: unknown top-level keys {sorted(extra)}; use preset, config, policy")
    if data.get("preset", "mit_baseline") != "mit_baseline":
        raise SettingsError("only the preset 'mit_baseline' exists so far")
    for k in data.get("config", {}):
        if k not in CONFIG_KEYS and k not in DEMAND_KEYS: _check_key(k)
    for k in data.get("policy", {}):
        if k not in POLICY_INPUT_KEYS: _check_key(k)
    return data


def parse_set(items) -> dict:
    out = {}
    for it in items or []:
        if "=" not in it:
            raise SettingsError(f"--set expects key=value, got '{it}'")
        k, v = it.split("=", 1); k = k.strip(); _check_key(k)
        out[k] = _parse_value(k, v.strip())
    return out


def resolve(file: str | None = None, sets=(), beta=None, gamma=None) -> Resolved:
    cfg_over, pol, prov = {}, {}, {}
    if file:
        data = load_file(file)
        for k, v in data.get("config", {}).items(): cfg_over[k] = v; prov[k] = "file"
        for k, v in data.get("policy", {}).items(): pol[k] = v; prov[k] = "file"
    for k, v in parse_set(sets).items():
        (pol if k in POLICY_INPUT_KEYS else cfg_over)[k] = v; prov[k] = "--set"
    for k, v in (("beta", beta), ("gamma", gamma)):
        if v is not None: pol[k] = _parse_value(k, str(v)); prov[k] = "--set"
    if "theta" in pol:                      # shortcut: one value for both; a specific key wins
        v, how = pol.pop("theta"), prov.pop("theta", "--set")
        for k in POLICY_ALIASES["theta"]:
            if k not in pol: pol[k] = v; prov[k] = how
    d = cfg_over.get("demand")
    if isinstance(d, (list, tuple)) and d and d[0] == "step":
        h = cfg_over.get("horizon", GameConfig().horizon)
        cfg_over["demand"] = step_demand(d[1], d[2], d[3], h)
    if "horizon" in cfg_over and "demand" not in cfg_over:
        prov.setdefault("demand", f"derived from horizon ({prov['horizon']})")
    if isinstance(cfg_over.get("names"), list): cfg_over["names"] = tuple(cfg_over["names"])
    gen = {k: cfg_over.pop(k) for k in DEMAND_KEYS if k in cfg_over}
    for k in gen: prov.setdefault(k, "default")
    gen = {**DEMAND_DEFAULTS, **gen}
    try:
        if gen["demand_model"] not in DEMAND_MODELS:
            raise SettingsError(f"demand_model must be one of {', '.join(DEMAND_MODELS)}, got '{gen['demand_model']}'")
        if not isinstance(gen["seed"], int) or isinstance(gen["seed"], bool): raise SettingsError("seed must be a whole number, e.g. 7")
        if not isinstance(gen["demand_noise"], (int, float)) or gen["demand_noise"] < 0: raise SettingsError("demand_noise must be a number >= 0")
        cfg = mit_baseline(**cfg_over)
        base_demand = cfg.demand
        if gen["demand_model"] != "step":
            import dataclasses
            cfg = dataclasses.replace(cfg, demand=random_demand(cfg.demand, gen["demand_model"], gen["demand_noise"], gen["seed"]))
            prov["demand"] = f"generated: {gen['demand_model']}, seed {gen['seed']}"
    except (ValueError, TypeError) as e:
        raise SettingsError(f"invalid configuration: {e}")
    for k in CONFIG_KEYS: prov.setdefault(k, "default")
    for k in POLICY_KEYS: prov.setdefault(k, "default")
    for k in DEMAND_KEYS: prov.setdefault(k, "default")
    return Resolved(cfg, pol, prov, resolve_policy(pol, cfg), gen, base_demand)


def resolve_policy(pol: dict, cfg) -> dict:
    """Raw policy parameters -> numbers / per-week tuples / PerRole, checked against the game."""
    out = {}
    for k, v in pol.items():
        try:
            out[k] = schedules.resolve(k, v, cfg.n_stages, cfg.horizon, cfg.demand, per_role_allowed=(k in PER_STAGE_OK))
        except schedules.ScheduleError as e:
            raise SettingsError(str(e))
    return out


def to_file_dict(r: Resolved) -> dict:
    """Everything resolved, written back in the file format, so it can be edited and passed to --config."""
    from dataclasses import asdict
    c = asdict(r.cfg)
    c = {k: (list(v) if isinstance(v, tuple) else v) for k, v in c.items()}
    return {"preset": "mit_baseline", "config": c, "policy": {**BASELINE, **r.params}}   # params exactly as given
