"""Decision-makers built on the Controller interface. None of this lives in the environment.

StermanAgent   local rule in Sterman's (1989) anchoring-and-adjustment form (see below)
EchelonTower   centralized echelon order-up-to policy with a shared forecast and zero safety stock
OrderWhatYouReceive, ConstantOrder   reference policies
"""
from __future__ import annotations

from .config import GameConfig
from .control import Agent, Controller, Decision
from .schedules import PerRole, at


class StermanAgent(Agent):
    """order = max(0, f + alpha * (cover*f - stock - beta*on_order)),  f <- theta*incoming + (1-theta)*f

    Sterman (1989): IO = Le + alpha_S * (S' - S - beta * SL), Le = theta * L + (1 - theta) * Le.
    Here S = inventory - backlog, SL = on_order, and the desired level S' = cover * f follows the forecast
    (in Sterman's estimates S' is a constant). With theta=0.3, alpha=1, beta=1 and cover = the stage's lead
    time this is exactly the local policy of the earlier simulator (checked by a test).
    The agent reads one Observation only.
    """

    def __init__(self, role: int, theta: float = 0.3, alpha: float = 1.0, beta: float = 1.0,
                 cover=None, lag: int = 0):
        super().__init__(role, lag=lag)
        # each of theta, alpha, beta: a number, or a per-week tuple (see schedules.py)
        self.theta, self.alpha, self.beta, self.cover = theta, alpha, beta, cover

    def reset(self, cfg: GameConfig) -> None:
        self.f = cfg.init_flow
        self.L = cfg.lead_time(self.roles[0]) if self.cover is None else self.cover

    def act(self, obs) -> float:
        t, r = obs.week, self.roles[0]
        theta, alpha, beta = at(self.theta, r, t), at(self.alpha, r, t), at(self.beta, r, t)
        self.f = theta * obs.incoming_order + (1 - theta) * self.f
        stock = obs.inventory - obs.backlog
        pos = stock + beta * obs.on_order
        target = self.f * (self.L + 1)
        return max(0.0, self.f + alpha * (target - pos - self.f))


def decentralized_team(cfg: GameConfig, **params):
    """params may be numbers, per-week tuples, or PerRole (one entry per stage)."""
    return [StermanAgent(i, **{k: (v[i] if isinstance(v, PerRole) else v) for k, v in params.items()})
            for i in range(cfg.n_stages)]


class EchelonTower(Controller):
    """One orchestrator that sees every stage and places every order.

    Forecast f smooths end-customer demand. For stage i the echelon inventory position is the goods held or
    in transit at stages 0..i, minus the end-customer backlog, plus what stage i+1 still owes stage i, plus
    stage i's own orders still travelling to its supplier (zero when order_delay is 1). The order is
    max(0, f + gamma * (S_i - IP_i)) with S_i = f * (cumulative lead time + safety_weeks).
    safety_weeks = 0 (the default) means the target covers the lead time and nothing more; each extra week adds
    one week of forecast demand as safety stock. (Earlier versions wrote this as f*(lead + 1) - IP - f: the same number.)
    """

    def __init__(self, n_stages: int, theta: float = 0.3, gamma: float = 1.0, lag: int = 0, name: str = "tower", safety_weeks=0.0):
        super().__init__(roles=range(n_stages), lag=lag, name=name)
        self.n, self.theta, self.gamma, self.safety = n_stages, theta, gamma, safety_weeks

    def reset(self, cfg: GameConfig) -> None:
        self.cfg = cfg
        self.f = cfg.init_flow

    def decide(self, week: int, views: dict) -> Decision:
        theta, gamma, safety = at(self.theta, 0, week), at(self.gamma, 0, week), at(self.safety, 0, week)    # numbers or per-week tuples
        self.f = theta * views[0].incoming_order + (1 - theta) * self.f
        orders, cum = {}, 0
        for i in range(self.n):
            cum += self.cfg.lead_time(i)
            pos = sum(views[j].inventory + sum(views[j].pipeline) for j in range(i + 1)) - views[0].backlog
            pos += sum(views[i].order_pipeline)
            if i < self.n - 1:
                pos += views[i + 1].backlog
            target = self.f * (cum + safety)
            orders[i] = max(0.0, self.f + gamma * (target - pos))
        return Decision(orders, info={"forecast": self.f, "gamma": gamma})


class OrderWhatYouReceive(Agent):
    """The naive policy: pass on exactly the demand you were just handed."""

    def act(self, obs) -> float:
        return obs.incoming_order


class ConstantOrder(Agent):
    def __init__(self, role: int, quantity: float):
        super().__init__(role)
        self.quantity = quantity

    def act(self, obs) -> float:
        return self.quantity
