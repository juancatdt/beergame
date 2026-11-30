"""Clark-Scarf echelon base-stock levels for a serial chain, computed from the textbook recursion.

What it is. For a chain of stages in a row (stage 0 sells to customers, the last stage is supplied without limit),
with independent demand from a known distribution, linear holding costs, a backlog penalty on customer orders only,
and fixed lead times, an echelon base-stock policy is optimal (Clark and Scarf, 1960). The levels come from one
single-stage problem per stage, solved in turn from the customer upstream.

This implementation follows the standard textbook form of the recursion (not the original paper, which has not been
read for this project), and it is checked two ways by tests: one stage reduces to the newsvendor quantile, and the
levels are compared by simulation in the real game (no nearby level does measurably better).

Conventions, stated so they can be checked.
  stage j has echelon holding cost  e_j = h_j - h_{j+1}   (h of the supplier of the last stage is 0), which must be >= 0.
  lead time l_j = (order delay + shipping delay) - 1       (the game places orders at the END of a week, so an order is
                                                            received one week "sooner" than its delay counted from the
                                                            start of the next week); the last stage uses production delay - 1.
  customer backlog penalty p = b_0. Backlog at the other stages is NOT charged in this model, but the game does charge
  it. So the levels are exactly optimal for a game with backlog cost only at the customer (backlog_cost=(p,0,0,0)),
  and only an approximation for the game as normally configured.
  The model charges goods in transit between stages at the supplying stage's holding rate; the game does not. The
  difference is a constant per week, computed and reported (`transit_offset`), so costs can be compared with the game.

When two neighbouring stages have the SAME holding cost (e_j = 0, as in the MIT game's 0.5 everywhere), the recursion has
no finite best level for the downstream stage: holding there costs no more than holding upstream, so the best plan is to
push stock to the customer-facing stage and cap the total at the last level. `bounded` is then False and the levels of the
stages below the last are not meaningful; use strictly decreasing holding costs, or the simulation search below.

Demand is any per-week distribution on whole numbers (Poisson, or the rounded normal noise used by the game's 'noisy' model).
Pure Python, no dependencies.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from .config import GameConfig
from .control import Controller, Decision


# ---------------------------------------------------------------- demand distributions
def poisson_pmf(mean: float) -> list:
    """Probability of 0, 1, 2, ... cases in a week, cut off where the remaining tail is negligible."""
    if mean < 0: raise ValueError("mean must be >= 0")
    p = [math.exp(-mean)]
    k = 0
    while sum(p) < 1 - 1e-13 and k < 10 * (mean + 10):
        k += 1
        p.append(p[-1] * mean / k)
    return p


def noisy_pmf(mean: float, sd: float) -> list:
    """The game's 'noisy' demand at a constant mean: normal(mean, sd) rounded to whole cases and never below 0."""
    if sd <= 0:
        p = [0.0] * (int(round(mean)) + 1); p[int(round(mean))] = 1.0
        return p
    cdf = lambda x: 0.5 * (1 + math.erf((x - mean) / (sd * math.sqrt(2))))
    top = int(mean + 9 * sd + 2)
    p = [cdf(0.5)]
    p += [cdf(k + 0.5) - cdf(k - 0.5) for k in range(1, top + 1)]
    s = sum(p)
    return [x / s for x in p]


def _convolve(a, b):
    out = [0.0] * (len(a) + len(b) - 1)
    for i, x in enumerate(a):
        if x:
            for j, y in enumerate(b):
                out[i + j] += x * y
    return out


def _power(pmf, m):
    """Distribution of the sum of m independent weeks."""
    out = [1.0]
    for _ in range(m): out = _convolve(out, pmf)
    return out


# ---------------------------------------------------------------- the recursion
@dataclass
class ClarkScarf:
    levels: tuple             # echelon base-stock level for each stage (stage 0 first)
    cost_model: float         # expected cost per week in the textbook model (transit goods charged)
    transit_offset: float     # what the game does not charge: goods in transit between stages
    lead: tuple               # lead times used
    echelon_holding: tuple    # e_j
    penalty: float            # customer backlog penalty p
    mean_demand: float
    exact: bool               # False when the game charges backlog at stages other than the customer
    bounded: bool = True      # False when a level hit the top of the search range: no finite level is best (see notes)

    @property
    def cost_game(self) -> float:
        """Expected cost per week in the game's own accounting (holding on shelves, backlog costs as configured, no transit holding)."""
        return self.cost_model - self.transit_offset


CS_COSTS = {"holding_cost": [2, 1.5, 1, 0.5], "backlog_cost": [5, 0, 0, 0]}   # --cs-costs: the textbook cost structure


def mode_status(cfg: GameConfig) -> tuple:
    """(exact, reasons): whether the Clark-Scarf recursion is exactly optimal for this game's costs (for stationary known demand),
    and what stops it if not. The beer game's own costs (0.5 everywhere, backlog 1 at every stage) fail both tests."""
    n = cfg.n_stages
    h = [cfg.h(i) for i in range(n)] + [0.0]
    why = []
    if any(h[j] < h[j + 1] - 1e-12 for j in range(n)): why.append("holding cost rises upstream")
    elif any(abs(h[j] - h[j + 1]) <= 1e-12 for j in range(n - 1)): why.append("two neighbouring stages have the same holding cost")
    if any(cfg.b(i) != 0 for i in range(1, n)): why.append("backlog is charged at stages other than the customer")
    return (not why), why


def lead_times(cfg: GameConfig) -> tuple:
    return tuple(cfg.lead_time(i) - 1 for i in range(cfg.n_stages))


def solve(cfg: GameConfig, pmf: list) -> ClarkScarf:
    n = cfg.n_stages
    h = [cfg.h(i) for i in range(n)] + [0.0]
    e = [h[j] - h[j + 1] for j in range(n)]
    if min(e) < -1e-12:
        raise ValueError("Clark-Scarf needs holding costs that do not rise upstream (echelon holding cost h_j - h_{j+1} >= 0)")
    ell = lead_times(cfg)
    if min(ell) < 0: raise ValueError("every stage needs a lead time of at least 1 week")
    lam = sum(k * p for k, p in enumerate(pmf))
    p_pen = cfg.b(0)
    exact = all(cfg.b(i) == 0 for i in range(1, n))
    total_len = sum(l + 1 for l in ell)
    spread = math.sqrt(sum((k - lam) ** 2 * p for k, p in enumerate(pmf)) * total_len)
    top = int(lam * total_len + 12 * spread + 30)
    lo = -int(4 * spread + 30)
    ys = list(range(lo, top + 1))
    pw = {}
    def dist(m):
        if m not in pw: pw[m] = _power(pmf, m)
        return pw[m]

    def expect(m, f):          # E[f(D)] where D is m weeks of demand
        return sum(p * f(k) for k, p in enumerate(dist(m)))

    levels, C, bounded = [], None, True
    for j in range(n):
        if j == 0:
            Cj = [e[0] * (y - (ell[0] + 1) * lam) + (p_pen + h[0]) * expect(ell[0] + 1, lambda k, y=y: max(k - y, 0)) for y in ys]
        else:
            S_prev = levels[-1]
            F = lambda y: C[min(S_prev, max(y, lo)) - lo]            # clamp: cost of the stage below, capped at its own level
            d = dist(ell[j]); d1 = dist(ell[j] + 1)
            Cj = [e[j] * (y - (ell[j] + 1) * lam) + sum(p * F(y - k) for k, p in enumerate(d)) for y in ys]
        k = min(range(len(ys)), key=lambda i: Cj[i])
        if k >= len(ys) - 3: bounded = False
        S = ys[k]
        levels.append(S)
        C = Cj
    cost = C[levels[-1] - lo]
    transit = lam * sum(h[k + 1] * cfg.arrival_delay(k) for k in range(n - 1))
    return ClarkScarf(tuple(levels), cost, transit, ell, tuple(e), p_pen, lam, exact, bounded)


# ---------------------------------------------------------------- the policy
class ClarkScarfTower(Controller):
    """Plays the echelon base-stock levels: every week each stage orders up to its level. One decision-maker, sees every stage."""

    def __init__(self, levels, name="clark-scarf"):
        super().__init__(roles=range(len(levels)), name=name)
        self.levels = tuple(levels)

    def decide(self, week, views):
        n = len(self.levels)
        orders = {}
        for i in range(n):
            pos = sum(views[j].inventory + sum(views[j].pipeline) for j in range(i + 1)) - views[0].backlog
            pos += sum(views[i].order_pipeline)
            if i < n - 1:
                pos += views[i + 1].backlog
            orders[i] = max(0.0, self.levels[i] - pos)
        return Decision(orders, info={"levels": self.levels})


# ---------------------------------------------------------------- the game as configured: search within the base-stock family
def demand_paths(mean, model, sd, weeks, n, first_seed=1):
    """n stationary demand paths of the given length (same mean every week), seeded, so comparisons share the same demand."""
    import random
    from .config import _poisson
    paths = []
    for s in range(first_seed, first_seed + n):
        rng = random.Random(s)
        if model == "poisson":
            paths.append(tuple(float(_poisson(rng, mean)) for _ in range(weeks)))
        else:
            paths.append(tuple(float(max(0, round(rng.gauss(mean, sd)))) for _ in range(weeks)))
    return paths


def mean_cost(cfg, team_factory, paths, burn):
    """Average cost per week over the paths, ignoring the first `burn` weeks (start-up)."""
    import dataclasses
    from .control import play
    tot = cnt = 0
    for d in paths:
        c = dataclasses.replace(cfg, demand=d, horizon=len(d))
        tr = play(c, team_factory())
        tot += sum(w.cost for w in tr.weeks[burn:]); cnt += len(tr.weeks[burn:])
    return tot / cnt


def search_levels(cfg, paths, start=None, burn=50, rounds=30):
    """Best echelon base-stock levels for the game with ITS cost structure (backlog at every stage, equal holding costs),
    found by simulation: change one level at a time by 1 or 2 while the average cost over the paths falls.
    Not a proof of optimality, but a rigorous upper bound on what any policy can achieve and a strong benchmark."""
    n = cfg.n_stages
    lam = sum(sum(d) for d in paths) / sum(len(d) for d in paths)
    cum, lv = 0, []
    for i in range(n):
        cum += cfg.lead_time(i)
        lv.append(int(round(lam * cum)) + 2)
    levels = list(start or lv)
    f = lambda L: mean_cost(cfg, lambda: [ClarkScarfTower(L)], paths, burn)
    best = f(levels)
    for _ in range(rounds):
        improved = False
        for j in range(n):
            for step in (-2, -1, 1, 2):
                trial = list(levels); trial[j] = max(0, trial[j] + step)
                c = f(trial)
                if c < best - 1e-9:
                    best, levels, improved = c, trial, True
        if not improved: break
    return tuple(levels), best


# ---------------------------------------------------------------- the screen
def view(st, cfg, mean, model="poisson", sd=1.5, n_search=20, n_eval=50, weeks=250, burn=50):
    """Text report: the textbook levels, a simulation check, and every team on the same stationary demand."""
    import textwrap
    from .ui import rule, pad, box, ACCENT, GOOD, BAD, WARN, MUTED, BORDER
    from .teams import teams
    W = 100
    pmf = poisson_pmf(mean) if model == "poisson" else noisy_pmf(mean, sd)
    cs = solve(cfg, pmf)
    L = [rule("CLARK-SCARF  stationary demand", W, st), ""]
    desc = f"Poisson, mean {mean:g} a week" if model == "poisson" else f"normal noise (sd {sd:g}) rounded to whole cases, mean {mean:g} a week"
    L += ["  " + st.dim(x) for x in textwrap.wrap(
        f"Demand: {desc}, the same every week. Clark and Scarf (1960) showed that for a chain of stages in a row with independent demand "
        "from a known distribution, an order-up-to rule on each stage's echelon position (its stock plus everything downstream, "
        "minus customer backlog, plus what is on order) is optimal. Levels below come from the textbook recursion.", W - 4)]
    L += ["", "  " + st.dim("lead times used (weeks)   ") + "  ".join(str(x) for x in cs.lead) +
          st.dim("     echelon holding cost   ") + "  ".join(f"{x:g}" for x in cs.echelon_holding) + st.dim(f"     customer backlog {cs.penalty:g}")]
    paths_eval = demand_paths(mean, model, sd, weeks, n_eval, first_seed=1001)
    rows = []
    if cs.exact and cs.bounded:
        sim = mean_cost(cfg, lambda: [ClarkScarfTower(cs.levels)], paths_eval, burn)
        L += ["", "  " + st.fg("textbook levels  ", ACCENT, True) + "  ".join(f"{x}" for x in cs.levels) +
              st.dim(f"   (stage 0 first)   predicted cost per week {cs.cost_game:.2f}   simulated {sim:.2f} (short paths: includes some start-up cost)")]
        rows.append(("Clark-Scarf levels", sim))
    else:
        why = []
        if not cs.bounded: why.append("holding costs are equal across stages, so the recursion has no finite level for the stages below the last (stock costs the same wherever it sits)")
        if not cs.exact: why.append("the game also charges backlog at stages other than the customer, which the textbook model does not")
        L += [""] + ["  " + st.fg("!", WARN, True) + " " + st.dim(x) for x in textwrap.wrap(
            "The textbook result is not exact for this game: " + "; and ".join(why) + ". So the benchmark below is found by simulation instead.", W - 6)]
    if cs.exact and cs.bounded:
        from . import shang_song
        ss = shang_song.levels(cfg, pmf)
        rows.append((f"Shang-Song heuristic {'/'.join(str(x) for x in ss)}", mean_cost(cfg, lambda: [ClarkScarfTower(ss)], paths_eval, burn)))
    paths_s = demand_paths(mean, model, sd, weeks, n_search, first_seed=1)
    lv, _ = search_levels(cfg, paths_s, burn=burn)
    rows.append((f"best base-stock levels {'/'.join(str(x) for x in lv)}", mean_cost(cfg, lambda: [ClarkScarfTower(lv)], paths_eval, burn)))
    from .oracle import available, solve as osolve
    if available():
        import dataclasses
        tot = cnt = 0
        for d in paths_eval:
            tr = osolve(dataclasses.replace(cfg, demand=d, horizon=len(d))).trajectory
            tot += sum(w.cost for w in tr.weeks[burn:]); cnt += len(tr.weeks[burn:])
        rows.append(("oracle (knows each path)", tot / cnt))
    for name, mk in teams(cfg).items():
        rows.append((name, mean_cost(cfg, mk, paths_eval, burn)))
    ref = min(c for n, c in rows if n.startswith(("Clark", "best base", "Shang")))
    L += ["", "  " + st.dim(f"cost per week, averaged over {n_eval} fresh demand paths of {weeks} weeks (first {burn} ignored)"),
          "  " + st.dim(pad("", 44) + pad("cost", 9, ">") + pad("× best base-stock", 20, ">"))]
    for name, c in sorted(rows, key=lambda r: r[1]):
        col = MUTED if name.startswith("oracle") else (GOOD if name.startswith(("Clark", "best base", "Shang")) else BAD if c / ref > 5 else ACCENT)
        L.append("  " + pad(name, 44) + st.fg(f"{c:9.2f}", col, True) + st.dim(f"{c / ref:19.2f}" if not name.startswith("oracle") else pad("(a floor)", 19, ">")))
    L += ["", "  " + st.dim("A benchmark, not a proof: the levels come from a recursion (when exact) or a simulation search (otherwise),")]
    L += ["  " + st.dim("and both assume the demand distribution is known and the same every week.")]
    return L
