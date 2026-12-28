"""Black-box tests for --name-file, --out, and audited boundary behavior."""

import base64
import csv
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


CLI = Path(__file__).resolve().parents[1] / "import_swapcheck.py"
FLAGS = ("-I", "-S", "-B")
PRIVATE = "private_v11_canary_73091"
DATA = b"value = 42\n"


def put(root, relative, data=DATA):
    path = Path(root) / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def sha256(data):
    digest = hashlib.sha256(data).digest()
    return "sha256=" + base64.urlsafe_b64encode(digest).decode().rstrip("=")


def claim(site, rows, folder="quiz-1.0.dist-info"):
    info = Path(site) / folder
    info.mkdir(parents=True, exist_ok=True)
    with (info / "RECORD").open("w", newline="", encoding="utf-8") as stream:
        csv.writer(stream).writerows(rows)


class V11FeatureTests(unittest.TestCase):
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
        for canary in (PRIVATE, PRIVATE.replace("_", "-"), "73091"):
            self.assertNotIn(canary.casefold(), output.casefold())
        self.assertFalse((self.cwd / "executed").exists())
        if expected == 2:
            self.assertEqual(proc.stdout, "")
            self.assertNotEqual(proc.stderr, "")
        else:
            self.assertEqual(proc.stderr, "")
        return proc

    def pair_modules(self, *names):
        for name in names:
            put(self.lp, name + ".py")
            put(self.rp, name + ".py")

    def test_name_file_separators_and_dedup(self):
        self.pair_modules("alpha", "beta", "gamma")
        names = put(self.cwd, "names.txt",
                    "alpha, beta\n gamma alpha\tbeta,alpha\n".encode())
        proc = self.invoke(0, *self.contexts, "--json", "--name-file", names)
        self.assertEqual([r["name"] for r in json.loads(proc.stdout)["results"]],
                         ["alpha", "beta", "gamma"])

    def test_name_file_merge_order_is_first_seen_in_argv(self):
        self.pair_modules("alpha", "beta", "gamma")
        names = put(self.cwd, "names.txt", b"beta,alpha\nbeta")
        proc = self.invoke(0, *self.contexts, "--json", "gamma",
                           "--name-file", names, "alpha")
        self.assertEqual([r["name"] for r in json.loads(proc.stdout)["results"]],
                         ["gamma", "beta", "alpha"])

    def test_name_file_rejects_invalid_tokens(self):
        for token in ("a.b", "class", "-foo", "é", "1abc", "a/b", "a\0b"):
            with self.subTest(token=token):
                names = put(self.cwd, "bad.txt", token.encode("utf-8"))
                self.invoke(2, *self.contexts, "--name-file", names, "widget")
        self.invoke(2, *self.contexts, "--name-file",
                    put(self.cwd, "empty.txt", b" , \n, "))

    def test_name_file_rejects_non_utf8_and_missing(self):
        names = put(self.cwd, "nonutf8.txt", b"\xff\xfe")
        self.invoke(2, *self.contexts, "--name-file", names)
        self.invoke(2, *self.contexts, "--name-file", self.cwd / PRIVATE / "absent")

    def test_name_file_size_boundary_64_kib(self):
        self.pair_modules("widget")
        exact_bytes = b"widget\n" + b" " * (65536 - 7)
        exact = put(self.cwd, "exact.txt", exact_bytes)
        self.assertEqual(len(exact.read_bytes()), 65536)
        proc = self.invoke(0, *self.contexts, "--json", "--name-file", exact)
        self.assertEqual(len(json.loads(proc.stdout)["results"]), 1)
        big = put(self.cwd, "big.txt", exact_bytes + b" ")
        self.assertEqual(len(big.read_bytes()), 65537)
        self.invoke(2, *self.contexts, "--name-file", big)

    def test_name_file_duplicate_missing_and_dash_values(self):
        names = put(self.cwd, "ok.txt", b"widget\n")
        self.pair_modules("widget")
        self.invoke(2, *self.contexts, "--name-file", names, "--name-file", names)
        self.invoke(2, *self.contexts, "--name-file")
        self.invoke(2, *self.contexts, "--name-file", "--json")
        self.invoke(2, *self.contexts, "--name-file", "-names.txt")

    def test_name_file_rejects_symlink_directory_and_fifo(self):
        target = put(self.cwd, "target.txt", b"widget\n")
        link = self.cwd / "link.txt"
        link.symlink_to(target)
        self.invoke(2, *self.contexts, "--name-file", link)
        self.invoke(2, *self.contexts, "--name-file", self.ls)
        if hasattr(os, "mkfifo"):
            fifo = self.cwd / "pipe.txt"
            os.mkfifo(fifo)
            self.invoke(2, *self.contexts, "--name-file", fifo)

    def test_name_file_raw_token_limit_before_dedup(self):
        put(self.lp, "widget.py")
        put(self.rp, "widget.py")
        n256 = put(self.cwd, "n256.txt", ("widget " * 255 + "widget").encode())
        proc = self.invoke(0, *self.contexts, "--json", "--name-file", n256)
        self.assertEqual(len(json.loads(proc.stdout)["results"]), 1)
        n257 = put(self.cwd, "n257.txt", b" ".join([b"widget"] * 257))
        self.invoke(2, *self.contexts, "--name-file", n257)
        n200 = put(self.cwd, "n200.txt", b" ".join([b"widget"] * 200))
        self.invoke(0, *self.contexts, "--name-file", n200, *(["widget"] * 56))
        self.invoke(2, *self.contexts, "--name-file", n200, *(["widget"] * 57))
        self.invoke(2, *self.contexts, *(["widget"] * 257))

    def test_dash_prefixed_paths_work_with_dot_slash(self):
        self.pair_modules("widget")
        (self.cwd / "-proj").mkdir()
        self.invoke(2, "--left", "-proj", self.ls,
                    "--right", self.rp, self.rs, "widget")
        self.invoke(3, "--left", "./-proj", self.ls,
                    "--right", self.rp, self.rs, "widget")
        put(self.cwd, "-names.txt", b"widget\n")
        self.invoke(2, *self.contexts, "--name-file", "-names.txt", "widget")
        self.invoke(0, *self.contexts, "--name-file", "./-names.txt", "widget")
        self.invoke(0, *self.contexts, "--out", "./-out.json", "widget")
        self.assertTrue((self.cwd / "-out.json").is_file())

    def test_missing_pair_values_cannot_swallow_options(self):
        self.invoke(2, "--left", "--right", self.lp,
                    "--right", self.rp, self.rs, "widget")
        self.invoke(2, "--left", self.lp, "--right", self.rp, self.rs, "widget")

    def test_out_writes_json_for_same_different_and_unknown(self):
        self.pair_modules("same")
        human = self.invoke(0, *self.contexts, "--out", self.cwd / "same.json", "same")
        self.assertIn("same: same", human.stdout)
        saved = (self.cwd / "same.json").read_text(encoding="utf-8")
        self.assertEqual(json.loads(saved)["results"][0]["status"], "same")
        self.assertEqual(stat.S_IMODE((self.cwd / "same.json").stat().st_mode) & 0o077, 0)

        put(self.lp, "diff.py", b"a = 1\n")
        put(self.rp, "diff.py", b"a = 2\n")
        proc = self.invoke(1, *self.contexts, "--json",
                           "--out", self.cwd / "diff.json", "diff")
        self.assertEqual((self.cwd / "diff.json").read_text(encoding="utf-8"), proc.stdout)
        self.assertEqual(json.loads(proc.stdout)["results"][0]["status"], "different")

        proc = self.invoke(3, *self.contexts, "--json",
                           "--out", self.cwd / "mixed.json", "diff", "absent")
        rows = json.loads(proc.stdout)["results"]
        self.assertEqual([r["status"] for r in rows], ["different", "unknown"])
        self.assertEqual(json.loads((self.cwd / "mixed.json").read_text()), json.loads(proc.stdout))

    def test_out_never_overwrites_files_dirs_or_symlinks(self):
        existing = put(self.cwd, "existing.json", b"KEEP")
        self.invoke(2, *self.contexts, "--out", existing, "widget")
        self.assertEqual(existing.read_bytes(), b"KEEP")

        directory = self.cwd / "adir"
        directory.mkdir()
        self.invoke(2, *self.contexts, "--out", directory, "widget")

        target = put(self.cwd, "target.json", b"KEEP2")
        link = self.cwd / "link.json"
        link.symlink_to(target)
        self.invoke(2, *self.contexts, "--out", link, "widget")
        self.assertEqual(target.read_bytes(), b"KEEP2")

        dangling = self.cwd / "dangling.json"
        dangling.symlink_to(self.cwd / "never-created.json")
        self.invoke(2, *self.contexts, "--out", dangling, "widget")
        self.assertFalse((self.cwd / "never-created.json").exists())

    def test_out_failure_or_usage_error_writes_nothing(self):
        out = self.cwd / "usage.json"
        self.invoke(2, *self.contexts, "--out", out, "bad.name")
        self.assertFalse(out.exists())
        bad_parent = self.cwd / PRIVATE / "missing"
        self.invoke(2, *self.contexts, "--out", bad_parent / "out.json", "widget")
        self.assertFalse((bad_parent / "out.json").exists())
        self.invoke(2, *self.contexts, "--out", self.cwd / "a.json",
                    "--out", self.cwd / "b.json", "widget")
        self.assertFalse((self.cwd / "a.json").exists())
        self.assertFalse((self.cwd / "b.json").exists())

    def test_help_and_default_outputs_are_unchanged(self):
        help_text = self.invoke(0, "--help").stdout
        self.assertIn("--name-file", help_text)
        self.assertIn("--out", help_text)
        for line in help_text.splitlines():
            self.assertLessEqual(len(line), 60, line)
        commands = [line for line in help_text.splitlines() if line.startswith("python ")]
        self.assertEqual(len(commands), 1)

        self.pair_modules("widget")
        first = self.invoke(0, *self.contexts, "--json", "widget").stdout
        second = self.invoke(0, *self.contexts, "--json", "widget").stdout
        self.assertEqual(first, second)
        self.assertIn("widget: same", self.invoke(0, *self.contexts, "widget").stdout)

    def test_extension_namespace_and_package_priority_regressions(self):
        put(self.lp, "pkg.py")
        put(self.lp, "pkg/__init__.py")
        put(self.rp, "pkg/__init__.py")
        put(self.lp, "ns.py")
        put(self.lp, "ns/child.py", b"# child\n")
        put(self.rp, "ns.py")
        put(self.lp, "native.cpython-310-darwin.so")
        put(self.lp, "native.py")
        proc = self.invoke(3, *self.contexts, "--json", "pkg", "ns", "native")
        pkg, ns, native = json.loads(proc.stdout)["results"]
        self.assertEqual(pkg["cells"]["LL"]["kind"], "package")
        self.assertEqual(ns["cells"]["LL"]["kind"], "module")
        self.assertEqual(native["cells"]["LL"]["kind"], "unsupported")
        self.assertEqual(native["cells"]["LL"]["reason"], "extension")

    def test_record_conflicts_and_noncanonical_paths_regression(self):
        for site in (self.ls, self.rs):
            put(site, "widget.py")
            put(site, "other.py")
            put(site, "padded.py")
        good = sha256(DATA)
        bad = sha256(b"other")
        claim(self.ls, [
            ("widget.py", good, str(len(DATA))),
            ("widget.py", bad, str(len(DATA))),
            ("widget.py", "sha256=broken", ""),
            ("../other.py", good, str(len(DATA))),
            ("sub/../other.py", good, str(len(DATA))),
            ("padded.py", good + "=", str(len(DATA))),
        ])
        claim(self.rs, [("widget.py", good, str(len(DATA)))])
        proc = self.invoke(0, *self.contexts, "--json", "widget", "other", "padded")
        rows = {r["name"]: r for r in json.loads(proc.stdout)["results"]}
        self.assertEqual(rows["widget"]["installed"]["left"], "ambiguous")
        self.assertIsNone(rows["widget"]["installed"]["same_release"])
        self.assertEqual(rows["other"]["installed"]["left"], "unclaimed")
        self.assertEqual(rows["padded"]["installed"]["left"], "unknown")

    def test_name_file_tokens_are_never_opened_as_paths(self):
        outside = put(self.cwd, "outside.py", b"SECRET = 'never read'\n")
        for token in ("..", "../outside", "/etc/passwd"):
            with self.subTest(token=token):
                names = put(self.cwd, "traverse.txt", token.encode())
                self.invoke(2, *self.contexts, "--name-file", names)
        (self.lp / "linked.py").symlink_to(outside)
        proc = self.invoke(3, *self.contexts, "--json", "linked")
        self.assertEqual(json.loads(proc.stdout)["results"][0]["cells"]["LL"]["reason"],
                         "symlink")
        self.assertNotIn("SECRET", proc.stdout)


if __name__ == "__main__":
    unittest.main()
