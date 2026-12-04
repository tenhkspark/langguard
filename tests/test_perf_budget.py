"""使っている時の速度が落ちていないことの回帰試験（bench.py の限界値を使う）。"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

import bench  # noqa: E402


class PerfBudgetTest(unittest.TestCase):
    def test_bench_within_budget(self):
        r = bench.run()
        for key, limit in bench.LIMITS.items():
            v = r.get(key)
            if isinstance(v, (int, float)):
                self.assertLess(v, limit, f"{key} が {v}ms（限界 {limit}ms）")
