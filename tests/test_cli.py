"""Offline black-box tests of the documented standalone command."""

import base64
import csv
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


CLI = Path(__file__).resolve().parents[1] / "import_swapcheck.py"
FLAGS = ("-I", "-S", "-B")
PRIVATE = "private-canary-48271"
TRAP = f"open('executed', 'w').write('{PRIVATE}')\n".encode()


def put(root, relative, data=TRAP):
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def sha256(data):
    digest = hashlib.sha256(data).digest()
    return "sha256=" + base64.urlsafe_b64encode(digest).decode().rstrip("=")


def claim(site, *rows, name="private_canary_48271", version="1.2"):
    info = site / f"{name}-{version}.dist-info"
    put(info, "METADATA", (
        f"Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n\n"
    ).encode())
    with (info / "RECORD").open("w", newline="", encoding="utf-8") as stream:
        csv.writer(stream).writerows(rows)


class CommandTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(prefix=PRIVATE + ",")
        self.addCleanup(temp.cleanup)
        self.cwd = Path(temp.name)
        self.lp, self.ls, self.rp, self.rs = roots = [
            self.cwd / label for label in ("left project", "left site", "right project", "right site")
        ]
        for root in roots:
            root.mkdir()
        self.contexts = ["--left", self.lp, self.ls, "--right", self.rp, self.rs]

    def invoke(self, expected, *args, flags=FLAGS, script=CLI):
        proc = subprocess.run(
            [sys.executable, *flags, script, *args],
            cwd=self.cwd, capture_output=True, text=True, timeout=10,
            env={"PYTHONPATH": str(self.cwd), "SYNTHETIC_TOKEN": PRIVATE},
        )
        output = proc.stdout + proc.stderr
        self.assertEqual(proc.returncode, expected, output)
        for forbidden in (PRIVATE, PRIVATE.replace("-", "_"), PRIVATE.replace("-", "."), "Traceback",
                          sha256(TRAP).split("=")[1], hashlib.sha256(TRAP).hexdigest()):
            self.assertNotIn(forbidden.casefold(), output.casefold())
        self.assertFalse((self.cwd / "executed").exists())
        return proc.stdout

    def receipt(self, expected, *names):
        data = json.loads(self.invoke(expected, *self.contexts, "--json", *names))
        self.assertEqual(data["schema"], 1)
        self.assertEqual([row["name"] for row in data["results"]], list(names))
        for row in data["results"]:
            self.assertEqual(set(row["cells"]), {"LL", "LR", "RL", "RR"})
        return data

    def result(self, expected, name="widget"):
        return self.receipt(expected, name)["results"][0]

    def test_both_inputs_must_change_to_uncover_right_site(self):
        put(self.lp, "widget.py", b"local")
        put(self.ls, "widget.py", b"old")
        put(self.rs, "widget.py", b"new")
        row = self.result(1)
        self.assertEqual((row["status"], row["bytes"]), ("different", "different"))
        self.assertEqual(row["installed"]["bytes"], "different")
        for key, origin in (("LL", "project"), ("LR", "project"), ("RL", "site"), ("RR", "site")):
            self.assertEqual(row["cells"][key]["origin"], origin)
        self.assertIs(row["project_swap_matches_right"], False)
        self.assertIs(row["site_swap_matches_right"], False)

    def test_either_single_swap_can_reproduce_right_content(self):
        put(self.ls, "widget.py", b"old")
        put(self.rp, "widget.py")
        put(self.rs, "widget.py")
        row = self.result(1)
        self.assertIs(row["project_swap_matches_right"], True)
        self.assertIs(row["site_swap_matches_right"], True)

    def test_role_and_form_count_separately_from_bytes(self):
        put(self.lp, "widget.py")
        put(self.rs, "widget.py")
        put(self.lp, "other.py", b"ignored")
        put(self.lp, "other/__init__.py")
        put(self.rp, "other.py")
        role, form = self.receipt(1, "widget", "other")["results"]
        for row in (role, form):
            self.assertEqual((row["status"], row["bytes"]), ("different", "same"))
        self.assertIsNone(role["project_swap_matches_right"])  # empty RP + LS
        self.assertIs(role["site_swap_matches_right"], True)  # role ignored
        self.assertEqual(form["cells"]["LL"]["kind"], "package")
        self.assertIs(form["project_swap_matches_right"], True)
        self.assertIs(form["site_swap_matches_right"], False)

    def test_hidden_site_drift_does_not_override_entry_comparison(self):
        for project in (self.lp, self.rp):
            put(project, "widget/__init__.py")
        put(self.ls, "widget.py", b"old")
        put(self.rs, "widget.py", b"new")
        row = self.result(0)
        self.assertEqual((row["status"], row["bytes"]), ("same", "same"))
        self.assertEqual(row["installed"]["bytes"], "different")

    def test_unsupported_cross_cell_only_limits_one_swap(self):
        put(self.lp, "widget.py")
        put(self.ls, "widget.so")
        put(self.rs, "widget.py", b"new")
        row = self.result(1)
        self.assertEqual(row["cells"]["RL"]["kind"], "unsupported")
        self.assertIsNone(row["project_swap_matches_right"])
        self.assertIs(row["site_swap_matches_right"], False)
        self.assertEqual(row["installed"]["bytes"], "unknown")

    def test_namespace_yields_to_regular_source_and_cache_is_ignored(self):
        put(self.lp, "widget/child.py")
        put(self.lp, "__pycache__/widget.cpython-310.pyc")
        put(self.ls, "widget.py", b"a\r\n")
        put(self.rs, "widget.py", b"a\n")
        row = self.result(1)
        self.assertEqual(row["cells"]["LL"]["origin"], "site")
        self.assertEqual(row["bytes"], "different")
        self.assertIs(row["project_swap_matches_right"], False)
        self.assertIs(row["site_swap_matches_right"], True)

    def test_unknown_dominates_difference_and_never_implies_byte_equality(self):
        for root in (self.lp, self.rp):
            (root / "partial").mkdir()
            put(root, "Widget.py")
        put(self.lp, "changed.py", b"one")
        put(self.rp, "changed.py", b"two")
        changed, partial, absent = self.receipt(3, "changed", "partial", "widget")["results"]
        self.assertEqual(changed["status"], "different")
        for row, kind in ((partial, "namespace"), (absent, "missing")):
            self.assertEqual(row["cells"]["LL"]["kind"], kind)
            self.assertEqual((row["status"], row["bytes"]), ("unknown", "unknown"))
            self.assertEqual(row["installed"]["left"], "unavailable")

    def test_unsupported_candidates_and_runner_stdlib(self):
        put(self.lp, "native.cpython-310-darwin.so")
        put(self.lp, "native.py")
        put(self.lp, "windows.pyd")
        put(self.lp, "legacy.pyc")
        put(self.lp, "oversize.py", b"x" * (8 * 1024 * 1024 + 1))
        put(self.lp, "json.py")
        for row in self.receipt(3, "native", "windows", "legacy", "oversize", "json")["results"]:
            self.assertEqual(row["cells"]["LL"]["kind"], "unsupported")
            self.assertEqual(row["status"], "unknown")

    def test_main_and_frozen_names_have_no_filesystem_origin(self):
        names = ("__main__", "__hello__", "__phello__")
        for name in names:
            for root in (self.lp, self.ls, self.rp, self.rs):
                put(root, name + ".py")
        for row in self.receipt(3, *names)["results"]:
            self.assertEqual(row["status"], "unknown")
            self.assertEqual(row["installed"]["left"], "unavailable")
            for cell in row["cells"].values():
                self.assertEqual((cell["kind"], cell["origin"]), ("unsupported", "none"))

    @unittest.skipUnless(hasattr(os, "mkfifo"), "POSIX named pipes")
    def test_symlinks_and_fifo_are_never_opened(self):
        target = put(self.cwd, "external/__init__.py")
        (self.lp / "linked.py").symlink_to(target)
        (self.lp / "directory").symlink_to(target.parent, target_is_directory=True)
        os.mkfifo(self.lp / "pipe.py")
        for row in self.receipt(3, "linked", "directory", "pipe")["results"]:
            self.assertEqual(row["cells"]["LL"]["kind"], "unsupported")

    def test_record_exact_paths_csv_optional_size_and_same_release_drift(self):
        entry = "widget/__init__.py"
        left = put(self.ls, entry)
        put(self.rs, entry, b"edited")
        claim(self.ls, (str(left), sha256(TRAP), ""))
        claim(self.rs, ("./" + entry, sha256(TRAP), len(TRAP)), name="Private.Canary.48271")
        info = self.result(1)["installed"]
        self.assertEqual((info["left"], info["right"]), ("match", "mismatch"))
        self.assertIs(info["same_release"], True)

    def test_duplicate_claims_and_malformed_hash_leave_status_intact(self):
        for site in (self.ls, self.rs):
            put(site, "widget.py")
        row = ("widget.py", sha256(TRAP), len(TRAP))
        claim(self.ls, row)
        claim(self.ls, row, name="second")
        claim(self.rs, ("widget.py", "sha256=broken!", len(TRAP)))
        info = self.result(0)["installed"]
        self.assertEqual((info["left"], info["right"]), ("ambiguous", "unknown"))
        self.assertIsNone(info["same_release"])

    def test_absolute_record_uses_site_reached_through_symlink_parent(self):
        child = self.ls / "child"
        child.mkdir()
        link = self.cwd / "link"
        link.symlink_to(child, target_is_directory=True)
        self.contexts[2] = link / ".."
        wrong = put(self.cwd, "widget.py")
        actual = put(self.ls, "widget.py")
        put(self.rs, "widget.py")
        claim(self.rs, ("widget.py", sha256(TRAP), len(TRAP)))
        claim(self.ls, (str(wrong), sha256(TRAP), len(TRAP)))
        info = self.result(0)["installed"]
        self.assertEqual(info["left"], "unclaimed")
        self.assertIsNone(info["same_release"])
        claim(self.ls, (str(actual.resolve()), sha256(TRAP), len(TRAP)))
        info = self.result(0)["installed"]
        self.assertEqual(info["left"], "match")
        self.assertIs(info["same_release"], True)

    def test_no_hash_no_claim_and_different_release(self):
        for site in (self.ls, self.rs):
            put(site, "widget.py")
            put(site, "extra.py")
        claim(self.ls, ("widget.py", "", ""))
        claim(self.rs, ("widget.py", sha256(TRAP), len(TRAP)), version="2.0")
        widget, extra = self.receipt(0, "widget", "extra")["results"]
        self.assertEqual(widget["installed"]["left"], "no-hash")
        self.assertIs(widget["installed"]["same_release"], False)
        self.assertEqual(extra["installed"]["right"], "unclaimed")

    def test_symlinked_record_cannot_supply_a_match(self):
        for site in (self.ls, self.rs):
            put(site, "widget.py")
        claim(self.ls, ("widget.py", sha256(TRAP), len(TRAP)))
        record = next(self.ls.glob("*.dist-info/RECORD"))
        record.symlink_to(record.rename(self.cwd / "outside"))
        self.assertEqual(self.result(0)["installed"]["left"], "unknown")

    def test_isolation_hooks_and_human_output(self):
        put(self.cwd, "sitecustomize.py")
        put(self.cwd, "base64.py")
        for site in (self.ls, self.rs):
            put(site, "widget.py")
        for hook, warning in ((PRIVATE + ".pth", ".pth"), (PRIVATE + ".start", ".start"),
                              ("sitecustomize.py", "sitecustomize"), ("usercustomize.py", "usercustomize")):
            with self.subTest(hook=hook):
                trap = put(self.ls, hook, b"import widget\n")
                warnings = self.receipt(0, "widget")["warnings"]
                self.assertEqual(warnings["left"], [warning])
                self.assertFalse(warnings["right"])
                self.assertIn("widget", self.invoke(0, *self.contexts, "widget"))
                trap.unlink()
        self.assertFalse(list(self.cwd.rglob("__pycache__")))

    def test_closed_pipe_returns_two_without_shutdown_diagnostics(self):
        names = [f"fixture_{i}" for i in range(256)]
        for args in (["--help"], [*self.contexts, "widget"], [*self.contexts, "--json", *names]):
            reader, writer = os.pipe()
            os.close(reader)
            with self.subTest(first=args[0], count=len(args)), os.fdopen(writer, "wb") as sink:
                proc = subprocess.run([sys.executable, *FLAGS, CLI, *args], cwd=self.cwd,
                                      stdout=sink, stderr=subprocess.PIPE, timeout=10)
                self.assertEqual(proc.returncode, 2, proc.stderr)
                self.assertEqual(proc.stderr, b"")

    def test_missing_startup_flags_and_bad_arguments_are_redacted(self):
        script = put(self.cwd, "check.py", CLI.read_bytes())
        put(self.cwd, "base64.py")
        for omitted in FLAGS:
            with self.subTest(omitted=omitted):
                flags = tuple(flag for flag in FLAGS if flag != omitted)
                self.invoke(2, *self.contexts, "widget", flags=flags, script=script)
        for name in ("a.b", "class", "é", "", "../" + PRIVATE, "--" + PRIVATE):
            with self.subTest(name=name):
                self.invoke(2, *self.contexts, name)
        for root in ("", self.cwd / PRIVATE, script):
            self.invoke(2, "--left", root, self.ls, "--right", self.rp, self.rs, "widget")
        self.invoke(2, *self.contexts, "--left", self.lp, self.ls, "widget")
        self.invoke(2, *self.contexts)


if __name__ == "__main__":
    unittest.main()
