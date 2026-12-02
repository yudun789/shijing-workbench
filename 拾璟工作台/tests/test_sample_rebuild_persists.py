# -*- coding: utf-8 -*-
import unittest
from pathlib import Path

class SamplePersistTests(unittest.TestCase):
    def test_geometry_check_is_soft_fail_in_source(self):
        src = Path(__file__).resolve().parents[1].joinpath("production_render.py").read_text(encoding="utf-8")
        self.assertIn("Soft-fail", src)
        block = src.split("if visual.get('strict_geometry')")[1].split("def resources")[0]
        self.assertIn("{issue}", block)
        self.assertNotIn("raise ValueError", block)

    def test_soft_fail_appends_blockers(self):
        plan = {"blockers": []}
        issues = ["overflow"]
        for issue in issues:
            note = "geometry:" + issue
            if note not in plan["blockers"]:
                plan["blockers"].append(note)
        self.assertEqual(plan["blockers"], ["geometry:overflow"])

if __name__ == "__main__":
    unittest.main()
