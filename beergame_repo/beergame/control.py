"""The interface every decision-maker implements, and the loop that plays a game.

A Controller decides the orders of a set of roles (`roles`) while reading the observations of a set of
roles (`visible`), optionally `lag` weeks stale. Everything is an instance of this one idea:

  one stage, sees itself, lag 0      -> a local agent (heuristic, LLM, human)
  all stages, sees all, lag k        -> a control tower, possibly with delayed data
  a contiguous segment               -> a partial orchestrator (milestone M7)

Controllers see only `Observation` objects, never the environment, so the information boundary is
enforced by construction.
"""
from __future__ import annotations

import csv
from dataclasses import dataclass
from typing import Optional

from .config import GameConfig
from .env import BeerGame, WeekRecord


@dataclass
class Decision:
    orders: dict                      # role -> requested order quantity
    info: Optional[dict] = None       # anything worth logging: prompt, response, forecast, reasoning


class Controller:
    def __init__(self, roles, visible=None, lag: int = 0, name: Optional[str] = None):
        self.roles = tuple(roles)
        self.visible = tuple(visible) if visible is not None else self.roles
        if lag < 0:
            raise ValueError("lag must be non-negative")
        self.lag = lag
        self.name = name or type(self).__name__

    def reset(self, cfg: GameConfig) -> None:
        """Called once before each game. Clear any internal state here."""

    def decide(self, week: int, views: dict) -> Decision:
        raise NotImplementedError


class Agent(Controller):
    """A single-stage controller that sees only its own observation."""

    def __init__(self, role: int, lag: int = 0, name: Optional[str] = None):
        super().__init__(roles=(role,), visible=(role,), lag=lag, name=name or f"{type(self).__name__}[{role}]")

    def act(self, obs) -> float:
        raise NotImplementedError

    def decide(self, week: int, views: dict) -> Decision:
        r = self.roles[0]
        return Decision({r: self.act(views[r])})


# ---------------------------------------------------------------- results

def _var(xs) -> float:
    m = sum(xs) / len(xs)
    return sum((x - m) ** 2 for x in xs) / len(xs)


@dataclass
class Trajectory:
    cfg: GameConfig
    weeks: list

    @property
    def total_cost(self) -> float:
        return sum(w.cost for w in self.weeks)

    @property
    def peak_backlog(self) -> float:
        return max(sum(w.backlog) for w in self.weeks)

    def role_cost(self, i: int) -> float:
        return sum(self.cfg.h(i) * w.inventory[i] + self.cfg.b(i) * w.backlog[i] for w in self.weeks)

    def bullwhip(self) -> Optional[list]:
        """Var(orders at stage i) / Var(customer demand), population variance over the horizon."""
        vd = _var([w.demand for w in self.weeks])
        if vd == 0:
            return None
        return [_var([w.orders[i] for w in self.weeks]) / vd for i in range(self.cfg.n_stages)]

    def to_csv(self, path: str) -> None:
        n = self.cfg.n_stages
        header = (["t", "demand"] + [f"order{i}" for i in range(n)] + [f"inv{i}" for i in range(n)]
                  + [f"bl{i}" for i in range(n)] + ["cost"])
        with open(path, "w", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(header)
            for r in self.weeks:
                w.writerow([r.t, r.demand, *r.orders, *r.inventory, *r.backlog, r.cost])


def play(cfg: GameConfig, controllers) -> Trajectory:
    """Play one full game. Controllers must cover every role exactly once."""
    n = cfg.n_stages
    covered = sorted(r for c in controllers for r in c.roles)
    if covered != list(range(n)):
        raise ValueError(f"controllers must cover each of the {n} roles exactly once, got {covered}")
    env = BeerGame(cfg)
    for c in controllers:
        c.reset(cfg)
    history = []
    for t in range(cfg.horizon):
        history.append(env.begin_week())
        orders, infos = {}, {}
        for c in controllers:
            # before week `lag` the earliest snapshot is used; other stages' data is also cfg.info_delay weeks stale
            views = {r: history[max(0, t - c.lag - (0 if r in c.roles else cfg.info_delay))][r] for r in c.visible}
            dec = c.decide(t, views)
            if set(dec.orders) != set(c.roles):
                raise ValueError(f"{c.name} must return orders for exactly its roles {c.roles}")
            orders.update(dec.orders)
            if dec.info is not None:
                infos[c.name] = dec.info
        env.end_week([orders[i] for i in range(n)], decisions=infos)
    return Trajectory(cfg, env.weeks)
