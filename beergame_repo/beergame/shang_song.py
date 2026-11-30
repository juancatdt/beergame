"""The Shang-Song newsvendor heuristic for the echelon base-stock levels of a serial chain (Shang and Song, 2003).

What it is. The exact Clark-Scarf levels need a nested optimisation, one stage after another. Shang and Song replace it by two
independent newsvendor problems per stage whose solutions bracket the exact level, and take the average. For echelon j
(stage 0 = customer side), with D_j the demand over the protection period m_j = 1 + sum over k <= j of lead_k weeks (the review week counts once):
  lower bound   overage cost e_j                 underage cost b + h_{j+1}     (e_j = h_j - h_{j+1}; h of the last stage's supplier = 0)
  upper bound   overage cost h_0 - h_{j+1}       underage cost b + h_{j+1}     (= the sum of e_0..e_j)
  level_j = round( 0.5 * (smallest y with P(D_j <= y) >= fractile_lower + the same for the upper bound) )
fractile = underage / (underage + overage). Stage 0 has equal bounds, so its level is the exact one.

Source and checks. Written from a tutorial's statement of the bounds (continuous-review form; Shang & Song's weight 0.5), not
from the paper. Translated to our weekly game by using the same protection periods as clark_scarf.py. Tests compare the result
with the exact recursion (levels and simulated cost). It applies only where Clark-Scarf is exact: stationary demand with a
known distribution, backlog charged at the customer only, holding costs strictly decreasing upstream.
"""
from __future__ import annotations

from .config import GameConfig
from .clark_scarf import _power, lead_times


def _quantile(pmf, q):
    c = 0.0
    for k, p in enumerate(pmf):
        c += p
        if c >= q - 1e-12: return k
    return len(pmf) - 1


def levels(cfg: GameConfig, pmf: list, weight: float = 0.5) -> tuple:
    n = cfg.n_stages
    h = [cfg.h(i) for i in range(n)] + [0.0]
    e = [h[j] - h[j + 1] for j in range(n)]
    if min(e) <= 1e-12:
        raise ValueError("the Shang-Song heuristic needs holding costs that strictly decrease upstream (equal costs have no finite best level)")
    if any(cfg.b(i) != 0 for i in range(1, n)):
        raise ValueError("the Shang-Song heuristic assumes backlog is charged at the customer only (backlog_cost=[p,0,0,0])")
    ell = lead_times(cfg)
    out, m = [], 1                                     # one week for the review period, counted once for the whole chain
    for j in range(n):
        m += ell[j]
        d = _power(pmf, m)
        under = cfg.b(0) + h[j + 1]
        lo = _quantile(d, under / (under + e[j]))
        hi = _quantile(d, under / (under + (h[0] - h[j + 1])))
        out.append(int(round((1 - weight) * lo + weight * hi)))
    return tuple(out)
