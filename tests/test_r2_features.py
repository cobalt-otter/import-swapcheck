"""Black-box tests for --markdown and --exclude."""

import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


CLI = Path(__file__).resolve().parents[1] / "import_swapcheck.py"
FLAGS = ("-I", "-S", "-B")
PRIVATE = "r2_private_canary_91827"
DATA = b"value = 1\n"
TRAP = b"open('executed', 'w').write('bad')\n"

RENDER_SCRIPT = r"""
import json, runpy, sys
ns = runpy.run_path(sys.argv[1], run_name="r2_render")
ns["markdown"](json.loads(sys.argv[2]))
"""


def put(root, relative, data=DATA):
    path = Path(root) / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


class R2FeatureTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(prefix=PRIVATE + "-")
        self.addCleanup(temp.cleanup)
        self.cwd = Path(temp.name)
        self.lp, self.ls, self.rp, self.rs = [
            self.cwd / label for label in ("lp", "ls", "rp", "rs")
        ]
        for root in (self.lp, self.ls, self.rp, self.rs):
            root.mkdir()
        self.contexts = [
            "--left", str(self.lp), str(self.ls),
            "--right", str(self.rp), str(self.rs),
        ]

    def invoke(self, expected, *args):
        proc = subprocess.run(
            [sys.executable, *FLAGS, str(CLI), *[str(a) for a in args]],
            cwd=self.cwd, capture_output=True, text=True, timeout=10,
            env={"PYTHONPATH": str(self.cwd), "SYNTHETIC_TOKEN": PRIVATE},
        )
        output = proc.stdout + proc.stderr
        self.assertEqual(proc.returncode, expected, output[:2000])
        self.assertNotIn("Traceback", output)
        for canary in (PRIVATE, PRIVATE.replace("_", "-"), "91827"):
            self.assertNotIn(canary.casefold(), output.casefold())
        self.assertFalse((self.cwd / "executed").exists())
        self.assertFalse(list(self.cwd.rglob("__pycache__")))
        if expected == 2:
            self.assertEqual(proc.stdout, "")
            self.assertNotEqual(proc.stderr, "")
        else:
            self.assertEqual(proc.stderr, "")
        return proc

    def pair_modules(self, *names, data=DATA):
        for name in names:
            put(self.lp, name + ".py", data)
            put(self.rp, name + ".py", data)

    def table_rows(self, text):
        lines = [line for line in text.splitlines() if line.startswith("| ")]
        self.assertGreaterEqual(len(lines), 2)
        return lines

    def test_markdown_same_exit_zero_and_columns(self):
        self.pair_modules("alpha", "beta")
        proc = self.invoke(0, *self.contexts, "--markdown", "alpha", "beta")
        self.assertTrue(proc.stdout.startswith("| name | status | LL | LR | RL | RR |\n"))
        lines = self.table_rows(proc.stdout)
        self.assertEqual(len(lines), 4)
        self.assertIn("| alpha | same | project/module |", lines[2])
        self.assertIn("| beta | same | project/module |", lines[3])

    def test_markdown_different_exit_one(self):
        self.pair_modules("widget")
        put(self.rp, "widget.py", b"value = 2\n")
        proc = self.invoke(1, *self.contexts, "--markdown", "widget")
        self.assertIn("| widget | different |", proc.stdout)
        self.assertNotIn('"schema"', proc.stdout)

    def test_markdown_unknown_takes_priority_over_different(self):
        self.pair_modules("changed")
        put(self.rp, "changed.py", b"other\n")
        proc = self.invoke(3, *self.contexts, "--markdown", "changed", "absent")
        self.assertIn("| changed | different |", proc.stdout)
        self.assertIn("| absent | unknown |", proc.stdout)
        self.assertIn("none/missing", proc.stdout)

    def test_markdown_unknown_alone_exit_three(self):
        self.pair_modules("present")
        proc = self.invoke(3, *self.contexts, "--markdown", "present", "missing_one")
        self.assertIn("| present | same |", proc.stdout)
        self.assertIn("| missing_one | unknown |", proc.stdout)

    def test_markdown_conflicts_with_json_in_both_orders(self):
        self.pair_modules("widget")
        for flags in (("--markdown", "--json"), ("--json", "--markdown")):
            with self.subTest(flags=flags):
                proc = self.invoke(2, *self.contexts, *flags, "widget")
                self.assertIn("error:", proc.stderr)
                self.assertIn("--help", proc.stderr)
                for line in proc.stderr.splitlines():
                    self.assertLessEqual(len(line), 60, line)

    def test_markdown_duplicate_is_usage_error(self):
        self.pair_modules("widget")
        self.invoke(2, *self.contexts, "--markdown", "widget", "--markdown")

    def test_markdown_with_out_still_writes_pure_json(self):
        self.pair_modules("same_one")
        put(self.lp, "diff_one.py", b"left\n")
        put(self.rp, "diff_one.py", b"right\n")
        out = self.cwd / "receipt.json"
        proc = self.invoke(1, *self.contexts, "--markdown", "--out", out,
                           "same_one", "diff_one")
        self.assertTrue(proc.stdout.startswith("| name |"))
        saved = out.read_text(encoding="utf-8")
        data = json.loads(saved)
        self.assertEqual(saved, json.dumps(data, ensure_ascii=True) + "\n")
        self.assertEqual([r["status"] for r in data["results"]],
                         ["same", "different"])

    def test_markdown_with_out_unknown_still_writes_receipt(self):
        out = self.cwd / "unknown.json"
        proc = self.invoke(3, *self.contexts, "--markdown", "--out", out, "absent")
        self.assertIn("absent", proc.stdout)
        self.assertEqual(json.loads(out.read_text(encoding="utf-8"))["results"][0]["status"],
                         "unknown")

    def test_markdown_with_name_file_and_exclude(self):
        self.pair_modules("alpha", "beta", "gamma")
        names = put(self.cwd, "names.txt", b"beta,alpha\n")
        proc = self.invoke(0, *self.contexts, "--markdown", "--name-file", names,
                           "gamma", "--exclude", "alpha")
        lines = self.table_rows(proc.stdout)[2:]
        self.assertEqual(len(lines), 2)
        self.assertIn("| beta |", lines[0])
        self.assertIn("| gamma |", lines[1])

    def test_markdown_renderer_escapes_special_characters(self):
        report = {
            "warnings": {"left": [], "right": []},
            "results": [{
                "name": "a|b\nc`d<e>&",
                "status": "s|t",
                "cells": {
                    key: {"origin": "pro|ject", "kind": "mod\n`ule`",
                          "reason": "<r>&|`"}
                    for key in ("LL", "LR", "RL", "RR")
                },
            }],
        }
        proc = subprocess.run(
            [sys.executable, *FLAGS, "-c", RENDER_SCRIPT, str(CLI),
             json.dumps(report)],
            cwd=self.cwd, capture_output=True, text=True, timeout=10,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        lines = proc.stdout.splitlines()
        self.assertEqual(len(lines), 3)
        self.assertIn(r"a\|b c&#96;d&lt;e&gt;&amp;", lines[2])
        self.assertIn(r"s\|t", lines[2])
        self.assertNotIn("<r>", lines[2])
        self.assertIn("&lt;r&gt;&amp;", lines[2])
        self.assertNotIn("`", lines[2])

    def test_exclude_repeatable_multiple_and_first_seen_order(self):
        self.pair_modules("alpha", "beta", "gamma", "delta")
        proc = self.invoke(0, *self.contexts, "--json", "beta", "alpha", "gamma",
                           "delta", "beta", "--exclude", "beta",
                           "--exclude", "alpha", "--exclude", "beta")
        self.assertEqual([r["name"] for r in json.loads(proc.stdout)["results"]],
                         ["gamma", "delta"])

    def test_exclude_all_names_exit_two_and_writes_no_out(self):
        self.pair_modules("alpha", "beta")
        out = self.cwd / "never.json"
        proc = self.invoke(2, *self.contexts, "--out", out, "alpha", "beta",
                           "--exclude", "alpha", "--exclude", "beta")
        self.assertIn("all names excluded.", proc.stderr)
        self.assertFalse(out.exists())

    def test_exclude_without_any_supplied_name_keeps_old_error(self):
        proc = self.invoke(2, *self.contexts, "--exclude", "alpha")
        self.assertIn("at least one", proc.stderr)
        self.assertNotIn("all names excluded.", proc.stderr)

    def test_exclude_unknown_names_is_ignored_and_default_bytes_identical(self):
        self.pair_modules("alpha", "beta")
        base_human = self.invoke(0, *self.contexts, "alpha", "beta").stdout
        base_json = self.invoke(0, *self.contexts, "--json", "alpha", "beta").stdout
        with_exclude_human = self.invoke(
            0, *self.contexts, "alpha", "beta", "--exclude", "not_present").stdout
        with_exclude_json = self.invoke(
            0, *self.contexts, "--json", "alpha", "beta",
            "--exclude", "not_present", "--exclude", "also_absent").stdout
        self.assertEqual(with_exclude_human, base_human)
        self.assertEqual(with_exclude_json, base_json)
        self.assertIn("alpha: same", base_human)
        self.assertIn('"schema": 1', base_json)

    def test_exclude_combines_with_name_file_merge_order(self):
        self.pair_modules("alpha", "beta", "gamma", "delta")
        names = put(self.cwd, "names.txt", b"beta,alpha beta\n")
        proc = self.invoke(0, *self.contexts, "--json", "gamma",
                           "--name-file", names, "delta", "alpha",
                           "--exclude", "beta")
        self.assertEqual([r["name"] for r in json.loads(proc.stdout)["results"]],
                         ["gamma", "alpha", "delta"])

    def test_exclude_rejects_bad_tokens_and_missing_values(self):
        self.pair_modules("widget")
        cases = [
            ("--exclude",),
            ("--exclude", "--json"),
            ("--exclude", "-bad"),
            ("--exclude", "a.b"),
            ("--exclude", "class"),
            ("--exclude", "é"),
            ("--exclude", "1bad"),
        ]
        for extra in cases:
            with self.subTest(extra=extra):
                self.invoke(2, *self.contexts, "widget", *extra)

    def test_exclude_tokens_do_not_consume_256_raw_name_budget(self):
        self.pair_modules("widget")
        excluded = []
        for index in range(300):
            excluded.extend(("--exclude", f"unused_{index}"))
        proc = self.invoke(0, *self.contexts, "--json",
                           *(["widget"] * 256), *excluded)
        self.assertEqual(len(json.loads(proc.stdout)["results"]), 1)
        self.invoke(2, *self.contexts, *(["widget"] * 257))

    def test_help_width_example_rule_and_trap_non_execution(self):
        help_text = self.invoke(0, "--help").stdout
        self.assertEqual(self.invoke(0, "-h").stdout, help_text)
        self.assertIn("--markdown", help_text)
        self.assertIn("--exclude", help_text)
        for line in help_text.splitlines():
            self.assertLessEqual(len(line), 60, line)
        commands = [line for line in help_text.splitlines()
                    if line.startswith("python ")]
        self.assertEqual(len(commands), 1)
        for root in (self.lp, self.rp):
            put(root, "trapmod.py", TRAP)
        proc = self.invoke(0, *self.contexts, "--markdown", "trapmod")
        self.assertIn("trapmod", proc.stdout)
        self.assertNotIn("open(", proc.stdout)


if __name__ == "__main__":
    unittest.main()
