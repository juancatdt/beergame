# Shared spec: four-echelon Beer game with a control tower

This is the contract that every implementation (Python, Julia, later Haskell and Lean) must satisfy.
If an implementation disagrees with this file, the implementation is wrong.

## Objects

Echelons `i = 0..3`: Retailer, Wholesaler, Distributor, Factory. Echelon 0 faces the customer,
echelon 3 is supplied by an unlimited production process.

Constants: shipping/production delay `LS = 2` weeks, order delay `LO = 1` week (fixed, built into the state),
holding cost `h = 0.5` per unit-week, backlog cost `b = 1.0` per unit-week, steady demand `D0 = 4`.
Quantities are real numbers (not rounded to integers).

State (per week):

- `inv[i] >= 0`   on-hand inventory
- `bl[i]  >= 0`   backlog owed to the downstream neighbour (echelon 0: owed to customers)
- `ship[i]`       queue of length `LS`: goods in transit to echelon `i`; the head arrives next week
- `q[i]`, `i < 3` the order echelon `i` placed last week, in transit to echelon `i+1`

Steady initial state for demand `D0`: `inv = D0`, `bl = 0`, every `ship[i]` queue filled with `D0`, every `q[i] = D0`.

## Weekly update (customer demand `dem`)

1. **Arrivals.** For all `i`: pop the head of `ship[i]` and add it to `inv[i]`.
2. **Incoming demand.** `d[0] = dem`; for `i >= 1`, `d[i] = q[i-1]`.
3. **Fulfilment.** For all `i`: `need = bl[i] + d[i]`; `shipped[i] = min(inv[i], need)`;
   `inv[i] -= shipped[i]`; `bl[i] = need - shipped[i]`.
4. **Shipping.** For `i >= 1`: push `shipped[i]` onto `ship[i-1]`. `shipped[0]` leaves the system to the customer.
5. **Ordering.** The policy sees the post-fulfilment state and `d`, returns `orders[0..3]`.
   For `i < 3`: `q[i] = orders[i]`. For `i = 3`: push `orders[3]` onto `ship[3]` (production start).

Cost for the week (after step 5): `sum_i h*inv[i] + b*bl[i]`.

## Invariants (Lean targets)

- `inv[i] >= 0` and `bl[i] >= 0` always.
- `0 <= shipped[i] <= min(inv_after_arrival[i], bl[i] + d[i])`.
- Goods conservation: let `G = sum_i inv[i] + sum_i sum(ship[i])`. Then `G_next - G = orders[3] - shipped[0]`.
- Steady state is a fixed point: with constant demand `D0` and each policy below, the state does not change and every order equals `D0`.

## Policies

Smoothed base-stock form: `order_i = max(0, f + gamma * (S_i - pos_i - f))`, where `f` is a demand forecast,
`S_i` a base-stock level, `pos_i` an inventory position, `gamma in (0, 1]` the correction gain.
Forecasts use exponential smoothing with `ALPHA = 0.3`, initialised at `D0`.
Replenishment lead times `LREP = [3, 3, 3, 2]` (order delay plus `LS`; the factory has no order delay).

**Decentralized** (each echelon sees only its own data): `f_i` smooths `d[i]`;
`pos_i = inv[i] - bl[i] + out_i`, where `out_i = sum(ship[i]) + bl[i+1]` (`bl[i+1]` only for `i < 3`) is the
outstanding-order count, i.e. cumulative orders placed minus cumulative goods received, which an echelon can
compute from its own books; `S_i = f_i * (LREP[i] + 1)`; `gamma = 1`.
(A first draft used `out_i = sum(ship[i])` only. That ignores orders upstream has received but not yet shipped, so a
backlogged echelon re-orders the same units every week and the chain diverges, with bullwhip ratios in the
thousands. That is a straw-man baseline, so it was replaced.)

**Control tower** (full visibility of all four databases): one forecast `f` smooths the end-customer demand `d[0]`;
`pos_i` is the echelon inventory position
`sum_{j<=i} (inv[j] + sum(ship[j])) - bl[0] + bl[i+1]` (the last term only for `i < 3`);
`S_i = f * (sum_{j<=i} LREP[j] + 1)`; `gamma` is a parameter (1.0 and 0.5 are run).

## Metrics

- Bullwhip ratio of echelon `i`: `Var(orders[i]) / Var(demand)` over the horizon.
- Total cost: sum of weekly costs over all echelons.
- Peak backlog: max over weeks of `sum_i bl[i]`.

## Scenarios

- `step`: demand 4 for 5 weeks, then 8, 40 weeks total.
- `noisy`: Poisson(4) demand, seed 0, 104 weeks.

## Cross-implementation check

Python writes `out/demand_<scenario>.csv` and `out/py_<scenario>_<policy>.csv`.
Julia reads the same demand files and writes `out/jl_<scenario>_<policy>.csv`.
`compare.py` requires the trajectories to agree to 1e-9.
