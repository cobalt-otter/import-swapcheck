"""Black-box tests for --csv, UTF-8 BOM name files, and --only-different."""

import csv
import io
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


CLI = Path(__file__).resolve().parents[1] / "import_swapcheck.py"
FLAGS = ("-I", "-S", "-B")
PRIVATE = "r3_private_canary_66413"
DATA = b"value = 1\n"
TRAP = b"open('executed', 'w').write('bad')\n"
CSV_HEADER = ["name", "status", "LL_kind", "LR_kind", "RL_kind", "RR_kind", "bytes"]


def put(root, relative, data=DATA):
    path = Path(root) / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


class R3FeatureTests(unittest.TestCase):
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
        for canary in (PRIVATE, PRIVATE.replace("_", "-"), "66413"):
            self.assertNotIn(canary.casefold(), output.casefold())
        self.assertFalse((self.cwd / "executed").exists())
        self.assertFalse(list(self.cwd.rglob("__pycache__")))
        if expected == 2:
            self.assertEqual(proc.stdout, "")
            self.assertNotEqual(proc.stderr, "")
            for line in proc.stderr.splitlines():
                self.assertLessEqual(len(line), 60, line)
        else:
            self.assertEqual(proc.stderr, "")
        return proc

    def pair_modules(self, *names, data=DATA):
        for name in names:
            put(self.lp, name + ".py", data)
            put(self.rp, name + ".py", data)

    def csv_rows(self, text):
        rows = list(csv.reader(io.StringIO(text)))
        self.assertEqual(rows[0], CSV_HEADER)
        for row in rows:
            self.assertEqual(len(row), 7)
        return rows[1:]

    def test_csv_header_columns_and_same_exit_zero(self):
        self.pair_modules("alpha", "beta")
        proc = self.invoke(0, *self.contexts, "--csv", "alpha", "beta")
        self.assertTrue(proc.stdout.startswith(
            "name,status,LL_kind,LR_kind,RL_kind,RR_kind,bytes\n"))
        rows = self.csv_rows(proc.stdout)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0],
                         ["alpha", "same", "module", "module", "module",
                          "module", "same"])
        self.assertNotIn('"schema"', proc.stdout)

    def test_csv_different_exit_one(self):
        self.pair_modules("widget")
        put(self.rp, "widget.py", b"value = 2\n")
        proc = self.invoke(1, *self.contexts, "--csv", "widget")
        self.assertEqual(self.csv_rows(proc.stdout),
                         [["widget", "different", "module", "module",
                           "module", "module", "different"]])

    def test_csv_unknown_priority_exit_three(self):
        self.pair_modules("changed")
        put(self.rp, "changed.py", b"other\n")
        proc = self.invoke(3, *self.contexts, "--csv", "changed", "absent")
        rows = self.csv_rows(proc.stdout)
        self.assertEqual([r[1] for r in rows], ["different", "unknown"])
        self.assertEqual(rows[1],
                         ["absent", "unknown", "missing", "missing",
                          "missing", "missing", "unknown"])

    def test_csv_unknown_alone_exit_three(self):
        proc = self.invoke(3, *self.contexts, "--csv", "absent_only")
        rows = self.csv_rows(proc.stdout)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0][1], "unknown")

    def test_csv_mutually_exclusive_with_json_and_markdown(self):
        self.pair_modules("widget")
        combos = [
            ("--csv", "--json"), ("--json", "--csv"),
            ("--csv", "--markdown"), ("--markdown", "--csv"),
        ]
        for flags in combos:
            with self.subTest(flags=flags):
                out = self.cwd / ("never_" + flags[0].lstrip("-") +
                                  flags[1].lstrip("-") + ".json")
                proc = self.invoke(2, *self.contexts, *flags, "--out", out, "widget")
                self.assertIn("error:", proc.stderr)
                self.assertIn("--help", proc.stderr)
                self.assertFalse(out.exists())

    def test_csv_and_only_different_duplicates_exit_two(self):
        self.pair_modules("widget")
        self.invoke(2, *self.contexts, "--csv", "widget", "--csv")
        self.invoke(2, *self.contexts, "--only-different", "widget",
                    "--only-different")

    def test_csv_with_out_keeps_json_file_and_exit_one(self):
        self.pair_modules("same_one")
        put(self.lp, "diff_one.py", b"left\n")
        put(self.rp, "diff_one.py", b"right\n")
        out = self.cwd / "receipt.csv-mode.json"
        proc = self.invoke(1, *self.contexts, "--csv", "--out", out,
                           "same_one", "diff_one")
        rows = self.csv_rows(proc.stdout)
        self.assertEqual([r[1] for r in rows], ["same", "different"])
        saved = out.read_text(encoding="utf-8")
        data = json.loads(saved)
        self.assertEqual(saved, json.dumps(data, ensure_ascii=True) + "\n")
        self.assertEqual([r["status"] for r in data["results"]],
                         ["same", "different"])
        self.assertEqual(stat_mode_private(out), True)

    def test_csv_with_name_file_and_exclude(self):
        self.pair_modules("alpha", "beta", "gamma")
        names = put(self.cwd, "names.txt", b"beta,alpha\n")
        proc = self.invoke(0, *self.contexts, "--csv", "--name-file", names,
                           "gamma", "--exclude", "alpha")
        rows = self.csv_rows(proc.stdout)
        self.assertEqual([r[0] for r in rows], ["beta", "gamma"])

    def test_name_file_utf8_bom_matches_plain_bytes(self):
        self.pair_modules("alpha", "beta")
        plain = put(self.cwd, "plain.txt", b"beta,alpha\n")
        bom = put(self.cwd, "bom.txt", b"\xef\xbb\xbfbeta,alpha\n")
        one_bom = put(self.cwd, "one_bom.txt", b"\xef\xbb\xbfalpha")
        p1 = self.invoke(0, *self.contexts, "--json", "--name-file", plain).stdout
        p2 = self.invoke(0, *self.contexts, "--json", "--name-file", bom).stdout
        self.assertEqual(p1, p2)
        self.assertEqual([r["name"] for r in json.loads(p2)["results"]],
                         ["beta", "alpha"])
        p3 = self.invoke(0, *self.contexts, "--json", "--name-file", one_bom).stdout
        self.assertEqual([r["name"] for r in json.loads(p3)["results"]], ["alpha"])

    def test_name_file_bom_only_plus_positional_and_invalid_utf8(self):
        self.pair_modules("widget")
        only_bom = put(self.cwd, "only_bom.txt", b"\xef\xbb\xbf")
        proc = self.invoke(0, *self.contexts, "--json", "--name-file",
                           only_bom, "widget")
        self.assertEqual([r["name"] for r in json.loads(proc.stdout)["results"]],
                         ["widget"])
        bad = put(self.cwd, "bad_bom.txt", b"\xef\xbb\xbf\xff")
        self.invoke(2, *self.contexts, "--name-file", bad)
        keyword_bom = put(self.cwd, "kw_bom.txt", b"\xef\xbb\xbfclass")
        self.invoke(2, *self.contexts, "--name-file", keyword_bom)

    def test_only_different_human_and_all_same_exit_zero(self):
        self.pair_modules("alpha", "beta")
        put(self.rp, "beta.py", b"value = 9\n")
        base = self.invoke(1, *self.contexts, "alpha", "beta").stdout
        filtered = self.invoke(1, *self.contexts, "--only-different",
                               "alpha", "beta").stdout
        self.assertIn("alpha: same", base)
        self.assertIn("beta: different", filtered)
        self.assertNotIn("alpha:", filtered)
        all_same = self.invoke(0, *self.contexts, "--only-different",
                               "alpha").stdout
        self.assertIn("LL = left pair.", all_same)
        self.assertNotIn(": same", all_same)

    def test_only_different_markdown_filters_rows(self):
        self.pair_modules("alpha", "beta")
        put(self.rp, "beta.py", b"value = 9\n")
        proc = self.invoke(1, *self.contexts, "--markdown", "--only-different",
                           "alpha", "beta")
        lines = [l for l in proc.stdout.splitlines() if l.startswith("| ")]
        self.assertEqual(len(lines), 3)
        self.assertIn("| name | status |", lines[0])
        self.assertIn("| beta | different |", lines[2])
        self.assertNotIn("alpha", proc.stdout)

    def test_only_different_csv_and_out_filtering_and_exit_codes(self):
        self.pair_modules("alpha", "beta")
        put(self.rp, "beta.py", b"value = 9\n")
        out = self.cwd / "filtered.csv.json"
        proc = self.invoke(1, *self.contexts, "--csv", "--only-different",
                           "--out", out, "alpha", "beta")
        rows = self.csv_rows(proc.stdout)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0][0], "beta")
        data = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual([r["name"] for r in data["results"]], ["alpha", "beta"])
        self.assertEqual([r["status"] for r in data["results"]],
                         ["same", "different"])

    def test_only_different_with_json_leaves_receipt_intact(self):
        self.pair_modules("alpha", "beta")
        plain = self.invoke(0, *self.contexts, "--json", "alpha", "beta").stdout
        proc = self.invoke(0, *self.contexts, "--json", "--only-different",
                           "alpha", "beta")
        self.assertEqual(proc.stdout, plain)

    def test_help_rules_cover_new_flags(self):
        help_text = self.invoke(0, "--help").stdout
        self.assertEqual(self.invoke(0, "-h").stdout, help_text)
        self.assertIn("--csv", help_text)
        self.assertIn("--only-different", help_text)
        self.assertIn("BOM", help_text)
        for line in help_text.splitlines():
            self.assertLessEqual(len(line), 60, line)
        commands = [line for line in help_text.splitlines()
                    if line.startswith("python ")]
        self.assertEqual(len(commands), 1)
        no_args = subprocess.run(
            [sys.executable, *FLAGS, str(CLI)],
            cwd=self.cwd, capture_output=True, text=True, timeout=10,
        )
        self.assertEqual(no_args.returncode, 2)
        self.assertEqual(no_args.stdout, "")
        for line in no_args.stderr.splitlines():
            self.assertLessEqual(len(line), 60, line)

    def test_default_outputs_deterministic_and_receipt_unchanged(self):
        self.pair_modules("alpha", "beta")
        human1 = self.invoke(0, *self.contexts, "alpha", "beta").stdout
        human2 = self.invoke(0, *self.contexts, "alpha", "beta").stdout
        self.assertEqual(human1, human2)
        self.assertIn("alpha: same", human1)
        md1 = self.invoke(0, *self.contexts, "--markdown", "alpha", "beta").stdout
        md2 = self.invoke(0, *self.contexts, "--markdown", "alpha", "beta").stdout
        self.assertEqual(md1, md2)
        out = self.cwd / "baseline.json"
        j_out = self.invoke(0, *self.contexts, "--json", "--out", out,
                            "alpha", "beta").stdout
        self.assertEqual(out.read_text(encoding="utf-8"), j_out)
        self.assertEqual(j_out, json.dumps(json.loads(j_out), ensure_ascii=True) + "\n")

    def test_trap_sources_never_execute_with_new_flags(self):
        for root in (self.lp, self.rp):
            put(root, "trapmod.py", TRAP)
        csv_out = self.invoke(0, *self.contexts, "--csv", "trapmod").stdout
        self.assertIn("trapmod", csv_out)
        self.assertNotIn("open(", csv_out)
        filtered = self.invoke(0, *self.contexts, "--only-different",
                               "trapmod").stdout
        self.assertNotIn("trapmod:", filtered)
        self.assertFalse((self.cwd / "executed").exists())

    def test_closed_pipe_csv_exits_two_without_stderr(self):
        self.pair_modules("widget")
        reader, writer = os.pipe()
        os.close(reader)
        with os.fdopen(writer, "wb") as sink:
            proc = subprocess.run(
                [sys.executable, *FLAGS, str(CLI), *self.contexts,
                 "--csv", "widget"],
                cwd=self.cwd, stdout=sink, stderr=subprocess.PIPE, timeout=10,
            )
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(proc.stderr, b"")
        self.assertFalse((self.cwd / "executed").exists())
        self.assertFalse(list(self.cwd.rglob("__pycache__")))

    def test_new_option_usage_errors_narrow_and_redacted(self):
        self.pair_modules("widget")
        cases = [
            ("--csv=" + PRIVATE,),
            ("--only-different=" + PRIVATE,),
            ("--csv", "--unknown-" + PRIVATE),
            ("--only-different", "--csv", "--json"),
        ]
        for extra in cases:
            with self.subTest(extra=extra[0][:12]):
                self.invoke(2, *self.contexts, *extra, "widget")

    def test_only_different_unknown_dominates_with_same_hidden(self):
        self.pair_modules("alpha")
        proc = self.invoke(3, *self.contexts, "--only-different", "alpha", "absent")
        self.assertIn("absent: unknown", proc.stdout)
        self.assertNotIn("alpha:", proc.stdout)
        out = self.cwd / "unknown-filter.json"
        self.invoke(3, *self.contexts, "--csv", "--only-different",
                    "--out", out, "alpha", "absent")
        self.assertEqual(len(json.loads(out.read_text())["results"]), 2)


def stat_mode_private(path):
    return (path.stat().st_mode & 0o077) == 0


if __name__ == "__main__":
    unittest.main()