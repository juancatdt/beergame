import unittest

from beer_game import (
    D0, N, POLICIES, State, outstanding_orders, scenarios, step,
)

EPS = 1e-9


def run(policy, demand):
    """Run and keep (post-step state, d, arrivals, shipped, orders) for every week."""
    s = State.steady()
    log = []
    for dem in demand:
        d, arr, shipped, orders = step(s, dem, policy)
        log.append((s.copy(), d, arr, shipped, orders))
    return log


def goods(s):
    return sum(s.inv) + sum(sum(q) for q in s.ship)


class SteadyState(unittest.TestCase):
    def test_fixed_point(self):
        for name, make in POLICIES.items():
            s = State.steady()
            policy = make()
            for _ in range(30):
                _, _, _, orders = step(s, D0, policy)
                self.assertTrue(all(abs(o - D0) < EPS for o in orders), name)
            ref = State.steady()
            self.assertEqual(s.inv, ref.inv, name)
            self.assertEqual(s.bl, ref.bl, name)
            self.assertEqual(s.ship, ref.ship, name)
            self.assertEqual(s.q, ref.q, name)


class Invariants(unittest.TestCase):
    def test_all_policies_all_scenarios(self):
        for sname, demand in scenarios().items():
            for pname, make in POLICIES.items():
                log = run(make(), demand)
                prev = State.steady()
                for s, d, arr, shipped, orders in log:
                    tag = f"{sname}/{pname}"
                    for i in range(N):
                        self.assertGreaterEqual(s.inv[i], -EPS, tag)
                        self.assertGreaterEqual(s.bl[i], -EPS, tag)
                        self.assertGreaterEqual(shipped[i], -EPS, tag)
                        # never hold stock while owing it
                        self.assertTrue(s.inv[i] < EPS or s.bl[i] < EPS, tag)
                        self.assertGreaterEqual(orders[i], 0.0, tag)
                    # goods conservation: G_next - G = orders[3] - shipped[0]
                    self.assertAlmostEqual(goods(s) - goods(prev), orders[N - 1] - shipped[0], delta=EPS, msg=tag)
                    prev = s


class LocalComputability(unittest.TestCase):
    def test_outstanding_orders_is_orders_minus_receipts(self):
        """outstanding_orders(i) must equal cumulative orders placed minus cumulative goods received (+ const),
        which is what makes it legitimate for the decentralized policy to use it."""
        log = run(POLICIES["decentralized"](), scenarios()["noisy"])
        for i in range(N):
            for t in range(1, len(log)):
                s_prev, _, _, _, o_prev = log[t - 1]
                s_now, _, arr, _, o_now = log[t]
                delta = outstanding_orders(s_now, i) - outstanding_orders(s_prev, i)
                # orders reach upstream one week after placement, except the factory's, which enter production at once
                placed = o_now[i] if i == N - 1 else o_prev[i]
                self.assertAlmostEqual(delta, placed - arr[i], delta=EPS, msg=f"echelon {i}, week {t}")


class Visibility(unittest.TestCase):
    def test_retailer_decisions_agree(self):
        """At echelon 0 the local and tower positions and forecasts coincide; visibility only matters upstream."""
        demand = scenarios()["noisy"]
        a = run(POLICIES["decentralized"](), demand)
        b = run(POLICIES["tower"](), demand)
        for (_, _, _, _, oa), (_, _, _, _, ob) in zip(a, b):
            self.assertAlmostEqual(oa[0], ob[0], delta=EPS)


if __name__ == "__main__":
    unittest.main()
