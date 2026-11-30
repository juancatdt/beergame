"""The oracle: the cheapest the game can possibly be played when the whole demand path is known in advance.

It is not a competitor. It is the zero of the scale: no policy that sees the future only as it happens can
beat it, so (cost of a policy) - (cost of the oracle) is the most that policy could ever improve.

The game's rules are linear (stock and backlog balances, delays) and its costs are piecewise linear, so the
cheapest order plan is a linear program: choose, for every stage and week, the order, the shipment, the end-of-week stock
and the end-of-week backlog, subject to the balance equations of env.py, to minimise holding plus backlog cost.

Two numbers come out:
  lower_bound  the LP optimum. Real-valued orders, and a stage may in principle hold back a shipment; both can only
               make the LP cheaper than the real game, so it is a floor.
  cost         the cost of replaying those orders in the real game (open loop), after the game's own clipping and
               rounding. It is what the oracle actually achieves, so it is an upper bound on the true optimum.
               When the two agree, the floor is tight (always so with real-valued orders and equal holding costs).

Needs scipy (HiGHS) for the LP. The rest of the package does not, so the import is optional.
"""
from __future__ import annotations

from dataclasses import dataclass

from .config import GameConfig
from .control import Controller, Decision, play


class OracleUnavailable(RuntimeError):
    pass


@dataclass
class OracleResult:
    lower_bound: float        # LP optimum (floor)
    cost: float               # replayed in the real game
    orders: tuple             # orders[t][i]: what each stage orders in week t
    trajectory: object        # the replayed game

    @property
    def tight(self) -> bool:
        return abs(self.cost - self.lower_bound) < 1e-6 * max(1.0, abs(self.cost))


class OraclePlayer(Controller):
    """Plays a fixed list of orders, one vector per week. All stages, no information needed."""

    def __init__(self, orders, n_stages):
        super().__init__(roles=range(n_stages), name="oracle")
        self.plan = [tuple(o) for o in orders]

    def decide(self, week, views):
        return Decision({i: self.plan[week][i] for i in self.roles})


def solve(cfg: GameConfig) -> OracleResult:
    try:
        import numpy as np
        from scipy.optimize import linprog
        from scipy.sparse import lil_matrix
    except ImportError as e:  # pragma: no cover - depends on the machine
        raise OracleUnavailable("the oracle needs scipy (pip install scipy); everything else works without it") from e
    n, T = cfg.n_stages, cfg.horizon
    for i in range(n):
        if cfg.arrival_delay(i) < 1 or (i < n - 1 and cfg.order_delay_at(i) < 1):
            raise ValueError("the oracle assumes every delay is at least 1 week")
    # variable layout: for each week t and stage i, four numbers q (order), s (shipped), I (stock), B (backlog)
    def q(i, t): return 4 * (t * n + i)
    def s(i, t): return q(i, t) + 1
    def I(i, t): return q(i, t) + 2
    def B(i, t): return q(i, t) + 3
    nv = 4 * n * T
    rows, rhs = [], []
    A = lil_matrix((2 * n * T, nv)); r = 0
    for t in range(T):
        for i in range(n):
            # stock: s + I[t] - I[t-1] - arrivals = 0 (arrivals are a constant or an earlier shipment/order)
            A[r, s(i, t)] += 1; A[r, I(i, t)] += 1
            const = 0.0
            if t > 0: A[r, I(i, t - 1)] -= 1
            else: const += cfg.init_inventory
            D = cfg.arrival_delay(i)
            if t < D: const += cfg.init_flow
            elif i < n - 1: A[r, s(i + 1, t - D)] -= 1
            else: A[r, q(n - 1, t - D)] -= 1
            rhs.append(const); r += 1
            # backlog: s + B[t] - B[t-1] - demand = 0
            A[r, s(i, t)] += 1; A[r, B(i, t)] += 1
            const = 0.0
            if t > 0: A[r, B(i, t - 1)] -= 1
            if i == 0: const += cfg.demand[t]
            else:
                E = cfg.order_delay_at(i - 1)
                if t < E: const += cfg.init_flow
                else: A[r, q(i - 1, t - E)] -= 1
            rhs.append(const); r += 1
    cost = np.zeros(nv)
    for t in range(T):
        for i in range(n):
            cost[I(i, t)] = cfg.h(i); cost[B(i, t)] = cfg.b(i)
    A_ub = b_ub = None
    if cfg.budget is not None:
        Au = lil_matrix((n, nv)); b_ub = []
        for i in range(n):
            for t in range(T): Au[i, q(i, t)] = 1
            b_ub.append(cfg.budget[i])
        A_ub, b_ub = Au.tocsr(), b_ub
    res = linprog(cost, A_eq=A.tocsr(), b_eq=np.array(rhs), A_ub=A_ub, b_ub=b_ub, bounds=(0, None), method="highs")
    if res.status != 0:
        raise RuntimeError(f"the oracle LP did not solve: {res.message}")
    orders = tuple(tuple(float(max(0.0, res.x[q(i, t)])) for i in range(n)) for t in range(T))
    traj = play(cfg, [OraclePlayer(orders, n)])
    return OracleResult(float(res.fun), traj.total_cost, orders, traj)


def available() -> bool:
    try:
        import scipy.optimize  # noqa: F401
        return True
    except ImportError:
        return False
