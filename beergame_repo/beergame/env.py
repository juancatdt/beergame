"""The policy-free environment.

This module knows the rules of the game and nothing about who plays. It must not import anything that
decides orders (a test enforces this). A week has two phases, because agents decide after fulfilment:

    obs = env.begin_week()     arrivals, incoming demand, fulfilment, shipping  -> local observations
    rec = env.end_week(orders) coerce and clip orders, push them into the pipelines, account costs

Weekly order of events (same as SPEC.md):
  1 goods due this week arrive;  2 demand arrives (customer demand at stage 0, the order placed
  `order_delay` weeks ago at the other stages);  3 each stage ships min(stock, backlog + demand), the
  rest becomes backlog;  4 shipped goods enter the downstream stage's pipeline;  5 orders are placed
  (the factory's order enters production directly, arriving after `production_delay` weeks).
"""
from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass, field

from .config import GameConfig


@dataclass(frozen=True)
class Observation:
    """What one stage knows at decision time, computed from its own books only."""
    week: int
    role: int
    name: str
    inventory: float
    backlog: float
    incoming_order: float      # demand this stage received this week
    last_order: float          # order this stage placed last week
    last_delivery: float       # goods that arrived this week
    shipped: float             # goods this stage shipped this week
    pipeline: tuple            # goods in transit to this stage, next arrival first
    order_pipeline: tuple      # this stage's orders still travelling to its supplier, oldest first
    on_order: float            # orders placed and not yet received as goods (own books)
    budget_left: float | None = None   # remaining order budget, or None when the game has no budget

    @property
    def net_stock(self) -> float:
        return self.inventory - self.backlog

    @property
    def inventory_position(self) -> float:
        return self.net_stock + self.on_order


@dataclass
class WeekRecord:
    t: int
    demand: float
    incoming: tuple
    arrivals: tuple
    shipped: tuple
    raw_orders: tuple          # what the controllers asked for
    orders: tuple              # after clipping at zero and (optionally) rounding to whole cases
    inventory: tuple           # end of week
    backlog: tuple             # end of week
    cost: float
    observations: dict = field(default_factory=dict)   # decision-time observations, by role
    decisions: dict = field(default_factory=dict)      # controller name -> free-form info (prompts, forecasts...)


class BeerGame:
    def __init__(self, cfg: GameConfig):
        self.cfg = cfg
        self.reset()

    def reset(self) -> None:
        c, n = self.cfg, self.cfg.n_stages
        self.t = 0
        self.inv = [c.init_inventory] * n
        self.bl = [0.0] * n
        self.ship = [deque([c.init_flow] * c.arrival_delay(i)) for i in range(n)]
        self.order_pipe = [deque([c.init_flow] * c.order_delay_at(i)) for i in range(n - 1)]
        self.budget_left = list(c.budget) if c.budget is not None else None
        self.last_order = [c.init_flow] * n
        self._on_order0 = [sum(self.ship[i]) + (sum(self.order_pipe[i]) if i < n - 1 else 0.0) for i in range(n)]
        self.cum_orders = [0.0] * n
        self.cum_arrivals = [0.0] * n
        self._cur: dict = {}
        self._phase = "begin"
        self.weeks: list[WeekRecord] = []

    # ------------------------------------------------------------ phase 1
    def begin_week(self) -> dict:
        if self._phase != "begin":
            raise RuntimeError("end_week must be called before the next begin_week")
        c, n = self.cfg, self.cfg.n_stages
        if self.t >= c.horizon:
            raise RuntimeError("game is over")
        arrivals = [self.ship[i].popleft() for i in range(n)]
        for i in range(n):
            self.inv[i] += arrivals[i]
            self.cum_arrivals[i] += arrivals[i]
        d = [c.demand[self.t]] + [self.order_pipe[i - 1].popleft() for i in range(1, n)]
        shipped = [0.0] * n
        for i in range(n):
            need = self.bl[i] + d[i]
            shipped[i] = min(self.inv[i], need)
            self.inv[i] -= shipped[i]
            self.bl[i] = need - shipped[i]
        for i in range(1, n):
            self.ship[i - 1].append(shipped[i])
        self._cur = {"d": d, "arrivals": arrivals, "shipped": shipped}
        self._phase = "decide"
        return self.observations()

    def observations(self) -> dict:
        if self._phase != "decide":
            raise RuntimeError("observations are only defined between begin_week and end_week")
        c, n = self.cfg, self.cfg.n_stages
        cur = self._cur
        return {
            i: Observation(
                week=self.t, role=i, name=c.role_name(i),
                inventory=self.inv[i], backlog=self.bl[i],
                incoming_order=cur["d"][i], last_order=self.last_order[i],
                last_delivery=cur["arrivals"][i], shipped=cur["shipped"][i],
                pipeline=tuple(self.ship[i]),
                order_pipeline=tuple(self.order_pipe[i]) if i < n - 1 else (),
                on_order=self._on_order0[i] + self.cum_orders[i] - self.cum_arrivals[i],
                budget_left=self.budget_left[i] if self.budget_left is not None else None,
            )
            for i in range(n)
        }

    # ------------------------------------------------------------ phase 2
    def end_week(self, orders, decisions=None) -> WeekRecord:
        if self._phase != "decide":
            raise RuntimeError("begin_week must be called before end_week")
        c, n = self.cfg, self.cfg.n_stages
        if len(orders) != n:
            raise ValueError(f"expected {n} orders, got {len(orders)}")
        raw = tuple(float(x) for x in orders)
        q = []
        for x in raw:
            if not math.isfinite(x):
                raise ValueError("orders must be finite numbers; handle parse failures in the agent")
            v = max(0.0, x)
            if c.integer_orders:
                v = float(math.floor(v + 0.5))      # half up
            q.append(v)
        obs = self.observations()                   # decision-time view, before the orders move
        if self.budget_left is not None:            # orders may not exceed the remaining budget
            for i in range(n):
                v = min(q[i], self.budget_left[i])
                q[i] = float(math.floor(v)) if c.integer_orders else v
                self.budget_left[i] -= q[i]
        for i in range(n - 1):
            self.order_pipe[i].append(q[i])
        self.ship[n - 1].append(q[n - 1])
        for i in range(n):
            self.cum_orders[i] += q[i]
            self.last_order[i] = q[i]
        cost = sum(c.h(i) * self.inv[i] for i in range(n)) + sum(c.b(i) * self.bl[i] for i in range(n))
        rec = WeekRecord(
            t=self.t, demand=c.demand[self.t], incoming=tuple(self._cur["d"]),
            arrivals=tuple(self._cur["arrivals"]), shipped=tuple(self._cur["shipped"]),
            raw_orders=raw, orders=tuple(q), inventory=tuple(self.inv), backlog=tuple(self.bl),
            cost=cost, observations=obs, decisions=dict(decisions or {}),
        )
        self.weeks.append(rec)
        self.t += 1
        self._phase = "begin"
        return rec
