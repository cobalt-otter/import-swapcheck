"""First-run help, redacted usage errors and narrow text receipts."""

from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = "import_swapcheck.py"
PAIRS = ("--left", "examples/left/project", "examples/left/site",
         "--right", "examples/right/project", "examples/right/site")
QUIZ = (*PAIRS, "lesson_math", "grading")
PRIVATE = "fixture_canary_937"


class UsageTests(unittest.TestCase):
    def invoke(self, code, *args):
        proc = subprocess.run(
            [sys.executable, "-I", "-S", "-B", SCRIPT, *args],
            cwd=ROOT, capture_output=True, text=True, timeout=10,
        )
        output = proc.stdout + proc.stderr
        self.assertEqual(proc.returncode, code, output)
        self.assertNotIn("Traceback", output)
        self.assertNotIn(PRIVATE, output)
        self.assertNotIn(str(ROOT), output)
        self.assertEqual(proc.stdout if code == 2 else proc.stderr, "")
        return output

    def assert_narrow(self, text):
        for line in text.splitlines():
            self.assertLessEqual(len(line), 60, line)

    def test_help_contains_working_quiz_command(self):
        help_text = self.invoke(0, "--help")
        self.assertEqual(self.invoke(0, "-h"), help_text)
        self.assertIn("exit 1", help_text)
        self.assertIn("site-packages", help_text)
        commands = [line.split() for line in help_text.replace("\\\n", "").splitlines()
                    if line.startswith("python ")]
        self.assertEqual(commands, [["python", "-I", "-S", "-B", SCRIPT, *QUIZ]])
        self.assertIn("grading: different", self.invoke(1, *commands[0][5:]))
        self.assert_narrow(help_text)

    def test_no_args_shows_a_starting_point(self):
        self.assertIn("lesson_math grading", self.invoke(2))

    def test_usage_errors_give_specific_fixes_without_echoing_arguments(self):
        cases = (
            (("--left", ".", "--right", ".", ".", PRIVATE), "--left SITE"),
            ((*PAIRS[:3], "--right", SCRIPT, ".", PRIVATE), "--right PROJECT"),
            ((*PAIRS[:5], PRIVATE, "--json", "widget"), "--right SITE"),
            ((*PAIRS[:3], PRIVATE), "--right PROJECT SITE"),
            ((*PAIRS, "--left", ".", ".", PRIVATE), "--left only once"),
            ((*PAIRS, "--json", "--json", PRIVATE), "--json only once"),
            ((*PAIRS, "--" + PRIVATE), "unknown option"),
            ((*PAIRS, PRIVATE + ".tools"), "before the first dot"),
            ((*PAIRS, PRIVATE, PRIVATE + ".tools"), "NAME 2"),
            ((*PAIRS, PRIVATE, PRIVATE, "class"), "NAME 3"),
            ((*PAIRS, "class"), "keyword"),
            ((*PAIRS, "é"), "ASCII"),
            (PAIRS, "at least one"),
            ((*PAIRS, *([PRIVATE] * 257)), "at most 256"),
        )
        for args, correction in cases:
            with self.subTest(correction=correction):
                diagnostic = self.invoke(2, *args)
                self.assertIn(correction, diagnostic)
                self.assertIn("--help", diagnostic)
                self.assert_narrow(diagnostic)

    def test_virtual_environment_root_is_not_a_site_directory(self):
        with TemporaryDirectory(prefix=PRIVATE) as folder:
            marker = Path(folder, "pyvenv.cfg")
            marker.write_text(PRIVATE)
            for side, slot in (("--left", 2), ("--right", 5)):
                with self.subTest(side=side):
                    args = list(PAIRS)
                    args[slot] = folder
                    diagnostic = self.invoke(2, *args, "--json", "grading")
                    self.assertIn(side + " SITE", diagnostic)
                    self.assertIn("site-packages", diagnostic)
                    self.assert_narrow(diagnostic)
            self.invoke(1, "--left", folder, PAIRS[2], *PAIRS[3:], "grading")
            marker.unlink()
            marker.symlink_to(ROOT / PAIRS[2] / "grading.py")
            self.invoke(3, "--left", PAIRS[1], folder, *PAIRS[3:], "grading")

    def test_narrow_receipt_groups_baselines_and_single_swaps(self):
        text = self.invoke(1, *QUIZ)
        self.assertIn("LL=project/module  RR=site/package", text)
        self.assertIn("RL=site/package  LR=project/module", text)
        self.assertIn("Matches RR: project swap yes | site swap no", text)
        self.assertIn("RECORD left: match right: mismatch", text)
        self.assert_narrow(text)
        with TemporaryDirectory() as folder:
            for name in ("demo.pth", "demo.start", "sitecustomize.py", "usercustomize.py"):
                Path(folder, name).touch()
            text = self.invoke(3, "--left", PAIRS[1], folder, *PAIRS[3:], "json", "absent")
            self.assertIn("site warnings", text)
            self.assertIn("none/unsupported(stdlib)", text)
            self.assert_narrow(text)
