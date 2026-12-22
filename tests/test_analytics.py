#!/usr/bin/env python3
"""
邊緣運算邏輯的單元測試 (不需要硬體，任何電腦都能跑)
用法: python -m unittest tests/test_analytics.py -v
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from analytics import AnomalyDetector, heat_index_c, heat_level  # noqa: E402


class HeatIndexTest(unittest.TestCase):
    def test_nws_table_values(self):
        # NWS 熱指數表：32.2°C(90°F)/RH 70% -> 約 41.1°C(106°F)
        self.assertAlmostEqual(heat_index_c(32.2, 70), 41.1, delta=1.0)
        # 26.7°C(80°F)/RH 40% -> 約 26.7°C(80°F)
        self.assertAlmostEqual(heat_index_c(26.7, 40), 26.7, delta=1.0)

    def test_levels(self):
        self.assertEqual(heat_level(25)[0], "Normal")
        self.assertEqual(heat_level(30)[0], "Caution")
        self.assertEqual(heat_level(45)[0], "Danger")


class AnomalyTest(unittest.TestCase):
    def test_rapid_rise_detected(self):
        d = AnomalyDetector(window=60, rise_limit=2.0)
        for i, t in enumerate([25.0, 25.2, 25.6, 26.1, 26.6, 27.0, 27.3]):
            d.accept(i * 6, t)          # 每 6 秒一筆，36 秒內升 2.3°C
        self.assertTrue(d.rapid_rise())

    def test_slow_change_not_alarm(self):
        d = AnomalyDetector(window=60, rise_limit=2.0)
        for i in range(20):
            d.accept(i * 3, 25 + i * 0.02)   # 60 秒升 0.4°C
        self.assertFalse(d.rapid_rise())

    def test_spike_dropped_then_real_change_accepted(self):
        d = AnomalyDetector(spike_limit=8.0)
        self.assertTrue(d.accept(0, 25))
        self.assertFalse(d.accept(3, 60))    # 單一離譜值丟棄
        self.assertTrue(d.accept(6, 25.1))
        self.assertFalse(d.accept(9, 40))
        self.assertFalse(d.accept(12, 40))
        self.assertTrue(d.accept(15, 40))    # 連續 3 筆 -> 視為真實變化

    def test_sensor_fault(self):
        d = AnomalyDetector(fault_count=3)
        self.assertFalse(d.read_failed())
        self.assertFalse(d.read_failed())
        self.assertTrue(d.read_failed())     # 第 3 次觸發，只通知一次
        self.assertFalse(d.read_failed())
        self.assertTrue(d.sensor_fault)
        d.accept(0, 25)
        self.assertFalse(d.sensor_fault)     # 讀到資料即恢復


if __name__ == "__main__":
    unittest.main()
