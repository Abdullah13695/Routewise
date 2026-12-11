"""Run:  python -m unittest discover tests -v"""
import itertools
import os
import random
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import optimizer as opt  # noqa: E402


def random_matrix(n, seed):
    rnd = random.Random(seed)
    pts = [(rnd.random() * 50, rnd.random() * 50) for _ in range(n + 1)]
    return [[((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** 0.5 for b in pts] for a in pts]


def brute(matrix, n, fixed, ret):
    orig = list(range(1, n + 1))
    best = None
    for perm in itertools.permutations(orig):
        if all(perm[orig.index(f)] == f for f in fixed):
            c = opt.order_cost(list(perm), matrix, ret)
            best = c if best is None or c < best else best
    return best


class OptimizerTests(unittest.TestCase):
    def test_cost_one_way_and_round_trip(self):
        m = [[0, 1, 4], [1, 0, 2], [4, 2, 0]]
        self.assertEqual(opt.order_cost([1, 2], m), 3)
        self.assertEqual(opt.order_cost([1, 2], m, True), 7)

    def test_exact_matches_brute_force(self):
        for seed in range(25):
            n = random.Random(seed).randint(2, 7)
            ret = seed % 2 == 0
            m = random_matrix(n, seed)
            res = opt.optimize(m, list(range(1, n + 1)), set(), ret)
            self.assertAlmostEqual(res["cost"], brute(m, n, set(), ret), places=6)

    def test_never_worse_than_original_or_heuristics(self):
        for seed in range(25):
            n = random.Random(seed + 100).randint(2, 8)
            m = random_matrix(n, seed + 100)
            res = opt.optimize(m, list(range(1, n + 1)), set(), False)
            self.assertLessEqual(res["cost"], res["original_cost"] + 1e-9)
            self.assertLessEqual(res["cost"], res["two_opt_cost"] + 1e-9)
            self.assertLessEqual(res["two_opt_cost"], res["nearest_neighbor_cost"] + 1e-9)
            self.assertEqual(sorted(res["order"]), list(range(1, n + 1)))

    def test_fixed_stops_keep_position(self):
        for seed in range(25):
            n = 6
            m = random_matrix(n, seed + 500)
            fixed = {2, 5}
            res = opt.optimize(m, list(range(1, n + 1)), fixed, seed % 2 == 0)
            self.assertEqual(res["order"][1], 2)
            self.assertEqual(res["order"][4], 5)
            self.assertAlmostEqual(res["cost"], brute(m, n, fixed, seed % 2 == 0), places=6)

    def test_all_stops_fixed(self):
        m = random_matrix(3, 1)
        res = opt.optimize(m, [1, 2, 3], {1, 2, 3}, False)
        self.assertEqual(res["order"], [1, 2, 3])

    def test_single_stop(self):
        m = random_matrix(1, 2)
        self.assertEqual(opt.optimize(m, [1], set(), False)["order"], [1])

    def test_heuristics_used_above_exact_limit(self):
        n = 10
        m = random_matrix(n, 7)
        res = opt.optimize(m, list(range(1, n + 1)), set(), False)
        self.assertFalse(res["exact_used"])
        self.assertLessEqual(res["cost"], res["original_cost"] + 1e-9)


if __name__ == "__main__":
    unittest.main()
