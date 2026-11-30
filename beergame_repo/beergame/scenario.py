"""The scenario engine: a planner that, every week, imagines possible futures and orders what is cheapest across them.

Each week the planner
  1. reads the state of all four stages (stock, backlog, goods and orders in transit),
  2. draws N possible demand futures from its BELIEF about demand,
  3. solves one linear program over all N futures (the same equations as the oracle) for the orders with the lowest
     average cost,
  4. places only this week's orders, then repeats next week with what it has learned.

This is rolling-horizon planning (model predictive control). The belief is the fidelity knob:
  exact        the true future (the oracle's knowledge, re-planned every week; the floor of this family)
  known        the schedule of mean demand is known (the step and its week), the noise around it is not
  learned      no schedule: the mean is the average of the last `window` weeks of observed demand, held flat
  fixed:M      a constant mean M believed for ever (a wrong belief, e.g. fixed:4 when demand steps to 8)

What the LP does and does not do. Orders of the first `commit` weeks are the same in every future (they must be
chosen now); later orders may differ per future, as if the planner saw that future in advance. That is optimistic
about later weeks (the planner will not know the path), so the cost the LP reports understates the real cost; what is
played is the real game, and its cost is what is compared. commit=1 is the default; larger values are more cautious.

Costs are counted from next week on (this week's cost is already sunk). Needs scipy (HiGHS) like the oracle.
"""
from __future__ import annotations

import random
from dataclasses import dataclass

from .config import GameConfig, _poisson
from .control import Controller, Decision
from .oracle import OracleUnavailable

KINDS = ("exact", "known", "learned", "fixed")


@dataclass(frozen=True)
class Belief:
    kind: str = "learned"
    mean: float | None = None            # fixed:M
    window: int = 4                      # learned: weeks averaged
    model: str = "step"                  # noise model of the futures: step (none) | noisy | poisson
    noise: float = 1.0                   # sd for noisy

    def __post_init__(self):
        if self.kind not in KINDS:
            raise ValueError(f"belief must be one of {', '.join(KINDS)} (fixed needs a mean: fixed:4), got '{self.kind}'")
        if self.kind == "fixed" and self.mean is None:
            raise ValueError("fixed needs a mean, written fixed:4")
        if self.window < 1:
            raise ValueError("window must be at least 1")

    @staticmethod
    def parse(text: str, model="step", noise=1.0) -> "Belief":
        kind, _, arg = text.partition(":")
        try:
            return Belief(kind, float(arg) if arg else None, model="step" if model == "random_step" and kind != "exact" else model, noise=noise)
        except ValueError as e:
            raise ValueError(str(e))

    def label(self) -> str:
        return f"fixed:{self.mean:g}" if self.kind == "fixed" else self.kind


def _draw(rng, mean, model, noise):
    if model == "poisson": return float(_poisson(rng, mean))
    if model == "noisy": return float(max(0, round(rng.gauss(mean, noise))))
    return float(mean)


def futures(belief: Belief, week, observed, n_weeks, n_paths, seed, truth=None, base=None):
    """n_paths demand futures for weeks week+1 .. week+n_weeks. truth/base are given by the caller for exact/known."""
    if belief.kind == "exact":
        return [list(truth[week + 1: week + 1 + n_weeks])]
    if belief.kind == "known":
        means = [base[min(week + 1 + m, len(base) - 1)] for m in range(n_weeks)]
    elif belief.kind == "fixed":
        means = [belief.mean] * n_weeks
    else:
        w = observed[-belief.window:]
        means = [sum(w) / len(w)] * n_weeks
    if belief.model == "step":
        return [list(means)]
    rng = random.Random(seed * 100003 + week)
    return [[_draw(rng, m, belief.model, belief.noise) for m in means] for _ in range(n_paths)]


def plan(cfg: GameConfig, views: dict, paths, commit=1):
    """The LP. views: observations of every stage at decision time. paths: futures for the weeks after this one.
    Returns (orders now, expected cost of the plan per future)."""
    try:
        import numpy as np
        from scipy.optimize import linprog
        from scipy.sparse import lil_matrix
    except ImportError as e:  # pragma: no cover
        raise OracleUnavailable("the scenario planner needs scipy (pip install scipy)") from e
    n, K, F = cfg.n_stages, len(paths), len(paths[0])      # F future weeks; u = 1..F, u = 0 is this week
    H = F + 1
    commit = max(1, min(commit, H))
    # variable layout. Orders of weeks u < commit are shared by every future; everything else is per future.
    idx, nv = {}, 0
    def new(key):
        nonlocal nv
        idx[key] = nv; nv += 1
    for i in range(n):
        for u in range(commit): new(("q", i, u))
    for k in range(K):
        for i in range(n):
            for u in range(commit, H): new(("q", k, i, u))
            for u in range(1, H):
                for name in "sIB": new((name, k, i, u))
    def q(k, i, u): return idx[("q", i, u)] if u < commit else idx[("q", k, i, u)]
    A = lil_matrix((2 * K * n * F, nv)); rhs = []; r = 0
    for k in range(K):
        for i in range(n):
            P = views[i].pipeline
            D = cfg.arrival_delay(i)
            for u in range(1, H):
                # stock:  I[u] + s[u] - I[u-1] - arrivals = 0
                A[r, idx[("I", k, i, u)]] = 1; A[r, idx[("s", k, i, u)]] = 1
                c = 0.0
                if u == 1: c += views[i].inventory
                else: A[r, idx[("I", k, i, u - 1)]] = -1
                if u <= len(P): c += P[u - 1]
                elif i < n - 1: A[r, idx[("s", k, i + 1, u - D)]] += -1
                else: A[r, q(k, i, u - D)] += -1
                rhs.append(c); r += 1
                # backlog: B[u] + s[u] - B[u-1] - demand = 0
                A[r, idx[("B", k, i, u)]] = 1; A[r, idx[("s", k, i, u)]] = 1
                c = 0.0
                if u == 1: c += views[i].backlog
                else: A[r, idx[("B", k, i, u - 1)]] = -1
                if i == 0: c += paths[k][u - 1]
                else:
                    E = cfg.order_delay_at(i - 1); O = views[i - 1].order_pipeline
                    if u <= len(O): c += O[u - 1]
                    else: A[r, q(k, i - 1, u - E)] += -1
                rhs.append(c); r += 1
    cost = np.zeros(nv)
    for k in range(K):
        for i in range(n):
            for u in range(1, H):
                cost[idx[("I", k, i, u)]] = cfg.h(i) / K
                cost[idx[("B", k, i, u)]] = cfg.b(i) / K
    res = linprog(cost, A_eq=A.tocsr()[:r], b_eq=np.array(rhs), bounds=(0, None), method="highs")
    if res.status != 0:
        raise RuntimeError(f"the scenario LP did not solve: {res.message}")
    return [float(res.x[idx[("q", i, 0)]]) for i in range(n)], float(res.fun)


class ScenarioPlanner(Controller):
    """One orchestrator that re-plans every week from imagined futures. See the module text."""

    def __init__(self, belief: Belief, paths: int = 30, weeks: int = 16, commit: int = 1, seed: int = 0,
                 truth=None, base=None, n_stages=4, name=None):
        super().__init__(roles=range(n_stages), name=name or f"scenario[{belief.label()}]")
        self.belief, self.n_paths, self.weeks, self.commit, self.seed = belief, paths, weeks, commit, seed
        self.truth, self.base = truth, base
        if belief.kind == "exact" and truth is None: raise ValueError("an exact belief needs the true demand path (truth=...)")
        if belief.kind == "known" and base is None: raise ValueError("a known belief needs the schedule of mean demand (base=...)")

    def reset(self, cfg: GameConfig) -> None:
        if cfg.budget is not None: raise ValueError("the scenario planner does not handle an order budget")
        if cfg.info_delay: raise ValueError("the scenario planner reads the live state of every stage (info_delay must be 0)")
        if cfg.n_stages != len(self.roles): raise ValueError(f"this planner was built for {len(self.roles)} stages, the game has {cfg.n_stages}")
        self.cfg, self.observed = cfg, []

    def decide(self, week, views):
        cfg = self.cfg
        self.observed.append(views[0].incoming_order)
        F = min(self.weeks, cfg.horizon - week - 1)
        if F < 1:                                    # last week: orders can no longer matter
            return Decision({i: 0.0 for i in self.roles})
        paths = futures(self.belief, week, self.observed, F, self.n_paths, self.seed, self.truth, self.base)
        orders, lp = plan(cfg, views, paths, self.commit)
        return Decision(dict(enumerate(orders)), info={"belief": self.belief.label(), "futures": len(paths), "lp_cost": round(lp, 2)})
