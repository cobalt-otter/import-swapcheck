"""Exercise the quickstart without running either quiz."""

import json
from pathlib import Path
import subprocess
import sys
import unittest


ROOT = Path(__file__).resolve().parents[1]


class QuickstartTests(unittest.TestCase):
    def invoke(self, *options):
        proc = subprocess.run(
            [sys.executable, "-I", "-S", "-B", "import_swapcheck.py", *options,
             "--left", "examples/left/project", "examples/left/site",
             "--right", "examples/right/project", "examples/right/site",
             "lesson_math", "grading"],
            cwd=ROOT, capture_output=True, text=True, timeout=10,
        )
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertEqual(proc.stderr, "")
        return proc.stdout

    def test_same_quiz_two_different_swaps(self):
        left, right = ROOT / "examples/left", ROOT / "examples/right"
        for path in ("project/quiz.py", "site/quiz_helpers-1.0.dist-info/RECORD"):
            self.assertEqual((left / path).read_bytes(), (right / path).read_bytes())

        human = self.invoke()
        self.assertIn("lesson_math: different", human)
        self.assertIn("grading: different", human)
        self.assertIn("RECORD left: match right: mismatch", human)

        lesson, grading = json.loads(self.invoke("--json"))["results"]
        self.assertEqual([lesson["name"], grading["name"]], ["lesson_math", "grading"])
        self.assertEqual(lesson["shadowed"], {"left": True, "right": False})
        self.assertEqual(grading["shadowed"], {"left": False, "right": False})
        for row, project_swap, site_swap, installed_bytes, right_record in (
            (lesson, True, False, "same", "match"),
            (grading, False, True, "different", "mismatch"),
        ):
            with self.subTest(name=row["name"]):
                self.assertEqual(row["bytes"], "different")
                self.assertIs(row["project_swap_matches_right"], project_swap)
                self.assertIs(row["site_swap_matches_right"], site_swap)
                installed = row["installed"]
                self.assertIs(installed["same_release"], True)
                self.assertEqual(installed["bytes"], installed_bytes)
                self.assertEqual((installed["left"], installed["right"]), ("match", right_record))


if __name__ == "__main__":
    unittest.main()
