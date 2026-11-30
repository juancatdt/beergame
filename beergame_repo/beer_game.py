"""Four-echelon Beer game with a decentralized baseline and a control-tower orchestrator.

Implements SPEC.md. Run `python3 beer_game.py` for the comparison table and CSV trajectories.
"""
from __future__ import annotations

import copy
import csv
import os
from dataclasses import dataclass
from typing import Callable

import numpy as np

NAMES = ["Retailer", "Wholesaler", "Distributor", "Factory"]
N = 4
LS = 2                      # shipping / production delay (weeks)
LREP = [3, 3, 3, 2]         # replenishment lead time per echelon (order delay 1 + LS; factory: LS only)
H, B = 0.5, 1.0             # holding / backlog cost per unit-week
D0 = 4.0                    # steady demand used for initialisation and forecasts
ALPHA = 0.3                 # exponential smoothing weight


@dataclass
class State:
    inv: list
    bl: list
    ship: list              # ship[i]: goods in transit to echelon i, head arrives next week
    q: list                 # q[i] (i < N-1): order placed last week by echelon i, in transit upstream

    @staticmethod
    def steady(d0: float = D0, inv0: float = D0) -> "State":
        return State(
            inv=[inv0] * N,
            bl=[0.0] * N,
            ship=[[d0] * LS for _ in range(N)],
            q=[d0] * (N - 1),
        )

    def copy(self) -> "State":
        return copy.deepcopy(self)


Policy = Callable[[State, list], list]   # (post-fulfilment state, incoming demands d) -> orders


def step(s: State, dem: float, policy: Policy):
    """Advance one week in place. Returns (d, arrivals, shipped, orders)."""
    arrivals = [s.ship[i].pop(0) for i in range(N)]
    for i in range(N):
        s.inv[i] += arrivals[i]

    d = [dem] + [s.q[i - 1] for i in range(1, N)]

    shipped = [0.0] * N
    for i in range(N):
        need = s.bl[i] + d[i]
        shipped[i] = min(s.inv[i], need)
        s.inv[i] -= shipped[i]
        s.bl[i] = need - shipped[i]

    for i in range(1, N):
        s.ship[i - 1].append(shipped[i])

    orders = policy(s, d)
    for i in range(N - 1):
        s.q[i] = orders[i]
    s.ship[N - 1].append(orders[N - 1])
    return d, arrivals, shipped, orders


# ---------------------------------------------------------------- policies

def outstanding_orders(s: State, i: int) -> float:
    """Orders echelon i has placed but not yet received as goods: goods in transit plus what upstream owes.

    Locally computable as (cumulative orders placed - cumulative goods received), so the
    decentralized policy may use it without seeing any other echelon's database.
    """
    return sum(s.ship[i]) + (s.bl[i + 1] if i < N - 1 else 0.0)


class LocalBaseStock:
    """Decentralized: each echelon sees only its own inventory, backlog, receipts and incoming orders."""

    def __init__(self, gamma: float = 1.0):
        self.gamma = gamma
        self.f = [D0] * N

    def __call__(self, s: State, d: list) -> list:
        out = []
        for i in range(N):
            self.f[i] = ALPHA * d[i] + (1 - ALPHA) * self.f[i]
            pos = s.inv[i] - s.bl[i] + outstanding_orders(s, i)
            target = self.f[i] * (LREP[i] + 1)
            out.append(max(0.0, self.f[i] + self.gamma * (target - pos - self.f[i])))
        return out


def echelon_position(s: State, i: int) -> float:
    """Goods held or in transit at echelons 0..i, minus customer backlog, plus what upstream still owes i."""
    pos = sum(s.inv[j] + sum(s.ship[j]) for j in range(i + 1)) - s.bl[0]
    if i < N - 1:
        pos += s.bl[i + 1]
    return pos


class ControlTower:
    """Orchestrator with full visibility: one end-customer forecast, echelon base-stock for every stage."""

    def __init__(self, gamma: float = 1.0):
        self.gamma = gamma
        self.f = D0

    def __call__(self, s: State, d: list) -> list:
        self.f = ALPHA * d[0] + (1 - ALPHA) * self.f
        out, cum = [], 0
        for i in range(N):
            cum += LREP[i]
            target = self.f * (cum + 1)
            pos = echelon_position(s, i)
            out.append(max(0.0, self.f + self.gamma * (target - pos - self.f)))
        return out


POLICIES = {
    "decentralized": lambda: LocalBaseStock(gamma=1.0),
    "tower": lambda: ControlTower(gamma=1.0),
    "tower_smooth": lambda: ControlTower(gamma=0.5),
}


# ---------------------------------------------------------------- simulation + metrics

def simulate(policy: Policy, demand, state: State | None = None):
    s = state if state is not None else State.steady()
    rows = []
    for t, dem in enumerate(demand):
        d, arrivals, shipped, orders = step(s, float(dem), policy)
        rows.append(
            dict(
                t=t,
                demand=float(dem),
                d=d,
                arrivals=arrivals,
                shipped=shipped,
                orders=orders,
                inv=s.inv[:],
                bl=s.bl[:],
                cost=sum(H * x for x in s.inv) + sum(B * x for x in s.bl),
            )
        )
    return rows


def bullwhip(rows):
    vd = np.var([r["demand"] for r in rows])
    return [float(np.var([r["orders"][i] for r in rows]) / vd) for i in range(N)]


def total_cost(rows):
    return float(sum(r["cost"] for r in rows))


def peak_backlog(rows):
    return float(max(sum(r["bl"]) for r in rows))


def scenarios():
    rng = np.random.default_rng(0)
    return {
        "step": [4.0] * 5 + [8.0] * 35,
        "noisy": [float(x) for x in rng.poisson(4, 104)],
    }


HEADER = (
    ["t", "demand"]
    + [f"order{i}" for i in range(N)]
    + [f"inv{i}" for i in range(N)]
    + [f"bl{i}" for i in range(N)]
    + ["cost"]
)


def write_rows(path, rows):
    with open(path, "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(HEADER)
        for r in rows:
            w.writerow([r["t"], r["demand"], *r["orders"], *r["inv"], *r["bl"], r["cost"]])


def write_demand(path, demand):
    with open(path, "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["t", "demand"])
        for t, x in enumerate(demand):
            w.writerow([t, x])


def main(outdir: str = "out"):
    os.makedirs(outdir, exist_ok=True)
    for sname, demand in scenarios().items():
        write_demand(os.path.join(outdir, f"demand_{sname}.csv"), demand)
        print(f"\nscenario: {sname}  (T={len(demand)})")
        print(f"{'policy':<14}{'cost':>10}{'peak bl':>10}   bullwhip " + " ".join(f"{n[:5]:>7}" for n in NAMES))
        for pname, make in POLICIES.items():
            rows = simulate(make(), demand)
            write_rows(os.path.join(outdir, f"py_{sname}_{pname}.csv"), rows)
            bw = bullwhip(rows)
            print(f"{pname:<14}{total_cost(rows):>10.1f}{peak_backlog(rows):>10.1f}   {'':9}" + " ".join(f"{x:>7.2f}" for x in bw))


if __name__ == "__main__":
    main()
