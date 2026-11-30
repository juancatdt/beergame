"""Game configuration and presets.

`GameConfig` describes the *rules* of a Beer Game: topology, delays, costs, demand, initial state.
It says nothing about who plays. Presets:

  mit_baseline()  the game of Long, Simchi-Levi et al. (arXiv:2605.17036) as far as it is disclosed.
                  Choices the paper does not disclose follow the classic-game convention and are
                  labelled in FIELD_SOURCES, so each one can be varied in a sensitivity study.
  legacy_spec()   the earlier SPEC.md simulator, kept so the refactor can be tested for equivalence.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Optional, Sequence, Union

ROLE_NAMES = ("Retailer", "Wholesaler", "Distributor", "Factory")
Num = Union[float, Sequence[float]]

# Where each field's default comes from. "paper" = read in Long et al.; "convention" = classic Beer Game
# default recalled from memory, NOT confirmed against the paper; "ours" = our own modelling choice.
FIELD_SOURCES = {
    "n_stages": "paper (four echelons)",
    "holding_cost": "paper (0.50 per case per week)",
    "backlog_cost": "paper (1.00 per case per week)",
    "order_delay": "paper (1 week)",
    "ship_delay": "paper (2 weeks)",
    "production_delay": "convention (factory delay = shipping delay); not stated in the parts of the paper I read",
    "horizon": "paper (20 weeks, classical game)",
    "demand": "paper (4,4,4,4 then 8)",
    "init_inventory": "convention (classic game: 12 cases); UNCONFIRMED, not found in the paper",
    "init_flow": "convention (classic game: 4 cases in every pipeline slot); UNCONFIRMED",
    "integer_orders": "convention (whole cases); UNCONFIRMED, paper only states orders are clipped at zero",
    "info_delay": "ours (extra weeks of staleness on what a controller sees of OTHER stages; 0 = none)",
    "budget": "convention (none by default); the paper gives each agent a fixed budget of undisclosed size, "
              "'orders not allowed to exceed available funds'; our reading as a cap on cumulative cases is UNCONFIRMED",
    "names": "ours",
}


def _vec(x: Num, n: int, name: str) -> tuple:
    if isinstance(x, (int, float)):
        return (float(x),) * n
    v = tuple(float(u) for u in x)
    if len(v) != n:
        raise ValueError(f"{name} needs {n} entries, got {len(v)}")
    return v


@dataclass(frozen=True)
class GameConfig:
    n_stages: int = 4
    holding_cost: Num = 0.5
    backlog_cost: Num = 1.0
    order_delay: Union[int, Sequence[int]] = 1   # weeks for an order to reach the supplier; int or one per link
    ship_delay: Union[int, Sequence[int]] = 2    # weeks for goods to travel between stages; int or one per link
    production_delay: Optional[int] = None  # factory: weeks from order to goods; None -> ship_delay
    horizon: int = 20
    demand: tuple = (4.0,) * 4 + (8.0,) * 16
    init_inventory: float = 12.0
    init_flow: float = 4.0                # initial content of every goods and order pipeline slot
    integer_orders: bool = True
    info_delay: int = 0                   # extra staleness of other stages' data, in weeks (see play())
    budget: Optional[Num] = None          # cap on cumulative cases ordered, per stage; None = no cap
    names: Optional[tuple] = None

    # Per-link delays: link i joins stage i (downstream) and stage i+1 (its supplier), for i = 0..n-2.
    #   order_delay[i]: weeks for stage i's order to reach stage i+1
    #   ship_delay[i] : weeks for goods shipped by stage i+1 to reach stage i
    # The factory (stage n-1) has no supplier; its goods arrive after production_delay.

    def __post_init__(self):
        n = self.n_stages
        if n < 2:
            raise ValueError("need at least two stages")
        for nm in ("order_delay", "ship_delay"):
            v = getattr(self, nm)
            if not isinstance(v, (int, float)):
                v = tuple(int(u) for u in v)
                if len(v) != n - 1:
                    raise ValueError(f"{nm} needs {n - 1} entries (one per link), got {len(v)}")
                object.__setattr__(self, nm, v)
            if any(u < 1 for u in ([v] if isinstance(v, (int, float)) else v)):
                raise ValueError("delays must be at least one week")
        if self.info_delay < 0:
            raise ValueError("info_delay must be non-negative")
        if self.budget is not None:
            object.__setattr__(self, "budget", _vec(self.budget, n, "budget"))
            if any(x < 0 for x in self.budget):
                raise ValueError("budget must be non-negative")
        if self.production_delay is not None and self.production_delay < 1:
            raise ValueError("production_delay must be at least one week")
        if self.init_inventory < 0 or self.init_flow < 0:
            raise ValueError("initial state must be non-negative")
        object.__setattr__(self, "holding_cost", _vec(self.holding_cost, n, "holding_cost"))
        object.__setattr__(self, "backlog_cost", _vec(self.backlog_cost, n, "backlog_cost"))
        object.__setattr__(self, "demand", tuple(float(x) for x in self.demand))
        if len(self.demand) < self.horizon:
            raise ValueError(f"demand has {len(self.demand)} weeks but horizon is {self.horizon}")
        if any(x < 0 for x in self.demand):
            raise ValueError("demand must be non-negative")
        if self.names is not None and len(self.names) != n:
            raise ValueError("names must have one entry per stage")

    # --- derived quantities (never hard-code these elsewhere) ---
    def h(self, i: int) -> float:
        return self.holding_cost[i]

    def b(self, i: int) -> float:
        return self.backlog_cost[i]

    def order_delay_at(self, i: int) -> int:
        """Weeks for stage i's order to reach its supplier (link i)."""
        return self.order_delay if isinstance(self.order_delay, (int, float)) else self.order_delay[i]

    def ship_delay_at(self, i: int) -> int:
        """Weeks for goods from stage i+1 to reach stage i (link i)."""
        return self.ship_delay if isinstance(self.ship_delay, (int, float)) else self.ship_delay[i]

    def prod_delay(self) -> int:
        return self.ship_delay_at(self.n_stages - 2) if self.production_delay is None else self.production_delay

    def arrival_delay(self, i: int) -> int:
        """Weeks between a shipment (or production start) and its arrival at stage i."""
        return self.ship_delay_at(i) if i < self.n_stages - 1 else self.prod_delay()

    def lead_time(self, i: int) -> int:
        """Replenishment lead time of stage i: order delay plus shipping; the factory has no order delay."""
        return self.order_delay_at(i) + self.ship_delay_at(i) if i < self.n_stages - 1 else self.prod_delay()

    def role_name(self, i: int) -> str:
        if self.names:
            return self.names[i]
        return ROLE_NAMES[i] if self.n_stages == 4 else f"Stage {i}"

    def with_(self, **kw) -> "GameConfig":
        return replace(self, **kw)


# ---------------------------------------------------------------- demand helpers

def step_demand(pre: float, post: float, n_pre: int, horizon: int) -> tuple:
    return (float(pre),) * n_pre + (float(post),) * (horizon - n_pre)


def poisson_demand(mean: float, horizon: int, seed: int) -> tuple:
    import numpy as np
    return tuple(float(x) for x in np.random.default_rng(seed).poisson(mean, horizon))


DEMAND_MODELS = ("step", "noisy", "poisson", "random_step")


def _poisson(rng, lam):
    if lam <= 0: return 0
    if lam > 30: return max(0, round(rng.gauss(lam, lam ** 0.5)))
    import math
    limit, k, p = math.exp(-lam), 0, 1.0
    while True:
        p *= rng.random()
        if p <= limit: return k
        k += 1


def random_demand(base: Sequence[float], model: str, noise: float, seed: int) -> tuple:
    """Seeded random demand built around a base path (the step path by default). Standard library only.
    noisy        base + normal noise (sd = noise), rounded to whole cases, never below 0
    poisson      Poisson draws with the base path as the mean
    random_step  flat at base[0], then jumps to base[-1] at a random week (same size as the base step)
    The same seed always gives the same path."""
    import random
    if model not in DEMAND_MODELS: raise ValueError(f"demand_model must be one of {', '.join(DEMAND_MODELS)}, got '{model}'")
    base = [float(x) for x in base]; n = len(base); rng = random.Random(seed)
    if model == "step": return tuple(base)
    if model == "noisy": return tuple(float(max(0, round(b + rng.gauss(0, noise)))) for b in base)
    if model == "poisson": return tuple(float(_poisson(rng, b)) for b in base)
    week = rng.randint(2, max(2, n - 3))
    return tuple(base[0] if t < week else base[-1] for t in range(n))


# ---------------------------------------------------------------- presets

def mit_baseline(**overrides) -> GameConfig:
    """Long, Simchi-Levi et al. setting. Overriding `horizon` alone regenerates the 4-then-8 demand path."""
    if "horizon" in overrides and "demand" not in overrides:
        overrides["demand"] = step_demand(4, 8, 4, overrides["horizon"])
    return replace(GameConfig(), **overrides)


def legacy_spec(demand: Sequence[float]) -> GameConfig:
    """The SPEC.md simulator: start with 4 in stock, real-valued orders, demand supplied by the caller."""
    d = tuple(float(x) for x in demand)
    return GameConfig(n_stages=4, holding_cost=0.5, backlog_cost=1.0, order_delay=1, ship_delay=2,
                      production_delay=2, horizon=len(d), demand=d, init_inventory=4.0, init_flow=4.0,
                      integer_orders=False)
