import unittest

import numpy as np

from svgflow.vpsc import SeparationConstraint, VpscInfeasibleError, solve_vpsc


def _kkt_violation(res, desired, weights, constraints, lower=None, upper=None):
    """Return the worst KKT violation (primal, dual, complementarity, stationarity) of ``res``."""
    t0 = np.asarray(desired, float)
    n = t0.size
    w = np.ones(n) if weights is None else np.broadcast_to(np.asarray(weights, float), (n,))
    lo = np.full(n, -np.inf) if lower is None else np.array([-np.inf if v is None else v for v in lower], float)
    hi = np.full(n, np.inf) if upper is None else np.array([np.inf if v is None else v for v in upper], float)
    x = res.positions
    scale = max(1.0, float(np.max(np.abs(t0))))
    worst = 0.0
    grad = w * (x - t0)
    resid = grad.copy()
    for k, c in enumerate(constraints):
        c = SeparationConstraint(*c)
        lam = res.multipliers[k]
        slack = x[c.right] - x[c.left] - c.gap
        if c.equality:
            worst = max(worst, abs(slack) / scale)
        else:
            worst = max(worst, max(0.0, -slack) / scale, max(0.0, -lam) / scale, abs(lam * slack) / scale**2)
        resid[c.right] -= lam
        resid[c.left] += lam
    mu_lo, mu_hi = res.lower_multipliers, res.upper_multipliers
    resid -= mu_lo
    resid += mu_hi
    worst = max(worst, float(np.max(np.maximum(lo - x, 0.0))) / scale, float(np.max(np.maximum(x - hi, 0.0))) / scale)
    worst = max(worst, float(np.max(np.maximum(-mu_lo, 0.0))) / scale, float(np.max(np.maximum(-mu_hi, 0.0))) / scale)
    fin_lo, fin_hi = np.isfinite(lo), np.isfinite(hi)
    worst = max(worst, float(np.max(np.abs(mu_lo[fin_lo] * (x[fin_lo] - lo[fin_lo])), initial=0.0)) / scale**2)
    worst = max(worst, float(np.max(np.abs(mu_hi[fin_hi] * (hi[fin_hi] - x[fin_hi])), initial=0.0)) / scale**2)
    worst = max(worst, float(np.max(np.abs(resid))) / (scale * max(1.0, float(w.max()))))
    return worst


def _random_problem(rng, n, m, n_eq=0, bounded=0.0):
    """Generate a random feasible VPSC instance (possibly with cycles, equalities and bounds)."""
    desired = rng.uniform(-100, 100, n)
    weights = rng.uniform(0.1, 10.0, n)
    y = rng.uniform(-150, 150, n)  # hidden feasible point
    constraints = []
    for _ in range(m):
        i, j = rng.choice(n, 2, replace=False)
        gap = (y[j] - y[i]) - rng.uniform(0.0, 5.0) * (rng.random() < 0.6)
        constraints.append((int(i), int(j), float(gap)))
    for _ in range(n_eq):
        i, j = rng.choice(n, 2, replace=False)
        constraints.append((int(i), int(j), float(y[j] - y[i]), True))
    lower = [float(y[i] - rng.uniform(0, 8)) if rng.random() < bounded else None for i in range(n)]
    upper = [float(y[i] + rng.uniform(0, 8)) if rng.random() < bounded else None for i in range(n)]
    return desired, weights, constraints, lower, upper


class VpscBasicTests(unittest.TestCase):
    def test_unconstrained_returns_desired(self):
        res = solve_vpsc([3.0, -2.0, 7.5])
        np.testing.assert_allclose(res.positions, [3.0, -2.0, 7.5])
        self.assertEqual(res.objective, 0.0)

    def test_empty_problem(self):
        res = solve_vpsc([], constraints=[])
        self.assertEqual(res.positions.size, 0)

    def test_two_overlapping_items_meet_at_weighted_average(self):
        res = solve_vpsc([10.0, 10.0], [1.0, 3.0], [(0, 1, 8.0)])
        # Block centroid stays at 10: x0 = 10 - 6, x1 = 10 + 2
        np.testing.assert_allclose(res.positions, [4.0, 12.0])
        self.assertTrue(res.active[0])
        self.assertAlmostEqual(res.multipliers[0], 6.0)

    def test_crowded_port_slots_center_symmetrically(self):
        res = solve_vpsc(
            [110.0, 112.0, 114.0], [1.0, 2.0, 1.0],
            [(0, 1, 10.5), (1, 2, 10.5)], lower=90.0, upper=140.0,
        )
        np.testing.assert_allclose(res.positions, [101.5, 112.0, 122.5])

    def test_fanout_slots_snap_to_target_centers(self):
        res = solve_vpsc(
            [58.0, 115.0, 172.0], None, [(0, 1, 10.5), (1, 2, 10.5)],
            lower=[52.5, 52.5, 52.5], upper=[177.5, 177.5, 177.5],
        )
        np.testing.assert_allclose(res.positions, [58.0, 115.0, 172.0])
        self.assertFalse(res.active.any())

    def test_merge_then_split_releases_tension(self):
        # Node 2 drags node 1 to ~30, so the 0-1 constraint must be released and node 0 returns to 10.
        desired, weights = [10.0, 5.0, 0.0], [10.0, 1.0, 100.0]
        cons = [(0, 1, 4.0), (2, 1, 30.0)]
        res = solve_vpsc(desired, weights, cons)
        np.testing.assert_allclose(res.positions, [10.0, 30.0 - 25.0 / 101.0, -25.0 / 101.0], atol=1e-9)
        self.assertFalse(res.active[0])
        self.assertTrue(res.active[1])
        self.assertLess(_kkt_violation(res, desired, weights, cons), 1e-9)

    def test_bounds_pin_block_and_report_multiplier(self):
        res = solve_vpsc([0.0, 0.0], None, [(0, 1, 10.0)], lower=[2.0, None])
        np.testing.assert_allclose(res.positions, [2.0, 12.0])
        self.assertAlmostEqual(res.lower_multipliers[0], 14.0)  # spring forces 2 + 12
        self.assertAlmostEqual(res.multipliers[0], 12.0)

    def test_upper_bound_and_fixed_variable(self):
        res = solve_vpsc([0.0, 50.0, 100.0], None, [(0, 1, 20.0), (1, 2, 20.0)], lower=[None, 30, None], upper=[None, 30, 60])
        self.assertAlmostEqual(res.positions[1], 30.0)
        self.assertAlmostEqual(res.positions[2], 60.0)
        self.assertAlmostEqual(res.positions[0], 0.0)

    def test_equality_constraints_hold_rigidly_with_signed_multiplier(self):
        cons = [SeparationConstraint(0, 1, 5.0, True), (1, 2, 3.0)]
        res = solve_vpsc([0.0, 20.0, 40.0], None, cons)
        self.assertAlmostEqual(res.positions[1] - res.positions[0], 5.0)
        np.testing.assert_allclose(res.positions, [7.5, 12.5, 40.0])
        self.assertAlmostEqual(res.multipliers[0], -7.5)  # equality pulls the pair together (tension)
        self.assertLess(_kkt_violation(res, [0.0, 20.0, 40.0], None, cons), 1e-9)
        with self.assertRaises(VpscInfeasibleError):
            solve_vpsc([0.0, 50.0, 100.0], None, [(0, 1, 20.0), (1, 2, 20.0)], lower=[None, 30, None], upper=[None, 30, 40])

    def test_cyclic_but_feasible_constraints(self):
        cons = [(0, 1, 4.0), (1, 2, 4.0), (2, 0, -12.0)]
        res = solve_vpsc([0.0, 0.0, 0.0], None, cons)
        self.assertLess(_kkt_violation(res, [0.0, 0.0, 0.0], None, cons), 1e-9)

    def test_warm_start_gives_same_answer(self):
        rng = np.random.default_rng(7)
        desired, weights, cons, lower, upper = _random_problem(rng, 30, 60, n_eq=3, bounded=0.3)
        cold = solve_vpsc(desired, weights, cons, lower=lower, upper=upper)
        warm = solve_vpsc(desired, weights, cons, lower=lower, upper=upper, initial=cold.positions)
        np.testing.assert_allclose(warm.positions, cold.positions, atol=1e-7)
        self.assertLessEqual(warm.iterations, cold.iterations)

    def test_self_constraints(self):
        res = solve_vpsc([1.0, 2.0], None, [(0, 0, 0.0), (0, 1, 3.0)])
        np.testing.assert_allclose(res.positions, [0.0, 3.0])
        self.assertEqual(res.multipliers.size, 2)
        with self.assertRaises(VpscInfeasibleError):
            solve_vpsc([1.0], None, [(0, 0, 1.0)])


class VpscErrorTests(unittest.TestCase):
    def test_positive_cycle_is_infeasible(self):
        with self.assertRaises(VpscInfeasibleError):
            solve_vpsc([0.0, 0.0], None, [(0, 1, 5.0), (1, 0, -4.0)])

    def test_bounds_too_tight_are_infeasible(self):
        with self.assertRaises(VpscInfeasibleError):
            solve_vpsc([0.0, 0.0, 0.0], None, [(0, 1, 10.0), (1, 2, 10.0)], lower=0.0, upper=15.0)
        with self.assertRaises(VpscInfeasibleError):
            solve_vpsc([0.0], lower=[5.0], upper=[4.0])

    def test_inconsistent_equalities_are_infeasible(self):
        with self.assertRaises(VpscInfeasibleError) as ctx:
            solve_vpsc([0.0, 0.0, 0.0], None, [(0, 1, 2.0, True), (1, 2, 2.0, True), (0, 2, 5.0, True)])
        self.assertEqual(set(ctx.exception.iis_constraints), {0, 1, 2})

    def test_infeasibility_iis_certificates_localize_minimal_subset(self):
        # 1. 3-cycle embedded inside a 6-variable graph with unrelated slack constraints:
        #    constraints 1, 2, 3 form x1-x0>=5, x2-x1>=5, x0-x2>=5 (sum 0 >= 15); constraints 0 & 4 are harmless.
        cons_cyc = [(3, 4, 2.0), (0, 1, 5.0), (1, 2, 5.0), (2, 0, 5.0), (4, 5, 3.0)]
        with self.assertRaises(VpscInfeasibleError) as ctx_cyc:
            solve_vpsc([0.0] * 6, None, cons_cyc)
        self.assertEqual(set(ctx_cyc.exception.iis_constraints), {1, 2, 3})
        self.assertIsNone(ctx_cyc.exception.iis_lower)
        self.assertIsNone(ctx_cyc.exception.iis_upper)

        # 2. Bound-overflow chain embedded inside unrelated variables:
        #    lo[1]=0 --(c1: +10)--> v2 --(c3: +10)--> v3 <= hi[3]=15 (0 + 20 > 15); c0 and c2 are unrelated!
        cons_bnd = [(0, 4, 3.0), (1, 2, 10.0), (4, 5, 3.0), (2, 3, 10.0)]
        lo = [-100.0, 0.0, -100.0, -100.0, -100.0, -100.0]
        hi = [100.0, 100.0, 100.0, 15.0, 100.0, 100.0]
        with self.assertRaises(VpscInfeasibleError) as ctx_bnd:
            solve_vpsc([0.0] * 6, None, cons_bnd, lower=lo, upper=hi)
        self.assertEqual(ctx_bnd.exception.iis_constraints, (1, 3))
        self.assertEqual(ctx_bnd.exception.iis_lower, 1)
        self.assertEqual(ctx_bnd.exception.iis_upper, 3)

        # 3. Direct inverted bounds on variable 2 + positive self-loop on constraint 1
        with self.assertRaises(VpscInfeasibleError) as ctx_inv:
            solve_vpsc([0.0, 0.0, 0.0], lower=[0.0, 0.0, 9.0], upper=[5.0, 5.0, 4.0])
        self.assertEqual(ctx_inv.exception.iis_lower, 2)
        self.assertEqual(ctx_inv.exception.iis_upper, 2)

        with self.assertRaises(VpscInfeasibleError) as ctx_self:
            solve_vpsc([0.0, 0.0], None, [(0, 1, 2.0), (1, 1, 3.0)])
        self.assertEqual(ctx_self.exception.iis_constraints, (1,))

    def test_invalid_input(self):
        with self.assertRaises(ValueError):
            solve_vpsc([0.0, 1.0], [1.0, 0.0])
        with self.assertRaises(ValueError):
            solve_vpsc([0.0, 1.0], None, [(0, 2, 1.0)])
        with self.assertRaises(ValueError):
            solve_vpsc([float("nan")])


class VpscRandomizedKktTests(unittest.TestCase):
    def test_random_problems_satisfy_kkt_certificate(self):
        rng = np.random.default_rng(2026)
        for trial in range(300):
            n = int(rng.integers(2, 45))
            m = int(rng.integers(0, 3 * n))
            n_eq = int(rng.integers(0, 4)) if trial % 3 == 0 else 0
            bounded = [0.0, 0.25, 0.6][trial % 3]
            desired, weights, cons, lower, upper = _random_problem(rng, n, m, n_eq=n_eq, bounded=bounded)
            res = solve_vpsc(desired, weights, cons, lower=lower, upper=upper)
            viol = _kkt_violation(res, desired, weights, cons, lower, upper)
            self.assertLess(viol, 1e-7, f"trial {trial}: KKT violation {viol:.3e}")

    def test_dense_chain_against_brute_force_projection(self):
        # Pure chain x_{i+1} - x_i >= gap with unit weights equals isotonic-style regression on
        # shifted targets; verify against the pool-adjacent-violators closed form.
        rng = np.random.default_rng(11)
        for _ in range(50):
            n = int(rng.integers(2, 60))
            desired = rng.uniform(0, 50, n)
            gaps = rng.uniform(0, 4, n - 1)
            cons = [(i, i + 1, float(gaps[i])) for i in range(n - 1)]
            res = solve_vpsc(desired, None, cons)
            shift = np.concatenate([[0.0], np.cumsum(gaps)])
            expected = _pava(desired - shift) + shift
            np.testing.assert_allclose(res.positions, expected, atol=1e-8)


def _pava(y):
    """Unit-weight isotonic regression (non-decreasing) via pool adjacent violators."""
    blocks = []
    for v in y:
        blocks.append([float(v), 1])
        while len(blocks) > 1 and blocks[-2][0] > blocks[-1][0]:
            v2, c2 = blocks.pop()
            v1, c1 = blocks.pop()
            blocks.append([(v1 * c1 + v2 * c2) / (c1 + c2), c1 + c2])
    return np.concatenate([[v] * c for v, c in blocks])


if __name__ == "__main__":
    unittest.main()
